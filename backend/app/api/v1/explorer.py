import json

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from app.api.deps import get_user
from app.core.logging import scrub_secrets
from app.db.session import get_db
from app.models.connection import DatabaseConnection
from app.models.user import User
from app.services.hub_service import (
    fetch_table_rows,
    inspect_database_info,
    inspect_table_structure,
    rows_to_csv,
)
from app.services.sql_guard import SqlSecurityError

router = APIRouter(prefix="/explorer", tags=["Database Explorer"])


def _get_owned_connection(db: Session, user: User, connection_id: str) -> DatabaseConnection:
    conn = (
        db.query(DatabaseConnection)
        .filter(DatabaseConnection.id == connection_id, DatabaseConnection.user_id == user.id)
        .first()
    )
    if not conn:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Connection not found.")
    if not conn.is_enabled:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Connection is currently disconnected.")
    return conn


@router.get("/{connection_id}/info")
def get_database_info(connection_id: str, user: User = Depends(get_user), db: Session = Depends(get_db)):
    conn = _get_owned_connection(db, user, connection_id)
    try:
        return inspect_database_info(conn)
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=scrub_secrets(str(exc))[:300])


@router.get("/{connection_id}/schemas/{schema}/tables/{table}/structure")
def get_table_structure(
    connection_id: str,
    schema: str,
    table: str,
    user: User = Depends(get_user),
    db: Session = Depends(get_db),
):
    conn = _get_owned_connection(db, user, connection_id)
    try:
        return inspect_table_structure(conn, schema, table)
    except SqlSecurityError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=scrub_secrets(str(exc))[:300])


@router.get("/{connection_id}/schemas/{schema}/tables/{table}/rows")
def get_table_rows(
    connection_id: str,
    schema: str,
    table: str,
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    sort_by: str | None = Query(default=None),
    sort_dir: str = Query(default="asc", pattern="^(asc|desc)$"),
    search_column: str | None = Query(default=None),
    search_term: str | None = Query(default=None),
    columns: str | None = Query(default=None, description="Comma-separated column names"),
    user: User = Depends(get_user),
    db: Session = Depends(get_db),
):
    conn = _get_owned_connection(db, user, connection_id)
    col_list = [c.strip() for c in columns.split(",") if c.strip()] if columns else None
    try:
        return fetch_table_rows(
            conn,
            schema=schema,
            table=table,
            limit=limit,
            offset=offset,
            sort_by=sort_by,
            sort_dir=sort_dir,
            search_column=search_column,
            search_term=search_term,
            columns=col_list,
        )
    except SqlSecurityError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=scrub_secrets(str(exc))[:300])


@router.get("/{connection_id}/schemas/{schema}/tables/{table}/export")
def export_table_rows(
    connection_id: str,
    schema: str,
    table: str,
    fmt: str = Query(default="csv", alias="format", pattern="^(csv|json)$"),
    limit: int = Query(default=500, ge=1, le=1000),
    user: User = Depends(get_user),
    db: Session = Depends(get_db),
):
    conn = _get_owned_connection(db, user, connection_id)
    try:
        data = fetch_table_rows(conn, schema=schema, table=table, limit=limit, offset=0)
    except SqlSecurityError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=scrub_secrets(str(exc))[:300])

    if fmt == "json":
        return Response(
            content=json.dumps(data["rows"], indent=2),
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="{table}.json"'},
        )
    csv_text = rows_to_csv(data["rows"], data["columns"])
    return Response(
        content=csv_text,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{table}.csv"'},
    )
