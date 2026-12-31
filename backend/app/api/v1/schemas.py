import json
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import get_user
from app.core.logging import scrub_secrets
from app.db.session import get_db
from app.models.connection import DatabaseConnection
from app.models.distribution import AuditLog, SchemaMigrationRecord
from app.models.logical_schema import LogicalTable
from app.models.user import User
from app.services.router_engine import pool_manager
from app.services.sql_guard import quote_identifier, validate_identifier

router = APIRouter(prefix="/schemas", tags=["Logical Schema Management"])

ALLOWED_PG_TYPES = {
    "TEXT",
    "VARCHAR(255)",
    "INTEGER",
    "BIGINT",
    "NUMERIC(12,2)",
    "BOOLEAN",
    "UUID",
    "JSONB",
    "TIMESTAMPTZ",
    "DATE",
}


class ColumnDef(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    type: str = Field(default="TEXT")
    nullable: bool = True


class LogicalTableCreateRequest(BaseModel):
    table_name: str = Field(min_length=1, max_length=128)
    description: str = Field(default="", max_length=400)
    primary_key_column: str = Field(default="id", min_length=1, max_length=128)
    shard_key_column: str = Field(default="org_id", min_length=1, max_length=128)
    columns: list[ColumnDef] = Field(min_length=1)


def _generate_ddl(tbl: LogicalTable) -> str:
    cols = json.loads(tbl.columns_json)
    q_table = quote_identifier(tbl.table_name, "table")
    defs = []
    for c in cols:
        col_name = quote_identifier(c["name"], "column")
        col_type = c["type"].upper()
        if col_type not in ALLOWED_PG_TYPES:
            raise ValueError(f"Unsupported column type '{col_type}'.")
        null_sql = "" if c.get("nullable", True) else " NOT NULL"
        pk_sql = " PRIMARY KEY" if c["name"] == tbl.primary_key_column else ""
        defs.append(f"  {col_name} {col_type}{null_sql}{pk_sql}")
    return f"CREATE TABLE IF NOT EXISTS {q_table} (\n" + ",\n".join(defs) + "\n);"


def _serialize(tbl: LogicalTable) -> dict:
    return {
        "id": tbl.id,
        "table_name": tbl.table_name,
        "description": tbl.description,
        "primary_key_column": tbl.primary_key_column,
        "shard_key_column": tbl.shard_key_column,
        "columns": json.loads(tbl.columns_json),
        "version": tbl.version,
        "ddl": _generate_ddl(tbl),
        "created_at": tbl.created_at.isoformat(),
    }


@router.get("")
def list_logical_tables(user: User = Depends(get_user), db: Session = Depends(get_db)):
    rows = db.query(LogicalTable).filter(LogicalTable.user_id == user.id).order_by(LogicalTable.table_name.asc()).all()
    return [_serialize(r) for r in rows]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_logical_table(
    payload: LogicalTableCreateRequest,
    user: User = Depends(get_user),
    db: Session = Depends(get_db),
):
    try:
        tname = validate_identifier(payload.table_name, "table")
        pk = validate_identifier(payload.primary_key_column, "primary key column")
        sk = validate_identifier(payload.shard_key_column, "shard key column")
        col_dicts = []
        seen = set()
        for c in payload.columns:
            cname = validate_identifier(c.name, "column")
            if cname in seen:
                raise ValueError(f"Duplicate column '{cname}'.")
            seen.add(cname)
            ctype = c.type.strip().upper()
            if ctype not in ALLOWED_PG_TYPES:
                raise ValueError(f"Unsupported type '{ctype}'. Allowed: {', '.join(sorted(ALLOWED_PG_TYPES))}")
            col_dicts.append({"name": cname, "type": ctype, "nullable": c.nullable})
        if pk not in seen:
            raise ValueError(f"Primary key column '{pk}' must be present in columns list.")
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    dup = (
        db.query(LogicalTable)
        .filter(LogicalTable.user_id == user.id, LogicalTable.table_name == tname)
        .first()
    )
    if dup:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Logical table '{tname}' already exists.")

    tbl = LogicalTable(
        user_id=user.id,
        table_name=tname,
        description=payload.description.strip(),
        primary_key_column=pk,
        shard_key_column=sk,
        columns_json=json.dumps(col_dicts),
        version=1,
    )
    db.add(tbl)
    db.add(AuditLog(user_id=user.id, action="schema.created", resource_type="logical_table", resource_id=tname, detail=f"Created logical table {tname} (shard_key={sk})"))
    db.commit()
    db.refresh(tbl)
    return _serialize(tbl)


@router.post("/{table_name}/apply")
def apply_logical_table_to_shards(
    table_name: str,
    user: User = Depends(get_user),
    db: Session = Depends(get_db),
):
    tbl = (
        db.query(LogicalTable)
        .filter(LogicalTable.user_id == user.id, LogicalTable.table_name == table_name)
        .first()
    )
    if not tbl:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Logical table not found.")

    conns = (
        db.query(DatabaseConnection)
        .filter(DatabaseConnection.user_id == user.id, DatabaseConnection.is_enabled == True)
        .all()
    )
    if not conns:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No enabled storage nodes connected.")

    ddl = _generate_ddl(tbl)
    version_tag = f"table_{tbl.table_name}_v{tbl.version}"
    results = []
    for c in conns:
        try:
            def _apply(pool):
                with pool.connection() as conn:
                    with conn.cursor() as cur:
                        cur.execute(ddl)
                    conn.commit()
            pool_manager.execute_with_retry(c, _apply, allow_retry=False)
            st = "applied"
            err = None
        except Exception as exc:
            st = "failed"
            err = scrub_secrets(str(exc))[:200]

        existing = (
            db.query(SchemaMigrationRecord)
            .filter(
                SchemaMigrationRecord.user_id == user.id,
                SchemaMigrationRecord.connection_id == c.id,
                SchemaMigrationRecord.version == version_tag,
            )
            .first()
        )
        if existing:
            existing.status = st
            existing.applied_at = datetime.now(timezone.utc)
        else:
            db.add(
                SchemaMigrationRecord(
                    user_id=user.id,
                    connection_id=c.id,
                    version=version_tag,
                    description=f"DDL sync for {tbl.table_name}",
                    status=st,
                )
            )
        results.append({"connection_id": c.id, "name": c.name, "status": st, "error": err})
    db.commit()
    failed = sum(1 for r in results if r["status"] == "failed")
    return {
        "table_name": tbl.table_name,
        "version": version_tag,
        "applied": len(results) - failed,
        "failed": failed,
        "results": results,
    }


@router.delete("/{table_name}", status_code=status.HTTP_204_NO_CONTENT)
def delete_logical_table(table_name: str, user: User = Depends(get_user), db: Session = Depends(get_db)):
    tbl = (
        db.query(LogicalTable)
        .filter(LogicalTable.user_id == user.id, LogicalTable.table_name == table_name)
        .first()
    )
    if not tbl:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Logical table not found.")
    db.delete(tbl)
    db.commit()
