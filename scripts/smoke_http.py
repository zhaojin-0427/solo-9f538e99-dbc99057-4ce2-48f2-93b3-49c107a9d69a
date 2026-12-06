#!/usr/bin/env python3
"""对运行中的打样台做端到端冒烟：状态 -> 试装 -> 返修单 -> 应用 -> 重测停用旧单 -> 交样。

用法：python scripts/smoke_http.py [BASE_URL]
默认 http://127.0.0.1:8000
注意：会重置为内置 demo 示例并走完整返修交样流程，会改写服务端数据。
"""

from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request


def call(base: str, method: str, path: str, body: dict | None = None):
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        base + path,
        data=data,
        method=method,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        payload = json.loads(exc.read().decode("utf-8"))
        return exc.code, payload


def check(cond: bool, msg: str) -> None:
    mark = "PASS" if cond else "FAIL"
    print(f"[{mark}] {msg}")
    if not cond:
        sys.exit(1)


def main() -> int:
    base = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000").rstrip("/")
    print(f"== 冒烟目标：{base} ==")

    status, h = call(base, "GET", "/healthz")
    check(status == 200 and h.get("ok") is True, "健康检查 /healthz")

    status, h = call(base, "POST", "/api/reset", {"preset": "demo"})
    check(status == 200, "重置为 demo 示例")
    st = h["state"]
    a = st["analysis"]
    check(a["overall_pass"] is False and a["pass_count"] == 2,
          f"首检 2/3 合格且有未过档（实际 {a['pass_count']}/{a['stop_count']}）")
    leak_stop = next(s for s in a["stops"] if not s["pass"])
    check(any(l["cell_name"].startswith("图B") for l in leak_stop["leaks"]),
          "首检定位到图B 1mm 串窗")
    plans = {p["strategy"]: p for p in a["repairs"]["plans"]}
    check(plans["shift"]["feasible"] and plans["shift"]["delta"] == 1,
          "移图方案给出 δ=+1mm 且试算全过")
    check(not plans["expand"]["feasible"], "扩窗方案对纯串窗不可行（符合几何口径）")

    status, h = call(base, "POST", "/api/repair/issue", {"strategy": "shift"})
    check(status == 200 and h["order"]["id"] == "RX-001", "下发返修单 RX-001")
    order_id = h["order"]["id"]

    status, h = call(base, "POST", "/api/repair/apply", {"order_id": order_id})
    check(status == 200, "应用返修尺寸（图格整体 +1mm）")
    st = h["state"]
    check(st["project"]["cells"][0]["x"] == 21, "图格新左缘已写入（cA 20→21）")
    check(h["gate"]["can_submit"] is False, "返修后未重测，交样闸门关闭")

    ranges = [
        {"id": "s1", "d_lo": 39, "d_hi": 51},
        {"id": "s2", "d_lo": -28, "d_hi": -22},
        {"id": "s3", "d_lo": -98, "d_hi": -92},
    ]
    status, h = call(base, "POST", "/api/retest", {"ranges": ranges})
    check(status == 200, "提交重测实测范围")
    st = h["state"]
    check(all(o["status"] == "void" for o in st["repair_orders"]),
          "重测后旧返修单全部停用")
    check(st["analysis"]["overall_pass"] and st["analysis"]["pass_count"] == 3,
          "最新实测在返修样版上 3/3 合格")
    check(h["gate"]["can_submit"] is True, "三道闸门全部通过")

    status, h = call(base, "POST", "/api/submit")
    check(status == 200 and h["submission"]["id"] == "JY-001", "交样单 JY-001 生成")
    check(all(r["pass"] for r in h["submission"]["stop_results"]), "交样单逐档结论全合格")

    # 无解案例分支
    status, h = call(base, "POST", "/api/reset", {"preset": "impossible"})
    check(status == 200 and h["state"]["analysis"]["repairs"]["unsolved_stops"],
          "无解案例标出未过档位")
    status, h = call(base, "POST", "/api/submit")
    check(status == 409, "无解状态下交样被 409 拦截")

    print("== 冒烟全部通过 ==")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
