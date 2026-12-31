import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from typing import Any

import psycopg
from psycopg.rows import dict_row
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.logging import scrub_secrets
from app.core.security import decrypt_secret
from app.models.connection import DatabaseConnection, ShardRecordMap
from app.models.telemetry import QueryLog
from app.services.router_engine import CircuitOpenError, pool_manager
from app.services.sql_guard import SqlSecurityError, quote_identifier, validate_query_sql
from app.services.ssrf import validate_and_parse_postgres_uri


def test_postgres_uri(raw_uri: str) -> dict[str, Any]:
    """Tests a PostgreSQL connection string directly without saving it."""
    info = validate_and_parse_postgres_uri(raw_uri)
    start = time.perf_counter()
    try:
        with psycopg.connect(
            info.normalized_uri,
            row_factory=dict_row,
            connect_timeout=max(3, int(settings.DEFAULT_QUERY_TIMEOUT_SECONDS)),
        ) as conn:
            with conn.cursor() as cur:
                # Set timeout inside session instead of startup options so Neon -pooler endpoints work cleanly
                cur.execute(f"SET statement_timeout = {int(settings.DEFAULT_QUERY_TIMEOUT_SECONDS * 1000)}")
                cur.execute("SELECT version() AS ver, pg_database_size(current_database()) AS db_size")
                meta = cur.fetchone() or {}
                cur.execute(
                    "SELECT count(*)::int AS table_count FROM information_schema.tables "
                    "WHERE table_schema = 'public' AND table_type = 'BASE TABLE'"
                )
                tbl = cur.fetchone() or {}
                cur.execute(
                    "SELECT COALESCE(sum(n_live_tup), 0)::bigint AS est_rows FROM pg_stat_user_tables"
                )
                rows_info = cur.fetchone() or {}

        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        pg_ver = str(meta.get("ver", "")).split(" on ")[0][:120]
        return {
            "ok": True,
            "status": "connected",
            "latency_ms": latency_ms,
            "pg_version": pg_ver,
            "storage_used_bytes": int(meta.get("db_size") or 0),
            "table_count": int(tbl.get("table_count") or 0),
            "row_count_estimate": int(rows_info.get("est_rows") or 0),
            "host_display": info.host_display,
            "database_name": info.database_name,
            "error": None,
        }
    except Exception as exc:
        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        return {
            "ok": False,
            "status": "error",
            "latency_ms": latency_ms,
            "host_display": info.host_display,
            "database_name": info.database_name,
            "error": scrub_secrets(str(exc))[:400],
        }


def refresh_connection_health(db: Session, conn_model: DatabaseConnection) -> dict[str, Any]:
    uri = decrypt_secret(conn_model.encrypted_connection_uri)
    result = test_postgres_uri(uri)
    conn_model.last_checked_at = datetime.now(timezone.utc)
    conn_model.latency_ms = result.get("latency_ms")
    if result["ok"]:
        conn_model.status = "connected"
        conn_model.last_error = None
        conn_model.pg_version = result.get("pg_version")
        conn_model.storage_used_bytes = result.get("storage_used_bytes") or 0
        conn_model.table_count = result.get("table_count") or 0
        conn_model.row_count_estimate = result.get("row_count_estimate") or 0
        pool_manager.record_success(conn_model.id)
    else:
        conn_model.status = "error"
        conn_model.last_error = result.get("error")
        pool_manager.record_failure(conn_model.id, result.get("error") or "Connection failed")
    db.commit()
    db.refresh(conn_model)
    return result


def log_query(
    db: Session,
    *,
    user_id: str,
    api_key_id: str | None,
    connection_id: str | None,
    operation: str,
    table_name: str | None,
    query_preview: str,
    status: str,
    http_status: int,
    rows_affected: int,
    latency_ms: float,
    error_message: str | None = None,
) -> None:
    entry = QueryLog(
        user_id=user_id,
        api_key_id=api_key_id,
        connection_id=connection_id,
        operation=operation,
        table_name=table_name,
        query_preview=scrub_secrets(query_preview)[:500],
        status=status,
        http_status=http_status,
        rows_affected=rows_affected,
        latency_ms=round(latency_ms, 2),
        error_message=scrub_secrets(error_message)[:500] if error_message else None,
    )
    db.add(entry)
    db.commit()


