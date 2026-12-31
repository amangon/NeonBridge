import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api.deps import get_user
from app.db.session import get_db
from app.models.connection import DatabaseConnection
from app.models.saved_query import SavedQuery
from app.models.telemetry import QueryLog
from app.models.user import User
from app.services.gateway_service import log_query
from app.services.hub_service import (
    cancel_execution,
    execute_multi_db_sql,
    register_execution,
    rows_to_csv,
    unregister_execution,
)
from app.services.sql_guard import SqlSecurityError

router = APIRouter(prefix="/sql", tags=["Unified SQL Workspace"])


class SqlExecuteRequest(BaseModel):
    sql: str = Field(min_length=1, max_length=30000)
    params: list[Any] | dict[str, Any] | None = None
    connection_ids: list[str] = Field(default_factory=list)
    read_only: bool = True
    max_rows: int = Field(default=200, ge=1, le=1000)
    execution_id: str | None = None


class SavedQueryCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=400)
    sql: str = Field(min_length=1, max_length=30000)
    target_connection_ids: list[str] = Field(default_factory=list)
    read_only: bool = True


class SavedQueryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    description: str
    sql: str
    target_connection_ids: str
    read_only: bool


class ExportRowsRequest(BaseModel):
    rows: list[dict[str, Any]]
    columns: list[str] | None = None
    format: str = Field(default="csv", pattern="^(csv|json)$")
    filename: str = Field(default="query_results", pattern="^[a-zA-Z0-9_-]{1,64}$")


@router.post("/execute")
def execute_sql(payload: SqlExecuteRequest, user: User = Depends(get_user), db: Session = Depends(get_db)):
    q = db.query(DatabaseConnection).filter(
        DatabaseConnection.user_id == user.id,
        DatabaseConnection.is_enabled == True,
    )
    if payload.connection_ids:
        q = q.filter(DatabaseConnection.id.in_(payload.connection_ids))
    conns = q.order_by(DatabaseConnection.name.asc()).all()

    if payload.connection_ids and len(conns) != len(set(payload.connection_ids)):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="One or more selected databases are unauthorized, missing, or disconnected.",
        )
    if not conns:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No enabled databases selected.")

    eid, cancel_ev = register_execution(payload.execution_id)
    try:
        result = execute_multi_db_sql(
            conns,
            sql=payload.sql,
            params=payload.params,
            read_only=payload.read_only,
            max_rows=payload.max_rows,
            execution_id=eid,
            cancel_event=cancel_ev,
        )
    except SqlSecurityError as exc:
        log_query(
            db,
            user_id=user.id,
            api_key_id=None,
            connection_id=conns[0].id if len(conns) == 1 else None,
            operation="sql_editor",
            table_name=None,
            query_preview=payload.sql[:300],
            status="blocked",
            http_status=400,
            rows_affected=0,
            latency_ms=0.0,
            error_message=str(exc),
        )
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    finally:
        unregister_execution(eid)

    log_query(
        db,
        user_id=user.id,
        api_key_id=None,
        connection_id=conns[0].id if len(conns) == 1 else None,
        operation="sql_editor",
        table_name=None,
        query_preview=f"[{len(conns)} DB(s)] {payload.sql[:280]}",
        status="degraded" if result["status"] == "partial_failure" else result["status"],
        http_status=200,
        rows_affected=result["total_rows"],
        latency_ms=result["duration_ms"],
        error_message=f"{result['databases_failed']} DB(s) failed" if result["databases_failed"] else None,
    )
    return result


@router.post("/cancel/{execution_id}")
def cancel_sql(execution_id: str, user: User = Depends(get_user)):
    cancelled = cancel_execution(execution_id)
    return {"execution_id": execution_id, "cancelled": cancelled}


@router.get("/history")
def sql_history(user: User = Depends(get_user), db: Session = Depends(get_db)):
    rows = (
        db.query(QueryLog)
        .filter(QueryLog.user_id == user.id)
        .order_by(QueryLog.created_at.desc())
        .limit(50)
        .all()
    )
    return [
        {
            "id": r.id,
            "operation": r.operation,
            "query_preview": r.query_preview,
            "status": r.status,
            "rows_affected": r.rows_affected,
            "latency_ms": r.latency_ms,
            "error_message": r.error_message,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]


@router.get("/saved", response_model=list[SavedQueryResponse])
def list_saved_queries(user: User = Depends(get_user), db: Session = Depends(get_db)):
    rows = (
        db.query(SavedQuery)
        .filter(SavedQuery.user_id == user.id)
        .order_by(SavedQuery.updated_at.desc())
        .all()
    )
    return [SavedQueryResponse.model_validate(r) for r in rows]


@router.post("/saved", response_model=SavedQueryResponse, status_code=status.HTTP_201_CREATED)
def create_saved_query(
    payload: SavedQueryCreateRequest,
    user: User = Depends(get_user),
    db: Session = Depends(get_db),
):
    sq = SavedQuery(
        user_id=user.id,
        name=payload.name.strip(),
        description=payload.description.strip(),
        sql=payload.sql,
        target_connection_ids=",".join(payload.target_connection_ids),
        read_only=payload.read_only,
    )
    db.add(sq)
    db.commit()
    db.refresh(sq)
    return SavedQueryResponse.model_validate(sq)


@router.delete("/saved/{query_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_saved_query(query_id: str, user: User = Depends(get_user), db: Session = Depends(get_db)):
    sq = db.query(SavedQuery).filter(SavedQuery.id == query_id, SavedQuery.user_id == user.id).first()
    if not sq:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Saved query not found.")
    db.delete(sq)
    db.commit()


@router.post("/export")
def export_results(payload: ExportRowsRequest, user: User = Depends(get_user)):
    if payload.format == "json":
        return Response(
            content=json.dumps(payload.rows, indent=2),
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="{payload.filename}.json"'},
        )
    return Response(
        content=rows_to_csv(payload.rows, payload.columns),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{payload.filename}.csv"'},
    )
