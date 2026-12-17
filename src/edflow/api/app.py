"""FastAPI endpoints and WebSocket streaming for ED Flow runs."""

from __future__ import annotations

import asyncio
import concurrent.futures
import json
import os
import tempfile
import uuid
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Any

import anyio
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from edflow.api.runs import ControlRun, RunManager
from edflow.benchmark import TUNING_SEEDS, run_benchmark
from edflow.params import EDConfig
from edflow.scenarios import SCENARIOS


class LabBody(BaseModel):
    scenario: str
    seed: int = Field(default=1, ge=0)
    speed: float = Field(default=60, gt=0, le=1440)


class ControlBody(BaseModel):
    scenario: str = "normal_weekday"
    seed: int = Field(default=101, ge=0)
    speed: float = Field(default=5, gt=0, le=1440)


class SpeedBody(BaseModel):
    speed: float = Field(gt=0, le=1440)


class SuggestionBody(BaseModel):
    accept: bool


class BatchBody(BaseModel):
    scenario: str
    seeds: int = Field(ge=1, le=20)


MAX_FINISHED_JOBS = 20


def create_app(manager: RunManager | None = None, benchmark_dir: Path = Path("results/benchmark"), tick_interval: float = 0.25) -> FastAPI:
    manager = manager or RunManager()
    benchmark_dir = Path(benchmark_dir)
    executor = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="edflow-batch")
    jobs: dict[str, dict[str, Any]] = {}
    jobs_lock = asyncio.Lock()

    async def reap_runs():
        while True:
            await asyncio.sleep(60)
            await anyio.to_thread.run_sync(manager.reap)

    @asynccontextmanager
    async def lifespan(_app):
        task = asyncio.create_task(reap_runs())
        try:
            yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
            executor.shutdown(wait=False, cancel_futures=True)

    app = FastAPI(lifespan=lifespan)
    app.state.run_manager = manager
    app.state.batch_jobs = jobs
    app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                       allow_credentials=True, allow_methods=["*"], allow_headers=["*"])

    def check_scenario(scenario: str):
        if scenario not in SCENARIOS:
            raise HTTPException(status_code=404, detail="unknown scenario")

    @app.get("/api/scenarios")
    def scenarios():
        return [{"key": s.key, "title": s.title, "description": s.description} for s in SCENARIOS.values()]

    @app.post("/api/runs/lab")
    def create_lab(body: LabBody):
        check_scenario(body.scenario)
        try:
            run_id = manager.create_lab(body.scenario, body.seed, body.speed)
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        return {"run_id": run_id}

    @app.post("/api/runs/control")
    def create_control(body: ControlBody):
        check_scenario(body.scenario)
        try:
            run_id = manager.create_control(body.scenario, body.seed, body.speed)
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        return {"run_id": run_id}

    def get_run(run_id):
        run = manager.get(run_id)
        if run is None:
            raise HTTPException(status_code=404, detail="unknown run")
        manager.touch(run_id)
        return run

    @app.post("/api/runs/{run_id}/pause")
    def pause(run_id: str):
        get_run(run_id).pause()
        return {"ok": True}

    @app.post("/api/runs/{run_id}/resume")
    def resume(run_id: str):
        get_run(run_id).resume()
        return {"ok": True}

    @app.post("/api/runs/{run_id}/speed")
    def speed(run_id: str, body: SpeedBody):
        get_run(run_id).set_speed(body.speed)
        return {"ok": True}

    @app.post("/api/runs/{run_id}/suggestions/{sid}")
    def decide(run_id: str, sid: str, body: SuggestionBody):
        run = get_run(run_id)
        if not isinstance(run, ControlRun):
            raise HTTPException(status_code=400, detail="not a control run")
        ok, reason = run.decide(sid, body.accept)
        if reason == "unknown suggestion":
            raise HTTPException(status_code=404, detail=reason)
        return {"ok": ok, "reason": reason}

    @app.websocket("/api/runs/{run_id}/stream")
    async def stream(websocket: WebSocket, run_id: str):
        await websocket.accept()
        run = manager.get(run_id)
        if run is None or not manager.attach(run_id):
            await websocket.close(code=4404)
            return
        try:
            while True:
                message = await anyio.to_thread.run_sync(run.tick, run.due_minutes())
                manager.touch(run_id)
                await websocket.send_json({"type": "tick", **message})
                if message.get("finished"):
                    await websocket.receive_text()
                else:
                    await asyncio.sleep(tick_interval)
        except WebSocketDisconnect:
            pass
        except Exception:
            # A disconnected/broken client must not cancel its simulation.
            pass
        finally:
            manager.detach(run_id)

    @app.post("/api/batch")
    async def create_batch(body: BatchBody):
        check_scenario(body.scenario)
        job_id = uuid.uuid4().hex
        job = {"status": "running"}
        async with jobs_lock:
            jobs[job_id] = job
            # Keep memory bounded: drop the oldest finished jobs beyond the most recent 20.
            finished = [key for key, value in jobs.items() if value["status"] != "running"]
            for key in finished[:max(0, len(finished) - MAX_FINISHED_JOBS)]:
                del jobs[key]

        def work():
            try:
                cfg = manager.config or EDConfig.default()
                with tempfile.TemporaryDirectory(prefix="edflow-batch-") as temp_dir:
                    summary = run_benchmark([body.scenario], list(TUNING_SEEDS)[:body.seeds], cfg,
                                            Path(temp_dir), workers=min(4, os.cpu_count() or 1))
                job["result"] = summary["scenarios"][body.scenario]
                job["status"] = "done"
            except Exception as exc:
                job["error"] = str(exc)
                job["status"] = "error"

        executor.submit(work)
        return {"job_id": job_id}

    @app.get("/api/batch/{job_id}")
    def batch_status(job_id: str):
        job = jobs.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="unknown batch job")
        return dict(job)

    @app.get("/api/benchmark")
    def benchmark():
        path = benchmark_dir / "summary.json"
        if not path.is_file():
            raise HTTPException(status_code=404, detail="no benchmark yet")
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise HTTPException(status_code=500, detail="invalid benchmark summary") from exc

    return app


app = create_app()
