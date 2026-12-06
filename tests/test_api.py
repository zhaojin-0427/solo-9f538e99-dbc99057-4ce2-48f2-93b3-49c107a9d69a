"""Flask API 与完整返修/重测/交样状态机的端到端测试（test_client）。"""

import json

import pytest

from app.server import create_app
from app.presets import preset_project


@pytest.fixture()
def client(tmp_path):
    app = create_app(data_path=tmp_path / "project.json")
    app.config["TESTING"] = True
    return app.test_client()


def test_state_seeds_demo_with_failed_analysis(client):
    r = client.get("/api/state")
    assert r.status_code == 200
    data = r.get_json()
    assert data["ok"] is True
    st = data["state"]
    assert st["preset"] == "demo"
    assert st["analysis"]["overall_pass"] is False
    assert st["analysis"]["pass_count"] == 2
    assert data["gate"]["can_submit"] is False


def test_healthz(client):
    assert client.get("/healthz").status_code == 200


def test_project_validation_errors_return_400(client):
    bad = preset_project("demo")
    bad["window_left"] = 999
    bad["window_right"] = 10
    r = client.post("/api/project", json=bad)
    assert r.status_code == 400
    body = r.get_json()
    assert body["ok"] is False
    assert any("左缘" in e for e in body["errors"])


def test_full_repair_retest_submit_flow(client):
    # 1. 下发移图返修单（demo 的 shift 方案可行，expand 不可行）
    r = client.post("/api/repair/issue", json={"strategy": "shift"})
    assert r.status_code == 200, r.get_data(as_text=True)
    order = r.get_json()["order"]
    assert order["id"] == "RX-001"
    assert order["status"] == "issued"
    assert order["dimensions"]["delta"] == 1
    assert order["dimensions"]["cells"][0]["x"] == 21  # cA 20+1

    # 扩窗方案在 demo 上无解 -> 409
    r = client.post("/api/repair/issue", json={"strategy": "expand"})
    assert r.status_code == 409
    assert r.get_json()["plan"]["feasible"] is False

    # 不能重复应用已处理的单：先应用 RX-001
    r = client.post("/api/repair/apply", json={"order_id": "RX-001"})
    assert r.status_code == 200
    st = r.get_json()["state"]
    assert st["design_seq"] == 2
    assert st["project"]["cells"][0]["x"] == 21
    assert st["repair_orders"][0]["status"] == "applied"
    # 返修后旧实测不对版，闸门关闭
    gate = r.get_json()["gate"]
    assert gate["can_submit"] is False
    assert not gate["checks"][2]["ok"]

    # 应用一个不存在的单 -> 404
    assert client.post("/api/repair/apply", json={"order_id": "RX-999"}).status_code == 404

    # 2. 重测：沿用同一组实测（重印后按规程复测），提交后旧单停用并自动试装
    ranges = [
        {"id": "s1", "d_lo": 39, "d_hi": 51},
        {"id": "s2", "d_lo": -28, "d_hi": -22},
        {"id": "s3", "d_lo": -98, "d_hi": -92},
    ]
    r = client.post("/api/retest", json={"ranges": ranges})
    assert r.status_code == 200, r.get_data(as_text=True)
    data = r.get_json()
    st = data["state"]
    assert st["retests"][0]["id"] == "RT-001"
    assert st["measure_seq"] == 2
    assert st["measured_against_design_seq"] == st["design_seq"] == 2
    assert all(o["status"] == "void" for o in st["repair_orders"])
    assert st["analysis"]["overall_pass"] is True
    assert st["analysis"]["pass_count"] == 3
    assert data["gate"]["can_submit"] is True

    # 重测数据缺档 -> 400
    r = client.post("/api/retest", json={"ranges": [ranges[0]]})
    assert r.status_code == 400

    # 3. 交样
    r = client.post("/api/submit")
    assert r.status_code == 200, r.get_data(as_text=True)
    sub = r.get_json()["submission"]
    assert sub["id"] == "JY-001"
    assert len(sub["stop_results"]) == 3
    assert all(x["pass"] for x in sub["stop_results"])

    # 交样后再改数据 -> 交样单失效
    r = client.post("/api/reset", json={"preset": "pass"})
    assert r.status_code == 200
    st = r.get_json()["state"]
    assert st["submission"] is None
    assert st["preset"] == "pass"


def test_pass_preset_can_submit_without_repair(client):
    client.post("/api/reset", json={"preset": "pass"})
    r = client.post("/api/analyze")
    assert r.status_code == 200
    assert r.get_json()["state"]["analysis"]["overall_pass"] is True
    r = client.post("/api/submit")
    assert r.status_code == 200
    assert r.get_json()["submission"]["id"] == "JY-001"


def test_impossible_preset_blocks_submission_and_issue(client):
    client.post("/api/reset", json={"preset": "impossible"})
    r = client.post("/api/analyze")
    assert r.get_json()["state"]["analysis"]["overall_pass"] is False
    r = client.post("/api/submit")
    assert r.status_code == 409
    body = r.get_json()
    assert "交样闸门未通过" in body["error"]
    # 两个方案都不能下发
    for strategy in ("expand", "shift"):
        r = client.post("/api/repair/issue", json={"strategy": strategy})
        assert r.status_code == 409


def test_analyze_endpoint_recomputes_and_persists(client):
    r = client.post("/api/analyze")
    assert r.status_code == 200
    fp1 = r.get_json()["state"]["analysis"]["fingerprint"]
    r2 = client.get("/api/state")
    assert r2.get_json()["state"]["analysis"]["fingerprint"] == fp1


def test_preview_endpoint(client):
    r = client.get("/api/preview?d=39")
    assert r.status_code == 200
    pv = r.get_json()["preview"]
    b = next(c for c in pv["cells"] if c["id"] == "cB")
    assert b["interval"] == [129, 179]
    assert client.get("/api/preview?d=abc").status_code == 400


def test_persistence_across_app_instances(tmp_path):
    path = tmp_path / "nested" / "project.json"
    app1 = create_app(data_path=path)
    c1 = app1.test_client()
    r = c1.post("/api/repair/issue", json={"strategy": "shift"})
    assert r.status_code == 200
    assert path.exists()
    on_disk = json.loads(path.read_text(encoding="utf-8"))
    assert on_disk["repair_orders"][0]["id"] == "RX-001"

    # 新进程/新 app 实例读到同一文件
    app2 = create_app(data_path=path)
    c2 = app2.test_client()
    st = c2.get("/api/state").get_json()["state"]
    assert st["repair_orders"][0]["id"] == "RX-001"
    assert st["preset"] == "demo"


def test_unknown_preset_rejected(client):
    assert client.post("/api/reset", json={"preset": "nope"}).status_code == 400
