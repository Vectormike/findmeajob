import asyncio
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from findmeajob.agents import scout
from findmeajob.config import Settings
from findmeajob.memory import write_profile
from findmeajob.scheduled_sweeps import (
    SCHEDULED_SWEEPS,
    ScheduledSweepCreate,
    compute_next_run,
    create_scheduled_sweep,
    effective_scout_limit,
    initial_next_run,
    is_due,
    list_scheduled_sweeps,
    patch_scheduled_sweep,
    run_due_sweeps,
    run_sweep_once,
    validate_daily_at,
)
from findmeajob.scheduled_sweeps import ScheduledSweepPatch
from findmeajob.web.app import create_app
from tests.test_dashboard import PROFILE_SEED, client

BODY = {
    "skill": "Node.js",
    "region": "Germany",
    "arrangement": "remote",
    "interval_minutes": 360,
    "title_only": True,
}


def test_daily_at_validation_rejects_invalid_times():
    with pytest.raises(ValueError):
        validate_daily_at("24:00")
    with pytest.raises(ValueError):
        validate_daily_at("12:60")
    assert validate_daily_at("09:30") == "09:30"


def test_initial_daily_next_run_is_in_the_future():
    body = ScheduledSweepCreate(
        skill="Go",
        region="Germany",
        arrangement="any",
        daily_at="09:00",
    )
    nxt = parse_iso(initial_next_run(body))
    assert nxt > datetime.now(UTC)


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


def test_create_rejects_blank_skill(deps, tmp_path):
    with client(deps, tmp_path) as http:
        response = http.post("/api/sweeps/schedules", json={**BODY, "skill": "   "})
        assert response.status_code == 422


def test_manual_scout_returns_409_while_scheduled_run_is_busy(deps, tmp_path, monkeypatch):
    hold = asyncio.Event()
    released = asyncio.Event()

    async def slow_run(*_args, **_kwargs):
        hold.set()
        await released.wait()
        return 0

    monkeypatch.setattr(scout, "run", slow_run)
    with client(deps, tmp_path) as http:
        sweep_id = http.post("/api/sweeps/schedules", json=BODY).json()["id"]

        async def kick_and_wait() -> None:
            asyncio.create_task(
                run_sweep_once(http.app, http.app.state.workflow, http.app.state.settings, sweep_id, force=True)
            )
            await hold.wait()

        http.portal.call(kick_and_wait)
        scout_body = {"region": "Germany", "skill": "Node.js", "arrangement": "remote", "title_only": True}
        assert http.post("/api/scout", json=scout_body).status_code == 409
        released.set()


def test_run_now_returns_409_when_scout_busy(deps, tmp_path, monkeypatch):
    hold = asyncio.Event()

    async def slow_run(*_args, **_kwargs):
        hold.set()
        await asyncio.sleep(0.3)
        return 0

    monkeypatch.setattr(scout, "run", slow_run)
    with client(deps, tmp_path) as http:
        sweep_id = http.post("/api/sweeps/schedules", json=BODY).json()["id"]
        http.post(f"/api/sweeps/schedules/{sweep_id}/run")

        async def wait_for_hold() -> None:
            await hold.wait()

        http.portal.call(wait_for_hold)
        assert http.post(f"/api/sweeps/schedules/{sweep_id}/run").status_code == 409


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


@pytest.mark.asyncio
async def test_execution_updates_do_not_clobber_concurrent_pause(workflow, monkeypatch):
    created = await create_scheduled_sweep(workflow.store, ScheduledSweepCreate(**BODY), 20)
    sweep_id = created["id"]
    gate = asyncio.Event()

    async def slow_run(*_args, **_kwargs):
        gate.set()
        await asyncio.sleep(0.05)
        return 0

    monkeypatch.setattr(scout, "run", slow_run)
    settings = Settings(_env_file=None, app_env="test", data_dir=workflow.deps.data_dir, ui_dir=workflow.deps.data_dir)
    with _app_client(workflow, settings) as http:
        app = http.app

        async def run_and_pause() -> None:
            task = asyncio.create_task(run_sweep_once(app, workflow, settings, sweep_id, force=True))
            await gate.wait()
            await patch_scheduled_sweep(workflow.store, sweep_id, ScheduledSweepPatch(enabled=False))
            await task

        http.portal.call(run_and_pause)
        row = (await list_scheduled_sweeps(workflow.store))[0]
        assert row["enabled"] is False
        assert row["last_status"] == "ok"


@pytest.mark.asyncio
async def test_deleted_schedule_is_not_recreated_by_completion(workflow, monkeypatch):
    created = await create_scheduled_sweep(workflow.store, ScheduledSweepCreate(**BODY), 20)
    sweep_id = created["id"]
    gate = asyncio.Event()

    async def slow_run(*_args, **_kwargs):
        gate.set()
        await asyncio.sleep(0.05)
        return 0

    monkeypatch.setattr(scout, "run", slow_run)
    settings = Settings(_env_file=None, app_env="test", data_dir=workflow.deps.data_dir, ui_dir=workflow.deps.data_dir)
    with _app_client(workflow, settings) as http:

        async def run_and_delete() -> None:
            task = asyncio.create_task(run_sweep_once(http.app, workflow, settings, sweep_id, force=True))
            await gate.wait()
            await workflow.store.adelete(SCHEDULED_SWEEPS, sweep_id)
            await task

        http.portal.call(run_and_delete)
        assert await workflow.store.aget(SCHEDULED_SWEEPS, sweep_id) is None


@pytest.mark.asyncio
async def test_invalid_daily_at_row_does_not_block_other_schedules(workflow, monkeypatch):
    good = await create_scheduled_sweep(workflow.store, ScheduledSweepCreate(**BODY), 20)
    bad_id = "bad000000001"
    await workflow.store.aput(
        SCHEDULED_SWEEPS,
        bad_id,
        {
            **{k: v for k, v in good.items() if k != "id"},
            "id": bad_id,
            "daily_at": "99:99",
            "interval_minutes": None,
            "next_run_at": "2000-01-01T00:00:00+00:00",
        },
    )
    await workflow.store.aput(
        SCHEDULED_SWEEPS,
        good["id"],
        {**{k: v for k, v in good.items() if k != "id"}, "next_run_at": "2000-01-01T00:00:00+00:00"},
    )
    calls = 0

    async def fake_run(*_args, **_kwargs):
        nonlocal calls
        calls += 1
        return 0

    monkeypatch.setattr(scout, "run", fake_run)
    settings = Settings(_env_file=None, app_env="test", data_dir=workflow.deps.data_dir, ui_dir=workflow.deps.data_dir)
    with _app_client(workflow, settings) as http:
        http.portal.call(run_due_sweeps, http.app)
        assert calls == 1


def test_effective_scout_limit_caps_to_settings(tmp_path):
    settings = Settings(_env_file=None, app_env="test", data_dir=tmp_path, scout_max_cases=12)
    assert effective_scout_limit({"limit": 80}, settings) == 12