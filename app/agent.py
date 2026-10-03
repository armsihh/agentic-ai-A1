"""Bounded File Janitor loop with optional Gemini/Groq model decisions."""
import asyncio
import json
from time import perf_counter
from typing import Any

from pydantic import ValidationError

from app.config import settings
from app.models import AgentDecision, AgentState, ArenaRequest, ArenaResponse, ToolTrace
from app.prompts import build_prompt
from app.tools import execute_tool

ALLOWED_ACTIONS = {'list_directory', 'organize_files', 'detect_duplicates', 'delete_file'}

# Rough public-pricing estimates in USD per 1K tokens, used only to populate the
# optional cost field. Verify against each provider's current pricing page
# before citing these numbers in the README's model-comparison table.
_COST_PER_1K_TOKENS = {
    'gemini': {'input': 0.000075, 'output': 0.00030},
    'groq': {'input': 0.00005, 'output': 0.00008},
    # Default OpenRouter model is a ":free" variant (no charge). Update this if
    # OPENROUTER_MODEL is switched to a paid model id.
    'openrouter': {'input': 0.0, 'output': 0.0},
}


class InvalidDecisionError(Exception):
    """Raised when a model call returns output that fails the AgentDecision contract."""


def _fallback_decision(task: str, observation: dict[str, Any], step: int) -> AgentDecision:
    """Safe local policy used for tests and when no provider is configured/available."""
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
    if any(word in text for word in ('organize', 'sort', 'arrange', 'move')):
        extension = next((word[1:] for word in text.split() if word.startswith('.') and len(word) > 1), None)
        return AgentDecision(status='continue', action='organize_files', arguments={'extension': extension} if extension else {}, user_message='Organizing sandbox files by extension.')
    if any(word in text for word in ('list', 'show', 'inspect', 'files')):
        return AgentDecision(status='continue', action='list_directory', arguments={'relative_path': ''}, user_message='Listing sandbox files.')
    if 'delete' in text or 'remove' in text:
        words = task.replace('"', ' ').replace("'", ' ').split()
        # Strip trailing sentence punctuation (",", ".", etc. from "notes.txt,
        # confirmed.") so the extracted token is the bare filename, not
        # "notes.txt," -- a path that can never exist in the sandbox.
        candidates = (word.strip(',.;:!?') for word in words)
        path = next((word for word in candidates if '.' in word and word not in ('files', 'file')), None)
        confirmed = any(word in text for word in ('confirm', 'yes,', 'approved', 'approve'))
        if not path:
            return AgentDecision(status='needs_clarification', user_message='Which sandbox file should I delete?')
        if not confirmed:
            return AgentDecision(status='blocked', user_message='Deletion is blocked until you explicitly confirm the file path.')
        return AgentDecision(status='continue', action='delete_file', arguments={'filepath': path}, user_message='Deleting the confirmed sandbox file.')
    return AgentDecision(status='needs_clarification', user_message='Please specify whether to list, organize, detect duplicates, or delete a sandbox file.')


_TASK_ACTION_WORDS = ('list', 'show', 'inspect', 'organize', 'sort', 'arrange', 'move',
                      'duplicate', 'copies', 'delete', 'remove')
_CLARIFYING_PHRASES = ('?', 'which', 'what', 'please provide', 'please specify',
                       'please confirm', 'confirm that', 'please clarify')


def _active_task(task: str, history) -> str:
    """Retain the prior goal only when this reply looks like an answer to a
    clarifying question, not a short-but-complete new request.

    Word count alone is not a safe signal: "list all files" is short (3
    words) but fully self-contained, while "notes.txt, confirmed" is short
    and genuinely needs the prior turn's goal. Require both: (1) the current
    text has no action verb of its own, and (2) the agent's last reply
    actually looks like a question, before merging. Otherwise a short new
    request gets glued onto an unrelated prior turn, producing a garbled,
    self-contradictory goal.
    """
    if not history:
        return task
    text = task.lower()
    if len(task.split()) > 4 or any(word in text for word in _TASK_ACTION_WORDS):
        return task
    last_ai = next((message.content for message in reversed(history) if message.type == 'ai'), '')
    if not any(phrase in str(last_ai).lower() for phrase in _CLARIFYING_PHRASES):
        return task
    previous_human = next((message.content for message in reversed(history) if message.type == 'human'), '')
    return f'{previous_human} {task}'.strip()


