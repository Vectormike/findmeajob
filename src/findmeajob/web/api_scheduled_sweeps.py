from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import ValidationError

from findmeajob.scheduled_sweeps import (
    ScheduledSweepCreate,
    ScheduledSweepPatch,
    create_scheduled_sweep,
    delete_scheduled_sweep,
    get_scheduled_sweep,
    list_scheduled_sweeps,
    patch_scheduled_sweep,
    release_sweep_reservation,
    run_sweep_once,
    try_reserve_sweep,
)
from findmeajob.web.common import background, workflow_of

router = APIRouter(prefix="/api/sweeps")


@router.get("/schedules")
async def schedules_list(request: Request) -> dict[str, Any]:
    workflow = workflow_of(request)
    return {"schedules": await list_scheduled_sweeps(workflow.store)}


@router.post("/schedules", status_code=201)
async def schedules_create(request: Request, body: ScheduledSweepCreate) -> dict[str, Any]:
    settings = request.app.state.settings
    workflow = workflow_of(request)
    try:
        return await create_scheduled_sweep(workflow.store, body, settings.scout_max_cases)
    except ValidationError as error:
        raise HTTPException(422, str(error.errors()[0]["msg"])) from error
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


@router.patch("/schedules/{sweep_id}")
async def schedules_patch(request: Request, sweep_id: str, body: ScheduledSweepPatch) -> dict[str, Any]:
    workflow = workflow_of(request)
    try:
        updated = await patch_scheduled_sweep(workflow.store, sweep_id, body)
    except ValidationError as error:
        raise HTTPException(422, str(error.errors()[0]["msg"])) from error
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    if not updated:
        raise HTTPException(404, "that schedule doesn't exist.")
    return updated


@router.delete("/schedules/{sweep_id}")
async def schedules_delete(request: Request, sweep_id: str) -> dict[str, str]:
    if not await delete_scheduled_sweep(workflow_of(request).store, sweep_id):
        raise HTTPException(404, "that schedule doesn't exist.")
    return {"status": "deleted"}


@router.post("/schedules/{sweep_id}/run", status_code=202)
async def schedules_run_now(request: Request, sweep_id: str) -> dict[str, str]:
    workflow = workflow_of(request)
    if not await get_scheduled_sweep(workflow.store, sweep_id):
        raise HTTPException(404, "that schedule doesn't exist.")
    if not await try_reserve_sweep(request.app, sweep_id):
        raise HTTPException(409, "scout is already sweeping.")

    async def work() -> None:
        try:
            await run_sweep_once(
                request.app,
                workflow,
                request.app.state.settings,
                sweep_id,
                force=True,
                reserved=True,
            )
        finally:
            release_sweep_reservation(request.app, sweep_id)

    background(request, work())
    return {"status": "running"}