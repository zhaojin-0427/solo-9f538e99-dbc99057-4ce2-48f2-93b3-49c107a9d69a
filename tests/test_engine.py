"""引擎几何与返修求解的单元测试（整数毫米口径）。"""

import copy

import pytest

from app.engine import (
    ValidationError,
    analyze_project,
    evaluate_stops,
    expand_plan,
    normalize_project,
    preview_at,
    shift_plan,
)
from app.presets import preset_project


def demo():
    return normalize_project(preset_project("demo"))


def pass_case():
    return normalize_project(preset_project("pass"))


def impossible():
    return normalize_project(preset_project("impossible"))


# ---------------------------------------------------------------- 示例基线

def test_demo_first_stop_has_exactly_1mm_neighbor_leak():
    p = demo()
    res = analyze_project(p)
    assert res["overall_pass"] is False
    assert res["pass_count"] == 2
    s1 = res["stops"][0]
    assert s1["id"] == "s1" and s1["pass"] is False
    assert s1["target_full"] is True
    assert len(s1["leaks"]) == 1
    leak = s1["leaks"][0]
    assert leak["cell_name"] == "图B·小鹿"
    assert leak["overlap_mm"] == 1
    assert leak["overlap_d"] == [39, 39]


def test_pass_preset_all_stops_pass():
    res = analyze_project(pass_case())
    assert res["overall_pass"] is True
    assert res["pass_count"] == 3
    assert all(not s["leaks"] for s in res["stops"])


def test_impossible_preset_marks_stop_and_keeps_measurements():
    p = impossible()
    res = analyze_project(p)
    assert res["overall_pass"] is False
    adv = res["repairs"]
    assert adv["any_feasible"] is False
    assert len(adv["unsolved_stops"]) == 1
    assert adv["unsolved_stops"][0]["id"] == "s1"
    # 实测数据原样保留在项目里
    assert p["stops"][0]["d_lo"] == 46 and p["stops"][0]["d_hi"] == 46


# ---------------------------------------------------------------- 移图返修

def test_shift_plan_finds_delta_plus_one_and_recheck_passes():
    p = demo()
    plan = shift_plan(p)
    assert plan["feasible"] is True
    assert plan["delta"] == 1
    assert plan["direction"] == "right"
    # 新坐标仍在条内
    for c in plan["new_cells"]:
        assert c["x"] >= 0
        assert c["x"] + c["w"] <= p["strip_length"]
    # 用推荐尺寸复核：全档合格
    fixed = copy.deepcopy(p)
    fixed["cells"] = plan["new_cells"]
    assert analyze_project(fixed)["overall_pass"] is True


def test_shift_plan_reports_all_feasible_segments():
    plan = shift_plan(demo())
    assert plan["feasible_segments"][0] == [1, 2]
    # δ=0 被禁止（当前漏格），δ=3 也会在第2档造成新漏格
    assert all(not (a <= 0 <= b) for a, b in plan["feasible_segments"])


def test_expand_cannot_fix_leak_only_case():
    p = demo()
    plan = expand_plan(p)
    assert plan["feasible"] is False
    assert plan["dimensions"]["expand_left_mm"] == 0
    assert plan["dimensions"]["expand_right_mm"] == 0
    assert any("邻格串窗" in r for r in plan["reasons"])


# ---------------------------------------------------------------- 扩窗返修

def _clip_project():
    # 窗右侧切了 3mm：目标 [40,103]，窗 [40,100]，左缘恰好贴齐
    return normalize_project({
        "window_left": 40, "window_right": 100,
        "expand_left": 10, "expand_right": 8,
        "strip_length": 200, "anchor": 0,
        "cells": [{"id": "c1", "name": "主图", "x": 40, "w": 63}],
        "stops": [{"id": "s1", "name": "一档", "d_lo": 0, "d_hi": 0, "cell_id": "c1"}],
    })


def test_expand_fixes_right_clip_within_budget():
    p = _clip_project()
    res = analyze_project(p)
    assert res["stops"][0]["target_full"] is False
    assert res["stops"][0]["target"]["clear_right"] == -3
    plan = expand_plan(p)
    assert plan["feasible"] is True
    d = plan["dimensions"]
    assert d["window_right"] == 103          # 刚好扩到所需
    assert d["expand_right_mm"] == 3
    assert d["expand_left_mm"] == 0
    fixed = copy.deepcopy(p)
    fixed["window_left"], fixed["window_right"] = d["window_left"], d["window_right"]
    assert analyze_project(fixed)["overall_pass"] is True


