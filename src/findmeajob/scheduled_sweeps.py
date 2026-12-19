import asyncio
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from fastapi import FastAPI
from pydantic import BaseModel, Field, model_validator
from langgraph.store.base import BaseStore

from findmeajob.agents import scout
from findmeajob.config import Settings
from findmeajob.memory import now
from findmeajob.tools.jobs.listing import ARRANGEMENTS
from findmeajob.workflow import Workflow

log = logging.getLogger(__name__)

SCHEDULED_SWEEPS = ("sweeps", "schedules")
TICK_SECONDS = 30
SweepStatus = Literal["idle", "running", "ok", "error"]

CADENCE_MINUTES = (360, 720, 1440)


class ScheduledSweepRecord(BaseModel):
    id: str
    skill: str
    region: str
    arrangement: str
    title_only: bool = True
    limit: int = Field(20, ge=1, le=100)
    interval_minutes: int | None = Field(None, ge=5, le=60 * 24 * 7)
    daily_at: str | None = Field(None, pattern=r"^\d{2}:\d{2}$")
    enabled: bool = True
    last_run_at: str = ""
    next_run_at: str = ""
    last_status: SweepStatus = "idle"
    last_error: str = ""
    created_at: str = ""

    @model_validator(mode="after")
    def schedule_defined(self) -> "ScheduledSweepRecord":
        if bool(self.interval_minutes) == bool(self.daily_at):
            raise ValueError("set either interval_minutes or daily_at, not both or neither.")
        return self


class ScheduledSweepCreate(BaseModel):
    skill: str = Field(min_length=1, max_length=120)
    region: str = Field(min_length=1, max_length=120)
    arrangement: str
    title_only: bool = True
    limit: int | None = Field(None, ge=1, le=100)
    interval_minutes: int | None = Field(None, ge=5, le=60 * 24 * 7)
    daily_at: str | None = Field(None, pattern=r"^\d{2}:\d{2}$")
    enabled: bool = True

    @model_validator(mode="after")
    def schedule_defined(self) -> "ScheduledSweepCreate":
        if bool(self.interval_minutes) == bool(self.daily_at):
            raise ValueError("set either interval_minutes or daily_at, not both or neither.")
        if self.arrangement not in ARRANGEMENTS:
            raise ValueError(f"arrangement must be one of {ARRANGEMENTS}")
        return self


class ScheduledSweepPatch(BaseModel):
    skill: str | None = Field(None, min_length=1, max_length=120)
    region: str | None = Field(None, min_length=1, max_length=120)
    arrangement: str | None = None
    title_only: bool | None = None
    limit: int | None = Field(None, ge=1, le=100)
    interval_minutes: int | None = Field(None, ge=5, le=60 * 24 * 7)
    daily_at: str | None = Field(None, pattern=r"^\d{2}:\d{2}$")
    enabled: bool | None = None

    @model_validator(mode="after")
    def schedule_exclusive(self) -> "ScheduledSweepPatch":
        if self.interval_minutes is not None and self.daily_at is not None:
            raise ValueError("set either interval_minutes or daily_at, not both.")
        if self.arrangement is not None and self.arrangement not in ARRANGEMENTS:
            raise ValueError(f"arrangement must be one of {ARRANGEMENTS}")
        return self


def parse_ts(value: str) -> datetime:
    return datetime.fromisoformat(value).astimezone(UTC)


def compute_next_run(
    *,
    interval_minutes: int | None,
    daily_at: str | None,
    after: datetime | None = None,
) -> str:
    base = after or datetime.now(UTC)
    if interval_minutes:
        return (base + timedelta(minutes=interval_minutes)).replace(microsecond=0).isoformat(timespec="seconds")
    assert daily_at
    hour, minute = (int(part) for part in daily_at.split(":"))
    candidate = base.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if candidate <= base:
        candidate += timedelta(days=1)
    return candidate.isoformat(timespec="seconds")


async def list_scheduled_sweeps(store: BaseStore) -> list[dict[str, Any]]:
    items = await store.asearch(SCHEDULED_SWEEPS, limit=200)
    rows = [{"id": item.key, **item.value} for item in items]
    return sorted(rows, key=lambda row: row.get("created_at", ""), reverse=True)


async def get_scheduled_sweep(store: BaseStore, sweep_id: str) -> dict[str, Any] | None:
    item = await store.aget(SCHEDULED_SWEEPS, sweep_id)
    return None if item is None else {"id": sweep_id, **item.value}


async def save_scheduled_sweep(store: BaseStore, record: ScheduledSweepRecord) -> dict[str, Any]:
    payload = record.model_dump()
    sweep_id = payload.pop("id")
    await store.aput(SCHEDULED_SWEEPS, sweep_id, payload)
    return {"id": sweep_id, **payload}


