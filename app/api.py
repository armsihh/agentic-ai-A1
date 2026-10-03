import json
from fastapi import APIRouter, Request, HTTPException
from fastapi.responses import FileResponse
from app.config import ROOT, settings
from app.models import ArenaRequest, ArenaResponse, ChatRequest
from app.arena import execute
router = APIRouter()
@router.get('/')
def index(): return FileResponse(ROOT / 'app/static/index.html')
@router.get('/health')
def health(): return {'status': 'healthy', 'domain': 'file_janitor'}
@router.get('/arena/manifest')
def manifest(): return json.loads((ROOT / 'arena_manifest.json').read_text())
def _default_model_token() -> str:
    """The model token used for POST /arena/run, kept in sync with /models."""
    provider = settings.model_provider.lower()
    if provider == 'gemini' and settings.gemini_api_key:
        return f'gemini:{settings.model_name}'
    if provider == 'groq' and settings.groq_api_key:
        return f'groq:{settings.model_name}'
    if provider == 'openrouter' and settings.openrouter_api_key:
        return f'openrouter:{settings.openrouter_model}'
    return 'unconfigured'
@router.get('/models')
def models():
    # Each entry is "provider:model_name" so the agent loop resolves the exact
    # provider that must run it, instead of guessing from a single global setting.
    configured = []
    if settings.gemini_api_key:
        name = settings.model_name if settings.model_provider == 'gemini' else 'gemini-3.8-flash'
        configured.append(f'gemini:{name}')
    if settings.groq_api_key:
        name = settings.model_name if settings.model_provider == 'groq' else 'qwen/qwen3.8-27b'
        configured.append(f'groq:{name}')
    if settings.openrouter_api_key:
        configured.append(f'openrouter:{settings.openrouter_model}')
    return {'models': sorted(set(configured or ['fallback']) | {'unconfigured'})}
@router.post('/arena/run', response_model=ArenaResponse)
async def arena_run(payload: ArenaRequest):
    return await execute(payload, model=_default_model_token())
@router.post('/chat', response_model=ArenaResponse)
async def chat(payload: ChatRequest, request: Request):
    if payload.model not in models()['models']:
        raise HTTPException(400, 'Model is not enabled')
    busy = request.app.state.busy
    if payload.session_id in busy: raise HTTPException(409, 'This chat is already running')
    busy.add(payload.session_id)
    memory = request.app.state.memory
    try:
        result = await execute(payload, memory.get(payload.session_id), payload.model)
        memory.add(payload.session_id, payload.task, result.final_response)
        return result
    finally:
        busy.discard(payload.session_id)
@router.delete('/chat/{session_id}')
def reset(session_id: str, request: Request):
    if session_id in request.app.state.busy: raise HTTPException(409, 'Chat is running')
    request.app.state.memory.clear(session_id)
    return {'status': 'cleared'}