def test_expand_budget_shortage_is_infeasible_and_reported():
    p = _clip_project()
    p["expand_right"] = 2  # 只允许扩 2，需要 3
    plan = expand_plan(p)
    assert plan["feasible"] is False
    assert plan["dimensions"]["window_right"] == 102  # 取边界最优
    assert any("右扩量不足" in r for r in plan["reasons"])


def test_expand_left_clip():
    p = normalize_project({
        "window_left": 55, "window_right": 130,
        "expand_left": 10, "expand_right": 0,
        "strip_length": 200, "anchor": 0,
        # 目标 [45,85]，左缘 45 比窗左缘 55 靠左 10mm
        "cells": [{"id": "c1", "name": "主图", "x": 45, "w": 40}],
        "stops": [{"id": "s1", "name": "一档", "d_lo": 0, "d_hi": 0, "cell_id": "c1"}],
    })
    plan = expand_plan(p)
    assert plan["feasible"] is True
    assert plan["dimensions"]["window_left"] == 45
    assert plan["dimensions"]["expand_left_mm"] == 10


# ---------------------------------------------------------------- 边界口径

def test_edge_touch_is_not_a_leak():
    p = normalize_project({
        "window_left": 50, "window_right": 130,
        "expand_left": 0, "expand_right": 0,
        "strip_length": 220, "anchor": 0,
        "cells": [
            {"id": "a", "name": "A", "x": 20, "w": 50},
            {"id": "b", "name": "B", "x": 90, "w": 50},
        ],
        # d=40 时 B 左缘 = 130，恰好贴窗右缘；A 区间 [60,110] 全在窗内
        "stops": [{"id": "s1", "name": "一档", "d_lo": 40, "d_hi": 40, "cell_id": "a"}],
    })
    s = evaluate_stops(p)[0]
    assert s["pass"] is True
    assert s["leaks"] == []
    assert len(s["edge_touches"]) == 1


def test_wide_range_forces_full_sweep_containment():
    # 位移跨度 20mm：目标在两端分别贴不同窗边，窗必须覆盖整个扫掠
    p = normalize_project({
        "window_left": 30, "window_right": 110,
        "expand_left": 0, "expand_right": 0,
        "strip_length": 200, "anchor": 0,
        "cells": [{"id": "a", "name": "A", "x": 10, "w": 50}],
        "stops": [{"id": "s1", "name": "一档", "d_lo": 20, "d_hi": 40, "cell_id": "a"}],
    })
    # 扫掠 [30,100] 正好在窗 [30,110] 内 -> 合格
    assert analyze_project(p)["overall_pass"] is True
    p["window_right"] = 99
    res = analyze_project(p)
    assert res["stops"][0]["pass"] is False
    assert res["stops"][0]["target"]["clear_right"] == -1


def test_preview_at_matches_direct_intervals():
    p = demo()
    pv = preview_at(p, 39)
    b = next(c for c in pv["cells"] if c["id"] == "cB")
    assert b["interval"] == [129, 179]
    assert b["intersects"] is True
    assert b["overlap_mm"] == 1


# ---------------------------------------------------------------- 校验

@pytest.mark.parametrize("mutate, fragment", [
    (lambda p: p.update(window_left=130, window_right=50), "左缘"),
    (lambda p: p.update(expand_left=-1), "可扩量不能为负"),
    (lambda p: p.update(strip_length=0), "拉条长度"),
    (lambda p: p["cells"][0].update(x=999), "超出拉条长度"),
    (lambda p: p["stops"][0].update(d_lo=99, d_hi=1), "下限"),
    (lambda p: p["stops"][0].update(cell_id="nope"), "不存在"),
    (lambda p: p.update(cells=[]), "至少要录入一个图格"),
    (lambda p: p.update(stops=[]), "至少要录入一个档位"),
])
def test_validation_rejects_bad_input(mutate, fragment):
    raw = preset_project("demo")
    mutate(raw)
    with pytest.raises(ValidationError) as ei:
        normalize_project(raw)
    assert any(fragment in msg for msg in ei.value.errors)


def test_integer_strings_accepted():
    raw = preset_project("demo")
    raw["window_left"] = "50"
    raw["cells"][0]["x"] = "20"
    p = normalize_project(raw)
    assert p["window_left"] is 50 and isinstance(p["window_left"], int)
    assert p["cells"][0]["x"] == 20