async def delete_scheduled_sweep(store: BaseStore, sweep_id: str) -> bool:
    existing = await store.aget(SCHEDULED_SWEEPS, sweep_id)
    if not existing:
        return False
    await store.adelete(SCHEDULED_SWEEPS, sweep_id)
    return True


def new_sweep_id() -> str:
    return uuid.uuid4().hex[:12]


async def create_scheduled_sweep(
    store: BaseStore,
    body: ScheduledSweepCreate,
    default_limit: int,
) -> dict[str, Any]:
    stamp = now()
    record = ScheduledSweepRecord(
        id=new_sweep_id(),
        skill=body.skill.strip(),
        region=body.region.strip(),
        arrangement=body.arrangement,
        title_only=body.title_only,
        limit=body.limit if body.limit is not None else default_limit,
        interval_minutes=body.interval_minutes,
        daily_at=body.daily_at,
        enabled=body.enabled,
        created_at=stamp,
        next_run_at=stamp,
    )
    return await save_scheduled_sweep(store, record)


async def patch_scheduled_sweep(store: BaseStore, sweep_id: str, body: ScheduledSweepPatch) -> dict[str, Any] | None:
    existing = await get_scheduled_sweep(store, sweep_id)
    if not existing:
        return None
    merged = {**existing, **body.model_dump(exclude_unset=True)}
    if body.interval_minutes is not None:
        merged["daily_at"] = None
    if body.daily_at is not None:
        merged["interval_minutes"] = None
    record = ScheduledSweepRecord.model_validate(merged)
    if body.interval_minutes is not None or body.daily_at is not None:
        record.next_run_at = compute_next_run(
            interval_minutes=record.interval_minutes,
            daily_at=record.daily_at,
            after=datetime.now(UTC),
        )
    elif body.enabled is True and not existing.get("enabled"):
        record.next_run_at = now()
    return await save_scheduled_sweep(store, record)


def is_due(record: dict[str, Any], at: datetime) -> bool:
    if not record.get("enabled"):
        return False
    nxt = record.get("next_run_at") or ""
    if not nxt:
        return True
    return parse_ts(nxt) <= at


async def run_sweep_once(
    app: FastAPI,
    workflow: Workflow,
    settings: Settings,
    sweep_id: str,
    *,
    force: bool = False,
) -> bool:
    running: set[str] = app.state.scheduled_sweep_running
    if sweep_id in running:
        return False
    record = await get_scheduled_sweep(workflow.store, sweep_id)
    if not record or (not record.get("enabled") and not force):
        return False

    lock: asyncio.Lock = app.state.scout_schedule_lock
    if lock.locked():
        return False

    running.add(sweep_id)
    try:
        started = now()
        await workflow.store.aput(
            SCHEDULED_SWEEPS,
            sweep_id,
            {
                **{k: v for k, v in record.items() if k != "id"},
                "last_run_at": started,
                "last_status": "running",
                "last_error": "",
            },
        )
        async with lock:
            try:
                await scout.run(
                    workflow,
                    record["region"],
                    record["skill"],
                    record["arrangement"],
                    record.get("limit", settings.scout_max_cases),
                    settings.the_muse_api_key,
                    record.get("title_only", True),
                    settings.hirify_api_key,
                )
            except Exception as error:
                finished = now()
                await workflow.store.aput(
                    SCHEDULED_SWEEPS,
                    sweep_id,
                    {
                        **{k: v for k, v in record.items() if k != "id"},
                        "last_run_at": finished,
                        "last_status": "error",
                        "last_error": str(error)[:500],
                        "next_run_at": compute_next_run(
                            interval_minutes=record.get("interval_minutes"),
                            daily_at=record.get("daily_at"),
                            after=parse_ts(finished),
                        ),
                    },
                )
                log.warning("Scheduled sweep %s failed", sweep_id, exc_info=error)
                return True
        finished = now()
        await workflow.store.aput(
            SCHEDULED_SWEEPS,
            sweep_id,
            {
                **{k: v for k, v in record.items() if k != "id"},
                "last_run_at": finished,
                "last_status": "ok",
                "last_error": "",
                "next_run_at": compute_next_run(
                    interval_minutes=record.get("interval_minutes"),
                    daily_at=record.get("daily_at"),
                    after=parse_ts(finished),
                ),
            },
        )
        return True
    finally:
        running.discard(sweep_id)


async def run_due_sweeps(app: FastAPI) -> None:
    workflow: Workflow = app.state.workflow
    settings: Settings = app.state.settings
    moment = datetime.now(UTC)
    for row in await list_scheduled_sweeps(workflow.store):
        if is_due(row, moment):
            await run_sweep_once(app, workflow, settings, row["id"])


async def scheduled_sweeps_forever(app: FastAPI) -> None:
    while True:
        await asyncio.sleep(TICK_SECONDS)
        try:
            await run_due_sweeps(app)
        except Exception:
            log.exception("Scheduled sweep tick failed")