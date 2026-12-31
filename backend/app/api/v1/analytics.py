from fastapi import APIRouter, Depends, Query
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.api.deps import get_user
from app.core.config import settings
from app.db.session import get_db
from app.models.api_key import ApiKey
from app.models.connection import DatabaseConnection
from app.models.telemetry import QueryLog
from app.models.user import User

router = APIRouter(prefix="/analytics", tags=["Analytics & Telemetry"])


@router.get("/overview")
def get_overview(user: User = Depends(get_user), db: Session = Depends(get_db)):
    conns = db.query(DatabaseConnection).filter(DatabaseConnection.user_id == user.id).all()
    total_dbs = len(conns)
    active_dbs = sum(1 for c in conns if c.is_enabled and c.status == "connected")
    failed_dbs = sum(1 for c in conns if c.status == "error")
    storage_used = sum(int(c.storage_used_bytes or 0) for c in conns)
    storage_capacity = sum(int(c.storage_limit_bytes or 0) for c in conns)

    total_requests = db.query(func.count(QueryLog.id)).filter(QueryLog.user_id == user.id).scalar() or 0
    error_requests = (
        db.query(func.count(QueryLog.id))
        .filter(QueryLog.user_id == user.id, QueryLog.status.in_(["error", "blocked"]))
        .scalar()
        or 0
    )
    avg_latency = (
        db.query(func.avg(QueryLog.latency_ms)).filter(QueryLog.user_id == user.id).scalar() or 0.0
    )
    active_keys = (
        db.query(func.count(ApiKey.id))
        .filter(ApiKey.user_id == user.id, ApiKey.is_revoked == False)
        .scalar()
        or 0
    )

    error_rate = round((error_requests / total_requests) * 100, 2) if total_requests else 0.0
    health_score = 100
    if total_dbs > 0:
        health_score = round(((total_dbs - failed_dbs) / total_dbs) * 100)

    return {
        "total_connected_databases": total_dbs,
        "active_connections": active_dbs,
        "failed_connections": failed_dbs,
        "max_connections": user.max_connections,
        "total_storage_used_bytes": storage_used,
        "total_storage_capacity_bytes": storage_capacity,
        "storage_utilization_pct": round((storage_used / storage_capacity) * 100, 2) if storage_capacity else 0.0,
        "api_requests": int(total_requests),
        "error_requests": int(error_requests),
        "error_rate_pct": error_rate,
        "avg_query_latency_ms": round(float(avg_latency), 2),
        "connection_health_pct": health_score,
        "active_api_keys": int(active_keys),
        "unified_endpoint": f"{settings.API_BASE_URL.rstrip('/')}/v1",
    }


@router.get("/storage")
def get_storage_breakdown(user: User = Depends(get_user), db: Session = Depends(get_db)):
    conns = (
        db.query(DatabaseConnection)
        .filter(DatabaseConnection.user_id == user.id)
        .order_by(DatabaseConnection.storage_used_bytes.desc())
        .all()
    )
    items = []
    for c in conns:
        pct = round((c.storage_used_bytes / c.storage_limit_bytes) * 100, 2) if c.storage_limit_bytes else 0.0
        alert = "ok"
        if pct >= 95:
            alert = "critical"
        elif pct >= 80:
            alert = "warning"
        items.append({
            "id": c.id,
            "name": c.name,
            "role": c.role,
            "host_display": c.host_display,
            "database_name": c.database_name,
            "storage_used_bytes": c.storage_used_bytes,
            "storage_limit_bytes": c.storage_limit_bytes,
            "utilization_pct": pct,
            "table_count": c.table_count,
            "row_count_estimate": c.row_count_estimate,
            "alert_level": alert,
            "status": c.status,
        })
    total_used = sum(i["storage_used_bytes"] for i in items)
    total_limit = sum(i["storage_limit_bytes"] for i in items)
    return {
        "total_used_bytes": total_used,
        "total_limit_bytes": total_limit,
        "utilization_pct": round((total_used / total_limit) * 100, 2) if total_limit else 0.0,
        "neon_free_account_cap_bytes": 20 * 1024 * 1024 * 1024,
        "databases": items,
    }


@router.get("/usage")
def get_usage_breakdown(user: User = Depends(get_user), db: Session = Depends(get_db)):
    by_op = (
        db.query(QueryLog.operation, func.count(QueryLog.id), func.avg(QueryLog.latency_ms))
        .filter(QueryLog.user_id == user.id)
        .group_by(QueryLog.operation)
        .all()
    )
    by_status = (
        db.query(QueryLog.status, func.count(QueryLog.id))
        .filter(QueryLog.user_id == user.id)
        .group_by(QueryLog.status)
        .all()
    )
    return {
        "by_operation": [
            {"operation": op, "count": int(cnt), "avg_latency_ms": round(float(lat or 0.0), 2)}
            for op, cnt, lat in by_op
        ],
        "by_status": [{"status": st, "count": int(cnt)} for st, cnt in by_status],
    }


@router.get("/logs")
def get_query_logs(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    operation: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    user: User = Depends(get_user),
    db: Session = Depends(get_db),
):
    q = db.query(QueryLog).filter(QueryLog.user_id == user.id)
    if operation:
        q = q.filter(QueryLog.operation == operation)
    if status_filter:
        q = q.filter(QueryLog.status == status_filter)
    total = q.count()
    rows = q.order_by(QueryLog.created_at.desc()).offset(offset).limit(limit).all()
    return {
        "total": total,
        "items": [
            {
                "id": r.id,
                "connection_id": r.connection_id,
                "operation": r.operation,
                "table_name": r.table_name,
                "query_preview": r.query_preview,
                "status": r.status,
                "http_status": r.http_status,
                "rows_affected": r.rows_affected,
                "latency_ms": r.latency_ms,
                "error_message": r.error_message,
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ],
    }
