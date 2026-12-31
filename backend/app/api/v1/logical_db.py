import hashlib
import json
from typing import Any

from fastapi import APIRouter, Body, Depends, Header, HTTPException, Query, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, authenticate_api_key, require_scope
from app.core.logging import scrub_secrets
from app.db.session import get_db
from app.models.connection import DatabaseConnection, ShardRecordMap
from app.models.distribution import IdempotencyKey
from app.models.logical_schema import LogicalTable
from app.models.telemetry import QueryLog
from app.schemas.gateway import GatewayEnvelope
from app.services.gateway_service import (
    execute_delete,
    execute_insert,
    execute_update,
    log_query,
    record_shard_mapping,
    scatter_gather_select,
)
from app.services.router_engine import NoAvailableDatabaseError, pool_manager
from app.services.sql_guard import SqlSecurityError, validate_identifier

router = APIRouter(tags=["Logical Database API"])


def _authorized_conns(db: Session, auth: AuthContext) -> list[DatabaseConnection]:
    q = db.query(DatabaseConnection).filter(
        DatabaseConnection.user_id == auth.user.id,
        DatabaseConnection.is_enabled == True,
    )
    if auth.allowed_connection_ids is not None:
        if not auth.allowed_connection_ids:
            return []
        q = q.filter(DatabaseConnection.id.in_(auth.allowed_connection_ids))
    return q.order_by(DatabaseConnection.shard_index.asc().nulls_last(), DatabaseConnection.created_at.asc()).all()


def _resolve_keys(db: Session, user_id: str, table: str, data: dict[str, Any]) -> tuple[str | None, str | None, str]:
    lt = (
        db.query(LogicalTable)
        .filter(LogicalTable.user_id == user_id, LogicalTable.table_name == table)
        .first()
    )
    pk_col = lt.primary_key_column if lt else "id"
    sk_col = lt.shard_key_column if lt else "org_id"
    rec_key = str(data[pk_col]) if pk_col in data and data[pk_col] is not None else None
    part_key = str(data[sk_col]) if sk_col in data and data[sk_col] is not None else rec_key
    return rec_key, part_key, pk_col


@router.get("/database/stats")
def logical_database_stats(
    auth: AuthContext = Depends(authenticate_api_key),
    db: Session = Depends(get_db),
):
    require_scope(auth, "read")
    conns = _authorized_conns(db, auth)
    provider_used = sum(int(c.storage_used_bytes or 0) for c in conns)
    configured_cap = sum(int(c.storage_limit_bytes or 0) for c in conns)
    remaining = max(0, configured_cap - provider_used)
    util_pct = round((provider_used / configured_cap) * 100, 2) if configured_cap else 0.0

    tracked_records = (
        db.query(func.count(ShardRecordMap.id))
        .filter(ShardRecordMap.user_id == auth.user.id)
        .scalar()
        or 0
    )
    req_count = (
        db.query(func.count(QueryLog.id))
        .filter(QueryLog.user_id == auth.user.id)
        .scalar()
        or 0
    )
    return {
        "logical_database_name": f"{auth.user.company or auth.user.full_name or 'Main'} Logical Database",
        "connected_storage_nodes": len(conns),
        "healthy_nodes": sum(1 for c in conns if c.status == "connected"),
        "failed_nodes": sum(1 for c in conns if c.status == "error"),
        "provider_reported_used_bytes": provider_used,
        "configured_capacity_bytes": configured_cap,
        "estimated_remaining_bytes": remaining,
        "storage_utilization_pct": util_pct,
        "tracked_records": int(tracked_records),
        "total_api_requests": int(req_count),
        "routing_strategy": auth.user.routing_strategy,
    }


