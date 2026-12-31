import hashlib
import json
import time

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, authenticate_api_key, require_scope
from app.core.logging import scrub_secrets
from app.db.session import get_db
from app.models.connection import DatabaseConnection
from app.models.distribution import IdempotencyKey
from app.schemas.gateway import (
    DataDeleteRequest,
    DataInsertRequest,
    DataUpdateRequest,
    GatewayEnvelope,
    ParameterizedQueryRequest,
)
from app.services.gateway_service import (
    execute_delete,
    execute_insert,
    execute_parameterized_query,
    execute_update,
    log_query,
    record_shard_mapping,
    scatter_gather_select,
)
from app.services.router_engine import CircuitOpenError, NoAvailableDatabaseError, pool_manager
from app.services.sql_guard import SqlSecurityError

router = APIRouter(tags=["Unified Data Gateway"])


def _get_authorized_connections(db: Session, auth: AuthContext) -> list[DatabaseConnection]:
    q = db.query(DatabaseConnection).filter(
        DatabaseConnection.user_id == auth.user.id,
        DatabaseConnection.is_enabled == True,
    )
    if auth.allowed_connection_ids is not None:
        if not auth.allowed_connection_ids:
            return []
        q = q.filter(DatabaseConnection.id.in_(auth.allowed_connection_ids))
    return q.order_by(DatabaseConnection.shard_index.asc().nulls_last(), DatabaseConnection.created_at.asc()).all()


def _filter_requested_connections(
    authorized: list[DatabaseConnection],
    connection_id: str | None = None,
    connection_ids: list[str] | None = None,
) -> list[DatabaseConnection]:
    by_id = {c.id: c for c in authorized}
    if connection_id:
        if connection_id not in by_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Requested database connection is not authorized for this API key.",
            )
        return [by_id[connection_id]]
    if connection_ids:
        selected = []
        for cid in connection_ids:
            if cid not in by_id:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=f"Database connection '{cid}' is not authorized for this API key.",
                )
            selected.append(by_id[cid])
        return selected
    return authorized


@router.get("/health")
def gateway_health():
    return {"status": "ok", "service": "neonbridge-gateway", "version": "1.0.0"}


@router.get("/databases", response_model=GatewayEnvelope)
def list_authorized_databases(
    auth: AuthContext = Depends(authenticate_api_key),
    db: Session = Depends(get_db),
):
    require_scope(auth, "read")
    conns = _get_authorized_connections(db, auth)
    data = [
        {
            "id": c.id,
            "name": c.name,
            "role": c.role,
            "shard_index": c.shard_index,
            "host_display": c.host_display,
            "database_name": c.database_name,
            "status": c.status,
            "latency_ms": c.latency_ms,
            "storage_used_bytes": c.storage_used_bytes,
            "storage_limit_bytes": c.storage_limit_bytes,
            "circuit": pool_manager.get_circuit_info(c.id),
        }
        for c in conns
    ]
    return GatewayEnvelope(
        status="ok",
        data=data,
        meta={"count": len(data), "routing_strategy": auth.user.routing_strategy},
    )