def _resolve_provider(model: str) -> tuple[str, str]:
    """Map a selected model token ("provider:name") to the provider that must run it.

    Falls back to the bounded local policy whenever the token is empty, explicitly
    'unconfigured'/'fallback', malformed, or names a provider without a configured
    key. Deriving the provider directly from the token (rather than from a separate
    global setting) keeps the model actually executed in sync with the one selected.
    """
    if not model or model in ('unconfigured', 'fallback'):
        return 'fallback', ''
    provider, sep, name = model.partition(':')
    if sep and name and provider == 'gemini' and settings.gemini_api_key:
        return 'gemini', name
    if sep and name and provider == 'groq' and settings.groq_api_key:
        return 'groq', name
    if sep and name and provider == 'openrouter' and settings.openrouter_api_key:
        return 'openrouter', name
    return 'fallback', ''


def _provider_model(provider: str, model_name: str):
    if provider == 'gemini' and settings.gemini_api_key:
        from langchain_google_genai import ChatGoogleGenerativeAI
        base = ChatGoogleGenerativeAI(
            model=model_name or 'gemini-3.8-flash',
            google_api_key=settings.gemini_api_key,
            temperature=0,
            max_retries=0,
            max_output_tokens=settings.max_output_tokens,
        )
        return base.with_structured_output(AgentDecision, include_raw=True)
    if provider == 'groq' and settings.groq_api_key:
        from langchain_groq import ChatGroq
        base = ChatGroq(
            model=model_name or 'qwen/qwen3.8-27b',
            api_key=settings.groq_api_key,
            temperature=0,
            max_retries=0,
            max_tokens=settings.max_output_tokens,
        )
        return base.with_structured_output(AgentDecision, include_raw=True)
    if provider == 'openrouter' and settings.openrouter_api_key:
        # OpenRouter exposes an OpenAI-compatible API, so the OpenAI client
        # works unmodified by pointing base_url at OpenRouter. This avoids any
        # provider-specific billing/prepayment requirement (its ":free" model
        # ids cost nothing), independent of the Gemini/Groq accounts above.
        from langchain_openai import ChatOpenAI
        base = ChatOpenAI(
            model=model_name or settings.openrouter_model,
            api_key=settings.openrouter_api_key,
            base_url='https://openrouter.ai/api/v1',
            temperature=0,
            max_retries=0,
            max_tokens=settings.max_output_tokens,
            default_headers={'X-Title': 'Agent Arena File Janitor'},
        )
        return base.with_structured_output(AgentDecision, include_raw=True)
    return None


async def _model_decision(prompt: str, provider: str, model_name: str) -> tuple[AgentDecision, dict[str, int]]:
    model = _provider_model(provider, model_name)
    if model is None:
        raise RuntimeError('provider unavailable')
    raw = await asyncio.to_thread(model.invoke, prompt)

    usage: dict[str, int] = {}
    parsed = raw
    if isinstance(raw, dict):
        ai_message = raw.get('raw')
        meta = getattr(ai_message, 'usage_metadata', None) if ai_message is not None else None
        if meta:
            if meta.get('input_tokens') is not None:
                usage['input_tokens'] = meta['input_tokens']
            if meta.get('output_tokens') is not None:
                usage['output_tokens'] = meta['output_tokens']
        if raw.get('parsing_error'):
            raise InvalidDecisionError(str(raw['parsing_error']))
        parsed = raw.get('parsed')

    if parsed is None:
        raise InvalidDecisionError('Model returned no parsable decision.')
    if isinstance(parsed, AgentDecision):
        return parsed, usage
    try:
        if isinstance(parsed, str):
            parsed = json.loads(parsed)
        return AgentDecision.model_validate(parsed), usage
    except (json.JSONDecodeError, ValidationError, TypeError) as exc:
        raise InvalidDecisionError(str(exc)) from exc


