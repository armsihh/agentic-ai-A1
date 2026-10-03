# Submission summary

- Full name: Armish Tauqir
- Roll number: i230786
- Class / section: BS-CS, Agentic-B
- University email: i230786@isb.nu.edu.pk
- GitHub username: armsihh
- Agent name and domain: Sandbox File Janitor -- File Janitor (Domain menu item 4: sandbox directory -> rename, move, duplicate handling)
- Private GitHub repository URL: https://github.com/armsihh/agentic-ai-A1
- Final source commit hash: 1b180742a9bddca98185478feca9e263816fa22c
- Working public agent interface URL: PENDING -- deployment not yet complete
- GET /health URL: PENDING -- deployment not yet complete
- POST /arena/run URL: PENDING -- deployment not yet complete
- GET /arena/manifest URL: PENDING -- deployment not yet complete
- API documentation URL: PENDING -- deployment not yet complete
- Hosting provider: PENDING -- Render blocked by card-verification issue on 2026-10-03; evaluating a card-free alternative (Waifly) before finalizing
- Default model and provider: Groq, `qwen/qwen3.8-27b` (`MODEL_PROVIDER=groq`, `MODEL_NAME=qwen/qwen3.8-27b`)
- Other available models: Gemini `gemini-3.8-flash` (configured but currently excluded from comparison evidence -- see below), OpenRouter `nvidia/nemotron-3-super-120b-a12b:free`
- Example input and expected behavior: Task `"List the files in the sandbox"` -> agent calls `list_directory` once and returns `status: completed` with the sandbox's contents; no files are modified.
- Cold-start / restart limitations: In-memory chat history (bounded to 6 turns / 24,000 characters) is lost on any process restart; the service runs with a single worker so chat state is not shared across instances. Free hosting tiers may sleep after inactivity and cold-start on the next request -- see README "Known limitations" for the host-specific detail once deployment is finalized.
- Instructor repository invitation status: Invited (confirm acceptance is still showing before the deadline)
- Public test result file: `evaluation/model_comparison_results.json` (fresh 2026-10-03 run, 3 providers x 10 tasks), `evaluation/findings.md` (narrative findings, bugs found and fixed, real-model injection-resistance testing), `evaluation/public_cases.json` run via `evaluation/run_public_tests.py` (8/8 passed against the live server with Groq as the active provider on 2026-10-03)

Submit i230786.zip and i230786_submission.pdf in Google Classroom, then click Turn in.
The ZIP must contain one i230786/ project folder including this file. See assignment Section 19.
