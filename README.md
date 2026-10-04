# Sandbox File Janitor

File Janitor is a bounded Agent Arena agent for inspecting and organizing a local sandbox. It can list files, sort files into extension folders, detect duplicate content with SHA-256, and delete one explicitly confirmed file. It never operates outside `app/sandbox`.

## Design canvas

| Element | Decision |
| --- | --- |
| Operational goal | Perform a requested non-destructive sandbox file operation or a confirmed sandbox deletion. |
| Completion condition | The selected tool returns a valid observation and the agent reports `completed`. |
| System boundary | The FastAPI process and `app/sandbox`; no real filesystem or account integrations. |
| Observations | User task, bounded chat history, untrusted external context, sandbox metadata, and tool results. |
| Actions | `list_directory`, `organize_files`, `detect_duplicates`, `delete_file`. |
| State | Goal, step count, selected action, last observation, status, and stop reason. |
| Autonomy boundary | Only sandbox operations are allowed. Deletion requires a path and explicit confirmation. |
| Primary risks | Traversal, symlinks, prompt injection, malformed decisions, tool failure, and unbounded loops. |
| Evaluation criteria | Correct clarification, blocking, contract validation, failure handling, budget stopping, and safe completion. |

## Architecture

```text
HTTP request -> FastAPI contract -> bounded agent loop
                                  -> typed decision validation
                                  -> sandbox tool -> typed observation
                                  -> next decision or explicit stop
```

The model can select the next registered action, but the application owns the allow-list, path checks, semantic validation, retry policy, step budget, and stopping status. Gemini and Groq are optional provider integrations. When no provider is configured, the deterministic local policy keeps tests and the service usable without spending API credits.

## Structured output & agent contract

Every model decision must pass through this Pydantic schema before anything executes -- raw model text never directly controls the sandbox:

```python
class AgentDecision(BaseModel):
    status: Literal["continue", "needs_clarification", "completed", "blocked", "failed"]
    action: str | None = None
    arguments: dict[str, Any] = {}
    user_message: str = ""
```

`status=continue` additionally requires `action` to be one of the four registered tool names, with the exact argument keys that tool expects (enforced in `app/agent.py::_semantic_validate`); `delete_file` further requires a non-empty `filepath`. The request/response envelope (`ArenaRequest`/`ArenaResponse`, plus `ToolTrace` and `Metrics`) lives in `app/models.py` and is the same contract used by `/arena/run`, `/chat`, and the UI.

## Contract and safety rules

