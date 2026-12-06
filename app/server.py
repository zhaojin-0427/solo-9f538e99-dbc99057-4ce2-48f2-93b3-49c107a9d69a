"""Flask 打样台后端：页面 + JSON API。

工作流状态机：
  录入/保存 (POST /api/project)
    -> 试装校验 (POST /api/analyze)，结果带返修方案
    -> 下发返修单 (POST /api/repair/issue)
    -> 应用返修尺寸 (POST /api/repair/apply)：design_seq +1，旧实测不再对版
    -> 重测 (POST /api/retest)：更新实测、旧返修单全部停用、自动重新试装
    -> 最新实测对当前样版且全部合格 -> 交样 (POST /api/submit)

任何改动都会使旧分析/交样单失效；交样闸门以指纹 + 版本对齐为准。
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

from flask import Flask, jsonify, render_template, request

from .engine import (
    ValidationError,
    analyze_project,
    fingerprint,
    normalize_project,
    preview_at,
)
from .presets import PRESETS, preset_project
from .store import Store, now_iso


def _design_fingerprint(p: dict[str, Any]) -> str:
    import hashlib
    import json

    part = {
        k: p[k]
        for k in (
            "window_left",
            "window_right",
            "expand_left",
            "expand_right",
            "strip_length",
            "anchor",
            "cells",
        )
    }
    return hashlib.sha1(
        json.dumps(part, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()[:16]


def _measure_fingerprint(p: dict[str, Any]) -> str:
    import hashlib
    import json

    return hashlib.sha1(
        json.dumps(p["stops"], ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()[:16]


def gate_checks(state: dict[str, Any]) -> dict[str, Any]:
    """交样前的三道闸门。"""
    p = state["project"]
    analysis = state.get("analysis")
    fp = fingerprint(p)
    checks = [
        {
            "key": "analysis_current",
            "label": "已对当前录入完成试装校验",
            "ok": analysis is not None and analysis.get("fingerprint") == fp,
            "detail": (
                "试装结果与当前尺寸/实测指纹一致"
                if analysis is not None and analysis.get("fingerprint") == fp
                else "录入或返修后尚未重新试装，或试装结果已过期"
            ),
        },
        {
            "key": "all_pass",
            "label": "最新试装所有档位合格",
            "ok": bool(analysis and analysis.get("overall_pass")),
            "detail": (
                f'{analysis["pass_count"]}/{analysis["stop_count"]} 档合格'
                if analysis
                else "尚无试装结果"
            ),
        },
        {
            "key": "measure_aligned",
            "label": "实测数据对应当前样版（返修后已重测）",
            "ok": state.get("measured_against_design_seq") == state.get("design_seq"),
            "detail": (
                f'实测对版版本 v{state.get("measured_against_design_seq")} / '
                f'当前样版 v{state.get("design_seq")}'
                if state.get("measured_against_design_seq") != state.get("design_seq")
                else f'实测与当前样版同为 v{state.get("design_seq")}'
            ),
        },
    ]
    return {"can_submit": all(c["ok"] for c in checks), "checks": checks}


def create_app(data_path: str | Path | None = None) -> Flask:
    app = Flask(__name__)
    app.config["JSON_AS_ASCII"] = False
    store = Store(data_path)
    app.extensions["proof_store"] = store

    def state_payload() -> dict[str, Any]:
        return {"ok": True, "state": store.get(), "gate": gate_checks(store.get())}

    # -- 页面 ----------------------------------------------------------------

    @app.get("/")
    def index():
        return render_template("index.html")

    @app.get("/healthz")
    def healthz():
        return jsonify({"ok": True, "service": "pop-up-book-proof"})

    # -- 状态与示例 -----------------------------------------------------------

    @app.get("/api/state")
    def api_state():
        st = store.get()
        return jsonify({"ok": True, "state": st, "gate": gate_checks(st)})

    @app.get("/api/presets")
    def api_presets():
        return jsonify(
            {
                "ok": True,
                "presets": [
                    {"id": key, "label": meta["label"]} for key, meta in PRESETS.items()
                ],
            }
        )

    @app.post("/api/reset")
    def api_reset():
        body = request.get_json(silent=True) or {}
        preset = body.get("preset", "demo")
        if preset not in PRESETS:
            return jsonify({"ok": False, "error": f"未知示例：{preset}"}), 400
        st = store.reset(preset)
        return jsonify({"ok": True, "state": st, "gate": gate_checks(st)})

    # -- 录入保存 -------------------------------------------------------------

    @app.post("/api/project")
    def api_save_project():
        payload = request.get_json(silent=True)
        if payload is None:
            return jsonify({"ok": False, "error": "请求体必须是 JSON。"}), 400
        try:
            project = normalize_project(payload)
        except ValidationError as exc:
            return jsonify({"ok": False, "error": "录入校验未通过", "errors": exc.errors}), 400

        def apply(st: dict[str, Any]) -> None:
            old = st["project"]
            if _design_fingerprint(old) != _design_fingerprint(project):
                st["design_seq"] += 1
            if _measure_fingerprint(old) != _measure_fingerprint(project):
                st["measure_seq"] += 1
            st["project"] = project
            # 整份录入保存时，随表提交的档位实测即视为对当前样版的实测
            st["measured_against_design_seq"] = st["design_seq"]
            st["analysis"] = None
            st["submission"] = None
            for order in st["repair_orders"]:
                if order.get("status") == "issued":
                    order["status"] = "superseded"
                    order["closed_at"] = now_iso()

        store.mutate(apply)
        return state_payload()

    # -- 试装 -----------------------------------------------------------------

    @app.post("/api/analyze")
    def api_analyze():
        def apply(st: dict[str, Any]) -> dict[str, Any]:
            try:
                project = normalize_project(st["project"])
            except ValidationError as exc:
                return {"_validation_errors": exc.errors}
            analysis = analyze_project(project)
            analysis["analyzed_at"] = now_iso()
            st["analysis"] = analysis
            return analysis

        result = store.mutate(apply)
        if isinstance(result, dict) and "_validation_errors" in result:
            return jsonify(
                {"ok": False, "error": "存档数据校验失败", "errors": result["_validation_errors"]}
            ), 400
        return state_payload()

    @app.get("/api/preview")
    def api_preview():
        try:
            d = int(request.args.get("d", "0"))
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": "d 必须是整数毫米。"}), 400
        st = store.get()
        return jsonify({"ok": True, "preview": preview_at(st["project"], d)})

    # -- 返修单 ---------------------------------------------------------------

    @app.post("/api/repair/issue")
    def api_repair_issue():
        body = request.get_json(silent=True) or {}
        strategy = body.get("strategy")
        if strategy not in ("expand", "shift"):
            return jsonify({"ok": False, "error": "strategy 必须是 expand 或 shift。"}), 400

        st = store.get()
        analysis = analyze_project(st["project"])
        if analysis["overall_pass"]:
            return (
                jsonify({"ok": False, "error": "当前试装已全部合格，无需下发返修单。"}),
                409,
            )
        plan = next(
            (p for p in analysis["repairs"]["plans"] if p["strategy"] == strategy), None
        )
        if plan is None:
            return jsonify({"ok": False, "error": "没有该返修方案。"}), 400
        if not plan["feasible"]:
            return (
                jsonify(
                    {
                        "ok": False,
                        "error": "该返修方案在当前边界/条长内无解，请改用另一方案或调整录入。",
                        "plan": plan,
                    }
                ),
                409,
            )

        def apply(state: dict[str, Any]) -> dict[str, Any]:
            counter = state["id_counters"]["order"] + 1
            state["id_counters"]["order"] = counter
            order = {
                "id": f"RX-{counter:03d}",
                "strategy": strategy,
                "title": plan["title"],
                "status": "issued",
                "created_at": now_iso(),
                "issued_at": now_iso(),
                "dimensions": (
                    copy.deepcopy(plan["dimensions"])
                    if strategy == "expand"
                    else {
                        "delta": plan["delta"],
                        "delta_text": plan["delta_text"],
                        "cells": copy.deepcopy(plan["new_cells"]),
                    }
                ),
                "apply_note": plan["apply_note"],
                "analysis_fingerprint": analysis["fingerprint"],
            }
            state["repair_orders"].insert(0, order)
            return order

        order = store.mutate(apply)
        return jsonify({"ok": True, "order": order, **state_payload()})

    @app.post("/api/repair/apply")
    def api_repair_apply():
        body = request.get_json(silent=True) or {}
        order_id = body.get("order_id")
        st = store.get()
        order = next((o for o in st["repair_orders"] if o["id"] == order_id), None)
        if order is None:
            return jsonify({"ok": False, "error": f"找不到返修单 {order_id}。"}), 404
        if order.get("status") != "issued":
            return (
                jsonify(
                    {
                        "ok": False,
                        "error": f"返修单 {order_id} 当前状态为 {order.get('status')}，不能应用。",
                    }
                ),
                409,
            )

        def apply(state: dict[str, Any]) -> None:
            target = next(o for o in state["repair_orders"] if o["id"] == order_id)
            proj = state["project"]
            if target["strategy"] == "expand":
                d = target["dimensions"]
                proj["window_left"] = int(d["window_left"])
                proj["window_right"] = int(d["window_right"])
            else:
                proj["cells"] = copy.deepcopy(target["dimensions"]["cells"])
            target["status"] = "applied"
            target["applied_at"] = now_iso()
            for other in state["repair_orders"]:
                if other["id"] != order_id and other.get("status") == "issued":
                    other["status"] = "superseded"
                    other["closed_at"] = now_iso()
            # 样版几何已变：旧实测不再对版，必须重测后才能交样
            state["design_seq"] += 1
            state["analysis"] = None
            state["submission"] = None

        store.mutate(apply)
        return state_payload()

    # -- 重测 -----------------------------------------------------------------

    @app.post("/api/retest")
    def api_retest():
        body = request.get_json(silent=True) or {}
        ranges = body.get("ranges")
        if not isinstance(ranges, list) or not ranges:
            return jsonify({"ok": False, "error": "请提交各档最新实测位移范围。"}), 400

        st = store.get()
        stop_ids = {s["id"] for s in st["project"]["stops"]}
        parsed: dict[str, tuple[int, int]] = {}
        errors: list[str] = []
        for idx, item in enumerate(ranges, start=1):
            if not isinstance(item, dict):
                errors.append(f"第 {idx} 条实测数据格式不正确。")
                continue
            sid = str(item.get("id") or "").strip()
            if sid not in stop_ids:
                errors.append(f"实测数据包含未知档位 id={sid!r}。")
                continue
            try:
                lo = int(item["d_lo"])
                hi = int(item["d_hi"])
            except (KeyError, TypeError, ValueError):
                errors.append(f"档位 {sid} 的位移范围必须是整数毫米。")
                continue
            if lo > hi:
                errors.append(f"档位 {sid} 的位移下限 {lo} 大于上限 {hi}。")
                continue
            parsed[sid] = (lo, hi)
        missing = stop_ids - set(parsed)
        if missing:
            errors.append(f"缺少档位实测：{sorted(missing)}。")
        if errors:
            return jsonify({"ok": False, "error": "重测数据校验未通过", "errors": errors}), 400

        def apply(state: dict[str, Any]) -> None:
            for s in state["project"]["stops"]:
                s["d_lo"], s["d_hi"] = parsed[s["id"]]
            counter = state["id_counters"]["retest"] + 1
            state["id_counters"]["retest"] = counter
            record = {
                "id": f"RT-{counter:03d}",
                "at": now_iso(),
                "ranges": [
                    {"id": sid, "d_lo": parsed[sid][0], "d_hi": parsed[sid][1]}
                    for sid in (s["id"] for s in state["project"]["stops"])
                ],
            }
            state["retests"].insert(0, record)
            state["measure_seq"] += 1
            state["measured_against_design_seq"] = state["design_seq"]
            # 重测一轮：所有旧返修单停用
            for order in state["repair_orders"]:
                if order.get("status") != "void":
                    order["status"] = "void"
                    order["voided_at"] = now_iso()
            state["submission"] = None
            analysis = analyze_project(state["project"])
            analysis["analyzed_at"] = now_iso()
            state["analysis"] = analysis

        store.mutate(apply)
        return state_payload()

    # -- 交样 -----------------------------------------------------------------

    @app.post("/api/submit")
    def api_submit():
        st = store.get()
        gate = gate_checks(st)
        if not gate["can_submit"]:
            return (
                jsonify(
                    {
                        "ok": False,
                        "error": "交样闸门未通过："
                        + "；".join(c["label"] for c in gate["checks"] if not c["ok"]),
                        "gate": gate,
                    }
                ),
                409,
            )

        def apply(state: dict[str, Any]) -> dict[str, Any]:
            counter = state["id_counters"]["submission"] + 1
            state["id_counters"]["submission"] = counter
            analysis = state["analysis"]
            sheet = {
                "id": f"JY-{counter:03d}",
                "at": now_iso(),
                "design_seq": state["design_seq"],
                "measure_seq": state["measure_seq"],
                "fingerprint": analysis["fingerprint"],
                "project": copy.deepcopy(state["project"]),
                "stop_results": [
                    {
                        "name": s["name"],
                        "d_lo": s["d_lo"],
                        "d_hi": s["d_hi"],
                        "cell_name": s["cell_name"],
                        "pass": s["pass"],
                        "target_sweep": s["target"]["sweep"],
                        "clear_left": s["target"]["clear_left"],
                        "clear_right": s["target"]["clear_right"],
                        "leaks": [
                            {"cell_name": lk["cell_name"], "overlap_mm": lk["overlap_mm"]}
                            for lk in s["leaks"]
                        ],
                    }
                    for s in analysis["stops"]
                ],
                "repair_orders": [
                    {"id": o["id"], "strategy": o["strategy"], "status": o["status"],
                     "title": o["title"]}
                    for o in state["repair_orders"]
                ],
                "retest_count": len(state["retests"]),
            }
            state["submission"] = sheet
            return sheet

        sheet = store.mutate(apply)
        return jsonify({"ok": True, "submission": sheet, **state_payload()})

    @app.errorhandler(404)
    def not_found(_err):
        if request.path.startswith("/api/"):
            return jsonify({"ok": False, "error": "接口不存在"}), 404
        return render_template("index.html"), 404

    return app


# gunicorn / flask 入口：app.server:app
app = create_app()


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(__import__("os").environ.get("PORT", "8000")), debug=False)
