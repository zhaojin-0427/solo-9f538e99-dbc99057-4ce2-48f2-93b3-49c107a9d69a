"""内置示例录入（整数毫米）。

- demo：首屏演示案例——初检有一档邻格串窗 1mm，方案 B 整体移图 1mm 即可修复；
- pass：全部档位本就合格的基线；
- impossible：扩窗余量为 0、图格又铺满拉条没有移图余量，且实测位置差 1mm，
  两类返修都无解，用于演示“标出未过档位、保留实测”。
"""

from __future__ import annotations

PRESETS: dict[str, dict] = {
    "demo": {
        "label": "演示案例（首检不过 · 移图可修）",
        "project": {
            "window_left": 50,
            "window_right": 130,
            "expand_left": 12,
            "expand_right": 12,
            "strip_length": 220,
            "anchor": 0,
            "cells": [
                {"id": "cA", "name": "图A·松果", "x": 20, "w": 50},
                {"id": "cB", "name": "图B·小鹿", "x": 90, "w": 50},
                {"id": "cC", "name": "图C·月亮", "x": 160, "w": 50},
            ],
            "stops": [
                {"id": "s1", "name": "第1档·松果", "d_lo": 39, "d_hi": 51, "cell_id": "cA"},
                {"id": "s2", "name": "第2档·小鹿", "d_lo": -28, "d_hi": -22, "cell_id": "cB"},
                {"id": "s3", "name": "第3档·月亮", "d_lo": -98, "d_hi": -92, "cell_id": "cC"},
            ],
        },
    },
    "pass": {
        "label": "合格基线（三档全过）",
        "project": {
            "window_left": 50,
            "window_right": 130,
            "expand_left": 12,
            "expand_right": 12,
            "strip_length": 220,
            "anchor": 0,
            "cells": [
                {"id": "cA", "name": "图A·松果", "x": 20, "w": 50},
                {"id": "cB", "name": "图B·小鹿", "x": 90, "w": 50},
                {"id": "cC", "name": "图C·月亮", "x": 160, "w": 50},
            ],
            "stops": [
                {"id": "s1", "name": "第1档·松果", "d_lo": 42, "d_hi": 48, "cell_id": "cA"},
                {"id": "s2", "name": "第2档·小鹿", "d_lo": -28, "d_hi": -22, "cell_id": "cB"},
                {"id": "s3", "name": "第3档·月亮", "d_lo": -98, "d_hi": -92, "cell_id": "cC"},
            ],
        },
    },
    "impossible": {
        "label": "无解案例（无扩窗/移图余量）",
        "project": {
            "window_left": 45,
            "window_right": 85,
            "expand_left": 0,
            "expand_right": 0,
            "strip_length": 100,
            "anchor": 0,
            "cells": [
                {"id": "cA", "name": "图A·主图", "x": 0, "w": 40},
                {"id": "cB", "name": "图B·副图", "x": 40, "w": 60},
            ],
            "stops": [
                {"id": "s1", "name": "第1档", "d_lo": 46, "d_hi": 46, "cell_id": "cA"},
            ],
        },
    },
}

DEFAULT_PRESET = "demo"


def preset_project(name: str) -> dict:
    import copy

    if name not in PRESETS:
        raise KeyError(name)
    return copy.deepcopy(PRESETS[name]["project"])
