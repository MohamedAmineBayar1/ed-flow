import json
import time
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from edflow.api.app import create_app
from edflow.api.runs import RunManager
from edflow.params import EDConfig


def client(tmp_path, *, config=None, tick_interval=0.02):
    return TestClient(create_app(RunManager(config=config), tmp_path, tick_interval))


def test_scenarios_15(tmp_path):
    with client(tmp_path) as c:
        response = c.get("/api/scenarios")
        assert response.status_code == 200
        assert len(response.json()) == 15
        assert all({"key", "title", "description"} <= item.keys() for item in response.json())


def test_lab_stream(tmp_path):
    cfg = replace(EDConfig.default(), sim=replace(EDConfig.default().sim, days=1))
    with client(tmp_path, config=cfg) as c:
        run_id = c.post("/api/runs/lab", json={"scenario": "normal_weekday"}).json()["run_id"]
        with c.websocket_connect(f"/api/runs/{run_id}/stream") as ws:
            first, second = ws.receive_json(), ws.receive_json()
            assert first["type"] == second["type"] == "tick"
            assert second["t"] > first["t"]
            assert "fixed" in second and "agents" in second
            json.dumps(second, allow_nan=False)


def test_suggestion_endpoint_rejects_unknown(tmp_path):
    with client(tmp_path) as c:
        run_id = c.post("/api/runs/control", json={}).json()["run_id"]
        response = c.post(f"/api/runs/{run_id}/suggestions/nope", json={"accept": True})
        assert response.status_code == 404


def test_ws_unknown_run(tmp_path):
    with client(tmp_path) as c:
        with pytest.raises(WebSocketDisconnect) as exc:
            with c.websocket_connect("/api/runs/missing/stream") as ws:
                ws.receive_json()
        assert exc.value.code == 4404


def test_disconnect_keeps_run(tmp_path):
    with client(tmp_path) as c:
        run_id = c.post("/api/runs/lab", json={"scenario": "low_volume"}).json()["run_id"]
        with c.websocket_connect(f"/api/runs/{run_id}/stream") as ws:
            last_t = ws.receive_json()["t"]
            last_t = ws.receive_json()["t"]
        time.sleep(0.03)
        with c.websocket_connect(f"/api/runs/{run_id}/stream") as ws:
            assert ws.receive_json()["t"] >= last_t


def test_benchmark_404_then_ok(tmp_path):
    with client(tmp_path) as c:
        assert c.get("/api/benchmark").status_code == 404
        (tmp_path / "summary.json").write_text('{"ok": true}', encoding="utf-8")
        assert c.get("/api/benchmark").json() == {"ok": True}


def test_validation(tmp_path):
    with client(tmp_path) as c:
        assert c.post("/api/runs/lab", json={"scenario": "nope"}).status_code == 404
        assert c.post("/api/runs/lab", json={"scenario": "normal_weekday", "seed": -1}).status_code == 422
        assert c.post("/api/runs/lab", json={"scenario": "normal_weekday", "speed": 0}).status_code == 422
        assert c.post("/api/batch", json={"scenario": "nope", "seeds": 1}).status_code == 404


@pytest.mark.slow
def test_batch_finishes(tmp_path):
    base = EDConfig.default()
    cfg = replace(base, sim=replace(base.sim, days=2),
                  arrivals=replace(base.arrivals, per_day=10))
    with client(tmp_path, config=cfg) as c:
        job_id = c.post("/api/batch", json={"scenario": "normal_weekday", "seeds": 2}).json()["job_id"]
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            response = c.get(f"/api/batch/{job_id}")
            if response.json()["status"] != "running":
                break
            time.sleep(0.05)
        assert response.json()["status"] == "done"
        assert response.json()["result"]


def test_finished_batch_jobs_are_pruned(tmp_path):
    from edflow.api.app import MAX_FINISHED_JOBS
    base = EDConfig.default()
    cfg = replace(base, sim=replace(base.sim, days=1), arrivals=replace(base.arrivals, per_day=10))
    with client(tmp_path, config=cfg) as c:
        jobs = c.app.state.batch_jobs
        for i in range(MAX_FINISHED_JOBS + 5):
            jobs[f"old{i}"] = {"status": "done", "result": {}}
        job_id = c.post("/api/batch", json={"scenario": "normal_weekday", "seeds": 1}).json()["job_id"]
        # Pruning happens when the new job is registered; the new job itself may finish at any time.
        assert len([key for key in jobs if key.startswith("old")]) == MAX_FINISHED_JOBS
        assert "old0" not in jobs and f"old{MAX_FINISHED_JOBS + 4}" in jobs and job_id in jobs