@router.post("/data/insert", response_model=GatewayEnvelope)
def data_insert(
    payload: DataInsertRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth: AuthContext = Depends(authenticate_api_key),
    db: Session = Depends(get_db),
):
    require_scope(auth, "write")
    req_hash = None
    if idempotency_key:
        ik = idempotency_key.strip()[:128]
        req_hash = hashlib.sha256(payload.model_dump_json().encode("utf-8")).hexdigest()
        existing_ik = (
            db.query(IdempotencyKey)
            .filter(IdempotencyKey.user_id == auth.user.id, IdempotencyKey.idempotency_key == ik)
            .first()
        )
        if existing_ik:
            if existing_ik.request_hash != req_hash:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Idempotency-Key was already used with a different request payload.",
                )
            cached = json.loads(existing_ik.response_body)
            cached.setdefault("meta", {})["idempotent_replay"] = True
            return GatewayEnvelope(**cached)

    conns = _get_authorized_connections(db, auth)
    try:
        target = pool_manager.select_connection_for_write(
            db,
            user_id=auth.user.id,
            strategy=auth.user.routing_strategy,
            default_connection_id=auth.user.default_connection_id,
            authorized_connections=conns,
            table_name=payload.table,
            partition_key=payload.partition_key,
            record_key=payload.record_key,
            explicit_connection_id=payload.connection_id,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    except NoAvailableDatabaseError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))

    try:
        rows, latency_ms = execute_insert(target, payload.table, payload.data, returning=payload.returning)
    except (SqlSecurityError, ValueError) as exc:
        log_query(
            db,
            user_id=auth.user.id,
            api_key_id=auth.api_key.id,
            connection_id=target.id,
            operation="insert",
            table_name=payload.table,
            query_preview=f"INSERT INTO {payload.table}",
            status="blocked",
            http_status=400,
            rows_affected=0,
            latency_ms=0.0,
            error_message=str(exc),
        )
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    except (CircuitOpenError, Exception) as exc:
        log_query(
            db,
            user_id=auth.user.id,
            api_key_id=auth.api_key.id,
            connection_id=target.id,
            operation="insert",
            table_name=payload.table,
            query_preview=f"INSERT INTO {payload.table}",
            status="error",
            http_status=502,
            rows_affected=0,
            latency_ms=0.0,
            error_message=str(exc),
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Database write failed on '{target.name}': {scrub_secrets(str(exc))[:200]}",
        )

    rec_key = payload.record_key
    if not rec_key and rows and "id" in rows[0]:
        rec_key = str(rows[0]["id"])
    if rec_key:
        record_shard_mapping(
            db,
            user_id=auth.user.id,
            connection_id=target.id,
            table_name=payload.table,
            record_key=rec_key,
            partition_key=payload.partition_key,
        )

    log_query(
        db,
        user_id=auth.user.id,
        api_key_id=auth.api_key.id,
        connection_id=target.id,
        operation="insert",
        table_name=payload.table,
        query_preview=f"INSERT INTO {payload.table} ({', '.join(payload.data.keys())})",
        status="success",
        http_status=200,
        rows_affected=len(rows),
        latency_ms=latency_ms,
    )
    envelope = GatewayEnvelope(
        status="ok",
        data=rows,
        meta={"routed_to": target.name, "connection_id": target.id, "latency_ms": round(latency_ms, 2)},
    )
    if idempotency_key and req_hash:
        db.add(
            IdempotencyKey(
                user_id=auth.user.id,
                idempotency_key=idempotency_key.strip()[:128],
                operation="insert",
                request_hash=req_hash,
                response_status=200,
                response_body=envelope.model_dump_json(),
            )
        )
        db.commit()
    return envelope


@router.get("/data/read", response_model=GatewayEnvelope)
def data_read(
    table: str = Query(min_length=1, max_length=128),
    filters: str | None = Query(default=None, description="JSON object of column=value equality filters"),
    record_key: str | None = Query(default=None),
    connection_id: str | None = Query(default=None),
    sort_by: str | None = Query(default=None),
    sort_dir: str = Query(default="asc", pattern="^(asc|desc)$"),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    auth: AuthContext = Depends(authenticate_api_key),
    db: Session = Depends(get_db),
):
    require_scope(auth, "read")
    parsed_filters = {}
    if filters:
        try:
            obj = json.loads(filters)
            if not isinstance(obj, dict):
                raise ValueError("filters must be a JSON object")
            parsed_filters = obj
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid filters JSON: {exc}")

    authorized = _get_authorized_connections(db, auth)
    if not authorized:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="No enabled databases connected.")

    targets = _filter_requested_connections(authorized, connection_id=connection_id)
    # If caller provided a record_key without connection_id, check routing registry first
    if record_key and not connection_id:
        routed = pool_manager.select_connection_for_write(
            db,
            user_id=auth.user.id,
            strategy=auth.user.routing_strategy,
            default_connection_id=auth.user.default_connection_id,
            authorized_connections=authorized,
            table_name=table,
            record_key=record_key,
        )
        targets = [routed]

    try:
        rows, degraded, latency_ms = scatter_gather_select(
            targets,
            table=table,
            filters=parsed_filters,
            sort_by=sort_by,
            sort_dir=sort_dir,
            limit=limit,
            offset=offset,
        )
    except SqlSecurityError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    overall_status = "degraded" if degraded else "ok"
    log_query(
        db,
        user_id=auth.user.id,
        api_key_id=auth.api_key.id,
        connection_id=targets[0].id if len(targets) == 1 else None,
        operation="read",
        table_name=table,
        query_preview=f"SELECT * FROM {table} (targets={len(targets)})",
        status="degraded" if degraded else "success",
        http_status=200,
        rows_affected=len(rows),
        latency_ms=latency_ms,
        error_message=f"{len(degraded)} database(s) unavailable" if degraded else None,
    )
    return GatewayEnvelope(
        status=overall_status,
        data=rows,
        meta={"count": len(rows), "limit": limit, "offset": offset, "queried_databases": len(targets), "latency_ms": round(latency_ms, 2)},
        degraded_databases=degraded,
    )