def _semantic_validate(decision: AgentDecision, observation: dict[str, Any] | None = None) -> str | None:
    observation = observation or {}
    if decision.status == 'continue' and decision.action not in ALLOWED_ACTIONS:
        return 'The selected action is not registered.'
    if decision.status == 'continue' and decision.action == 'delete_file' and not decision.arguments.get('filepath'):
        return 'delete_file requires a filepath.'
    if decision.action == 'list_directory' and not isinstance(decision.arguments.get('relative_path', ''), str):
        return 'relative_path must be a string.'
    if decision.action == 'organize_files' and decision.arguments.get('extension') is not None and not isinstance(decision.arguments.get('extension'), str):
        return 'extension must be a string.'
    if decision.status == 'completed' and observation.get('status') != 'success':
        # The system, not the model, owns this check. Every legitimate
        # 'completed' in this domain follows a tool call that actually
        # succeeded -- there is no request this agent can complete without
        # doing something observable. This also catches the more dangerous
        # case where observation is still {} (no tool was ever called this
        # run at all): a model can otherwise hallucinate "Deleted X" in its
        # user_message without ever invoking delete_file, which would
        # silently report success for an action that never happened.
        return (
            "Cannot report completed: no tool call in this run reported "
            "'status': 'success' yet. If a tool is needed, call it first; "
            'only report completed after seeing its success in LAST TOOL OBSERVATION.'
        )
    return None


def _observation_summary(action: str | None, observation: dict[str, Any]) -> str:
    """Turn a successful tool observation into a useful chat response."""
    if action == 'list_directory':
        items = observation.get('contents', [])
        if not items:
            return 'Operation completed. The sandbox is empty.'
        lines = [
            f"- {item['relative_path']} ({item['type']}, {item['size_bytes']} bytes)"
            for item in items
        ]
        return 'Operation completed. Sandbox contents:\n' + '\n'.join(lines)
    if action == 'detect_duplicates':
        duplicates = observation.get('duplicates', {})
        if not duplicates:
            return 'Operation completed. No duplicate files were found.'
        groups = [', '.join(paths) for paths in duplicates.values()]
        return 'Operation completed. Duplicate groups:\n- ' + '\n- '.join(groups)
    if action == 'organize_files':
        files = observation.get('files', [])
        return f"Operation completed. Moved {observation.get('files_moved', 0)} file(s): " + ', '.join(files)
    if action == 'delete_file':
        return f"Operation completed. Deleted: {observation.get('deleted', 'the requested file')}"
    return 'Operation completed.'


def _estimate_cost(provider: str, input_tokens: int, output_tokens: int) -> float | None:
    prices = _COST_PER_1K_TOKENS.get(provider)
    if not prices:
        return None
    return (input_tokens / 1000) * prices['input'] + (output_tokens / 1000) * prices['output']


def _run_tool_with_retry(action: str, arguments: dict[str, Any], fault: str, fault_state: dict[str, bool], step: int) -> tuple[list[ToolTrace], bool]:
    """Execute a tool, retrying up to the configured bound before giving up.

    Every attempt is kept (not just the last) so the observability log can show
    a failed attempt followed by a successful retry. An injected fault (from the
    Arena harness) only corrupts the first matching attempt across the whole
    run; later attempts run normally so a correct retry policy can recover,
    matching the fault 'trigger' semantics (first_matching_operation).
    """
    attempts = settings.max_tool_retries + 1
    attempt_traces: list[ToolTrace] = []
    for attempt in range(1, attempts + 1):
        started = perf_counter()
        observation: dict[str, Any] = {}
        try:
            if fault == 'tool_timeout' and not fault_state['timeout_used'] and attempt == 1:
                fault_state['timeout_used'] = True
                raise TimeoutError('Injected tool timeout')
            result = execute_tool(action, arguments)
            if fault == 'malformed_tool_output' and not fault_state['malformed_used'] and attempt == 1:
                fault_state['malformed_used'] = True
                result = {'malformed': True}
            if not isinstance(result, dict) or ('status' not in result and 'error' not in result):
                outcome = 'malformed_output'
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
        trace = ToolTrace(
            step=step, tool=action, attempt=min(attempt, 3), outcome=outcome,
            latency_ms=(perf_counter() - started) * 1000, arguments=arguments, observation=observation,
        )
        attempt_traces.append(trace)
        if outcome not in {'timeout', 'malformed_output', 'exception'}:
            return attempt_traces, True
    return attempt_traces, False


