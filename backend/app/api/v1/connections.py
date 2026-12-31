from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_user
from app.core.security import encrypt_secret
from app.db.session import get_db
from app.models.connection import DatabaseConnection, RoutingRule
from app.models.user import User
from app.schemas.connections import (
    ConnectionCreateRequest,
    ConnectionResponse,
    ConnectionTestRequest,
    ConnectionTestResponse,
    ConnectionUpdateRequest,
    RoutingRuleCreateRequest,
    RoutingRuleResponse,
)
from app.services.gateway_service import log_query, refresh_connection_health, test_postgres_uri
from app.services.router_engine import pool_manager
from app.services.ssrf import ConnectionValidationError, validate_and_parse_postgres_uri

router = APIRouter(prefix="/connections", tags=["Neon Database Connections"])


@router.get("", response_model=list[ConnectionResponse])
def list_connections(user: User = Depends(get_user), db: Session = Depends(get_db)):
    rows = (
        db.query(DatabaseConnection)
        .filter(DatabaseConnection.user_id == user.id)
        .order_by(DatabaseConnection.shard_index.asc().nulls_last(), DatabaseConnection.created_at.asc())
        .all()
    )
    return [ConnectionResponse.model_validate(c) for c in rows]


@router.post("/test-uri", response_model=ConnectionTestResponse)
def test_raw_connection(payload: ConnectionTestRequest, user: User = Depends(get_user)):
    try:
        result = test_postgres_uri(payload.connection_uri)
        return ConnectionTestResponse(**result)
    except ConnectionValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@router.post("", response_model=ConnectionResponse, status_code=status.HTTP_201_CREATED)
def create_connection(payload: ConnectionCreateRequest, user: User = Depends(get_user), db: Session = Depends(get_db)):
    current_count = db.query(DatabaseConnection).filter(DatabaseConnection.user_id == user.id).count()
    if current_count >= user.max_connections:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Connection limit reached ({user.max_connections}). Upgrade your plan to add more databases.",
        )

    dup = (
        db.query(DatabaseConnection)
        .filter(DatabaseConnection.user_id == user.id, DatabaseConnection.name == payload.name.strip())
        .first()
    )
    if dup:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="A connection with this name already exists.")

    try:
        info = validate_and_parse_postgres_uri(payload.connection_uri)
    except ConnectionValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    test_result = None
    if payload.test_before_save:
        test_result = test_postgres_uri(info.normalized_uri)
        if not test_result["ok"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Connection test failed: {test_result.get('error')}",
            )

    conn = DatabaseConnection(
        user_id=user.id,
        name=payload.name.strip(),
        role=payload.role,
        shard_index=payload.shard_index if payload.shard_index is not None else current_count,
        encrypted_connection_uri=encrypt_secret(info.normalized_uri),
        host_display=info.host_display,
        port_display=info.port_display,
        database_name=info.database_name,
        ssl_mode=info.ssl_mode,
        storage_limit_bytes=payload.storage_limit_bytes,
        notes=payload.notes.strip(),
        tags=payload.tags.strip(),
        status=test_result["status"] if test_result else "unknown",
        latency_ms=test_result.get("latency_ms") if test_result else None,
        storage_used_bytes=(test_result.get("storage_used_bytes") or 0) if test_result else 0,
        table_count=(test_result.get("table_count") or 0) if test_result else 0,
        row_count_estimate=(test_result.get("row_count_estimate") or 0) if test_result else 0,
        pg_version=test_result.get("pg_version") if test_result else None,
    )
    db.add(conn)
    db.commit()
    db.refresh(conn)
    return ConnectionResponse.model_validate(conn)


@router.get("/{connection_id}", response_model=ConnectionResponse)
def get_connection(connection_id: str, user: User = Depends(get_user), db: Session = Depends(get_db)):
    conn = (
        db.query(DatabaseConnection)
        .filter(DatabaseConnection.id == connection_id, DatabaseConnection.user_id == user.id)
        .first()
    )
    if not conn:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Connection not found.")
    return ConnectionResponse.model_validate(conn)