@router.get("/data/search", response_model=GatewayEnvelope)
def data_search(
    table: str = Query(min_length=1, max_length=128),
    column: str = Query(min_length=1, max_length=128),
    q: str = Query(min_length=1, max_length=256),
    connection_ids: str | None = Query(default=None, description="Comma-separated connection IDs"),
    sort_by: str | None = Query(default=None),
    sort_dir: str = Query(default="asc", pattern="^(asc|desc)$"),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    auth: AuthContext = Depends(authenticate_api_key),
    db: Session = Depends(get_db),
):
    require_scope(auth, "read")
    authorized = _get_authorized_connections(db, auth)
    if not authorized:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="No enabled databases connected.")

    req_ids = [x.strip() for x in connection_ids.split(",") if x.strip()] if connection_ids else None
    targets = _filter_requested_connections(authorized, connection_ids=req_ids)

    try:
        rows, degraded, latency_ms = scatter_gather_select(
            targets,
            table=table,
            search_column=column,
            search_term=q,
            sort_by=sort_by,
            sort_dir=sort_dir,
            limit=limit,
            offset=offset,
        )
    except SqlSecurityError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    overall_status = "degraded" if degraded else "ok"
    log_query(
        db,
        user_id=auth.user.id,
        api_key_id=auth.api_key.id,
        connection_id=None,
        operation="search",
        table_name=table,
        query_preview=f"SEARCH {table}.{column} ILIKE '%{q}%' (targets={len(targets)})",
        status="degraded" if degraded else "success",
        http_status=200,
        rows_affected=len(rows),
        latency_ms=latency_ms,
        error_message=f"{len(degraded)} database(s) unavailable" if degraded else None,
    )
    return GatewayEnvelope(
        status=overall_status,
        data=rows,
        meta={"count": len(rows), "limit": limit, "offset": offset, "queried_databases": len(targets), "latency_ms": round(latency_ms, 2)},
        degraded_databases=degraded,
    )


@router.post("/data/update", response_model=GatewayEnvelope)
def data_update(
    payload: DataUpdateRequest,
    auth: AuthContext = Depends(authenticate_api_key),
    db: Session = Depends(get_db),
):
    require_scope(auth, "write")
    authorized = _get_authorized_connections(db, auth)
    try:
        target = pool_manager.select_connection_for_write(
            db,
            user_id=auth.user.id,
            strategy=auth.user.routing_strategy,
            default_connection_id=auth.user.default_connection_id,
            authorized_connections=authorized,
            table_name=payload.table,
            partition_key=payload.partition_key,
            record_key=payload.record_key,
            explicit_connection_id=payload.connection_id,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    except NoAvailableDatabaseError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))

    try:
        affected, latency_ms = execute_update(target, payload.table, payload.filters, payload.data)
    except SqlSecurityError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    except Exception as exc:
        log_query(
            db,
            user_id=auth.user.id,
            api_key_id=auth.api_key.id,
            connection_id=target.id,
            operation="update",
            table_name=payload.table,
            query_preview=f"UPDATE {payload.table}",
            status="error",
            http_status=502,
            rows_affected=0,
            latency_ms=0.0,
            error_message=str(exc),
        )
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=scrub_secrets(str(exc))[:200])

    log_query(
        db,
        user_id=auth.user.id,
        api_key_id=auth.api_key.id,
        connection_id=target.id,
        operation="update",
        table_name=payload.table,
        query_preview=f"UPDATE {payload.table} SET {', '.join(payload.data.keys())}",
        status="success",
        http_status=200,
        rows_affected=affected,
        latency_ms=latency_ms,
    )
    return GatewayEnvelope(
        status="ok",
        data={"rows_affected": affected},
        meta={"routed_to": target.name, "connection_id": target.id, "latency_ms": round(latency_ms, 2)},
    )


