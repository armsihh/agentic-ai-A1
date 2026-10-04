from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from app.api import router
from app.config import ROOT
from app.memory import Memory
from app.tools import seed_sandbox_if_empty
@asynccontextmanager
async def lifespan(app):
    seed_sandbox_if_empty()
    app.state.memory = Memory()
    app.state.busy = set()
    yield
app = FastAPI(title='File Janitor Agent Arena', lifespan=lifespan)
app.include_router(router)
app.mount('/static', StaticFiles(directory=ROOT / 'app/static'), name='static')
# TODO: add admission/rate limits before enabling paid model calls publicly.
