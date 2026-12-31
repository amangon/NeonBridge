import csv
import io
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from typing import Any

from app.core.config import settings
from app.core.logging import scrub_secrets
from app.models.connection import DatabaseConnection
from app.services.router_engine import CircuitOpenError, pool_manager
from app.services.sql_guard import quote_identifier, validate_query_sql

# In-memory cancellation registry for active SQL executions
_cancel_lock = threading.Lock()
_active_cancellations: dict[str, threading.Event] = {}


def register_execution(execution_id: str | None = None) -> tuple[str, threading.Event]:
    eid = execution_id or str(uuid.uuid4())
    ev = threading.Event()
    with _cancel_lock:
        _active_cancellations[eid] = ev
    return eid, ev


def cancel_execution(execution_id: str) -> bool:
    with _cancel_lock:
        ev = _active_cancellations.get(execution_id)
        if not ev:
            return False
        ev.set()
        return True


def unregister_execution(execution_id: str) -> None:
    with _cancel_lock:
        _active_cancellations.pop(execution_id, None)


def _clean_value(v: Any) -> Any:
    if isinstance(v, datetime):
        return v.isoformat()
    if isinstance(v, (bytes, bytearray)):
        return v.hex()
    return v


def _clean_row(row: dict[str, Any]) -> dict[str, Any]:
    return {k: _clean_value(v) for k, v in row.items()}


def rows_to_csv(rows: list[dict[str, Any]], columns: list[str] | None = None) -> str:
    if not rows:
        return ""
    if not columns:
        seen: dict[str, None] = {}
        for r in rows:
            for k in r.keys():
                seen[k] = None
        columns = list(seen.keys())
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=columns, extrasaction="ignore")
    writer.writeheader()
    for r in rows:
        writer.writerow({k: ("" if r.get(k) is None else r.get(k)) for k in columns})
    return buf.getvalue()


def inspect_database_info(conn_model: DatabaseConnection) -> dict[str, Any]:
    def _run(pool):
        with pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT version() AS version, current_database() AS db_name, "
                    "pg_database_size(current_database()) AS size_bytes"
                )
                meta = cur.fetchone() or {}
                cur.execute(
                    """
                    SELECT nspname AS schema_name
                    FROM pg_namespace
                    WHERE nspname NOT LIKE 'pg_%' AND nspname <> 'information_schema'
                    ORDER BY nspname
                    """
                )
                schemas = [r["schema_name"] for r in cur.fetchall()]
                cur.execute(
                    """
                    SELECT
                        t.table_schema,
                        t.table_name,
                        t.table_type,
                        COALESCE(s.n_live_tup, 0)::bigint AS row_estimate
                    FROM information_schema.tables t
                    LEFT JOIN pg_stat_user_tables s
                      ON s.schemaname = t.table_schema AND s.relname = t.table_name
                    WHERE t.table_schema NOT LIKE 'pg_%' AND t.table_schema <> 'information_schema'
                    ORDER BY t.table_schema, t.table_name
                    """
                )
                objects = cur.fetchall()
                return meta, schemas, objects

    start = time.perf_counter()
    meta, schemas, objects = pool_manager.execute_with_retry(conn_model, _run, allow_retry=True)
    latency_ms = round((time.perf_counter() - start) * 1000, 2)
    return {
        "connection_id": conn_model.id,
        "connection_name": conn_model.name,
        "database_name": meta.get("db_name") or conn_model.database_name,
        "pg_version": str(meta.get("version", "")).split(" on ")[0][:120],
        "storage_used_bytes": int(meta.get("size_bytes") or 0),
        "schemas": schemas,
        "objects": [
            {
                "schema": o["table_schema"],
                "name": o["table_name"],
                "type": o["table_type"],
                "row_estimate": int(o["row_estimate"] or 0),
            }
            for o in objects
        ],
        "latency_ms": latency_ms,
    }


