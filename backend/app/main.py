import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.v1 import api_router, api_v1_alias_router
from app.core.config import settings
from app.core.logging import configure_logging, logger
from app.core.security import hash_password
from app.db.base import Base
from app.db.session import SessionLocal, engine
from app.models import User  # noqa: F401
from app.services.router_engine import pool_manager

configure_logging("DEBUG" if settings.DEBUG else "INFO")


def _bootstrap_admin() -> None:
    if not settings.BOOTSTRAP_ADMIN_EMAIL or not settings.BOOTSTRAP_ADMIN_PASSWORD:
        return
    db = SessionLocal()
    try:
        email = settings.BOOTSTRAP_ADMIN_EMAIL.lower().strip()
        existing = db.query(User).filter(User.email == email).first()
        if not existing:
            db.add(
                User(
                    email=email,
                    password_hash=hash_password(settings.BOOTSTRAP_ADMIN_PASSWORD),
                    full_name="Platform Admin",
                    company="NeonBridge",
                    role="admin",
                    plan="enterprise",
                    is_verified=True,
                    max_connections=100,
                    rate_limit_per_min=5000,
                )
            )
            db.commit()
            logger.info("Bootstrapped admin account for %s", email)
    finally:
        db.close()


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    _bootstrap_admin()
    logger.info("%s started (env=%s)", settings.APP_NAME, settings.APP_ENV)
    yield
    pool_manager.close_all()
    logger.info("%s stopped", settings.APP_NAME)


app = FastAPI(
    title=settings.APP_NAME,
    version="1.0.0",
    description=(
        "Multi-tenant Unified Neon Database Gateway. Connect multiple independent Neon PostgreSQL "
        "databases and access them through one secure unified API endpoint and API key."
    ),
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def security_and_size_middleware(request: Request, call_next):
    request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:16]
    content_length = request.headers.get("content-length")
    if content_length:
        try:
            if int(content_length) > settings.MAX_REQUEST_BODY_BYTES:
                return JSONResponse(
                    status_code=413,
                    content={"detail": f"Request payload exceeds {settings.MAX_REQUEST_BODY_BYTES} bytes limit."},
                )
        except ValueError:
            pass

    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    return response


@app.get("/")
def root():
    return {
        "name": settings.APP_NAME,
        "version": "1.0.0",
        "docs": "/docs",
        "api_base": f"{settings.API_BASE_URL.rstrip('/')}/v1",
    }


app.include_router(api_router)
app.include_router(api_v1_alias_router)