@router.patch("/{connection_id}", response_model=ConnectionResponse)
def update_connection(
    connection_id: str,
    payload: ConnectionUpdateRequest,
    user: User = Depends(get_user),
    db: Session = Depends(get_db),
):
    conn = (
        db.query(DatabaseConnection)
        .filter(DatabaseConnection.id == connection_id, DatabaseConnection.user_id == user.id)
        .first()
    )
    if not conn:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Connection not found.")

    if payload.name is not None:
        conn.name = payload.name.strip()
    if payload.role is not None:
        conn.role = payload.role
    if payload.shard_index is not None:
        conn.shard_index = payload.shard_index
    if payload.storage_limit_bytes is not None:
        conn.storage_limit_bytes = payload.storage_limit_bytes
    if payload.is_enabled is not None:
        conn.is_enabled = payload.is_enabled
        if not payload.is_enabled:
            conn.status = "disconnected"
            pool_manager.close_pool(conn.id)
    if payload.notes is not None:
        conn.notes = payload.notes.strip()
    if payload.tags is not None:
        conn.tags = payload.tags.strip()
    if payload.connection_uri is not None:
        try:
            info = validate_and_parse_postgres_uri(payload.connection_uri)
        except ConnectionValidationError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
        conn.encrypted_connection_uri = encrypt_secret(info.normalized_uri)
        conn.host_display = info.host_display
        conn.port_display = info.port_display
        conn.database_name = info.database_name
        conn.ssl_mode = info.ssl_mode
        pool_manager.close_pool(conn.id)

    db.commit()
    db.refresh(conn)
    return ConnectionResponse.model_validate(conn)


@router.post("/{connection_id}/test", response_model=ConnectionTestResponse)
def test_saved_connection(connection_id: str, user: User = Depends(get_user), db: Session = Depends(get_db)):
    conn = (
        db.query(DatabaseConnection)
        .filter(DatabaseConnection.id == connection_id, DatabaseConnection.user_id == user.id)
        .first()
    )
    if not conn:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Connection not found.")

    result = refresh_connection_health(db, conn)
    log_query(
        db,
        user_id=user.id,
        api_key_id=None,
        connection_id=conn.id,
        operation="test",
        table_name=None,
        query_preview="SELECT version(), pg_database_size(current_database())",
        status="success" if result["ok"] else "error",
        http_status=200 if result["ok"] else 502,
        rows_affected=0,
        latency_ms=result.get("latency_ms") or 0.0,
        error_message=result.get("error"),
    )
    return ConnectionTestResponse(**result)


@router.post("/{connection_id}/disconnect", response_model=ConnectionResponse)
def disconnect_connection(connection_id: str, user: User = Depends(get_user), db: Session = Depends(get_db)):
    conn = (
        db.query(DatabaseConnection)
        .filter(DatabaseConnection.id == connection_id, DatabaseConnection.user_id == user.id)
        .first()
    )
    if not conn:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Connection not found.")
    conn.is_enabled = False
    conn.status = "disconnected"
    pool_manager.close_pool(conn.id)
    db.commit()
    db.refresh(conn)
    return ConnectionResponse.model_validate(conn)


@router.delete("/{connection_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_connection(connection_id: str, user: User = Depends(get_user), db: Session = Depends(get_db)):
    conn = (
        db.query(DatabaseConnection)
        .filter(DatabaseConnection.id == connection_id, DatabaseConnection.user_id == user.id)
        .first()
    )
    if not conn:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Connection not found.")
    pool_manager.close_pool(conn.id)
    db.delete(conn)
    db.commit()


# --- Explicit Routing Rules ---

@router.get("/routing/rules", response_model=list[RoutingRuleResponse])
def list_routing_rules(user: User = Depends(get_user), db: Session = Depends(get_db)):
    rules = (
        db.query(RoutingRule)
        .filter(RoutingRule.user_id == user.id)
        .order_by(RoutingRule.priority.asc(), RoutingRule.table_name.asc())
        .all()
    )
    return [RoutingRuleResponse.model_validate(r) for r in rules]


@router.post("/routing/rules", response_model=RoutingRuleResponse, status_code=status.HTTP_201_CREATED)
def create_routing_rule(payload: RoutingRuleCreateRequest, user: User = Depends(get_user), db: Session = Depends(get_db)):
    conn = (
        db.query(DatabaseConnection)
        .filter(DatabaseConnection.id == payload.connection_id, DatabaseConnection.user_id == user.id)
        .first()
    )
    if not conn:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Target connection not found.")

    existing = (
        db.query(RoutingRule)
        .filter(
            RoutingRule.user_id == user.id,
            RoutingRule.table_name == payload.table_name,
            RoutingRule.partition_value == payload.partition_value,
        )
        .first()
    )
    if existing:
        existing.connection_id = conn.id
        existing.priority = payload.priority
        db.commit()
        db.refresh(existing)
        return RoutingRuleResponse.model_validate(existing)

    rule = RoutingRule(
        user_id=user.id,
        connection_id=conn.id,
        table_name=payload.table_name,
        partition_value=payload.partition_value,
        priority=payload.priority,
    )
    db.add(rule)
    db.commit()
    db.refresh(rule)
    return RoutingRuleResponse.model_validate(rule)


@router.delete("/routing/rules/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_routing_rule(rule_id: str, user: User = Depends(get_user), db: Session = Depends(get_db)):
    rule = db.query(RoutingRule).filter(RoutingRule.id == rule_id, RoutingRule.user_id == user.id).first()
    if not rule:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Routing rule not found.")
    db.delete(rule)
    db.commit()