@router.post("/data/delete", response_model=GatewayEnvelope)
def data_delete(
    payload: DataDeleteRequest,
    auth: AuthContext = Depends(authenticate_api_key),
    db: Session = Depends(get_db),
):
    require_scope(auth, "delete")
    authorized = _get_authorized_connections(db, auth)
    try:
        target = pool_manager.select_connection_for_write(
            db,
            user_id=auth.user.id,
            strategy=auth.user.routing_strategy,
            default_connection_id=auth.user.default_connection_id,
            authorized_connections=authorized,
            table_name=payload.table,
            partition_key=payload.partition_key,
            record_key=payload.record_key,
            explicit_connection_id=payload.connection_id,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    except NoAvailableDatabaseError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))

    try:
        affected, latency_ms = execute_delete(target, payload.table, payload.filters)
    except SqlSecurityError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=scrub_secrets(str(exc))[:200])

    log_query(
        db,
        user_id=auth.user.id,
        api_key_id=auth.api_key.id,
        connection_id=target.id,
        operation="delete",
        table_name=payload.table,
        query_preview=f"DELETE FROM {payload.table}",
        status="success",
        http_status=200,
        rows_affected=affected,
        latency_ms=latency_ms,
    )
    return GatewayEnvelope(
        status="ok",
        data={"rows_affected": affected},
        meta={"routed_to": target.name, "connection_id": target.id, "latency_ms": round(latency_ms, 2)},
    )


@router.post("/query", response_model=GatewayEnvelope)
def run_parameterized_query(
    payload: ParameterizedQueryRequest,
    auth: AuthContext = Depends(authenticate_api_key),
    db: Session = Depends(get_db),
):
    require_scope(auth, "query")
    if not payload.read_only:
        require_scope(auth, "write")

    authorized = _get_authorized_connections(db, auth)
    if not authorized:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="No enabled databases connected.")

    targets = _filter_requested_connections(
        authorized,
        connection_id=payload.connection_id,
        connection_ids=payload.connection_ids,
    )

    start = time.perf_counter()
    try:
        rows, degraded, latency_ms = execute_parameterized_query(
            targets,
            sql=payload.sql,
            params=payload.params,
            read_only=payload.read_only,
            max_rows=payload.max_rows,
        )
    except SqlSecurityError as exc:
        log_query(
            db,
            user_id=auth.user.id,
            api_key_id=auth.api_key.id,
            connection_id=targets[0].id if len(targets) == 1 else None,
            operation="query",
            table_name=None,
            query_preview=payload.sql[:300],
            status="blocked",
            http_status=400,
            rows_affected=0,
            latency_ms=(time.perf_counter() - start) * 1000,
            error_message=str(exc),
        )
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    overall_status = "degraded" if degraded else "ok"
    log_query(
        db,
        user_id=auth.user.id,
        api_key_id=auth.api_key.id,
        connection_id=targets[0].id if len(targets) == 1 else None,
        operation="query",
        table_name=None,
        query_preview=payload.sql[:300],
        status="degraded" if degraded else "success",
        http_status=200,
        rows_affected=len(rows),
        latency_ms=latency_ms,
        error_message=f"{len(degraded)} database(s) unavailable" if degraded else None,
    )
    return GatewayEnvelope(
        status=overall_status,
        data=rows,
        meta={"count": len(rows), "read_only": payload.read_only, "queried_databases": len(targets), "latency_ms": round(latency_ms, 2)},
        degraded_databases=degraded,
    )
