"""Common boundary; ordinary Arena requests have no chat memory."""
import asyncio
import logging
from time import perf_counter
from app.agent import run_agent
from app.config import settings
from app.models import ArenaResponse
log = logging.getLogger('arena')
async def execute(request, history=None, model='unconfigured'):
    started = perf_counter()
    request = request.model_copy(deep=True)
    request.arena_config.max_steps = min(request.arena_config.max_steps, settings.max_steps)
    try:
        async with asyncio.timeout(settings.run_timeout_seconds):
            result = await run_agent(request, history or [], model)
            result = ArenaResponse.model_validate(result)
    except TimeoutError:
        log.warning('request=%s run timed out after %ss', request.request_id, settings.run_timeout_seconds)
        result = ArenaResponse(request_id=request.request_id, status='budget_exceeded',
            final_response='The run timed out.', stop_reason='time_budget_reached')
    except Exception:
        # Log the real traceback for operators even though the caller only
        # gets a generic typed failure -- otherwise an actual bug here is
        # unreconstructable from the response alone.
        log.exception('request=%s unhandled error in run_agent', request.request_id)
        result = ArenaResponse(request_id=request.request_id, status='failed',
            final_response='The run stopped due to an internal error.', stop_reason='internal_error')
    result.metrics.latency_ms = (perf_counter() - started) * 1000
    if len(result.model_dump_json().encode()) > 50000:
        result = ArenaResponse(request_id=request.request_id, status='failed',
            final_response='Response exceeded the size limit.', stop_reason='response_too_large')
    log.info(
        'request=%s model=%s status=%s steps=%s stop_reason=%s model_calls=%s degraded=%s',
        request.request_id, model, result.status, result.steps,
        result.stop_reason, result.metrics.model_calls, bool(result.warnings),
    )
    return result