def inspect_table_structure(conn_model: DatabaseConnection, schema: str, table: str) -> dict[str, Any]:
    quote_identifier(schema, "schema")
    quote_identifier(table, "table")

    def _run(pool):
        with pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT column_name, data_type, is_nullable, column_default, ordinal_position
                    FROM information_schema.columns
                    WHERE table_schema = %s AND table_name = %s
                    ORDER BY ordinal_position
                    """,
                    (schema, table),
                )
                columns = cur.fetchall()

                cur.execute(
                    """
                    SELECT tc.constraint_name, tc.constraint_type, kcu.column_name,
                           ccu.table_schema AS ref_schema, ccu.table_name AS ref_table, ccu.column_name AS ref_column
                    FROM information_schema.table_constraints tc
                    LEFT JOIN information_schema.key_column_usage kcu
                      ON tc.constraint_name = kcu.constraint_name AND tc.table_schema = kcu.table_schema
                    LEFT JOIN information_schema.constraint_column_usage ccu
                      ON tc.constraint_name = ccu.constraint_name AND tc.table_schema = ccu.table_schema
                    WHERE tc.table_schema = %s AND tc.table_name = %s
                    ORDER BY tc.constraint_type, tc.constraint_name
                    """,
                    (schema, table),
                )
                constraints = cur.fetchall()

                cur.execute(
                    """
                    SELECT indexname, indexdef
                    FROM pg_indexes
                    WHERE schemaname = %s AND tablename = %s
                    ORDER BY indexname
                    """,
                    (schema, table),
                )
                indexes = cur.fetchall()

                cur.execute(
                    "SELECT COALESCE(n_live_tup, 0)::bigint AS row_estimate "
                    "FROM pg_stat_user_tables WHERE schemaname = %s AND relname = %s",
                    (schema, table),
                )
                est = cur.fetchone() or {}
                return columns, constraints, indexes, int(est.get("row_estimate") or 0)

    columns, constraints, indexes, row_est = pool_manager.execute_with_retry(conn_model, _run, allow_retry=True)
    primary_keys = sorted({c["column_name"] for c in constraints if c["constraint_type"] == "PRIMARY KEY" and c["column_name"]})
    foreign_keys = [
        {
            "constraint_name": c["constraint_name"],
            "column": c["column_name"],
            "references": f"{c['ref_schema']}.{c['ref_table']}.{c['ref_column']}",
        }
        for c in constraints
        if c["constraint_type"] == "FOREIGN KEY"
    ]
    return {
        "schema": schema,
        "table": table,
        "row_estimate": row_est,
        "columns": [
            {
                "name": col["column_name"],
                "data_type": col["data_type"],
                "is_nullable": col["is_nullable"] == "YES",
                "default": col["column_default"],
                "is_primary_key": col["column_name"] in primary_keys,
            }
            for col in columns
        ],
        "primary_keys": primary_keys,
        "foreign_keys": foreign_keys,
        "indexes": [{"name": idx["indexname"], "definition": idx["indexdef"]} for idx in indexes],
        "constraints": [
            {"name": c["constraint_name"], "type": c["constraint_type"], "column": c["column_name"]}
            for c in constraints
        ],
    }


def fetch_table_rows(
    conn_model: DatabaseConnection,
    *,
    schema: str,
    table: str,
    limit: int = 50,
    offset: int = 0,
    sort_by: str | None = None,
    sort_dir: str = "asc",
    search_column: str | None = None,
    search_term: str | None = None,
    columns: list[str] | None = None,
) -> dict[str, Any]:
    q_schema = quote_identifier(schema, "schema")
    q_table = quote_identifier(table, "table")
    select_cols = "*"
    if columns:
        select_cols = ", ".join(quote_identifier(c, "column") for c in columns)

    where_sql = ""
    params: list[Any] = []
    if search_column and search_term:
        where_sql = f" WHERE CAST({quote_identifier(search_column, 'column')} AS TEXT) ILIKE %s"
        params.append(f"%{search_term}%")

    order_sql = ""
    if sort_by:
        direction = "DESC" if sort_dir.lower() == "desc" else "ASC"
        order_sql = f" ORDER BY {quote_identifier(sort_by, 'column')} {direction}"

    limit = max(1, min(limit, settings.MAX_QUERY_ROWS))
    offset = max(0, offset)
    sql = f"SELECT {select_cols} FROM {q_schema}.{q_table}{where_sql}{order_sql} LIMIT %s OFFSET %s"
    params.extend([limit, offset])

    start = time.perf_counter()

    def _run(pool):
        with pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, params)
                col_names = [d.name for d in cur.description] if cur.description else []
                rows = cur.fetchall()
                return col_names, rows

    col_names, rows = pool_manager.execute_with_retry(conn_model, _run, allow_retry=True)
    latency_ms = round((time.perf_counter() - start) * 1000, 2)
    return {
        "schema": schema,
        "table": table,
        "columns": col_names,
        "rows": [_clean_row(r) for r in rows],
        "count": len(rows),
        "limit": limit,
        "offset": offset,
        "latency_ms": latency_ms,
    }


def merge_multi_db_results(per_db_results: list[dict[str, Any]]) -> dict[str, Any]:
    """Schema-aware result merger.

    - If all successful databases returned identical column sets, merges into unified_rows
      with `_source_db_id` and `_source_db_name` metadata columns.
    - If schemas differ, sets `schema_mismatch=True` and preserves each DB's columns/rows
      intact without silently dropping or corrupting data.
    """
    successful = [r for r in per_db_results if r["status"] == "success"]
    if not successful:
        return {
            "schema_mismatch": False,
            "columns": [],
            "unified_rows": [],
            "total_rows": 0,
        }

    first_cols = tuple(successful[0].get("columns") or [])
    schemas_match = all(tuple(r.get("columns") or []) == first_cols for r in successful[1:])

    if not schemas_match:
        return {
            "schema_mismatch": True,
            "columns": [],
            "unified_rows": [],
            "total_rows": sum(len(r.get("rows") or []) for r in successful),
            "schema_details": [
                {"connection_id": r["connection_id"], "name": r["name"], "columns": r.get("columns") or []}
                for r in successful
            ],
        }

    unified_rows: list[dict[str, Any]] = []
    for r in successful:
        for row in r.get("rows") or []:
            enriched = dict(row)
            enriched["_source_db_id"] = r["connection_id"]
            enriched["_source_db_name"] = r["name"]
            unified_rows.append(enriched)

    return {
        "schema_mismatch": False,
        "columns": list(first_cols),
        "unified_rows": unified_rows,
        "total_rows": len(unified_rows),
    }


def execute_multi_db_sql(
    connections: list[DatabaseConnection],
    *,
    sql: str,
    params: list[Any] | dict[str, Any] | None = None,
    read_only: bool = True,
    max_rows: int = 200,
    execution_id: str | None = None,
    cancel_event: threading.Event | None = None,
) -> dict[str, Any]:
    safe_sql = validate_query_sql(sql, read_only=read_only)
    max_rows = max(1, min(max_rows, settings.MAX_QUERY_ROWS))
    eid = execution_id or str(uuid.uuid4())
    total_start = time.perf_counter()

    def _run_one(conn_model: DatabaseConnection) -> dict[str, Any]:
        if cancel_event and cancel_event.is_set():
            return {
                "connection_id": conn_model.id,
                "name": conn_model.name,
                "status": "cancelled",
                "columns": [],
                "rows": [],
                "rows_returned": 0,
                "duration_ms": 0.0,
                "error": "Query was cancelled before execution.",
            }

        db_start = time.perf_counter()
        try:
            def _exec(pool):
                with pool.connection() as conn:
                    if cancel_event and cancel_event.is_set():
                        raise RuntimeError("Cancelled")
                    with conn.cursor() as cur:
                        if read_only:
                            cur.execute("SET TRANSACTION READ ONLY")
                        cur.execute(safe_sql, params or None)
                        cols = [d.name for d in cur.description] if cur.description else []
                        raw_rows = cur.fetchmany(max_rows) if cur.description else []
                        rowcount = cur.rowcount
                    if read_only:
                        conn.rollback()
                    else:
                        conn.commit()
                    return cols, raw_rows, rowcount

            cols, raw_rows, rowcount = pool_manager.execute_with_retry(
                conn_model, _exec, allow_retry=read_only
            )
            dur = round((time.perf_counter() - db_start) * 1000, 2)
            cleaned = [_clean_row(r) for r in raw_rows]
            return {
                "connection_id": conn_model.id,
                "name": conn_model.name,
                "status": "success",
                "columns": cols,
                "rows": cleaned,
                "rows_returned": len(cleaned) if cols else max(0, int(rowcount or 0)),
                "duration_ms": dur,
                "error": None,
            }
        except (CircuitOpenError, Exception) as exc:
            dur = round((time.perf_counter() - db_start) * 1000, 2)
            return {
                "connection_id": conn_model.id,
                "name": conn_model.name,
                "status": "error",
                "columns": [],
                "rows": [],
                "rows_returned": 0,
                "duration_ms": dur,
                "error": scrub_secrets(str(exc))[:300],
            }

    per_db: list[dict[str, Any]] = []
    max_workers = max(1, min(len(connections), settings.MAX_CONCURRENT_DB_QUERIES))
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {executor.submit(_run_one, c): c for c in connections}
        for fut in as_completed(futures):
            per_db.append(fut.result())

    # Deterministic ordering by DB name
    per_db.sort(key=lambda r: r["name"])
    merged = merge_multi_db_results(per_db)
    failed = [r for r in per_db if r["status"] in ("error", "cancelled")]
    status = "partial_failure" if (failed and len(failed) < len(per_db)) else ("error" if failed else "success")

    return {
        "execution_id": eid,
        "status": status,
        "read_only": read_only,
        "duration_ms": round((time.perf_counter() - total_start) * 1000, 2),
        "databases_queried": len(per_db),
        "databases_succeeded": len(per_db) - len(failed),
        "databases_failed": len(failed),
        **merged,
        "per_database_results": per_db,
        "degraded_databases": [
            {"connection_id": r["connection_id"], "name": r["name"], "error": r["error"] or "failed"}
            for r in failed
        ],
    }


def search_catalog_across_dbs(
    connections: list[DatabaseConnection],
    *,
    query: str,
    target: str = "both",  # tables | columns | both
) -> dict[str, Any]:
    pattern = f"%{query.strip()}%"
    matches: list[dict[str, Any]] = []
    degraded: list[dict[str, str]] = []
    start = time.perf_counter()

    def _run_one(conn_model: DatabaseConnection):
        found: list[dict[str, Any]] = []

        def _exec(pool):
            with pool.connection() as conn:
                with conn.cursor() as cur:
                    if target in ("tables", "both"):
                        cur.execute(
                            """
                            SELECT table_schema, table_name, table_type
                            FROM information_schema.tables
                            WHERE table_schema NOT LIKE 'pg_%%' AND table_schema <> 'information_schema'
                              AND table_name ILIKE %s
                            LIMIT 50
                            """,
                            (pattern,),
                        )
                        for r in cur.fetchall():
                            found.append({
                                "connection_id": conn_model.id,
                                "connection_name": conn_model.name,
                                "match_type": "table",
                                "schema": r["table_schema"],
                                "table": r["table_name"],
                                "column": None,
                                "detail": r["table_type"],
                            })
                    if target in ("columns", "both"):
                        cur.execute(
                            """
                            SELECT table_schema, table_name, column_name, data_type
                            FROM information_schema.columns
                            WHERE table_schema NOT LIKE 'pg_%%' AND table_schema <> 'information_schema'
                              AND column_name ILIKE %s
                            LIMIT 100
                            """,
                            (pattern,),
                        )
                        for r in cur.fetchall():
                            found.append({
                                "connection_id": conn_model.id,
                                "connection_name": conn_model.name,
                                "match_type": "column",
                                "schema": r["table_schema"],
                                "table": r["table_name"],
                                "column": r["column_name"],
                                "detail": r["data_type"],
                            })
            return found

        return pool_manager.execute_with_retry(conn_model, _exec, allow_retry=True)

    max_workers = max(1, min(len(connections), settings.MAX_CONCURRENT_DB_QUERIES))
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {executor.submit(_run_one, c): c for c in connections}
        for fut in as_completed(futures):
            c = futures[fut]
            try:
                matches.extend(fut.result())
            except Exception as exc:
                degraded.append({"connection_id": c.id, "name": c.name, "error": scrub_secrets(str(exc))[:200]})

    return {
        "status": "degraded" if degraded else "ok",
        "query": query,
        "count": len(matches),
        "matches": matches,
        "degraded_databases": degraded,
        "duration_ms": round((time.perf_counter() - start) * 1000, 2),
    }
