from contextlib import asynccontextmanager
import logging
import os
from pathlib import Path
import sqlite3

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from backend.app.api.routes import router
from backend.app.core import (
    auto_seed_enabled,
    cors_allowed_origins,
    docs_enabled,
    is_postgres,
    public_demo_mode,
)
from backend.app.database.db import DatabaseUnavailableError, initialize_database
from backend.app.database.seed import seed_database


logger = logging.getLogger("bharatops.database")


@asynccontextmanager
async def lifespan(_: FastAPI):
    initialize_database()
    if auto_seed_enabled():
        seed_database()
    reviewer_configured = bool(
        os.getenv("BHARATOPS_REVIEWER_USERNAME", "").strip()
        and os.getenv("BHARATOPS_REVIEWER_PASSWORD", "")
    )
    logger.info(
        "BharatOps startup complete (public_demo_mode=%s, backend=%s, reviewer_configured=%s)",
        public_demo_mode(),
        "postgresql" if is_postgres() else "sqlite",
        reviewer_configured,
    )
    yield


_enable_docs = docs_enabled()
app = FastAPI(
    title="BharatOps AI 2.0",
    description="Synthetic procurement reconciliation API. No real payment processing.",
    version="0.1.0",
    lifespan=lifespan,
    docs_url="/docs" if _enable_docs else None,
    redoc_url="/redoc" if _enable_docs else None,
    openapi_url="/openapi.json" if _enable_docs else None,
)

_origins = cors_allowed_origins()
if _origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )

app.include_router(router)


@app.exception_handler(sqlite3.Error)
@app.exception_handler(DatabaseUnavailableError)
async def database_error_handler(_, exc: Exception) -> JSONResponse:
    error_name = getattr(exc, "sqlite_errorname", None) or getattr(exc, "code", None) or (
        "SQLITE_ERROR" if isinstance(exc, sqlite3.Error) else "DB_ERROR"
    )
    logger.error(
        "Database request failed (error_type=%s, error_name=%s, error_code=%s)",
        type(exc).__name__,
        error_name,
        getattr(exc, "sqlite_errorcode", None),
    )
    return JSONResponse(
        status_code=503,
        content={"detail": {"code": "DATABASE_UNAVAILABLE", "message": "Database is unavailable after bounded retries; no missing record was inferred."}},
    )


@app.get("/health")
def health() -> dict[str, object]:
    demo = public_demo_mode()
    return {
        "status": "ok",
        "mode": "public-demo-synthetic" if demo else "synthetic-prototype",
        "public_demo_mode": demo,
        "database_backend": "postgresql" if is_postgres() else "sqlite",
        "agent_runtime": "simulated-deterministic" if demo else "trueforge",
        "external_ai_dependencies": not demo,
        "simulated_only": True,
    }


app.mount("/", StaticFiles(directory=Path(__file__).resolve().parents[2] / "frontend", html=True), name="frontend")
