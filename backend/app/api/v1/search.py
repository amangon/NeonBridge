from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import get_user
from app.db.session import get_db
from app.models.connection import DatabaseConnection
from app.models.user import User
from app.services.gateway_service import scatter_gather_select
from app.services.hub_service import search_catalog_across_dbs
from app.services.sql_guard import SqlSecurityError

router = APIRouter(prefix="/search", tags=["Multi-Database Search"])


class CatalogSearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=200)
    target: str = Field(default="both", pattern="^(tables|columns|both)$")
    connection_ids: list[str] = Field(default_factory=list)


class RecordSearchRequest(BaseModel):
    table: str = Field(min_length=1, max_length=128)
    column: str = Field(min_length=1, max_length=128)
    query: str = Field(min_length=1, max_length=256)
    connection_ids: list[str] = Field(default_factory=list)
    sort_by: str | None = None
    sort_dir: str = Field(default="asc", pattern="^(asc|desc)$")
    limit: int = Field(default=50, ge=1, le=500)
    offset: int = Field(default=0, ge=0)


def _select_user_dbs(db: Session, user: User, connection_ids: list[str]) -> list[DatabaseConnection]:
    q = db.query(DatabaseConnection).filter(
        DatabaseConnection.user_id == user.id,
        DatabaseConnection.is_enabled == True,
    )
    if connection_ids:
        q = q.filter(DatabaseConnection.id.in_(connection_ids))
    conns = q.order_by(DatabaseConnection.name.asc()).all()
    if connection_ids and len(conns) != len(set(connection_ids)):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="One or more requested databases are unauthorized or unavailable.",
        )
    if not conns:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No enabled databases available.")
    return conns


@router.post("/catalog")
def catalog_search(payload: CatalogSearchRequest, user: User = Depends(get_user), db: Session = Depends(get_db)):
    conns = _select_user_dbs(db, user, payload.connection_ids)
    return search_catalog_across_dbs(conns, query=payload.query, target=payload.target)


@router.post("/records")
def record_search(payload: RecordSearchRequest, user: User = Depends(get_user), db: Session = Depends(get_db)):
    conns = _select_user_dbs(db, user, payload.connection_ids)
    try:
        rows, degraded, latency_ms = scatter_gather_select(
            conns,
            table=payload.table,
            search_column=payload.column,
            search_term=payload.query,
            sort_by=payload.sort_by,
            sort_dir=payload.sort_dir,
            limit=payload.limit,
            offset=payload.offset,
        )
    except SqlSecurityError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    return {
        "status": "degraded" if degraded else "ok",
        "rows": rows,
        "count": len(rows),
        "queried_databases": len(conns),
        "degraded_databases": degraded,
        "duration_ms": round(latency_ms, 2),
        "limit": payload.limit,
        "offset": payload.offset,
    }
