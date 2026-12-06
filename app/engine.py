"""立体书拉条打样 —— 一维水平位移几何校验引擎。

所有尺寸均为整数毫米（mm）。

坐标约定（与前端预览完全一致）：
- 纸面坐标 X：录入的“已开窗左右边”就位于该坐标系；
- 位移 d：拉条相对装配基准的水平位移，向右为正；每档给出实测范围 [d_lo, d_hi]；
- 图格位置 x：图格左缘相对“拉条左端”的距离，图格宽 w，故图格在条上占 [x, x+w]；
- anchor：位移 d=0 时拉条左端在纸面坐标系中的位置（装配基准）。

于是图格 c 在位移 d 时位于纸面区间：
    [anchor + c.x + d, anchor + c.x + c.w + d]

判定口径：
- 某档指定图格必须在整段实测位移内“露全”：窗 [WL,WR] 必须覆盖该图格
  在 d∈[d_lo,d_hi] 上的扫掠并集 [anchor+x+d_lo, anchor+x+w+d_hi]；
- 其余图格在整段位移内“不能露出”：其扫掠并集与窗不得有正长度重叠
  （端点相贴视为不露出，结果里给“贴边”提示）；
- 图格必须始终在拉条长度内：0 <= x 且 x+w <= strip_length。
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
from typing import Any

# ---------------------------------------------------------------------------
# 输入校验
# ---------------------------------------------------------------------------

_INT_RE = re.compile(r"^-?\d+$")


class ValidationError(ValueError):
    """录入数据不合法；errors 为面向用户的中文错误列表。"""

    def __init__(self, errors: list[str]):
        super().__init__("; ".join(errors))
        self.errors = errors


def _mm(value: Any, field: str, errors: list[str]) -> int | None:
    """把整数毫米输入严格转成 int；接受整数、整数字符串、整值浮点。"""
    if isinstance(value, bool):
        errors.append(f"「{field}」必须是整数毫米，不能是布尔值。")
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str) and _INT_RE.match(value.strip()):
        return int(value.strip())
    errors.append(f"「{field}」必须填写整数毫米，收到的是 {value!r}。")
    return None


def _name(value: Any, field: str, errors: list[str], default: str = "") -> str:
    if value is None or (isinstance(value, str) and not value.strip()):
        if default:
            return default
        errors.append(f"「{field}」不能为空。")
        return ""
    text = str(value).strip()
    if len(text) > 40:
        errors.append(f"「{field}」最长 40 个字符。")
        return text[:40]
    return text


def normalize_project(data: dict[str, Any]) -> dict[str, Any]:
    """校验并规范化整份录入；返回干净的 project dict。"""
    if not isinstance(data, dict):
        raise ValidationError(["录入数据必须是 JSON 对象。"])

    errors: list[str] = []
    p: dict[str, Any] = {}

    wl = _mm(data.get("window_left"), "已开窗左缘", errors)
    wr = _mm(data.get("window_right"), "已开窗右缘", errors)
    el = _mm(data.get("expand_left"), "向左可扩量", errors)
    er = _mm(data.get("expand_right"), "向右可扩量", errors)
    length = _mm(data.get("strip_length"), "拉条长度", errors)
    anchor = _mm(data.get("anchor"), "装配基准条端坐标", errors)

    if wl is not None and wr is not None and wl >= wr:
        errors.append(f"已开窗左缘（{wl}）必须小于右缘（{wr}）。")
    if el is not None and el < 0:
        errors.append("向左可扩量不能为负。")
    if er is not None and er < 0:
        errors.append("向右可扩量不能为负。")
    if length is not None and length <= 0:
        errors.append("拉条长度必须是正整数毫米。")
    if anchor is None:
        anchor = 0

    raw_cells = data.get("cells")
    if not isinstance(raw_cells, list) or not raw_cells:
        errors.append("至少要录入一个图格。")
        raw_cells = []

    cells: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for idx, c in enumerate(raw_cells, start=1):
        if not isinstance(c, dict):
            errors.append(f"第 {idx} 个图格格式不正确。")
            continue
        cid = str(c.get("id") or f"c{idx}").strip()
        if cid in seen_ids:
            cid = f"{cid}-{idx}"
        seen_ids.add(cid)
        name = _name(c.get("name"), f"图格{idx}名称", errors, default=f"图格{idx}")
        x = _mm(c.get("x"), f"图格「{name or idx}」条上左缘", errors)
        w = _mm(c.get("w"), f"图格「{name or idx}」宽度", errors)
        if x is not None and x < 0:
            errors.append(f"图格「{name}」的条上左缘不能小于 0（图格须留在条内）。")
        if w is not None and w <= 0:
            errors.append(f"图格「{name}」的宽度必须是正整数。")
        if (
            x is not None
            and w is not None
            and length is not None
            and x >= 0
            and w > 0
            and x + w > length
        ):
            errors.append(
                f"图格「{name}」占条上 [{x}, {x + w}]，超出拉条长度 {length}"
                f"（右端多出 {x + w - length}mm，图格须留在条内）。"
            )
        if x is not None and w is not None and w > 0 and x >= 0:
            cells.append({"id": cid, "name": name, "x": x, "w": w})

    raw_stops = data.get("stops")
    if not isinstance(raw_stops, list) or not raw_stops:
        errors.append("至少要录入一个档位。")
        raw_stops = []

    cell_ids = {c["id"] for c in cells}
    stops: list[dict[str, Any]] = []
    seen_stop_ids: set[str] = set()
    for idx, s in enumerate(raw_stops, start=1):
        if not isinstance(s, dict):
            errors.append(f"第 {idx} 档格式不正确。")
            continue
        sid = str(s.get("id") or f"s{idx}").strip()
        if sid in seen_stop_ids:
            sid = f"{sid}-{idx}"
        seen_stop_ids.add(sid)
        name = _name(s.get("name"), f"第{idx}档名称", errors, default=f"第{idx}档")
        d0 = _mm(s.get("d_lo"), f"档位「{name}」实测位移下限", errors)
        d1 = _mm(s.get("d_hi"), f"档位「{name}」实测位移上限", errors)
        cid = str(s.get("cell_id") or "").strip()
        if not cid:
            errors.append(f"档位「{name}」没有指定应露出的图格。")
        elif cid not in cell_ids:
            errors.append(f"档位「{name}」指定的图格 id={cid} 不存在。")
        if d0 is not None and d1 is not None and d0 > d1:
            errors.append(
                f"档位「{name}」位移下限（{d0}）不能大于上限（{d1}）。"
            )
        if d0 is not None and d1 is not None and d0 <= d1 and cid in cell_ids:
            stops.append(
                {"id": sid, "name": name, "d_lo": d0, "d_hi": d1, "cell_id": cid}
            )

    if errors:
        raise ValidationError(errors)

    p.update(
        {
            "window_left": wl,
            "window_right": wr,
            "expand_left": el or 0,
            "expand_right": er or 0,
            "strip_length": length,
            "anchor": anchor,
            "cells": cells,
            "stops": stops,
        }
    )
    return p


def fingerprint(project: dict[str, Any]) -> str:
    """对决定试装结果的全部几何/实测数据取指纹。"""
    payload = {
        k: project[k]
        for k in (
            "window_left",
            "window_right",
            "expand_left",
            "expand_right",
            "strip_length",
            "anchor",
            "cells",
            "stops",
        )
    }
    blob = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha1(blob.encode("utf-8")).hexdigest()[:16]


# ---------------------------------------------------------------------------
# 几何计算
# ---------------------------------------------------------------------------


def swept_span(cell: dict[str, Any], anchor: int, d_lo: int, d_hi: int) -> tuple[int, int]:
    """图格在位移区间 [d_lo,d_hi] 上扫过的纸面并集 [左缘最小, 右缘最大]。"""
    return (anchor + cell["x"] + d_lo, anchor + cell["x"] + cell["w"] + d_hi)


def cell_at(cell: dict[str, Any], anchor: int, d: int) -> tuple[int, int]:
    """位移恰为 d 时图格的纸面区间。"""
    return (anchor + cell["x"] + d, anchor + cell["x"] + cell["w"] + d)


def _overlap_d_integer(
    cx: int, w: int, wl: int, wr: int, d_lo: int, d_hi: int
) -> list[int] | None:
    """整数位移 d 下，该图格与窗发生正长度重叠的 d 区间（整数端点）。"""
    lo = max(d_lo, wl - cx - w + 1)
    hi = min(d_hi, wr - cx - 1)
    return [lo, hi] if lo <= hi else None


def evaluate_stops(project: dict[str, Any]) -> list[dict[str, Any]]:
    """对每个档位做完整判定，返回逐档结果（不做返修建议）。"""
    wl = project["window_left"]
    wr = project["window_right"]
    anchor = project["anchor"]
    cells_by_id = {c["id"]: c for c in project["cells"]}

    results: list[dict[str, Any]] = []
    for s in project["stops"]:
        target = cells_by_id[s["cell_id"]]
        d0, d1 = s["d_lo"], s["d_hi"]
        tL, tR = swept_span(target, anchor, d0, d1)
        clear_left = tL - wl  # >=0：窗左缘在扫掠左端点左侧的余量
        clear_right = wr - tR  # >=0：窗右缘在扫掠右端点右侧的余量
        target_full = wl <= tL and tR <= wr

        leaks: list[dict[str, Any]] = []
        touches: list[dict[str, Any]] = []
        for c in project["cells"]:
            if c["id"] == target["id"]:
                continue
            sL, sR = swept_span(c, anchor, d0, d1)
            overlap_width = min(sR, wr) - max(sL, wl)
            if sR > wl and sL < wr:  # 扫掠并集与窗有正长度重叠
                cx = anchor + c["x"]
                od = _overlap_d_integer(cx, c["w"], wl, wr, d0, d1)
                leaks.append(
                    {
                        "cell_id": c["id"],
                        "cell_name": c["name"],
                        "sweep": [sL, sR],
                        "overlap_mm": overlap_width,
                        "overlap_d": od,
                        "side": "right" if sL >= wl else "left",
                    }
                )
            elif sR == wl or sL == wr:
                touches.append(
                    {
                        "cell_id": c["id"],
                        "cell_name": c["name"],
                        "sweep": [sL, sR],
                        "edge": "right_edge_at_window_left" if sR == wl else "left_edge_at_window_right",
                    }
                )

        reasons: list[str] = []
        if not target_full:
            if clear_left < 0:
                reasons.append(
                    f"指定图格「{target['name']}」整段扫掠区间 [{tL}, {tR}] "
                    f"左侧超出窗左缘 { -clear_left }mm（d={d0} 时最紧），"
                    f"需窗左缘 ≤ {tL}。"
                )
            if clear_right < 0:
                reasons.append(
                    f"指定图格「{target['name']}」整段扫掠区间 [{tL}, {tR}] "
                    f"右侧超出窗右缘 { -clear_right }mm（d={d1} 时最紧），"
                    f"需窗右缘 ≥ {tR}。"
                )
        for lk in leaks:
            od = lk["overlap_d"]
            d_txt = (
                f"位移 d∈[{od[0]}, {od[1]}]mm 时"
                if od and od[0] == od[1]
                else f"位移 d∈[{od[0]}, {od[1]}]mm 区间内"
                if od
                else "整段内"
            )
            reasons.append(
                f"邻格「{lk['cell_name']}」扫掠 [{lk['sweep'][0]}, {lk['sweep'][1]}] "
                f"与窗 [{wl}, {wr}] 重叠 {lk['overlap_mm']}mm，{d_txt}会露出。"
            )

        passed = target_full and not leaks
        results.append(
            {
                "id": s["id"],
                "name": s["name"],
                "d_lo": d0,
                "d_hi": d1,
                "cell_id": target["id"],
                "cell_name": target["name"],
                "window": [wl, wr],
                "target": {
                    "x": target["x"],
                    "w": target["w"],
                    "sweep": [tL, tR],
                    "clear_left": clear_left,
                    "clear_right": clear_right,
                },
                "target_full": target_full,
                "leaks": leaks,
                "edge_touches": touches,
                "pass": passed,
                "reasons": reasons,
            }
        )
    return results


def analyze_project(project: dict[str, Any]) -> dict[str, Any]:
    stops = evaluate_stops(project)
    overall = all(s["pass"] for s in stops)
    advice = advise_repairs(project, stops)
    return {
        "fingerprint": fingerprint(project),
        "overall_pass": overall,
        "stop_count": len(stops),
        "pass_count": sum(1 for s in stops if s["pass"]),
        "stops": stops,
        "repairs": advice,
        "analyzed_at": None,  # 由 server 盖时间戳
    }


def preview_at(project: dict[str, Any], d: int) -> dict[str, Any]:
    """滑杆在 d 时的实时画面数据（前端 JS 用同一公式）。"""
    wl, wr = project["window_left"], project["window_right"]
    anchor = project["anchor"]
    cells = []
    for c in project["cells"]:
        a, b = cell_at(c, anchor, d)
        overlap = min(b, wr) - max(a, wl)
        cells.append(
            {
                "id": c["id"],
                "name": c["name"],
                "interval": [a, b],
                "inside": wl <= a and b <= wr,
                "overlap_mm": max(0, overlap),
                "intersects": b > wl and a < wr,
            }
        )
    return {
        "d": d,
        "window": [wl, wr],
        "strip": [anchor + d, anchor + project["strip_length"] + d],
        "cells": cells,
    }


# ---------------------------------------------------------------------------
# 返修方案求解
# ---------------------------------------------------------------------------


def _clone_project(p: dict[str, Any]) -> dict[str, Any]:
    return copy.deepcopy(p)


def _candidate_verdict(candidate: dict[str, Any]) -> tuple[bool, list[dict[str, Any]]]:
    stops = evaluate_stops(candidate)
    return all(s["pass"] for s in stops), stops


def expand_plan(project: dict[str, Any]) -> dict[str, Any]:
    """方案 A：在可扩边界内扩窗（只向外扩），其余不动。

    扩窗只会让窗成为原窗的超集，因此它只能修复“目标图格被裁切”，
    不能消除“邻格串窗”（串窗必须靠整体移图或重新设计图格间距）。
    """
    wl0, wr0 = project["window_left"], project["window_right"]
    wl_min = wl0 - project["expand_left"]
    wr_max = wr0 + project["expand_right"]

    # 所有档位对目标图格的硬性要求：WL <= min_i A_i，WR >= max_i B_i
    wl_cap: int | None = None
    wr_floor: int | None = None
    for s in project["stops"]:
        t = next(c for c in project["cells"] if c["id"] == s["cell_id"])
        a_i = project["anchor"] + t["x"] + s["d_lo"]
        b_i = project["anchor"] + t["x"] + t["w"] + s["d_hi"]
        wl_cap = a_i if wl_cap is None else min(wl_cap, a_i)
        wr_floor = b_i if wr_floor is None else max(wr_floor, b_i)
    assert wl_cap is not None and wr_floor is not None

    # 在允许域内取改动最小的边：尽量保持原边，不够再扩到刚好满足的位置。
    wl_new = max(wl_min, min(wl0, wl_cap))
    wr_new = min(wr_max, max(wr0, wr_floor))

    candidate = _clone_project(project)
    candidate["window_left"] = wl_new
    candidate["window_right"] = wr_new
    ok, cand_stops = _candidate_verdict(candidate)

    left_budget_ok = wl_cap >= wl_min
    right_budget_ok = wr_floor <= wr_max
    residual = [
        {"id": s["id"], "name": s["name"], "reasons": s["reasons"]}
        for s in cand_stops
        if not s["pass"]
    ]

    reasons: list[str] = []
    if not left_budget_ok:
        reasons.append(
            f"左侧需要窗左缘 ≤ {wl_cap}，但向左扩窗边界只到 {wl_min}"
            f"（可扩 {project['expand_left']}mm），左扩量不足 {wl_min - wl_cap}mm。"
        )
    if not right_budget_ok:
        reasons.append(
            f"右侧需要窗右缘 ≥ {wr_floor}，但向右扩窗边界只到 {wr_max}"
            f"（可扩 {project['expand_right']}mm），右扩量不足 {wr_floor - wr_max}mm。"
        )
    leak_now = any(
        not s["pass"] and s["leaks"] for s in evaluate_stops(project)
    )
    if leak_now and ok is False:
        reasons.append("当前存在邻格串窗；扩窗只会把窗开大，无法把串入的邻格挡出去。")

    return {
        "strategy": "expand",
        "title": "方案 A · 边界内扩窗",
        "feasible": bool(ok),
        "dimensions": {
            "window_left": wl_new,
            "window_right": wr_new,
            "expand_left_mm": wl0 - wl_new,
            "expand_right_mm": wr_new - wr0,
            "bound_left": wl_min,
            "bound_right": wr_max,
        },
        "candidate_pass": bool(ok),
        "residual_stops": residual,
        "reasons": reasons,
        "apply_note": (
            f"按新尺寸重开天窗：左缘 {wl0}→{wl_new}（向左扩 {wl0 - wl_new}mm），"
            f"右缘 {wr0}→{wr_new}（向右扩 {wr_new - wr0}mm）；拉条与图格不动。"
        ),
    }


def _merge_intervals(intervals: list[tuple[int, int]]) -> list[tuple[int, int]]:
    if not intervals:
        return []
    intervals = sorted(intervals)
    merged = [list(intervals[0])]
    for a, b in intervals[1:]:
        if a <= merged[-1][1] + 1:  # 整数区间相邻也合并
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return [(a, b) for a, b in merged]


def shift_plan(project: dict[str, Any]) -> dict[str, Any]:
    """方案 B：保留原窗，把全部图格沿条整体平移 δ mm 后重印。

    δ>0 表示图格整体向纸面右方移（等价于重印时条上坐标 x→x+δ）。
    先由“图格留在条内”和各档目标露全求 δ 的基础区间，
    再扣除每个邻格串窗所禁止的 δ 整数区间。
    """
    wl0, wr0 = project["window_left"], project["window_right"]
    L = project["strip_length"]
    anchor = project["anchor"]

    # 条内容纳：0 <= x_j + δ 且 x_j + w_j + δ <= L
    strip_lo = max(-c["x"] for c in project["cells"])
    strip_hi = min(L - c["x"] - c["w"] for c in project["cells"])

    # 目标露全给出的 δ 上下界
    target_lo: int | None = None
    target_hi: int | None = None
    for s in project["stops"]:
        t = next(c for c in project["cells"] if c["id"] == s["cell_id"])
        # WL <= anchor + x_t + δ + d_lo  ->  δ >= WL - anchor - x_t - d_lo
        lo_i = wl0 - anchor - t["x"] - s["d_lo"]
        # WR >= anchor + x_t + w_t + δ + d_hi -> δ <= WR - anchor - x_t - w_t - d_hi
        hi_i = wr0 - anchor - t["x"] - t["w"] - s["d_hi"]
        target_lo = lo_i if target_lo is None else max(target_lo, lo_i)
        target_hi = hi_i if target_hi is None else min(target_hi, hi_i)
    assert target_lo is not None and target_hi is not None

    base_lo = max(strip_lo, target_lo)
    base_hi = min(strip_hi, target_hi)

    # 每个“档位 × 邻格”排除约束给出的禁止整数区间 [Uc+1, Lc-1]
    forbidden: list[tuple[int, int]] = []
    constraint_count = 0
    for s in project["stops"]:
        target = next(c for c in project["cells"] if c["id"] == s["cell_id"])
        d0, d1 = s["d_lo"], s["d_hi"]
        for c in project["cells"]:
            if c["id"] == target["id"]:
                continue
            constraint_count += 1
            sL = anchor + c["x"] + d0          # δ=0 时扫掠左端点
            sR = anchor + c["x"] + c["w"] + d1  # δ=0 时扫掠右端点
            # 不露出 ⇔ WR <= sL+δ（邻格在窗右）或 WL >= sR+δ（邻格在窗左）
            lc = wr0 - sL   # δ >= lc 走右侧排除
            uc = wl0 - sR   # δ <= uc 走左侧排除
            if uc + 1 <= lc - 1:
                forbidden.append((uc + 1, lc - 1))
    merged = _merge_intervals(forbidden)

    segments: list[list[int]] = []
    if base_lo <= base_hi:
        cur = base_lo
        for a, b in merged:
            if b < cur:
                continue
            if a > base_hi:
                break
            if a > cur:
                segments.append([cur, min(a - 1, base_hi)])
            cur = max(cur, b + 1)
            if cur > base_hi:
                break
        if cur <= base_hi:
            segments.append([cur, base_hi])

    # 选 |δ| 最小的可行量（重印位移最小）
    best_delta: int | None = None
    for a, b in segments:
        cand = a if a > 0 else b if b < 0 else 0
        if best_delta is None or (abs(cand), cand) < (abs(best_delta), best_delta):
            best_delta = cand

    reasons: list[str] = []
    if strip_lo > strip_hi:
        reasons.append("现有图格尺寸/位置本身无法全部留在拉条长度内。")
    if target_lo > target_hi:
        reasons.append(
            f"各档目标图格同时露全要求移图量 δ∈[{target_lo}, {target_hi}]，区间为空，"
            "与实测位移跨度/窗宽不兼容。"
        )
    if base_lo > base_hi:
        reasons.append(
            f"目标露全与“图格留在条内”冲突：条内允许 δ∈[{strip_lo}, {strip_hi}]，"
            f"目标要求 δ∈[{target_lo}, {target_hi}]，无交集。"
        )
    elif not segments:
        reasons.append(
            f"在条内允许的 δ∈[{base_lo}, {base_hi}]mm 中，全部 {constraint_count} 条"
            "邻格排除约束的禁止区间已覆盖所有整数移图量；整体移图无法同时满足。"
        )

    new_cells = None
    ok = False
    residual: list[dict[str, Any]] = []
    strip_margins = None
    if best_delta is not None:
        candidate = _clone_project(project)
        candidate["cells"] = [
            {**c, "x": c["x"] + best_delta} for c in project["cells"]
        ]
        ok, cand_stops = _candidate_verdict(candidate)
        residual = [
            {"id": s["id"], "name": s["name"], "reasons": s["reasons"]}
            for s in cand_stops
            if not s["pass"]
        ]
        new_cells = candidate["cells"]
        strip_margins = {
            "left_min": min(c["x"] for c in new_cells),
            "right_min": min(L - c["x"] - c["w"] for c in new_cells),
        }
        if not ok:
            reasons.append("求解出的移图量经逐档复核仍有未过档位。")

    if best_delta is None:
        delta_text = "无可行移图量"
        direction = "none"
    elif best_delta == 0:
        delta_text = "无需移动（δ=0）"
        direction = "none"
    elif best_delta > 0:
        delta_text = f"整体向右移 {best_delta}mm"
        direction = "right"
    else:
        delta_text = f"整体向左移 {-best_delta}mm"
        direction = "left"

    return {
        "strategy": "shift",
        "title": "方案 B · 保留原窗、整体移图重印",
        "feasible": bool(ok and best_delta is not None),
        "delta": best_delta,
        "direction": direction,
        "delta_text": delta_text,
        "base_range": [base_lo, base_hi],
        "strip_range": [strip_lo, strip_hi],
        "target_range": [target_lo, target_hi],
        "feasible_segments": segments[:20],
        "feasible_segment_count": len(segments),
        "new_cells": new_cells,
        "strip_margins": strip_margins,
        "candidate_pass": bool(ok),
        "residual_stops": residual,
        "reasons": reasons,
        "apply_note": (
            f"窗 [{wl0}, {wr0}] 不动；拉条图格整体{delta_text}后重印，"
            "各图格在条上的新左缘见尺寸表，且全部仍在条内。"
            if best_delta is not None
            else "保留原窗的前提下，找不到满足全部档位的整体移图量。"
        ),
    }


def advise_repairs(project: dict[str, Any], stops: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """汇总两类返修方案与无解档位。"""
    if stops is None:
        stops = evaluate_stops(project)
    plans = [expand_plan(project), shift_plan(project)]
    failed = [s for s in stops if not s["pass"]]
    feasible = [pl for pl in plans if pl["feasible"]]

    # 两个方案各自复核后仍不过的档位；只有“两个方案都救不回”的档位才标无解。
    unsolved: list[dict[str, Any]] = []
    if not feasible:
        plan_residual: dict[str, set[str]] = {}
        for pl in plans:
            for r in pl.get("residual_stops", []):
                plan_residual.setdefault(r["id"], set()).add(pl["strategy"])
        for s in failed:
            unsolved.append(
                {
                    "id": s["id"],
                    "name": s["name"],
                    "reasons": s["reasons"],
                    "repair_blockers": sorted(plan_residual.get(s["id"], set())),
                }
            )
    return {
        "needed": bool(failed),
        "any_feasible": bool(feasible),
        "plans": plans,
        "unsolved_stops": unsolved,
    }
