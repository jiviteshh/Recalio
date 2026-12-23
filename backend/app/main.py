from contextlib import asynccontextmanager
import logging
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError
from app.api import auth, brain, memories
from app.core.config import get_settings
from app.services.embeddings import EmbeddingService


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    app.state.embedding_service = EmbeddingService(settings.embedding_model)
    yield


app = FastAPI(title="Recallio API", version="1.0.0", lifespan=lifespan)
logger = logging.getLogger(__name__)
settings = get_settings()
app.add_middleware(CORSMiddleware, allow_origins=[settings.frontend_url], allow_credentials=True, allow_methods=["GET", "POST", "PUT", "DELETE"], allow_headers=["Content-Type", "Idempotency-Key"])
app.include_router(auth.router, prefix="/api")
app.include_router(memories.router, prefix="/api")
app.include_router(brain.router, prefix="/api")


@app.exception_handler(SQLAlchemyError)
async def database_error_handler(_request: Request, _exc: SQLAlchemyError):
    logger.exception("Database operation failed.")
    return JSONResponse(
        status_code=503,
        content={"detail": {"code": "database_unavailable", "message": "Database is unavailable. Please try again."}},
    )


@app.get("/health")
def health():
    return {"status": "ok"}
