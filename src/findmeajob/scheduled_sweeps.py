import asyncio
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from fastapi import FastAPI
from langgraph.store.base import BaseStore
from pydantic import BaseModel, Field, model_validator

from findmeajob.agents import scout
from findmeajob.config import Settings
from findmeajob.events import broker
from findmeajob.memory import now
from findmeajob.tools.jobs.listing import ARRANGEMENTS
from findmeajob.workflow import Workflow

log = logging.getLogger(__name__)

SCHEDULED_SWEEPS = ("sweeps", "schedules")
TICK_SECONDS = 30
SEARCH_PAGE = 200
MAX_SCHEDULES = 500
SweepStatus = Literal["idle", "running", "ok", "error"]
EXECUTION_FIELDS = frozenset({"last_run_at", "next_run_at", "last_status", "last_error"})

CADENCE_MINUTES = (360, 720, 1440)


def validate_daily_at(value: str | None) -> str | None:
    if value is None:
        return None
    hour, minute = (int(part) for part in value.split(":"))
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError("daily_at must be a valid UTC time between 00:00 and 23:59.")
    return value


def strip_required(value: str, field: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field} cannot be blank.")
    return cleaned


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
        validate_daily_at(self.daily_at)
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
        validate_daily_at(self.daily_at)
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
        validate_daily_at(self.daily_at)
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
    validate_daily_at(daily_at)
    hour, minute = (int(part) for part in daily_at.split(":"))
    candidate = base.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if candidate <= base:
        candidate += timedelta(days=1)
    return candidate.isoformat(timespec="seconds")


def initial_next_run(body: ScheduledSweepCreate) -> str:
    moment = datetime.now(UTC)
    if body.interval_minutes:
        return moment.replace(microsecond=0).isoformat(timespec="seconds")
    return compute_next_run(interval_minutes=None, daily_at=body.daily_at, after=moment)


async def list_scheduled_sweeps(store: BaseStore) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    offset = 0
    while True:
        items = await store.asearch(SCHEDULED_SWEEPS, limit=SEARCH_PAGE, offset=offset)
        if not items:
            break
        rows.extend({"id": item.key, **item.value} for item in items)
        offset += len(items)
        if len(items) < SEARCH_PAGE:
            break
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
    if len(await list_scheduled_sweeps(store)) >= MAX_SCHEDULES:
        raise ValueError(f"cannot store more than {MAX_SCHEDULES} schedules.")
    stamp = now()
    record = ScheduledSweepRecord(
        id=new_sweep_id(),
        skill=strip_required(body.skill, "skill"),
        region=strip_required(body.region, "region"),
        arrangement=body.arrangement,
        title_only=body.title_only,
        limit=body.limit if body.limit is not None else default_limit,
        interval_minutes=body.interval_minutes,
        daily_at=body.daily_at,
        enabled=body.enabled,
        created_at=stamp,
        next_run_at=initial_next_run(body),
    )
    return await save_scheduled_sweep(store, record)


async def patch_scheduled_sweep(store: BaseStore, sweep_id: str, body: ScheduledSweepPatch) -> dict[str, Any] | None:
    existing = await get_scheduled_sweep(store, sweep_id)
    if not existing:
        return None
    merged = {**existing, **body.model_dump(exclude_unset=True)}
    if body.skill is not None:
        merged["skill"] = strip_required(body.skill, "skill")
    if body.region is not None:
        merged["region"] = strip_required(body.region, "region")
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
    try:
        if record.get("daily_at"):
            validate_daily_at(record["daily_at"])
        nxt = record.get("next_run_at") or ""
        if not nxt:
            return True
        return parse_ts(nxt) <= at
    except (ValueError, TypeError):
        return False


def schedule_is_valid(record: dict[str, Any]) -> bool:
    try:
        if record.get("daily_at"):
            validate_daily_at(record["daily_at"])
        ScheduledSweepRecord.model_validate({**record, "id": record.get("id", "x")})
        return True
    except Exception:
        return False


def effective_scout_limit(record: dict[str, Any], settings: Settings) -> int:
    return min(int(record.get("limit", settings.scout_max_cases)), settings.scout_max_cases)


