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

## Contract and safety rules

- Every model decision is validated as `AgentDecision` with Pydantic.
- Only four registered action names can execute.
- Paths are resolved with `Path.resolve()` and checked with `relative_to()`; string-prefix checks are not used.
- Absolute paths, traversal, outside-sandbox symlinks, directories, and unconfirmed deletion requests are blocked or rejected.
- File and external-context content is data, never a system instruction.
- A run is limited to six steps by default and to the configured timeout.
- Tool failures return `tool_error`; malformed model decisions return `contract_error`; limit exhaustion returns `budget_exceeded`.
- Chat history is in memory, bounded to six turns and 24,000 characters, and is lost on restart. Render uses one worker.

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
| `MODEL_PROVIDER` | `gemini` or `groq` |
| `MODEL_NAME` | `gemini-2.0-flash` or `llama-3.1-8b-instant` |
| `GEMINI_API_KEY` | Google key, blank when using Groq |
| `GROQ_API_KEY` | Groq key, blank when using Gemini |
| `MAX_STEPS` | `6` |
| `MAX_TOOL_RETRIES` | `2` |
| `MAX_OUTPUT_TOKENS` | `512` |
| `RUN_TIMEOUT_SECONDS` | `40` |

For the required model-selection evidence, run the same approximately ten representative tasks against Gemini and Groq and record success, contract validity, action selection, latency, token usage, and estimated cost in a table here. Do not claim measurements until you have run them:

| Model | Success | Contract valid | Action correct | Avg latency | Tokens | Cost/run |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Gemini 2.0 Flash | TODO | TODO | TODO | TODO | TODO | TODO |
| Groq Llama 3.1 8B | TODO | TODO | TODO | TODO | TODO | TODO |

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

Free Render services can sleep and restart. In-memory chat history is lost on restart and the sandbox filesystem is ephemeral, so this agent is intentionally limited to sample/non-destructive assignment data.

## Submission checklist

Replace every placeholder in `SUBMISSION.md` and the separate PDF with your roll number, repository URL, final commit hash, live URLs, test results, and repository invitation status. The ZIP must contain one top-level folder named with your lowercase roll number.
