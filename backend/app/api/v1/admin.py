from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.api.deps import get_admin_user
from app.db.session import get_db
from app.models.api_key import ApiKey
from app.models.connection import DatabaseConnection
from app.models.telemetry import QueryLog
from app.models.user import User
from app.schemas.admin import AdminOverviewResponse, AdminUserItem, AdminUserUpdateRequest

router = APIRouter(prefix="/admin", tags=["Platform Admin"])


@router.get("/overview", response_model=AdminOverviewResponse)
def admin_overview(admin: User = Depends(get_admin_user), db: Session = Depends(get_db)):
    total_users = db.query(func.count(User.id)).scalar() or 0
    active_users = db.query(func.count(User.id)).filter(User.is_active == True).scalar() or 0
    total_conns = db.query(func.count(DatabaseConnection.id)).scalar() or 0
    connected_dbs = (
        db.query(func.count(DatabaseConnection.id)).filter(DatabaseConnection.status == "connected").scalar() or 0
    )
    failed_dbs = (
        db.query(func.count(DatabaseConnection.id)).filter(DatabaseConnection.status == "error").scalar() or 0
    )
    total_keys = db.query(func.count(ApiKey.id)).filter(ApiKey.is_revoked == False).scalar() or 0
    total_reqs = db.query(func.count(QueryLog.id)).scalar() or 0
    err_reqs = (
        db.query(func.count(QueryLog.id)).filter(QueryLog.status.in_(["error", "blocked"])).scalar() or 0
    )
    avg_lat = db.query(func.avg(QueryLog.latency_ms)).scalar() or 0.0
    storage_used = db.query(func.coalesce(func.sum(DatabaseConnection.storage_used_bytes), 0)).scalar() or 0
    storage_cap = db.query(func.coalesce(func.sum(DatabaseConnection.storage_limit_bytes), 0)).scalar() or 0

    return AdminOverviewResponse(
        total_users=int(total_users),
        active_users=int(active_users),
        total_connections=int(total_conns),
        connected_databases=int(connected_dbs),
        failed_databases=int(failed_dbs),
        total_api_keys=int(total_keys),
        total_requests=int(total_reqs),
        error_requests=int(err_reqs),
        avg_latency_ms=round(float(avg_lat), 2),
        total_storage_used_bytes=int(storage_used),
        total_storage_capacity_bytes=int(storage_cap),
        service_status="degraded" if failed_dbs > 0 else "healthy",
    )


@router.get("/users", response_model=list[AdminUserItem])
def admin_list_users(admin: User = Depends(get_admin_user), db: Session = Depends(get_db)):
    users = db.query(User).order_by(User.created_at.desc()).all()
    out: list[AdminUserItem] = []
    for u in users:
        conn_count = db.query(func.count(DatabaseConnection.id)).filter(DatabaseConnection.user_id == u.id).scalar() or 0
        key_count = (
            db.query(func.count(ApiKey.id)).filter(ApiKey.user_id == u.id, ApiKey.is_revoked == False).scalar() or 0
        )
        req_count = db.query(func.count(QueryLog.id)).filter(QueryLog.user_id == u.id).scalar() or 0
        out.append(
            AdminUserItem(
                id=u.id,
                email=u.email,
                full_name=u.full_name,
                company=u.company,
                role=u.role,
                plan=u.plan,
                is_active=u.is_active,
                is_verified=u.is_verified,
                max_connections=u.max_connections,
                rate_limit_per_min=u.rate_limit_per_min,
                connection_count=int(conn_count),
                api_key_count=int(key_count),
                total_requests=int(req_count),
                created_at=u.created_at,
            )
        )
    return out


@router.patch("/users/{user_id}", response_model=AdminUserItem)
def admin_update_user(
    user_id: str,
    payload: AdminUserUpdateRequest,
    admin: User = Depends(get_admin_user),
    db: Session = Depends(get_db),
):
    u = db.query(User).filter(User.id == user_id).first()
    if not u:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")
    if payload.is_active is not None:
        u.is_active = payload.is_active
    if payload.plan is not None:
        u.plan = payload.plan
    if payload.role is not None:
        u.role = payload.role
    if payload.max_connections is not None:
        u.max_connections = payload.max_connections
    if payload.rate_limit_per_min is not None:
        u.rate_limit_per_min = payload.rate_limit_per_min
    db.commit()
    db.refresh(u)

    conn_count = db.query(func.count(DatabaseConnection.id)).filter(DatabaseConnection.user_id == u.id).scalar() or 0
    key_count = db.query(func.count(ApiKey.id)).filter(ApiKey.user_id == u.id, ApiKey.is_revoked == False).scalar() or 0
    req_count = db.query(func.count(QueryLog.id)).filter(QueryLog.user_id == u.id).scalar() or 0
    return AdminUserItem(
        id=u.id,
        email=u.email,
        full_name=u.full_name,
        company=u.company,
        role=u.role,
        plan=u.plan,
        is_active=u.is_active,
        is_verified=u.is_verified,
        max_connections=u.max_connections,
        rate_limit_per_min=u.rate_limit_per_min,
        connection_count=int(conn_count),
        api_key_count=int(key_count),
        total_requests=int(req_count),
        created_at=u.created_at,
    )


@router.get("/errors")
def admin_recent_errors(
    limit: int = Query(default=50, ge=1, le=200),
    admin: User = Depends(get_admin_user),
    db: Session = Depends(get_db),
):
    rows = (
        db.query(QueryLog)
        .filter(QueryLog.status.in_(["error", "blocked", "degraded"]))
        .order_by(QueryLog.created_at.desc())
        .limit(limit)
        .all()
    )
    return [
        {
            "id": r.id,
            "user_id": r.user_id,
            "connection_id": r.connection_id,
            "operation": r.operation,
            "status": r.status,
            "http_status": r.http_status,
            "error_message": r.error_message,
            "latency_ms": r.latency_ms,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]