async def patch_schedule_execution(store: BaseStore, sweep_id: str, **updates: Any) -> bool:
    item = await store.aget(SCHEDULED_SWEEPS, sweep_id)
    if item is None:
        return False
    payload = {**item.value, **{k: v for k, v in updates.items() if k in EXECUTION_FIELDS}}
    await store.aput(SCHEDULED_SWEEPS, sweep_id, payload)
    broker.publish("scheduled_sweep", sweep_id=sweep_id, **{k: payload[k] for k in EXECUTION_FIELDS if k in payload})
    return True


def scout_busy(app: FastAPI) -> bool:
    return app.state.scout_schedule_lock.locked() or bool(app.state.scheduled_sweep_running)


async def try_reserve_sweep(app: FastAPI, sweep_id: str) -> bool:
    async with app.state.scout_admission_lock:
        if scout_busy(app):
            return False
        if sweep_id in app.state.scheduled_sweep_running:
            return False
        app.state.scheduled_sweep_running.add(sweep_id)
        return True


def release_sweep_reservation(app: FastAPI, sweep_id: str) -> None:
    app.state.scheduled_sweep_running.discard(sweep_id)


async def finish_execution(
    store: BaseStore,
    sweep_id: str,
    *,
    status: SweepStatus,
    error: str = "",
    finished: str,
    record: dict[str, Any],
) -> None:
    try:
        next_at = compute_next_run(
            interval_minutes=record.get("interval_minutes"),
            daily_at=record.get("daily_at"),
            after=parse_ts(finished),
        )
    except (ValueError, TypeError):
        next_at = record.get("next_run_at", "")
    await patch_schedule_execution(
        store,
        sweep_id,
        last_run_at=finished,
        last_status=status,
        last_error=error[:500],
        next_run_at=next_at,
    )


async def run_sweep_once(
    app: FastAPI,
    workflow: Workflow,
    settings: Settings,
    sweep_id: str,
    *,
    force: bool = False,
    reserved: bool = False,
) -> bool:
    if not reserved and not await try_reserve_sweep(app, sweep_id):
        return False
    try:
        record = await get_scheduled_sweep(workflow.store, sweep_id)
        if not record or (not record.get("enabled") and not force):
            return False
        if not force and not is_due(record, datetime.now(UTC)):
            return False

        started = now()
        if not await patch_schedule_execution(
            workflow.store,
            sweep_id,
            last_run_at=started,
            last_status="running",
            last_error="",
        ):
            return False

        limit = effective_scout_limit(record, settings)
        try:
            async with app.state.scout_schedule_lock:
                record = await get_scheduled_sweep(workflow.store, sweep_id)
                if not record:
                    return False
                await scout.run(
                    workflow,
                    record["region"],
                    record["skill"],
                    record["arrangement"],
                    limit,
                    settings.the_muse_api_key,
                    record.get("title_only", True),
                    settings.hirify_api_key,
                )
        except asyncio.CancelledError:
            finished = now()
            refreshed = await get_scheduled_sweep(workflow.store, sweep_id) or record
            await finish_execution(
                workflow.store,
                sweep_id,
                status="error",
                error="cancelled",
                finished=finished,
                record=refreshed,
            )
            raise
        except Exception as error:
            finished = now()
            refreshed = await get_scheduled_sweep(workflow.store, sweep_id) or record
            await finish_execution(
                workflow.store,
                sweep_id,
                status="error",
                error=str(error),
                finished=finished,
                record=refreshed,
            )
            log.warning("Scheduled sweep %s failed", sweep_id, exc_info=error)
            return True

        finished = now()
        refreshed = await get_scheduled_sweep(workflow.store, sweep_id) or record
        await finish_execution(
            workflow.store,
            sweep_id,
            status="ok",
            finished=finished,
            record=refreshed,
        )
        return True
    finally:
        release_sweep_reservation(app, sweep_id)


async def run_due_sweeps(app: FastAPI) -> None:
    workflow: Workflow = app.state.workflow
    settings: Settings = app.state.settings
    moment = datetime.now(UTC)
    for row in await list_scheduled_sweeps(workflow.store):
        if not schedule_is_valid(row):
            log.warning("Skipping invalid scheduled sweep %s", row.get("id"))
            continue
        if not is_due(row, moment):
            continue
        try:
            await run_sweep_once(app, workflow, settings, row["id"])
        except Exception:
            log.exception("Scheduled sweep %s tick failed", row.get("id"))


async def scheduled_sweeps_forever(app: FastAPI) -> None:
    while True:
        await asyncio.sleep(TICK_SECONDS)
        try:
            await run_due_sweeps(app)
        except Exception:
            log.exception("Scheduled sweep tick failed")