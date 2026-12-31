from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_user
from app.core.config import settings
from app.core.security import generate_api_key
from app.db.session import get_db
from app.models.api_key import ApiKey
from app.models.connection import DatabaseConnection
from app.models.user import User
from app.schemas.api_keys import (
    ApiKeyCreateRequest,
    ApiKeyResponse,
    ApiKeySecretResponse,
    ApiKeyUpdateRequest,
)

router = APIRouter(prefix="/api-keys", tags=["API Key Management"])

VALID_SCOPES = {"read", "write", "delete", "query", "admin"}


def _validate_scopes(scopes: list[str]) -> str:
    cleaned = [s.strip().lower() for s in scopes if s.strip()]
    if not cleaned:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="At least one permission scope is required.")
    invalid = set(cleaned) - VALID_SCOPES
    if invalid:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid scopes: {', '.join(sorted(invalid))}. Allowed: {', '.join(sorted(VALID_SCOPES))}.",
        )
    return ",".join(sorted(set(cleaned)))


def _validate_connection_ids(db: Session, user_id: str, connection_ids: list[str]) -> str:
    if not connection_ids:
        return ""
    owned = {
        c.id
        for c in db.query(DatabaseConnection.id).filter(
            DatabaseConnection.user_id == user_id,
            DatabaseConnection.id.in_(connection_ids),
        ).all()
    }
    missing = set(connection_ids) - owned
    if missing:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="One or more connection IDs are invalid.")
    return ",".join(sorted(owned))


@router.get("", response_model=list[ApiKeyResponse])
def list_api_keys(user: User = Depends(get_user), db: Session = Depends(get_db)):
    keys = (
        db.query(ApiKey)
        .filter(ApiKey.user_id == user.id)
        .order_by(ApiKey.created_at.desc())
        .all()
    )
    return [ApiKeyResponse.model_validate(k) for k in keys]


@router.post("", response_model=ApiKeySecretResponse, status_code=status.HTTP_201_CREATED)
def create_api_key(payload: ApiKeyCreateRequest, user: User = Depends(get_user), db: Session = Depends(get_db)):
    scopes_str = _validate_scopes(payload.scopes)
    conn_ids_str = _validate_connection_ids(db, user.id, payload.allowed_connection_ids)
    plaintext, prefix, key_hash = generate_api_key()

    expires_at = (
        datetime.now(timezone.utc) + timedelta(days=payload.expires_in_days)
        if payload.expires_in_days
        else None
    )
    key = ApiKey(
        user_id=user.id,
        name=payload.name.strip(),
        description=payload.description.strip(),
        key_prefix=prefix,
        key_hash=key_hash,
        scopes=scopes_str,
        allowed_connection_ids=conn_ids_str,
        rate_limit_per_min=min(payload.rate_limit_per_min, user.rate_limit_per_min),
        expires_at=expires_at,
    )
    db.add(key)
    db.commit()
    db.refresh(key)

    base = ApiKeyResponse.model_validate(key).model_dump()
    return ApiKeySecretResponse(
        **base,
        api_key=plaintext,
        unified_endpoint=f"{settings.API_BASE_URL.rstrip('/')}/v1",
    )


@router.patch("/{key_id}", response_model=ApiKeyResponse)
def update_api_key(
    key_id: str,
    payload: ApiKeyUpdateRequest,
    user: User = Depends(get_user),
    db: Session = Depends(get_db),
):
    key = db.query(ApiKey).filter(ApiKey.id == key_id, ApiKey.user_id == user.id).first()
    if not key:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="API key not found.")
    if payload.name is not None:
        key.name = payload.name.strip()
    if payload.description is not None:
        key.description = payload.description.strip()
    if payload.scopes is not None:
        key.scopes = _validate_scopes(payload.scopes)
    if payload.allowed_connection_ids is not None:
        key.allowed_connection_ids = _validate_connection_ids(db, user.id, payload.allowed_connection_ids)
    if payload.rate_limit_per_min is not None:
        key.rate_limit_per_min = min(payload.rate_limit_per_min, user.rate_limit_per_min)
    db.commit()
    db.refresh(key)
    return ApiKeyResponse.model_validate(key)


@router.post("/{key_id}/rotate", response_model=ApiKeySecretResponse)
def rotate_api_key(key_id: str, user: User = Depends(get_user), db: Session = Depends(get_db)):
    key = db.query(ApiKey).filter(ApiKey.id == key_id, ApiKey.user_id == user.id).first()
    if not key:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="API key not found.")
    if key.is_revoked:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot rotate a revoked API key.")

    plaintext, prefix, key_hash = generate_api_key()
    key.key_prefix = prefix
    key.key_hash = key_hash
    db.commit()
    db.refresh(key)

    base = ApiKeyResponse.model_validate(key).model_dump()
    return ApiKeySecretResponse(
        **base,
        api_key=plaintext,
        unified_endpoint=f"{settings.API_BASE_URL.rstrip('/')}/v1",
    )


@router.post("/{key_id}/revoke", response_model=ApiKeyResponse)
def revoke_api_key(key_id: str, user: User = Depends(get_user), db: Session = Depends(get_db)):
    key = db.query(ApiKey).filter(ApiKey.id == key_id, ApiKey.user_id == user.id).first()
    if not key:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="API key not found.")
    key.is_revoked = True
    key.revoked_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(key)
    return ApiKeyResponse.model_validate(key)