def _serialize_row(row: dict[str, Any], connection_id: str, connection_name: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in row.items():
        if isinstance(v, datetime):
            out[k] = v.isoformat()
        elif isinstance(v, (bytes, bytearray)):
            out[k] = v.hex()
        else:
            out[k] = v
    out["_db_id"] = connection_id
    out["_db_name"] = connection_name
    return out


def execute_insert(
    conn_model: DatabaseConnection,
    table: str,
    data: dict[str, Any],
    returning: list[str] | None = None,
) -> tuple[list[dict[str, Any]], float]:
    if not data:
        raise ValueError("Insert data cannot be empty.")
    q_table = quote_identifier(table, "table")
    cols = [quote_identifier(c, "column") for c in data.keys()]
    placeholders = ", ".join(["%s"] * len(cols))
    ret_clause = ""
    if returning:
        ret_clause = " RETURNING " + ", ".join(quote_identifier(c, "column") for c in returning)
    else:
        ret_clause = " RETURNING *"
    sql = f"INSERT INTO {q_table} ({', '.join(cols)}) VALUES ({placeholders}){ret_clause}"
    values = list(data.values())

    start = time.perf_counter()

    def _run(pool):
        with pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, values)
                rows = cur.fetchall() if cur.description else []
            conn.commit()
            return rows

    rows = pool_manager.execute_with_retry(conn_model, _run, allow_retry=False)
    latency_ms = (time.perf_counter() - start) * 1000
    return [_serialize_row(r, conn_model.id, conn_model.name) for r in rows], latency_ms


def execute_update(
    conn_model: DatabaseConnection,
    table: str,
    filters: dict[str, Any],
    data: dict[str, Any],
) -> tuple[int, float]:
    q_table = quote_identifier(table, "table")
    set_parts = [f"{quote_identifier(c, 'column')} = %s" for c in data.keys()]
    where_parts = [f"{quote_identifier(c, 'column')} = %s" for c in filters.keys()]
    sql = f"UPDATE {q_table} SET {', '.join(set_parts)} WHERE {' AND '.join(where_parts)}"
    values = list(data.values()) + list(filters.values())

    start = time.perf_counter()

    def _run(pool):
        with pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, values)
                count = cur.rowcount
            conn.commit()
            return count

    count = pool_manager.execute_with_retry(conn_model, _run, allow_retry=False)
    latency_ms = (time.perf_counter() - start) * 1000
    return int(count or 0), latency_ms


def execute_delete(
    conn_model: DatabaseConnection,
    table: str,
    filters: dict[str, Any],
) -> tuple[int, float]:
    q_table = quote_identifier(table, "table")
    where_parts = [f"{quote_identifier(c, 'column')} = %s" for c in filters.keys()]
    sql = f"DELETE FROM {q_table} WHERE {' AND '.join(where_parts)}"
    values = list(filters.values())

    start = time.perf_counter()

    def _run(pool):
        with pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, values)
                count = cur.rowcount
            conn.commit()
            return count

    count = pool_manager.execute_with_retry(conn_model, _run, allow_retry=False)
    latency_ms = (time.perf_counter() - start) * 1000
    return int(count or 0), latency_ms


def _run_select_on_connection(
    conn_model: DatabaseConnection,
    table: str,
    filters: dict[str, Any],
    search_column: str | None,
    search_term: str | None,
    sort_by: str | None,
    sort_dir: str,
    fetch_limit: int,
) -> tuple[list[dict[str, Any]], float]:
    q_table = quote_identifier(table, "table")
    clauses: list[str] = []
    params: list[Any] = []
    for k, v in filters.items():
        clauses.append(f"{quote_identifier(k, 'column')} = %s")
        params.append(v)
    if search_column and search_term:
        clauses.append(f"CAST({quote_identifier(search_column, 'column')} AS TEXT) ILIKE %s")
        params.append(f"%{search_term}%")

    where_sql = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    order_sql = ""
    if sort_by:
        direction = "DESC" if sort_dir.lower() == "desc" else "ASC"
        order_sql = f" ORDER BY {quote_identifier(sort_by, 'column')} {direction}"

    sql = f"SELECT * FROM {q_table}{where_sql}{order_sql} LIMIT %s"
    params.append(fetch_limit)

    start = time.perf_counter()

    def _run(pool):
        with pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, params)
                return cur.fetchall()

    rows = pool_manager.execute_with_retry(conn_model, _run, allow_retry=True)
    latency_ms = (time.perf_counter() - start) * 1000
    return [_serialize_row(r, conn_model.id, conn_model.name) for r in rows], latency_ms