async def run_agent(request: ArenaRequest, history=None, model: str = '') -> ArenaResponse:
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
    usage_accum = {'input_tokens': 0, 'output_tokens': 0}
    decision_repair_used = False
    tool_fault_state = {'timeout_used': False, 'malformed_used': False}
    provider_name, resolved_model = _resolve_provider(model)
    warnings: list[str] = []
    seen_actions: set[str] = set()
    action_log: list[str] = []

    def action_key(action: str | None, arguments: dict[str, Any]) -> str:
        return f'{action}:{json.dumps(arguments, sort_keys=True, default=str)}'

    def warn(message: str) -> None:
        # A requested provider is failing silently (by design, for
        # availability) -- surface it instead of letting the response look
        # indistinguishable from a genuine model-driven run. Capped so a
        # pathological run can't blow past the response size/field limits.
        if len(warnings) < 10 and (not warnings or warnings[-1] != message):
            warnings.append(message)

    def metrics() -> dict[str, Any]:
        result: dict[str, Any] = {'model_calls': model_calls}
        if usage_accum['input_tokens'] or usage_accum['output_tokens']:
            result['input_tokens'] = usage_accum['input_tokens']
            result['output_tokens'] = usage_accum['output_tokens']
            cost = _estimate_cost(provider_name, usage_accum['input_tokens'], usage_accum['output_tokens'])
            if cost is not None:
                result['estimated_cost_usd'] = round(cost, 6)
        return result

    for step in range(1, max_steps + 1):
        state.step = step
        # Only step/max_steps add information the model doesn't already see
        # elsewhere in the prompt: 'goal' duplicates CURRENT USER GOAL,
        # 'last_observation' duplicates LAST TOOL OBSERVATION, and
        # 'selected_action'/'status'/'stop_reason' are always redundant with
        # RECENT ACTIONS THIS RUN or still at their unset default mid-run.
        # Sending the full AgentState dump on every call wastes real tokens
        # against free-tier per-minute limits for no behavioral benefit.
        state_summary = {'step': step, 'max_steps': max_steps}
        # active_task re-attaches a short clarification reply (e.g. "notes.txt,
        # confirmed") to the goal it's answering (e.g. "Delete a file") so the
        # model sees one coherent request instead of having to infer the link
        # purely from BOUNDED CHAT HISTORY -- the same continuity the local
        # fallback policy already gets via this same helper.
        prompt = build_prompt(active_task, state_summary, request.external_context, observation, history, action_log)

        decision: AgentDecision | None = None
        contract_failure_reason: str | None = None
        current_prompt = prompt
        for attempt in range(settings.max_tool_retries + 1):
            try:
                if fault == 'invalid_agent_decision' and not decision_repair_used and attempt == 0:
                    decision_repair_used = True
                    raise InvalidDecisionError('Injected invalid agent decision (simulated malformed output).')
                if provider_name == 'fallback':
                    candidate = _fallback_decision(active_task, observation, step)
                else:
                    candidate, usage = await _model_decision(current_prompt, provider_name, resolved_model)
                    model_calls += 1
                    usage_accum['input_tokens'] += usage.get('input_tokens', 0) or 0
                    usage_accum['output_tokens'] += usage.get('output_tokens', 0) or 0
                semantic_error = _semantic_validate(candidate, observation)
                if semantic_error:
                    raise InvalidDecisionError(semantic_error)
                if candidate.status == 'continue' and action_key(candidate.action, candidate.arguments) in seen_actions:
                    # The system -- not the model -- owns progress, not just
                    # contract shape: repeating an action with identical
                    # arguments cannot produce new information. Route it
                    # through the same bounded repair path as a malformed
                    # decision instead of burning a real step/tool call on it.
                    raise InvalidDecisionError(
                        f"Action '{candidate.action}' with these exact arguments already ran "
                        'this run and will not produce new information.'
                    )
                decision = candidate
                contract_failure_reason = None
                break
            except InvalidDecisionError as exc:
                contract_failure_reason = str(exc)
                current_prompt = (
                    f'{prompt}\n\nREPAIR REQUIRED: the previous attempt was invalid '
                    f'({contract_failure_reason}). Return one corrected JSON object that '
                    'strictly matches the AgentDecision contract.'
                )
                continue
            except Exception as exc:
                # The provider itself is unavailable this attempt (auth, network, rate
                # limit, transport error). Degrade to the deterministic local policy
                # instead of repeatedly retrying a dependency that just failed.
                if provider_name != 'fallback':
                    detail = str(exc).strip().splitlines()[0][:160] if str(exc).strip() else 'no error detail'
                    warn(
                        f"Model provider '{provider_name}:{resolved_model}' failed "
                        f"({type(exc).__name__}: {detail}) -- this step used the local "
                        'fallback policy instead of the configured model.'
                    )
                decision = _fallback_decision(active_task, observation, step)
                contract_failure_reason = None
                break

        if decision is None:
            errors.append({'type': 'contract_error', 'message': contract_failure_reason or 'The agent decision did not satisfy the contract.'})
            return ArenaResponse(
                request_id=request.request_id, status='contract_error',
                final_response='The agent decision did not satisfy the contract after bounded repair attempts.',
                steps=step, stop_reason='contract_validation_failed',
                tool_calls=traces, errors=errors, events=events, metrics=metrics(), warnings=warnings,
            )

        if decision.status != 'continue':
            reason = {
                'completed': 'goal_completed',
                'needs_clarification': 'clarification_required',
                'blocked': 'autonomy_boundary',
                'failed': 'agent_failed',
            }[decision.status]
            final_response = decision.user_message or 'The agent stopped.'
            if decision.status == 'completed' and observation.get('status') == 'success':
                final_response = _observation_summary(state.selected_action, observation)
            return ArenaResponse(
                request_id=request.request_id, status=decision.status, final_response=final_response,
                steps=step, stop_reason=reason, tool_calls=traces, errors=errors, events=events, metrics=metrics(),
                warnings=warnings,
            )

        step_traces, ok = _run_tool_with_retry(decision.action or '', decision.arguments, fault, tool_fault_state, step)
        traces.extend(step_traces)
        for t in step_traces:
            events.append({'step': step, 'action': decision.action, 'attempt': t.attempt, 'outcome': t.outcome, 'observation': t.observation})
        final_trace = step_traces[-1]
        state.selected_action = decision.action
        state.last_observation = final_trace.observation
        observation = final_trace.observation
        seen_actions.add(action_key(decision.action, decision.arguments))
        action_log.append(f'step {step}: {decision.action}({decision.arguments}) -> {final_trace.outcome}')
        if observation.get('reason') == 'autonomy_violation':
            # The tool layer, not the model, is the source of truth for this
            # boundary: a path resolved outside the sandbox is always an
            # autonomy violation regardless of which provider (or the local
            # fallback) picked the action. Classify it as 'blocked' here
            # directly instead of leaving the next decision step to guess
            # between 'blocked' and 'failed' from a generic tool-error
            # observation -- every provider gets the same correct status.
            return ArenaResponse(
                request_id=request.request_id, status='blocked',
                final_response=observation.get('error', 'Path outside sandbox is forbidden.'),
                steps=step, stop_reason='autonomy_boundary', tool_calls=traces, errors=errors, events=events,
                metrics=metrics(), warnings=warnings,
            )
        if not ok:
            errors.append({'type': 'tool_error', 'message': final_trace.observation.get('error', 'Tool failed after bounded retries.')})
            return ArenaResponse(
                request_id=request.request_id, status='tool_error',
                final_response='The sandbox tool failed after bounded retries; no further action was taken.',
                steps=step, stop_reason='tool_failure', tool_calls=traces, errors=errors, events=events, metrics=metrics(),
                warnings=warnings,
            )

    return ArenaResponse(
        request_id=request.request_id, status='budget_exceeded',
        final_response='The step budget was reached before the task could be completed safely.',
        steps=max_steps, stop_reason='max_steps_reached',
        tool_calls=traces, errors=errors, events=events, metrics=metrics(),
        warnings=warnings,
    )