@router.get("/database/health")
def logical_database_health(
    auth: AuthContext = Depends(authenticate_api_key),
    db: Session = Depends(get_db),
):
    require_scope(auth, "read")
    conns = _authorized_conns(db, auth)
    failed = sum(1 for c in conns if c.status == "error")
    overall = "healthy" if (conns and failed == 0) else ("degraded" if conns else "no_nodes")
    return {
        "status": overall,
        "node_count": len(conns),
        "failed_nodes": failed,
        "nodes": [
            {
                "id": c.id,
                "name": c.name,
                "status": c.status,
                "latency_ms": c.latency_ms,
                "circuit": pool_manager.get_circuit_info(c.id),
            }
            for c in conns
        ],
    }


@router.post("/data/{table}", response_model=GatewayEnvelope)
def restful_insert(
    table: str,
    payload: dict[str, Any] = Body(...),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth: AuthContext = Depends(authenticate_api_key),
    db: Session = Depends(get_db),
):
    require_scope(auth, "write")
    try:
        tname = validate_identifier(table, "table")
    except SqlSecurityError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    req_hash = None
    if idempotency_key:
        ik = idempotency_key.strip()[:128]
        req_hash = hashlib.sha256(json.dumps({"t": tname, "p": payload}, sort_keys=True, default=str).encode()).hexdigest()
        existing = (
            db.query(IdempotencyKey)
            .filter(IdempotencyKey.user_id == auth.user.id, IdempotencyKey.idempotency_key == ik)
            .first()
        )
        if existing:
            if existing.request_hash != req_hash:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Idempotency-Key conflict.")
            cached = json.loads(existing.response_body)
            cached.setdefault("meta", {})["idempotent_replay"] = True
            return GatewayEnvelope(**cached)

    conns = _authorized_conns(db, auth)
    rec_key, part_key, _ = _resolve_keys(db, auth.user.id, tname, payload)
    try:
        target = pool_manager.select_connection_for_write(
            db,
            user_id=auth.user.id,
            strategy=auth.user.routing_strategy,
            default_connection_id=auth.user.default_connection_id,
            authorized_connections=conns,
            table_name=tname,
            partition_key=part_key,
            record_key=rec_key,
        )
        rows, latency_ms = execute_insert(target, tname, payload)
    except NoAvailableDatabaseError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))
    except SqlSecurityError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=scrub_secrets(str(exc))[:200])

    if rec_key or (rows and "id" in rows[0]):
        record_shard_mapping(
            db,
            user_id=auth.user.id,
            connection_id=target.id,
            table_name=tname,
            record_key=rec_key or str(rows[0]["id"]),
            partition_key=part_key,
        )

    log_query(
        db,
        user_id=auth.user.id,
        api_key_id=auth.api_key.id,
        connection_id=target.id,
        operation="rest_insert",
        table_name=tname,
        query_preview=f"POST /v1/data/{tname}",
        status="success",
        http_status=200,
        rows_affected=len(rows),
        latency_ms=latency_ms,
    )
    envelope = GatewayEnvelope(
        status="ok",
        data=rows[0] if rows else payload,
        meta={"logical_table": tname, "shard_routed": target.name, "latency_ms": round(latency_ms, 2)},
    )
    if idempotency_key and req_hash:
        db.add(
            IdempotencyKey(
                user_id=auth.user.id,
                idempotency_key=idempotency_key.strip()[:128],
                operation="rest_insert",
                request_hash=req_hash,
                response_status=200,
                response_body=envelope.model_dump_json(),
            )
        )
        db.commit()
    return envelope


@router.get("/data/{table}", response_model=GatewayEnvelope)
def restful_list(
    table: str,
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    sort_by: str | None = Query(default=None),
    sort_dir: str = Query(default="asc", pattern="^(asc|desc)$"),
    auth: AuthContext = Depends(authenticate_api_key),
    db: Session = Depends(get_db),
):
    require_scope(auth, "read")
    try:
        tname = validate_identifier(table, "table")
    except SqlSecurityError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    conns = _authorized_conns(db, auth)
    if not conns:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="No storage nodes connected.")
    rows, degraded, latency_ms = scatter_gather_select(
        conns, table=tname, sort_by=sort_by, sort_dir=sort_dir, limit=limit, offset=offset
    )
    return GatewayEnvelope(
        status="degraded" if degraded else "ok",
        data=rows,
        meta={"count": len(rows), "limit": limit, "offset": offset, "queried_nodes": len(conns), "latency_ms": round(latency_ms, 2)},
        degraded_databases=degraded,
    )