def scatter_gather_select(
    connections: list[DatabaseConnection],
    *,
    table: str,
    filters: dict[str, Any] | None = None,
    search_column: str | None = None,
    search_term: str | None = None,
    sort_by: str | None = None,
    sort_dir: str = "asc",
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[dict[str, Any]], list[dict[str, str]], float]:
    """Queries selected databases with bounded concurrency, merges, sorts, and paginates centrally."""
    filters = filters or {}
    limit = max(1, min(limit, settings.MAX_QUERY_ROWS))
    offset = max(0, offset)
    per_db_limit = min(limit + offset, settings.MAX_QUERY_ROWS)

    results: list[dict[str, Any]] = []
    degraded: list[dict[str, str]] = []
    start = time.perf_counter()

    max_workers = max(1, min(len(connections), settings.MAX_CONCURRENT_DB_QUERIES))
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {
            executor.submit(
                _run_select_on_connection,
                conn,
                table,
                filters,
                search_column,
                search_term,
                sort_by,
                sort_dir,
                per_db_limit,
            ): conn
            for conn in connections
        }
        for fut in as_completed(futures):
            conn = futures[fut]
            try:
                rows, _ = fut.result()
                results.extend(rows)
            except (CircuitOpenError, Exception) as exc:
                degraded.append({
                    "connection_id": conn.id,
                    "name": conn.name,
                    "error": scrub_secrets(str(exc))[:200],
                })

    if sort_by:
        reverse = sort_dir.lower() == "desc"
        results.sort(key=lambda r: (r.get(sort_by) is None, str(r.get(sort_by, ""))), reverse=reverse)

    total_latency_ms = (time.perf_counter() - start) * 1000
    paged = results[offset : offset + limit]
    return paged, degraded, total_latency_ms


def execute_parameterized_query(
    connections: list[DatabaseConnection],
    *,
    sql: str,
    params: list[Any] | dict[str, Any] | None = None,
    read_only: bool = True,
    max_rows: int = 100,
) -> tuple[list[dict[str, Any]], list[dict[str, str]], float]:
    safe_sql = validate_query_sql(sql, read_only=read_only)
    max_rows = max(1, min(max_rows, settings.MAX_QUERY_ROWS))

    results: list[dict[str, Any]] = []
    degraded: list[dict[str, str]] = []
    start = time.perf_counter()

    def _run_one(conn_model: DatabaseConnection) -> list[dict[str, Any]]:
        def _exec(pool):
            with pool.connection() as conn:
                with conn.cursor() as cur:
                    if read_only:
                        cur.execute("SET TRANSACTION READ ONLY")
                    cur.execute(safe_sql, params or None)
                    rows = cur.fetchmany(max_rows) if cur.description else []
                    rowcount = cur.rowcount
                if read_only:
                    conn.rollback()
                else:
                    conn.commit()
                if rows:
                    return [_serialize_row(r, conn_model.id, conn_model.name) for r in rows]
                return [{"rows_affected": int(rowcount or 0), "_db_id": conn_model.id, "_db_name": conn_model.name}]

        return pool_manager.execute_with_retry(conn_model, _exec, allow_retry=read_only)

    max_workers = max(1, min(len(connections), settings.MAX_CONCURRENT_DB_QUERIES))
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {executor.submit(_run_one, c): c for c in connections}
        for fut in as_completed(futures):
            conn = futures[fut]
            try:
                results.extend(fut.result())
            except Exception as exc:
                degraded.append({
                    "connection_id": conn.id,
                    "name": conn.name,
                    "error": scrub_secrets(str(exc))[:200],
                })

    latency_ms = (time.perf_counter() - start) * 1000
    return results[: settings.MAX_QUERY_ROWS], degraded, latency_ms


def record_shard_mapping(
    db: Session,
    *,
    user_id: str,
    connection_id: str,
    table_name: str,
    record_key: str,
    partition_key: str | None = None,
) -> None:
    existing = (
        db.query(ShardRecordMap)
        .filter(
            ShardRecordMap.user_id == user_id,
            ShardRecordMap.table_name == table_name,
            ShardRecordMap.record_key == str(record_key),
        )
        .first()
    )
    if existing:
        existing.connection_id = connection_id
        existing.partition_key = partition_key
    else:
        db.add(
            ShardRecordMap(
                user_id=user_id,
                connection_id=connection_id,
                table_name=table_name,
                record_key=str(record_key),
                partition_key=partition_key,
            )
        )
    db.commit()
