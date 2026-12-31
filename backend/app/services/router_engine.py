import hashlib
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Callable, TypeVar

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.logging import logger
from app.core.security import decrypt_secret
from app.models.connection import DatabaseConnection, RoutingRule, ShardRecordMap
from app.services.consistent_hash import ConsistentHashRing

T = TypeVar("T")


@dataclass
class CircuitBreakerState:
    failure_count: int = 0
    open_until: float = 0.0
    last_error: str | None = None

    @property
    def is_open(self) -> bool:
        return time.monotonic() < self.open_until


class CircuitOpenError(RuntimeError):
    """Raised when a connection's circuit breaker is temporarily open."""


class NoAvailableDatabaseError(RuntimeError):
    """Raised when the user has no enabled/authorized database connections."""


class ConnectionPoolManager:
    """Manages per-connection PostgreSQL pools and circuit breakers lazily.

    - Pools are opened lazily on first query so idle Neon Free computes can scale to zero.
    - Never logs decrypted URIs.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        # Bounded LRU cache: holds at most MAX_ACTIVE_POOLS live pools even if 1000+ DBs are saved.
        self._pools: OrderedDict[str, tuple[str, ConnectionPool, float]] = OrderedDict()
        self._breakers: dict[str, CircuitBreakerState] = {}
        self._rr_counters: dict[str, int] = {}

    @property
    def active_pool_count(self) -> int:
        with self._lock:
            return len(self._pools)

    def cleanup_idle_pools(self, max_idle_seconds: float | None = None) -> int:
        threshold = settings.POOL_IDLE_SECONDS if max_idle_seconds is None else max_idle_seconds
        now = time.monotonic()
        to_close: list[ConnectionPool] = []
        with self._lock:
            stale_ids = [cid for cid, (_, _, last_used) in self._pools.items() if now - last_used > threshold]
            for cid in stale_ids:
                _, pool, _ = self._pools.pop(cid)
                to_close.append(pool)
        for pool in to_close:
            try:
                pool.close()
            except Exception:
                pass
        return len(to_close)

    def _get_breaker(self, connection_id: str) -> CircuitBreakerState:
        with self._lock:
            state = self._breakers.get(connection_id)
            if state is None:
                state = CircuitBreakerState()
                self._breakers[connection_id] = state
            return state

    def record_success(self, connection_id: str) -> None:
        state = self._get_breaker(connection_id)
        with self._lock:
            state.failure_count = 0
            state.open_until = 0.0
            state.last_error = None

    def record_failure(self, connection_id: str, error: str) -> None:
        state = self._get_breaker(connection_id)
        with self._lock:
            state.failure_count += 1
            state.last_error = error[:300]
            if state.failure_count >= settings.CIRCUIT_BREAKER_THRESHOLD:
                state.open_until = time.monotonic() + settings.CIRCUIT_BREAKER_RESET_SECONDS
                logger.warning(
                    "Circuit breaker opened for connection_id=%s for %ss",
                    connection_id,
                    settings.CIRCUIT_BREAKER_RESET_SECONDS,
                )

    def ensure_circuit_closed(self, connection_id: str) -> None:
        state = self._get_breaker(connection_id)
        if state.is_open:
            raise CircuitOpenError(
                f"Database connection is temporarily unavailable (circuit open). Last error: {state.last_error or 'unknown'}"
            )

    def get_circuit_info(self, connection_id: str) -> dict:
        state = self._get_breaker(connection_id)
        return {
            "state": "open" if state.is_open else "closed",
            "failure_count": state.failure_count,
            "last_error": state.last_error,
        }

    def get_pool(self, conn_model: DatabaseConnection) -> ConnectionPool:
        self.ensure_circuit_closed(conn_model.id)
        encrypted = conn_model.encrypted_connection_uri
        evicted: list[ConnectionPool] = []
        pool_to_return: ConnectionPool | None = None
        now = time.monotonic()

        with self._lock:
            existing = self._pools.get(conn_model.id)
            if existing and existing[0] == encrypted:
                self._pools[conn_model.id] = (encrypted, existing[1], now)
                self._pools.move_to_end(conn_model.id)
                return existing[1]
            # Close stale pool if connection URI rotated
            if existing:
                evicted.append(existing[1])
                self._pools.pop(conn_model.id, None)

            # Enforce LRU cap so 1000+ saved databases never exhaust file descriptors
            while len(self._pools) >= settings.MAX_ACTIVE_POOLS:
                _, (_, old_pool, _) = self._pools.popitem(last=False)
                evicted.append(old_pool)

            uri = decrypt_secret(encrypted)
            pool_to_return = ConnectionPool(
                conninfo=uri,
                min_size=0,
                max_size=settings.POOL_MAX_SIZE_PER_DB,
                timeout=settings.DEFAULT_QUERY_TIMEOUT_SECONDS,
                max_idle=settings.POOL_IDLE_SECONDS,
                kwargs={
                    "row_factory": dict_row,
                    "connect_timeout": max(3, int(settings.DEFAULT_QUERY_TIMEOUT_SECONDS)),
                    "options": f"-c statement_timeout={int(settings.DEFAULT_QUERY_TIMEOUT_SECONDS * 1000)}",
                },
                open=True,
            )
            self._pools[conn_model.id] = (encrypted, pool_to_return, now)
            self._pools.move_to_end(conn_model.id)

        for old in evicted:
            try:
                old.close()
            except Exception:
                pass
        assert pool_to_return is not None
        return pool_to_return

    def close_pool(self, connection_id: str) -> None:
        with self._lock:
            existing = self._pools.pop(connection_id, None)
            self._breakers.pop(connection_id, None)
        if existing:
            try:
                existing[1].close()
            except Exception:
                pass

    def close_all(self) -> None:
        with self._lock:
            pools = list(self._pools.values())
            self._pools.clear()
            self._breakers.clear()
        for _, pool, _ in pools:
            try:
                pool.close()
            except Exception:
                pass

    def execute_with_retry(
        self,
        conn_model: DatabaseConnection,
        fn: Callable[[ConnectionPool], T],
        *,
        allow_retry: bool = True,
    ) -> T:
        attempts = 1 + (settings.MAX_RETRIES if allow_retry else 0)
        last_exc: Exception | None = None
        for attempt in range(attempts):
            try:
                pool = self.get_pool(conn_model)
                result = fn(pool)
                self.record_success(conn_model.id)
                return result
            except CircuitOpenError:
                raise
            except Exception as exc:
                last_exc = exc
                self.record_failure(conn_model.id, str(exc))
                if attempt < attempts - 1:
                    time.sleep(0.15 * (2 ** attempt))
        assert last_exc is not None
        raise last_exc

    # --- Deterministic Routing Engine ---

    @staticmethod
    def deterministic_shard_index(key: str, num_shards: int) -> int:
        if num_shards <= 0:
            raise ValueError("num_shards must be positive")
        digest = hashlib.sha256(key.encode("utf-8")).digest()
        value = int.from_bytes(digest[:8], "big")
        return value % num_shards

    def select_connection_for_write(
        self,
        db: Session,
        *,
        user_id: str,
        strategy: str,
        default_connection_id: str | None,
        authorized_connections: list[DatabaseConnection],
        table_name: str,
        partition_key: str | None = None,
        record_key: str | None = None,
        explicit_connection_id: str | None = None,
    ) -> DatabaseConnection:
        if not authorized_connections:
            raise NoAvailableDatabaseError("No enabled and authorized databases are connected.")

        by_id = {c.id: c for c in authorized_connections}

        # 1. Explicit target requested by caller (must be authorized)
        if explicit_connection_id:
            if explicit_connection_id not in by_id:
                raise PermissionError("Requested database connection is not authorized or does not exist.")
            return by_id[explicit_connection_id]

        # 2. Check existing ShardRecordMap if updating/re-inserting a known record key
        if record_key:
            mapped = (
                db.query(ShardRecordMap)
                .filter(
                    ShardRecordMap.user_id == user_id,
                    ShardRecordMap.table_name == table_name,
                    ShardRecordMap.record_key == str(record_key),
                )
                .first()
            )
            if mapped and mapped.connection_id in by_id:
                return by_id[mapped.connection_id]

        # 3. Check explicit user RoutingRules (exact partition_value first, then wildcard '*')
        rules = (
            db.query(RoutingRule)
            .filter(RoutingRule.user_id == user_id, RoutingRule.table_name == table_name)
            .order_by(RoutingRule.priority.asc())
            .all()
        )
        for rule in rules:
            if rule.connection_id not in by_id:
                continue
            if partition_key and rule.partition_value == str(partition_key):
                return by_id[rule.connection_id]
        for rule in rules:
            if rule.connection_id in by_id and rule.partition_value == "*":
                return by_id[rule.connection_id]

        # Sort deterministically by (shard_index, created_at, id)
        ordered = sorted(
            authorized_connections,
            key=lambda c: (c.shard_index if c.shard_index is not None else 999999, str(c.created_at), c.id),
        )

        # 4. Storage-aware filtering: avoid routing NEW writes to shards >= 95% full
        #    (if all shards are >= 95% full, fall back to all authorized shards so writes don't vanish).
        non_full = [
            c for c in ordered
            if not c.storage_limit_bytes
            or (c.storage_used_bytes or 0) < int(c.storage_limit_bytes * 0.95)
        ]
        candidate_pool = non_full if non_full else ordered

        # 5. Strategy dispatch
        if strategy == "explicit" and default_connection_id and default_connection_id in by_id:
            chosen = by_id[default_connection_id]
            if chosen in candidate_pool or not non_full:
                return chosen

        if strategy == "round_robin":
            with self._lock:
                idx = self._rr_counters.get(user_id, 0)
                self._rr_counters[user_id] = idx + 1
            return candidate_pool[idx % len(candidate_pool)]

        # Default: consistent hash ring (minimal remapping + skips full shards automatically)
        key_material = partition_key or record_key or table_name
        ring = ConsistentHashRing([c.id for c in candidate_pool], vnodes=100)
        chosen_id = ring.get_node(f"{user_id}:{table_name}:{key_material}")
        if chosen_id and chosen_id in by_id:
            return by_id[chosen_id]
        idx = self.deterministic_shard_index(f"{user_id}:{table_name}:{key_material}", len(candidate_pool))
        return candidate_pool[idx]


pool_manager = ConnectionPoolManager()