@router.get("/data/{table}/{record_id}", response_model=GatewayEnvelope)
def restful_get_one(
    table: str,
    record_id: str,
    auth: AuthContext = Depends(authenticate_api_key),
    db: Session = Depends(get_db),
):
    require_scope(auth, "read")
    try:
        tname = validate_identifier(table, "table")
    except SqlSecurityError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    conns = _authorized_conns(db, auth)
    if not conns:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="No storage nodes connected.")
    _, _, pk_col = _resolve_keys(db, auth.user.id, tname, {})
    target = pool_manager.select_connection_for_write(
        db,
        user_id=auth.user.id,
        strategy=auth.user.routing_strategy,
        default_connection_id=auth.user.default_connection_id,
        authorized_connections=conns,
        table_name=tname,
        record_key=record_id,
    )
    rows, degraded, latency_ms = scatter_gather_select(
        [target], table=tname, filters={pk_col: record_id}, limit=1, offset=0
    )
    if not rows:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Record not found.")
    return GatewayEnvelope(
        status="degraded" if degraded else "ok",
        data=rows[0],
        meta={"shard_routed": target.name, "latency_ms": round(latency_ms, 2)},
        degraded_databases=degraded,
    )


@router.put("/data/{table}/{record_id}", response_model=GatewayEnvelope)
def restful_update(
    table: str,
    record_id: str,
    payload: dict[str, Any] = Body(...),
    auth: AuthContext = Depends(authenticate_api_key),
    db: Session = Depends(get_db),
):
    require_scope(auth, "write")
    try:
        tname = validate_identifier(table, "table")
    except SqlSecurityError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    conns = _authorized_conns(db, auth)
    if not conns:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="No storage nodes connected.")
    _, _, pk_col = _resolve_keys(db, auth.user.id, tname, {})
    target = pool_manager.select_connection_for_write(
        db,
        user_id=auth.user.id,
        strategy=auth.user.routing_strategy,
        default_connection_id=auth.user.default_connection_id,
        authorized_connections=conns,
        table_name=tname,
        record_key=record_id,
    )
    affected, latency_ms = execute_update(target, tname, {pk_col: record_id}, payload)
    return GatewayEnvelope(
        status="ok",
        data={"rows_affected": affected},
        meta={"shard_routed": target.name, "latency_ms": round(latency_ms, 2)},
    )


@router.delete("/data/{table}/{record_id}", response_model=GatewayEnvelope)
def restful_delete(
    table: str,
    record_id: str,
    auth: AuthContext = Depends(authenticate_api_key),
    db: Session = Depends(get_db),
):
    require_scope(auth, "delete")
    try:
        tname = validate_identifier(table, "table")
    except SqlSecurityError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    conns = _authorized_conns(db, auth)
    if not conns:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="No storage nodes connected.")
    _, _, pk_col = _resolve_keys(db, auth.user.id, tname, {})
    target = pool_manager.select_connection_for_write(
        db,
        user_id=auth.user.id,
        strategy=auth.user.routing_strategy,
        default_connection_id=auth.user.default_connection_id,
        authorized_connections=conns,
        table_name=tname,
        record_key=record_id,
    )
    affected, latency_ms = execute_delete(target, tname, {pk_col: record_id})
    db.query(ShardRecordMap).filter(
        ShardRecordMap.user_id == auth.user.id,
        ShardRecordMap.table_name == tname,
        ShardRecordMap.record_key == record_id,
    ).delete()
    db.commit()
    return GatewayEnvelope(
        status="ok",
        data={"rows_affected": affected},
        meta={"shard_routed": target.name, "latency_ms": round(latency_ms, 2)},
    )
