import asyncio
import time
from typing import Any

from langchain_xai import ChatXAI
from pydantic import BaseModel

from findmeajob.config import Settings, get_settings
from findmeajob.llm_tasks import spec

LOW_EFFORT = "low"
NO_KEY = "no xai key, so the agents are just standing there. drop XAI_API_KEY in .env and they'll lock in."


def get_model(settings: Settings) -> ChatXAI | None:
    if not settings.xai_api_key:
        return None
    return ChatXAI(
        model=settings.xai_model,
        api_key=settings.xai_api_key,
        temperature=0.2,
        max_retries=settings.llm_max_retries,
    )


def get_fast_model(settings: Settings) -> ChatXAI | None:
    if not settings.xai_api_key:
        return None
    name = settings.effective_fast_model()
    if name == settings.xai_model:
        return get_model(settings)
    return ChatXAI(
        model=name,
        api_key=settings.xai_api_key,
        temperature=0.2,
        max_retries=settings.llm_max_retries,
    )


def _estimate_tokens(text: str) -> int:
    return max(0, len(text) // 4)


def _usage_from_metadata(model_name: str, task: str, effort: str, latency_ms: int, meta: dict[str, Any]) -> dict[str, Any]:
    usage = meta.get("token_usage") or meta.get("usage") or {}
    if isinstance(usage, dict):
        input_tokens = int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0)
        output_tokens = int(usage.get("completion_tokens") or usage.get("output_tokens") or 0)
        cached = int(usage.get("cached_tokens") or usage.get("cache_read_input_tokens") or 0)
    else:
        input_tokens = output_tokens = cached = 0
    record: dict[str, Any] = {
        "task": task,
        "model": model_name,
        "effort": effort,
        "latency_ms": latency_ms,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cached_tokens": cached,
        "short_circuited": False,
    }
    return record


def usage_record_short_circuit(task: str, reason: str) -> dict[str, Any]:
    return {"task": task, "short_circuited": True, "reason": reason, "latency_ms": 0}


async def ask[T: BaseModel](
    model: Any, schema: type[T], system: str, user: str, reasoning_effort: str | None = None
) -> T:
    if model is None:
        raise RuntimeError(NO_KEY)
    if reasoning_effort:
        model = model.model_copy(update={"reasoning_effort": reasoning_effort})
    return await model.with_structured_output(schema).ainvoke([("system", system), ("human", user)])


def _pick_model(deps: Any, task: str) -> Any:
    settings = getattr(deps, "settings", None) or get_settings()
    task_spec = spec(task)
    if task_spec.use_fast_model and settings:
        fast = get_fast_model(settings)
        if fast is not None:
            return fast, settings.effective_fast_model()
    model = deps.model
    name = settings.xai_model if settings else getattr(model, "model", "fake")
    return model, name


async def agent_ask[T: BaseModel](
    deps: Any,
    task: str,
    schema: type[T],
    system: str,
    user: str,
    *,
    case_id: str = "",
) -> tuple[T, dict[str, Any]]:
    if getattr(deps.model, "_is_fake", False):
        effort = spec(task).effort
        started = time.perf_counter()
        result = await ask(deps.model, schema, system, user, reasoning_effort=effort if effort != "medium" else None)
        latency_ms = int((time.perf_counter() - started) * 1000)
        record = {
            "task": task,
            "model": "fake",
            "effort": effort,
            "latency_ms": latency_ms,
            "input_tokens": _estimate_tokens(system) + _estimate_tokens(user),
            "output_tokens": 0,
            "cached_tokens": 0,
            "short_circuited": False,
        }
        if case_id:
            from findmeajob.audit import case_log

            case_log(case_id, task, "llm_call", **{k: v for k, v in record.items() if k != "task"})
        return result, record

    task_spec = spec(task)
    model, model_name = _pick_model(deps, task)
    if model is None:
        raise RuntimeError(NO_KEY)
    effort = task_spec.effort
    bound_model = model
    if effort:
        bound_model = model.model_copy(update={"reasoning_effort": effort})
    started = time.perf_counter()
    try:
        result = await asyncio.wait_for(
            bound_model.with_structured_output(schema).ainvoke([("system", system), ("human", user)]),
            timeout=task_spec.timeout_seconds,
        )
    except TimeoutError as error:
        raise TimeoutError(f"LLM task {task} timed out after {task_spec.timeout_seconds}s") from error
    latency_ms = int((time.perf_counter() - started) * 1000)
    meta = getattr(result, "response_metadata", None) or {}
    record = _usage_from_metadata(model_name, task, effort, latency_ms, meta if isinstance(meta, dict) else {})
    if not record["input_tokens"]:
        record["input_tokens"] = _estimate_tokens(system) + _estimate_tokens(user)
    if case_id:
        from findmeajob.audit import case_log

        case_log(case_id, task, "llm_call", **{k: v for k, v in record.items() if k != "task"})
    return result, record