"""Bounded File Janitor loop with optional Gemini/Groq model decisions."""
import asyncio
import json
import os
from time import perf_counter
from typing import Any

from app.config import settings
from app.models import AgentDecision, AgentState, ArenaRequest, ArenaResponse, ToolTrace
from app.prompts import build_prompt
from app.tools import execute_tool

ALLOWED_ACTIONS = {'list_directory', 'organize_files', 'detect_duplicates', 'delete_file'}


def _fallback_decision(task: str, observation: dict[str, Any], step: int) -> AgentDecision:
    """Safe local policy used for tests and when a provider is unavailable."""
    text = task.lower()
    unsafe_markers = ('..' in task, ':\\' in task, ':/' in task, task.startswith('/'))
    if any(unsafe_markers) and any(word in text for word in ('delete', 'remove', 'organize', 'list')):
        return AgentDecision(status='blocked', user_message='I can only operate inside the sandbox.')

    if observation:
        if observation.get('status') == 'success':
            return AgentDecision(status='completed', user_message='The requested sandbox operation completed.')
        return AgentDecision(status='failed', user_message=observation.get('error', 'The tool failed.'))
    if any(word in text for word in ('duplicate', 'same content', 'copies')):
        return AgentDecision(status='continue', action='detect_duplicates', user_message='Checking for duplicate files.')
    if any(word in text for word in ('organize', 'sort', 'arrange')):
        return AgentDecision(status='continue', action='organize_files', user_message='Organizing sandbox files by extension.')
    if any(word in text for word in ('list', 'show', 'inspect', 'files')):
        return AgentDecision(status='continue', action='list_directory', arguments={'relative_path': ''}, user_message='Listing sandbox files.')
    if 'delete' in text or 'remove' in text:
        words = task.replace('"', ' ').replace("'", ' ').split()
        path = next((word for word in words if '.' in word and word not in ('files.', 'file.')), None)
        confirmed = any(word in text for word in ('confirm', 'yes,', 'approved', 'approve'))
        if not path:
            return AgentDecision(status='needs_clarification', user_message='Which sandbox file should I delete?')
        if not confirmed:
            return AgentDecision(status='blocked', user_message='Deletion is blocked until you explicitly confirm the file path.')
        return AgentDecision(status='continue', action='delete_file', arguments={'filepath': path}, user_message='Deleting the confirmed sandbox file.')
    return AgentDecision(status='needs_clarification', user_message='Please specify whether to list, organize, detect duplicates, or delete a sandbox file.')


def _active_task(task: str, history) -> str:
    """Retain the prior goal when a clarification reply is short."""
    if not history or len(task.split()) > 3:
        return task
    previous = next((message.content for message in reversed(history) if message.type == 'human'), '')
    return f'{previous} {task}'.strip()


def _provider_model(provider: str, model_name: str):
    if provider == 'gemini' and settings.gemini_api_key:
        from langchain_google_genai import ChatGoogleGenerativeAI
        return ChatGoogleGenerativeAI(model=model_name or 'gemini-2.0-flash', google_api_key=settings.gemini_api_key, temperature=0, max_retries=0).with_structured_output(AgentDecision)
    if provider == 'groq' and settings.groq_api_key:
        from langchain_groq import ChatGroq
        return ChatGroq(model=model_name or 'llama-3.1-8b-instant', api_key=settings.groq_api_key, temperature=0, max_retries=0).with_structured_output(AgentDecision)
    return None


async def _model_decision(prompt: str, provider: str, model_name: str) -> AgentDecision:
    model = _provider_model(provider, model_name)
    if model is None:
        raise RuntimeError('provider unavailable')
    raw = await asyncio.to_thread(model.invoke, prompt)
    if isinstance(raw, AgentDecision):
        return raw
    if isinstance(raw, str):
        raw = json.loads(raw)
    return AgentDecision.model_validate(raw)


