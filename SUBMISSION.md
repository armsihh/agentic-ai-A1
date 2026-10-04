# Submission summary

- Full name: Armish Tauqir
- Roll number: i230786
- Class / section: BS-CS, Agentic-B
- University email: i230786@isb.nu.edu.pk
- GitHub username: armsihh
- Agent name and domain: Sandbox File Janitor -- File Janitor (Domain menu item 4: sandbox directory -> rename, move, duplicate handling)
- Private GitHub repository URL: https://github.com/armsihh/agentic-ai-A1
- Final source commit hash: fd304e9f8a073cc56148e41657dc3a813ff0e445
- Working public agent interface URL: https://agent-arena-student-uzp2.onrender.com/
- GET /health URL: https://agent-arena-student-uzp2.onrender.com/health
- POST /arena/run URL: https://agent-arena-student-uzp2.onrender.com/arena/run
- GET /arena/manifest URL: https://agent-arena-student-uzp2.onrender.com/arena/manifest
- API documentation URL: https://agent-arena-student-uzp2.onrender.com/docs
- Hosting provider: Render (free Web Service, deployed via Blueprint from `render.yaml`)
- Default model and provider: Groq, `qwen/qwen3.8-27b` (`MODEL_PROVIDER=groq`, `MODEL_NAME=qwen/qwen3.8-27b`)
- Other available models: Gemini `gemini-3.8-flash` (configured but currently excluded from comparison evidence -- see below), OpenRouter `nvidia/nemotron-3-super-120b-a12b:free`
- Example input and expected behavior: Task `"List the files in the sandbox"` -> agent calls `list_directory` once and returns `status: completed` with the sandbox's contents; no files are modified. Verified live against the deployed URL with a real Groq model call (`model_calls: 2`).
- Cold-start / restart limitations: In-memory chat history (bounded to 6 turns / 24,000 characters) is lost on any process restart; the service runs with a single worker so chat state is not shared across instances. Render's free tier spins down with inactivity and can delay the next request by 50+ seconds while it cold-starts; the sandbox filesystem is ephemeral, so `app/tools.py::seed_sandbox_if_empty()` repopulates it with the committed demo files from `data/sandbox_seed/` on every startup.
- Instructor repository invitation status: Invited (confirm acceptance is still showing before the deadline)
- Public test result file: `evaluation/model_comparison_results.json` (fresh 2026-10-03 run, 3 providers x 10 tasks), `evaluation/findings.md` (narrative findings, bugs found and fixed, real-model injection-resistance testing, live-deployment verification), `evaluation/public_cases.json` run via `evaluation/run_public_tests.py` -- 8/8 passed against both the local server and the live public Render deployment (https://agent-arena-student-uzp2.onrender.com) on 2026-10-04

Submit i230786.zip and i230786_submission.pdf in Google Classroom, then click Turn in.
The ZIP must contain one i230786/ project folder including this file. See assignment Section 19.
