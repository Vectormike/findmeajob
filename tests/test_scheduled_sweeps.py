import asyncio
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from findmeajob.agents import scout
from findmeajob.config import Settings
from findmeajob.memory import write_profile
from findmeajob.scheduled_sweeps import (
    ScheduledSweepCreate,
    compute_next_run,
    create_scheduled_sweep,
    is_due,
    list_scheduled_sweeps,
    run_due_sweeps,
    run_sweep_once,
)
from findmeajob.web.app import create_app
from tests.test_dashboard import PROFILE_SEED, client

BODY = {
    "skill": "Node.js",
    "region": "Germany",
    "arrangement": "remote",
    "interval_minutes": 360,
    "title_only": True,
}


def test_compute_next_run_interval_and_daily():
    base = datetime(2026, 1, 1, 10, 0, tzinfo=UTC)
    assert parse_iso(compute_next_run(interval_minutes=60, daily_at=None, after=base)) == base + timedelta(hours=1)
    daily = compute_next_run(interval_minutes=None, daily_at="09:00", after=base)
    assert parse_iso(daily).hour == 9 and parse_iso(daily).day == 2


def parse_iso(value: str) -> datetime:
    return datetime.fromisoformat(value).astimezone(UTC)


@pytest.mark.asyncio
async def test_schedule_persistence(workflow):
    created = await create_scheduled_sweep(workflow.store, ScheduledSweepCreate(**BODY), 20)
    rows = await list_scheduled_sweeps(workflow.store)
    assert len(rows) == 1
    assert rows[0]["id"] == created["id"]
    assert rows[0]["skill"] == "Node.js"
    assert rows[0]["enabled"] is True
    assert rows[0]["next_run_at"]


def test_crud_endpoints(deps, tmp_path):
    with client(deps, tmp_path) as http:
        assert http.get("/api/sweeps/schedules").status_code == 200
        created = http.post("/api/sweeps/schedules", json=BODY).json()
        sweep_id = created["id"]
        listed = http.get("/api/sweeps/schedules").json()["schedules"]
        assert len(listed) == 1 and listed[0]["id"] == sweep_id
        patched = http.patch(f"/api/sweeps/schedules/{sweep_id}", json={"enabled": False}).json()
        assert patched["enabled"] is False
        assert http.delete(f"/api/sweeps/schedules/{sweep_id}").status_code == 200
        assert http.get("/api/sweeps/schedules").json()["schedules"] == []


@pytest.mark.asyncio
async def test_disabled_sweeps_not_due(workflow):
    row = await create_scheduled_sweep(workflow.store, ScheduledSweepCreate(**BODY), 20)
    await workflow.store.aput(
        ("sweeps", "schedules"),
        row["id"],
        {**{k: v for k, v in row.items() if k != "id"}, "enabled": False, "next_run_at": "2000-01-01T00:00:00+00:00"},
    )
    fresh = (await list_scheduled_sweeps(workflow.store))[0]
    assert is_due(fresh, datetime.now(UTC)) is False


@pytest.mark.asyncio
async def test_due_sweep_triggers_scout(workflow, monkeypatch):
    created = await create_scheduled_sweep(workflow.store, ScheduledSweepCreate(**BODY), 20)
    await workflow.store.aput(
        ("sweeps", "schedules"),
        created["id"],
        {
            **{k: v for k, v in created.items() if k != "id"},
            "next_run_at": "2000-01-01T00:00:00+00:00",
        },
    )
    calls: list[tuple] = []

    async def fake_run(*args, **kwargs):
        calls.append((args, kwargs))
        return 0

    monkeypatch.setattr(scout, "run", fake_run)
    settings = Settings(_env_file=None, app_env="test", data_dir=workflow.deps.data_dir, ui_dir=workflow.deps.data_dir)
    with _app_client(workflow, settings) as http:
        http.portal.call(run_due_sweeps, http.app)
        assert len(calls) == 1
        stored = (await list_scheduled_sweeps(workflow.store))[0]
        assert stored["last_status"] == "ok"
        assert stored["last_run_at"]
        assert parse_iso(stored["next_run_at"]) > datetime.now(UTC)


@pytest.mark.asyncio
async def test_overlap_protection_skips_second_sweep(workflow, monkeypatch):
    row = await create_scheduled_sweep(workflow.store, ScheduledSweepCreate(**BODY), 20)
    await workflow.store.aput(
        ("sweeps", "schedules"),
        row["id"],
        {**{k: v for k, v in row.items() if k != "id"}, "next_run_at": "2000-01-01T00:00:00+00:00"},
    )
    started = asyncio.Event()
    release = asyncio.Event()
    calls = 0

    async def slow_run(*_args, **_kwargs):
        nonlocal calls
        calls += 1
        started.set()
        await release.wait()
        return 0

    monkeypatch.setattr(scout, "run", slow_run)
    settings = Settings(_env_file=None, app_env="test", data_dir=workflow.deps.data_dir, ui_dir=workflow.deps.data_dir)
    with _app_client(workflow, settings) as http:
        app = http.app

        async def overlap() -> None:
            task = asyncio.create_task(run_due_sweeps(app))
            await started.wait()
            await run_due_sweeps(app)
            release.set()
            await task

        http.portal.call(overlap)
        assert calls == 1


@contextmanager
def _app_client(workflow, settings: Settings):
    deps = workflow.deps
    with TestClient(create_app(settings, deps)) as http:
        http.app.state.workflow = workflow

        async def seed() -> None:
            await write_profile(workflow.store, PROFILE_SEED)

        http.portal.call(seed)
        yield http


def test_run_now_endpoint(deps, tmp_path, monkeypatch):
    async def fake_run(*_args, **_kwargs):
        return 0

    monkeypatch.setattr(scout, "run", fake_run)
    with client(deps, tmp_path) as http:
        sweep_id = http.post("/api/sweeps/schedules", json=BODY).json()["id"]
        assert http.post(f"/api/sweeps/schedules/{sweep_id}/run").status_code == 202
        http.portal.call(asyncio.sleep, 0.05)
        row = http.get("/api/sweeps/schedules").json()["schedules"][0]
        assert row["last_status"] == "ok"


@pytest.mark.asyncio
async def test_same_sweep_not_reentered(workflow, monkeypatch):
    created = await create_scheduled_sweep(workflow.store, ScheduledSweepCreate(**BODY), 20)
    sweep_id = created["id"]
    calls = 0

    async def fake_run(*_args, **_kwargs):
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.08)
        return 0

    monkeypatch.setattr(scout, "run", fake_run)
    settings = Settings(_env_file=None, app_env="test", data_dir=workflow.deps.data_dir, ui_dir=workflow.deps.data_dir)
    with _app_client(workflow, settings) as http:
        app = http.app

        async def parallel() -> None:
            first = asyncio.create_task(run_sweep_once(app, workflow, settings, sweep_id))
            await asyncio.sleep(0.02)
            second = await run_sweep_once(app, workflow, settings, sweep_id)
            assert second is False
            await first

        http.portal.call(parallel)
        assert calls == 1