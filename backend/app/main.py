# backend/app/main.py
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api.auth import router as auth_router
from app.api.chat import router as chat_router
from app.api.eval_hooks import router as eval_router
from app.api.ops import router as ops_router
from app.config import get_settings
from app.db.database import init_db


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    yield


app = FastAPI(
    title="Dellivery NDR Rescue",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(eval_router)
app.include_router(ops_router)
app.include_router(chat_router)


@app.get("/health")
async def health():
    settings = get_settings()
    return {
        "status": "ok",
        "env": settings.app_env,
        "eval_hooks_enabled": settings.enable_eval_hooks,
    }


# Serve compiled React Ops Console + WhatsApp Simulator when frontend/dist exists
_DIST_CANDIDATES = [
    Path(__file__).resolve().parents[2] / "frontend" / "dist",
    Path("frontend/dist"),
]
_FRONTEND_DIST = next((p for p in _DIST_CANDIDATES if p.exists() and (p / "index.html").exists()), None)

if _FRONTEND_DIST:
    assets_dir = _FRONTEND_DIST / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}")
    async def serve_spa(full_path: str):
        candidate = _FRONTEND_DIST / full_path
        if full_path and candidate.exists() and candidate.is_file():
            return FileResponse(str(candidate))
        return FileResponse(str(_FRONTEND_DIST / "index.html"))