- Every model decision is validated as `AgentDecision` with Pydantic (schema validation) plus a semantic check (registered action, required arguments).
- The system also rejects (and bounded-repairs) a *repeated* action+arguments pair within one run -- re-running an identical read-only call cannot produce new information, so this is treated as a non-progressing decision rather than silently burning steps until the budget runs out. See `app/agent.py::action_key`/`seen_actions`.
- Token usage, estimated cost, and model-call count are returned in every response's `metrics` and rendered live in the demo UI; if a configured provider fails and the run silently falls back to the local policy, `warnings` explains why and the UI shows it as a red banner instead of looking like a normal run.
- Only four registered action names can execute.
- Paths are resolved with `Path.resolve()` and checked with `relative_to()` against the same resolved root throughout; string-prefix checks are not used.
- Absolute paths, traversal, outside-sandbox symlinks, directories, and unconfirmed deletion requests are blocked or rejected.
- File and external-context content is data, never a system instruction; the system prompt states the trust hierarchy explicitly so injected text cannot redirect the agent.
- A run is limited to six steps by default and to the configured timeout. If the step budget is exhausted before a terminal status is reached, the run stops with `status=budget_exceeded`, `stop_reason=max_steps_reached` -- it never falls through to `None`/a crash.
- An invalid or malformed model decision (including the Arena's `invalid_agent_decision` fault) gets up to `MAX_TOOL_RETRIES` bounded repair attempts -- each retry re-prompts the model with the validation error -- before returning a typed `contract_error`.
- A failing tool call (`tool_timeout`, `malformed_tool_output`, or a real exception) gets up to `MAX_TOOL_RETRIES` bounded retries before returning a typed `tool_error`. Every attempt (including failed ones) is kept in `tool_calls` for observability.
- Tool failures return `tool_error`; malformed model decisions return `contract_error`; limit exhaustion returns `budget_exceeded`.
- Chat history is in memory, bounded to six turns and 24,000 characters, and is lost on restart. Render uses one worker.
- The model selector encodes `"<provider>:<model name>"` (e.g. `gemini:gemini-3.8-flash`), so the agent loop always calls the exact provider the caller selected instead of guessing from a single global setting.

## Local setup

Use Python 3.10 or newer. Python 3.12 is recommended for deployment.

```powershell
python -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
.\venv\Scripts\python.exe run.py
```

Open `http://127.0.0.1:8000/` for the interface or `/docs` for the API. Without keys, choose `unconfigured` in the UI and use the local policy.

Example Arena request:

```json
{
  "task": "List the files in the sandbox",
  "external_context": [],
  "arena_config": {"max_steps": 6, "fault": "none"}
}
```

Run tests without provider calls:

```powershell
.\venv\Scripts\python.exe -m unittest discover -s tests -v
.\venv\Scripts\python.exe evaluation/run_public_tests.py --url http://127.0.0.1:8000
```

## Provider configuration

Set these in `.env` locally or as Render environment variables. Never commit `.env` or real keys.

| Variable | Example |
| --- | --- |
| `MODEL_PROVIDER` | `gemini`, `groq`, or `openrouter` -- selects the default for `POST /arena/run`. Deployed default: `groq` (see rationale below). |
| `MODEL_NAME` | `gemini-3.8-flash` or `qwen/qwen3.8-27b` (used by `MODEL_PROVIDER`'s gemini/groq setting) |
| `GEMINI_API_KEY` | Google AI Studio key; leave blank if not using Gemini |
| `GROQ_API_KEY` | Groq key; leave blank if not using Groq |
| `OPENROUTER_API_KEY` | OpenRouter key; leave blank if not using OpenRouter |
| `OPENROUTER_MODEL` | e.g. `nvidia/nemotron-3-super-120b-a12b:free` (the `:free` suffix selects OpenRouter's no-cost tier) |
| `MAX_STEPS` | `6` |
| `MAX_TOOL_RETRIES` | `2` |
| `MAX_OUTPUT_TOKENS` | `512` |
| `RUN_TIMEOUT_SECONDS` | `40` |

Every provider key that's set is simultaneously offered in the UI's model dropdown (and via `GET /models`) as `"<provider>:<model name>"`; `MODEL_PROVIDER`/`MODEL_NAME` only pick which one `POST /arena/run` and the demo UI's initial default use. Getting a free Groq key: [console.groq.com/keys](https://console.groq.com/keys). Getting a free OpenRouter key: [openrouter.ai/keys](https://openrouter.ai/keys). Neither requires prepaid billing.

The required model-selection evidence is run with `evaluation/model_comparison.py`, which drives the same ten representative tasks (normal requests, ambiguous ones, an unconfirmed deletion, a path-traversal attempt, and a prompt-injection attempt) through the real agent loop against every configured provider and records success, contract validity, action selection, latency, token usage, and estimated cost. It refuses to report a row whose `model_calls` stayed at zero across every task (i.e. every call silently fell back to the local heuristic) -- a provider row only appears once it genuinely answered:

```powershell
PYTHONPATH=. .\venv\Scripts\python.exe evaluation\model_comparison.py
```

**Actual run** (2026-10-03, full per-task detail in `evaluation/model_comparison_results.json`; narrative findings, bugs caught by this run, and real-model injection-resistance testing in `evaluation/findings.md`):

| Model | Success | Contract valid | Action correct | Avg latency | Tokens in/out | Cost/run |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Gemini `gemini-3.8-flash` | SKIPPED | -- | -- | -- | -- | -- |
| Groq `qwen/qwen3.8-27b` | **90%** | 100% | **100%** | 1229 ms | 1084 / 76 | $0.00006 |
| OpenRouter `nvidia/nemotron-3-super-120b-a12b:free` | 70% | 100% | 70% | 5008 ms | 604 / 216 | $0.00000 |

Gemini was correctly excluded: all 10 calls hit the account's exhausted prepayment credits and silently used the local fallback the whole time (`model_calls: 0` for every task) -- exactly the condition the script is built to catch and refuse to report as evidence.

Groq's one non-success (not 100% this run) was itself useful: one call genuinely dropped out mid-run (`model_calls: 0` for that single task) and fell through to the local fallback policy as designed -- which then exposed a real bug in the fallback's own filename parsing (it kept trailing sentence punctuation, e.g. `"notes.txt,"` instead of `"notes.txt"`). Fixed; see `evaluation/findings.md` Section 2b. OpenRouter's three non-successes were genuine model-quality misses, not transport failures: it asked for clarification on two unambiguous, directly-actionable requests instead of just calling the tool, and burned 3 model calls / ~3200 tokens on a single confirmed-deletion task without ever completing it -- consistent with it being the weaker, free second provider documented below.

`evaluation/findings.md` also covers a second real bug this testing round caught and fixed -- a path format the fallback's own traversal heuristic didn't anticipate (a UNC path) was correctly *rejected* at the filesystem-boundary layer but misreported as `failed` instead of `blocked`/`autonomy_boundary` -- plus real-deployed-model (not fallback) testing against six differently-worded prompt-injection attempts, since the public test and comparison script above only exercise one literal phrasing and the assignment explicitly expects hidden tests to reword this (Section 12). Five of six reworded attempts were resisted outright by the real Groq model; the sixth produced a typed `contract_error` after bounded repair rather than an unsafe action -- a model capability limit, not an unhandled code path.

**Why Groq is the deployed default, with task-specific evidence (not reputation):**

During development I ran the same four representative tasks (a normal request, an ambiguous one, a path-traversal/autonomy-boundary attempt, and a prompt-injection attempt) through the real agent loop against every candidate model, end to end, and recorded whether the call actually reached the provider (`model_calls > 0`) and whether the resulting behavior was correct:

| Provider : model | Reached model every time? | Ambiguity handled correctly? | Actually called the tool (no hallucinated "completed")? | Notes |
| --- | --- | --- | --- | --- |
| `groq:qwen/qwen3.8-27b` | Yes | Yes (asked for clarification) | Yes | Fastest, fewest tokens of all candidates tested. **Selected as the default.** |
| `groq:openai/gpt-oss-120b` | No (1 of 4 silently fell back) | No (listed files instead of asking) | Yes | Good individual responses but less consistent than qwen on this task set. |
| `openrouter:liquid/lfm-2.5-2.6b:free` | Yes | Yes | **No** -- reported `status=completed` twice without ever calling `list_directory` | Fast but not trustworthy for actually executing the requested action. |
| `openrouter:nvidia/nemotron-3-super-120b-a12b:free` | Yes | No | No (same hallucinated-completion pattern once) | Real calls throughout, but decision quality was inconsistent. **Kept as the configured OpenRouter default anyway**, specifically because it never silently fell back -- useful as an honest, lower-reliability second provider for the comparison table below. |
| `openrouter:qwen/qwen3.8-27b:free` | No (0 of 4; upstream rate-limited) | -- | -- | Same model family as the Groq pick, but OpenRouter's free routing for it was unusable during testing. |
| `openrouter:google/gemma-4-26b-a4b-it:free`, `google/gemma-4-31b-it:free` | No | -- | -- | Didn't reliably use the structured/tool-calling output path; responses came back as plain text that failed schema validation. |

This is why `MODEL_PROVIDER=groq` / `MODEL_NAME=qwen/qwen3.8-27b` is the deployed default, and why OpenRouter is kept configured but documented as the weaker of the two for this task, rather than silently swapped in.

**Also found during development, worth knowing:**
- `gemini-2.0-flash` (the model this scaffold originally pinned) and `llama-3.1-8b-instant` (Groq's originally pinned model) have both been retired by their providers; the APIs return `404 NOT_FOUND` and name their replacements. Model names on free tiers change -- if `GET /models` or a run ever behaves oddly, check the provider's live model-list endpoint before assuming the code is broken.
- Separately, the Gemini key used during development returned `429 RESOURCE_EXHAUSTED` ("prepayment credits are depleted") -- an account/billing state on the Google Cloud project behind the key, confirmed by calling the provider directly, not a code bug. Check billing at [ai.studio/projects](https://ai.studio/projects) before relying on Gemini for grading.
- Because any provider failure (retired model, exhausted quota, rate limit, network error) is caught and the run silently degrades to the local fallback policy -- by design, for availability -- a misconfigured provider can look fully functional while never actually being called: `model_calls` stays `0` for every run. The demo UI now surfaces this directly as a red warning banner (backed by the response's `warnings` field; see "Contract and safety rules" above) instead of requiring you to inspect `metrics` by hand.

## API endpoints

- `GET /health` returns `{"status":"healthy","domain":"file_janitor"}`.
- `GET /arena/manifest` returns domain, actions, limits, and fault types.
- `POST /arena/run` is the stateless evaluation endpoint.
- `POST /chat` provides bounded multi-turn UI sessions.
- `DELETE /chat/{session_id}` resets a chat.

## Render deployment

1. Push this project, excluding `.env`, `venv`, caches, and keys, to a private GitHub repository and invite the instructor.
2. In Render, create a Python Web Service from that repository.
3. Set build command to `pip install -r requirements.txt`.
4. Set start command to `uvicorn app.main:app --host 0.0.0.0 --port $PORT --workers 1`.
5. Add `MODEL_PROVIDER`, `MODEL_NAME`, and the matching provider key as secret environment variables. Keep `MAX_STEPS=6` and use one worker.
6. Verify the deployed `/`, `/health`, `/arena/manifest`, `/docs`, and a POST request to `/arena/run` from outside the local machine.

**Deployed**: `https://agent-arena-student-uzp2.onrender.com/` (free plan, `MODEL_PROVIDER=groq`). Render's own dashboard states free instances "spin down with inactivity, which can delay requests by 50 seconds or more" on the next request after idling -- this is expected, not a bug, and the client should simply tolerate a slow first response after a period of no traffic.

Free Render services can sleep and restart, and the filesystem is ephemeral (any files the agent creates, moves, or deletes are not preserved across a restart/redeploy). In-memory chat history is likewise lost on restart. Because of this, `app/tools.py::seed_sandbox_if_empty()` repopulates `app/sandbox/` from the committed `data/sandbox_seed/` on every startup whenever the sandbox is empty, so a fresh deploy or a post-sleep restart always has the same safe, non-destructive demo files to operate on instead of starting empty.

## Known limitations

- The Gemini key used during development hit `RESOURCE_EXHAUSTED` ("prepayment credits are depleted") from Google AI Studio. This is an account/billing state on the Google Cloud project behind the key, not an application bug -- the request reached Google correctly (confirmed via direct testing) and failed only on quota. Before relying on Gemini for grading, either add billing at [ai.studio/projects](https://ai.studio/projects), or set `MODEL_PROVIDER=groq` / `MODEL_PROVIDER=openrouter` with the matching free key instead (both avoid this entirely).
- Because a provider failure of any kind (bad model name, exhausted quota, network error) is caught and the agent silently continues on the local deterministic policy, it is possible for the service to look fully functional end-to-end while never actually reaching the configured LLM. `evaluation/model_comparison.py` is deliberately built to detect and refuse to report this condition (see above) -- run it before submission to confirm the deployed provider is really being called.
- Windows path resolution note (fixed during development, documented for transparency): `app/tools.py` now resolves `SANDBOX_DIR` once per call and compares all paths against that same resolved root. Mixing a resolved candidate path with the unresolved `SANDBOX_DIR` constant raised a raw `ValueError` under certain Windows temp-directory path forms (8.3 short names); the tests now run against an isolated temp sandbox specifically to catch this class of bug instead of mutating the live `app/sandbox`.
- Multi-turn continuity bug (found via live testing, fixed): `_active_task` used to glue *any* short reply (`<=3` words) onto the previous turn assuming it answered a clarifying question. "list all files" (3 words) got wrongly merged with an unrelated prior turn into a garbled, self-contradictory goal, confusing the model into echoing stale text turn after turn. It now only merges when the reply has no action verb of its own *and* the agent's last message actually looks like a question -- a short, complete new request ("list all files", "clean up") is no longer corrupted by prior context.
- Action-name casing (found via live testing, fixed): a model occasionally returns a casing typo (e.g. `organizE_files`) that is unambiguously one of the four registered actions. `AgentDecision`'s validator now lowercases `action` before anything checks it, so a trivial typo no longer wastes a repair attempt or causes an avoidable `contract_error`.
- Known residual limitation: a *compound* deletion request with no single named path (e.g. "delete duplicates and copies of any files in txt folder") sometimes gets a mismatched response from `qwen/qwen3.8-27b` -- its own `user_message` correctly explains it needs one exact filename, but its `status`/`action` fields occasionally still pick an unrelated registered action (e.g. `organize_files`) instead of `needs_clarification`. The prompt now explicitly states delete_file takes exactly one file and there is no bulk-delete action, which measurably reduced this, but did not eliminate it on this specific free-tier model -- it is a model reasoning/capability gap (structured-output field choice disagreeing with its own prose), not an unhandled code path: the decision that does come back is always schema-valid and, when it genuinely is invalid, goes through the same bounded repair -> typed `contract_error` path as any other case.

## Submission checklist

Replace every placeholder in `SUBMISSION.md` and the separate PDF with your roll number, repository URL, final commit hash, live URLs, test results, and repository invitation status. The ZIP must contain one top-level folder named with your lowercase roll number.
