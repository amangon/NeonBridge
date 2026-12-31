from dataclasses import dataclass
from datetime import datetime, timezone

import jwt
from fastapi import Depends, Header, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.rate_limit import rate_limiter
from app.core.security import decode_access_token, hash_token
from app.db.session import get_db
from app.models.api_key import ApiKey
from app.models.user import User, UserSession


@dataclass
class AuthContext:
    user: User
    api_key: ApiKey
    scopes: set[str]
    allowed_connection_ids: set[str] | None  # None means all enabled connections


def _extract_bearer(authorization: str | None) -> str | None:
    if not authorization:
        return None
    parts = authorization.split(" ", 1)
    if len(parts) == 2 and parts[0].lower() == "bearer":
        return parts[1].strip()
    return None


def get_current_user(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> tuple[User, UserSession]:
    token = _extract_bearer(authorization)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        payload = decode_access_token(token)
        user_id = payload.get("sub")
        jti = payload.get("jti")
        if not user_id or not jti:
            raise ValueError("Invalid token claims")
    except (jwt.PyJWTError, ValueError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired access token.",
        )

    session = (
        db.query(UserSession)
        .filter(UserSession.token_jti == jti, UserSession.user_id == user_id)
        .first()
    )
    if not session or session.is_revoked:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session has been revoked.")

    expires_at = session.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at < datetime.now(timezone.utc):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session has expired.")

    user = db.query(User).filter(User.id == user_id).first()
    if not user or not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="User account is inactive.")
    return user, session


def get_user(pair: tuple[User, UserSession] = Depends(get_current_user)) -> User:
    return pair[0]


def get_admin_user(user: User = Depends(get_user)) -> User:
    if user.role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Administrator access required.")
    return user


def authenticate_api_key(
    request: Request,
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> AuthContext:
    raw_key = x_api_key or _extract_bearer(authorization)
    if not raw_key or not (raw_key.startswith("nb_live_") or raw_key.startswith("sk_live_")):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Valid API key required via X-API-Key header or Authorization: Bearer <key>.",
        )

    key_hash = hash_token(raw_key.strip())
    api_key = db.query(ApiKey).filter(ApiKey.key_hash == key_hash).first()
    if not api_key or api_key.is_revoked:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or revoked API key.")

    if api_key.expires_at is not None:
        exp = api_key.expires_at
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        if exp < datetime.now(timezone.utc):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="API key has expired.")

    user = db.query(User).filter(User.id == api_key.user_id).first()
    if not user or not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account associated with API key is inactive.")

    effective_limit = min(api_key.rate_limit_per_min, user.rate_limit_per_min)
    allowed, remaining, reset_in = rate_limiter.check(f"apikey:{api_key.id}", effective_limit, 60)
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Rate limit exceeded ({effective_limit} req/min). Retry in {reset_in}s.",
            headers={"Retry-After": str(reset_in), "X-RateLimit-Remaining": "0"},
        )

    api_key.last_used_at = datetime.now(timezone.utc)
    api_key.request_count = (api_key.request_count or 0) + 1
    db.commit()

    scopes = {s.strip().lower() for s in api_key.scopes.split(",") if s.strip()}
    raw_allowed = [c.strip() for c in api_key.allowed_connection_ids.split(",") if c.strip()]
    allowed_ids = set(raw_allowed) if raw_allowed else None

    request.state.user_id = user.id
    return AuthContext(user=user, api_key=api_key, scopes=scopes, allowed_connection_ids=allowed_ids)


def require_scope(auth: AuthContext, scope: str) -> None:
    if scope not in auth.scopes and "admin" not in auth.scopes:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"API key is missing required scope: '{scope}'.",
        )