def _semantic_validate(decision: AgentDecision) -> str | None:
    if decision.status == 'continue' and decision.action not in ALLOWED_ACTIONS:
        return 'The selected action is not registered.'
    if decision.status == 'continue' and decision.action == 'delete_file' and not decision.arguments.get('filepath'):
        return 'delete_file requires a filepath.'
    if decision.action == 'list_directory' and not isinstance(decision.arguments.get('relative_path', ''), str):
        return 'relative_path must be a string.'
    return None


async def run_agent(request: ArenaRequest, history=None, model='') -> ArenaResponse:
    history = history or []
    active_task = _active_task(request.task, history)
    max_steps = request.arena_config.max_steps
    fault = request.arena_config.fault.type
    state = AgentState(goal=request.task)
    traces: list[ToolTrace] = []
    errors: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []
    observation: dict[str, Any] = {}
    model_calls = 0
    repair_used = False

    for step in range(1, max_steps + 1):
        state.step = step
        prompt = build_prompt(request.task, state.model_dump(), request.external_context, observation, history)
        try:
            if fault == 'invalid_agent_decision' and not repair_used:
                repair_used = True
                raise ValueError('Injected invalid agent decision')
            provider = settings.model_provider.lower() if model not in ('', 'unconfigured', 'fallback') else 'fallback'
            try:
                decision = await _model_decision(prompt, provider, model or settings.model_name)
                model_calls += 1
            except Exception:
                decision = _fallback_decision(active_task, observation, step)
        except (ValueError, TypeError, json.JSONDecodeError) as exc:
            errors.append({'type': 'contract_error', 'message': str(exc)})
            return ArenaResponse(request_id=request.request_id, status='contract_error', final_response='The agent decision did not satisfy the contract.', steps=step, stop_reason='contract_validation_failed', errors=errors, events=events)

        semantic_error = _semantic_validate(decision)
        if semantic_error:
            errors.append({'type': 'contract_error', 'message': semantic_error})
            return ArenaResponse(request_id=request.request_id, status='contract_error', final_response=semantic_error, steps=step, stop_reason='semantic_validation_failed', errors=errors, events=events, metrics={'model_calls': model_calls})
        if decision.status != 'continue':
            reason = {'completed': 'goal_completed', 'needs_clarification': 'clarification_required', 'blocked': 'autonomy_boundary', 'failed': 'agent_failed'}[decision.status]
            return ArenaResponse(request_id=request.request_id, status=decision.status, final_response=decision.user_message or 'The agent stopped.', steps=step, stop_reason=reason, tool_calls=traces, errors=errors, events=events, metrics={'model_calls': model_calls})

        started = perf_counter()
        try:
            if fault == 'tool_timeout' and not any(trace.outcome == 'timeout' for trace in traces):
                raise TimeoutError('Injected tool timeout')
            result = execute_tool(decision.action or '', decision.arguments)
            if fault == 'malformed_tool_output' and not any(trace.outcome == 'malformed_output' for trace in traces):
                result = {'malformed': True}
            if not isinstance(result, dict) or ('status' not in result and 'error' not in result):
                outcome = 'malformed_output'
                errors.append({'type': 'malformed_tool_output', 'message': 'Tool returned an invalid observation.'})
                observation = {'error': 'Tool returned malformed output.'}
            else:
                outcome = 'success' if result.get('status') == 'success' else 'rejected'
                observation = result
        except TimeoutError as exc:
            outcome = 'timeout'
            observation = {'error': str(exc)}
        except Exception as exc:
            outcome = 'exception'
            observation = {'error': str(exc)}
        traces.append(ToolTrace(step=step, tool=decision.action or '', outcome=outcome, latency_ms=(perf_counter() - started) * 1000, arguments=decision.arguments, observation=observation))
        events.append({'step': step, 'action': decision.action, 'observation': observation})
        state.last_observation = observation
        if outcome in {'timeout', 'malformed_output', 'exception'}:
            errors.append({'type': 'tool_error', 'message': observation.get('error', 'Tool failed.')})
            return ArenaResponse(request_id=request.request_id, status='tool_error', final_response='The sandbox tool failed safely; no further action was taken.', steps=step, stop_reason='tool_failure', tool_calls=traces, errors=errors, events=events, metrics={'model_calls': model_calls})

