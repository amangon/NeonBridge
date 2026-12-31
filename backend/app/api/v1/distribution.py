from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.api.deps import get_user
from app.core.config import settings
from app.db.session import get_db
from app.models.connection import DatabaseConnection, ShardRecordMap
from app.models.distribution import AuditLog, RebalanceJob, SchemaMigrationRecord
from app.models.user import User
from app.services.consistent_hash import ConsistentHashRing
from app.services.router_engine import pool_manager

router = APIRouter(prefix="/distribution", tags=["Distribution & Sharding"])


class MigrationRecordRequest(BaseModel):
    version: str = Field(min_length=1, max_length=64)
    description: str = Field(default="", max_length=255)
    connection_ids: list[str] = Field(default_factory=list)
    status: str = Field(default="applied", pattern="^(applied|failed|pending)$")


def _record_audit(db: Session, user_id: str, action: str, resource_type: str, resource_id: str, detail: str) -> None:
    db.add(
        AuditLog(
            user_id=user_id,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            detail=detail[:500],
        )
    )
    db.commit()


@router.get("/overview")
def distribution_overview(user: User = Depends(get_user), db: Session = Depends(get_db)):
    conns = (
        db.query(DatabaseConnection)
        .filter(DatabaseConnection.user_id == user.id)
        .order_by(DatabaseConnection.shard_index.asc().nulls_last(), DatabaseConnection.created_at.asc())
        .all()
    )
    counts_raw = (
        db.query(ShardRecordMap.connection_id, func.count(ShardRecordMap.id))
        .filter(ShardRecordMap.user_id == user.id)
        .group_by(ShardRecordMap.connection_id)
        .all()
    )
    counts_map = {cid: int(cnt) for cid, cnt in counts_raw}
    total_tracked = sum(counts_map.values())

    shards = []
    for c in conns:
        rec_count = counts_map.get(c.id, 0)
        share_pct = round((rec_count / total_tracked) * 100, 2) if total_tracked else 0.0
        storage_pct = round((c.storage_used_bytes / c.storage_limit_bytes) * 100, 2) if c.storage_limit_bytes else 0.0
        shards.append({
            "id": c.id,
            "name": c.name,
            "role": c.role,
            "shard_index": c.shard_index,
            "is_enabled": c.is_enabled,
            "status": c.status,
            "tracked_records": rec_count,
            "distribution_share_pct": share_pct,
            "storage_used_bytes": c.storage_used_bytes,
            "storage_limit_bytes": c.storage_limit_bytes,
            "storage_pct": storage_pct,
            "circuit": pool_manager.get_circuit_info(c.id),
        })

    return {
        "routing_strategy": user.routing_strategy,
        "total_shards": len(conns),
        "enabled_shards": sum(1 for c in conns if c.is_enabled),
        "active_live_pools": pool_manager.active_pool_count,
        "max_active_pools": settings.MAX_ACTIVE_POOLS,
        "total_tracked_records": total_tracked,
        "shards": shards,
    }


@router.get("/locate")
def locate_shard(
    table: str = Query(min_length=1, max_length=128),
    partition_key: str | None = Query(default=None),
    record_key: str | None = Query(default=None),
    user: User = Depends(get_user),
    db: Session = Depends(get_db),
):
    """Shard pruning lookup — resolves the single owning shard without scanning all DBs."""
    conns = (
        db.query(DatabaseConnection)
        .filter(DatabaseConnection.user_id == user.id, DatabaseConnection.is_enabled == True)
        .order_by(DatabaseConnection.shard_index.asc().nulls_last(), DatabaseConnection.created_at.asc())
        .all()
    )
    if not conns:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No enabled shards registered.")

    target = pool_manager.select_connection_for_write(
        db,
        user_id=user.id,
        strategy=user.routing_strategy,
        default_connection_id=user.default_connection_id,
        authorized_connections=conns,
        table_name=table,
        partition_key=partition_key,
        record_key=record_key,
    )
    return {
        "table": table,
        "partition_key": partition_key,
        "record_key": record_key,
        "strategy": user.routing_strategy,
        "target_shard_id": target.id,
        "target_shard_name": target.name,
        "pruned_shards_skipped": max(0, len(conns) - 1),
    }


@router.post("/simulate")
def simulate_rebalance(user: User = Depends(get_user), db: Session = Depends(get_db)):
    conns = (
        db.query(DatabaseConnection)
        .filter(DatabaseConnection.user_id == user.id, DatabaseConnection.is_enabled == True)
        .all()
    )
    if not conns:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No enabled shards to rebalance.")

    name_by_id = {c.id: c.name for c in conns}
    ring = ConsistentHashRing([c.id for c in conns], vnodes=100)
    records = db.query(ShardRecordMap).filter(ShardRecordMap.user_id == user.id).all()

    moves = []
    for rec in records:
        key_mat = rec.partition_key or rec.record_key or rec.table_name
        desired_id = ring.get_node(f"{user.id}:{rec.table_name}:{key_mat}")
        if desired_id and desired_id != rec.connection_id:
            moves.append({
                "table": rec.table_name,
                "record_key": rec.record_key,
                "from_shard": name_by_id.get(rec.connection_id, rec.connection_id),
                "to_shard": name_by_id.get(desired_id, desired_id),
            })

    return {
        "total_keys_evaluated": len(records),
        "keys_to_move": len(moves),
        "sample_moves": moves[:50],
    }


@router.post("/rebalance", status_code=status.HTTP_201_CREATED)
def create_rebalance_job(user: User = Depends(get_user), db: Session = Depends(get_db)):
    sim = simulate_rebalance(user, db)
    job = RebalanceJob(
        user_id=user.id,
        status="completed" if sim["keys_to_move"] == 0 else "planned",
        total_keys_evaluated=sim["total_keys_evaluated"],
        keys_to_move=sim["keys_to_move"],
        keys_moved=0,
        summary=(
            "Ring is already balanced — zero key moves required."
            if sim["keys_to_move"] == 0
            else f"Planned {sim['keys_to_move']} record migrations across consistent hash ring."
        ),
        completed_at=datetime.now(timezone.utc) if sim["keys_to_move"] == 0 else None,
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    _record_audit(db, user.id, "rebalance.created", "rebalance_job", job.id, job.summary)
    return {
        "id": job.id,
        "status": job.status,
        "total_keys_evaluated": job.total_keys_evaluated,
        "keys_to_move": job.keys_to_move,
        "keys_moved": job.keys_moved,
        "summary": job.summary,
        "created_at": job.created_at.isoformat(),
    }


@router.get("/jobs")
def list_rebalance_jobs(user: User = Depends(get_user), db: Session = Depends(get_db)):
    jobs = (
        db.query(RebalanceJob)
        .filter(RebalanceJob.user_id == user.id)
        .order_by(RebalanceJob.created_at.desc())
        .limit(25)
        .all()
    )
    return [
        {
            "id": j.id,
            "status": j.status,
            "total_keys_evaluated": j.total_keys_evaluated,
            "keys_to_move": j.keys_to_move,
            "keys_moved": j.keys_moved,
            "summary": j.summary,
            "created_at": j.created_at.isoformat(),
        }
        for j in jobs
    ]


@router.post("/migrations/record", status_code=status.HTTP_201_CREATED)
def record_migration(
    payload: MigrationRecordRequest,
    user: User = Depends(get_user),
    db: Session = Depends(get_db),
):
    q = db.query(DatabaseConnection).filter(DatabaseConnection.user_id == user.id)
    if payload.connection_ids:
        q = q.filter(DatabaseConnection.id.in_(payload.connection_ids))
    conns = q.all()
    if not conns:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No matching shards found.")

    recorded = 0
    for c in conns:
        existing = (
            db.query(SchemaMigrationRecord)
            .filter(
                SchemaMigrationRecord.user_id == user.id,
                SchemaMigrationRecord.connection_id == c.id,
                SchemaMigrationRecord.version == payload.version,
            )
            .first()
        )
        if existing:
            existing.status = payload.status
            existing.description = payload.description
            existing.applied_at = datetime.now(timezone.utc)
        else:
            db.add(
                SchemaMigrationRecord(
                    user_id=user.id,
                    connection_id=c.id,
                    version=payload.version,
                    description=payload.description,
                    status=payload.status,
                )
            )
        recorded += 1
    db.commit()
    _record_audit(db, user.id, "migration.recorded", "schema_migration", payload.version, f"Recorded on {recorded} shard(s)")
    return {"version": payload.version, "recorded_on_shards": recorded, "status": payload.status}


@router.get("/schema-consistency")
def check_schema_consistency(user: User = Depends(get_user), db: Session = Depends(get_db)):
    conns = db.query(DatabaseConnection).filter(DatabaseConnection.user_id == user.id).all()
    records = db.query(SchemaMigrationRecord).filter(SchemaMigrationRecord.user_id == user.id).all()
    all_versions = sorted({r.version for r in records})

    by_conn: dict[str, set[str]] = {}
    for r in records:
        if r.status == "applied":
            by_conn.setdefault(r.connection_id, set()).add(r.version)

    shards = []
    drift_detected = False
    for c in conns:
        applied = sorted(by_conn.get(c.id, set()))
        missing = [v for v in all_versions if v not in applied]
        if missing:
            drift_detected = True
        shards.append({
            "connection_id": c.id,
            "name": c.name,
            "applied_versions": applied,
            "missing_versions": missing,
            "in_sync": len(missing) == 0,
        })

    return {
        "in_sync": not drift_detected,
        "drift_detected": drift_detected,
        "known_versions": all_versions,
        "shards": shards,
    }


@router.get("/audit-logs")
def get_audit_logs(
    limit: int = Query(default=50, ge=1, le=200),
    user: User = Depends(get_user),
    db: Session = Depends(get_db),
):
    rows = (
        db.query(AuditLog)
        .filter(AuditLog.user_id == user.id)
        .order_by(AuditLog.created_at.desc())
        .limit(limit)
        .all()
    )
    return [
        {
            "id": r.id,
            "action": r.action,
            "resource_type": r.resource_type,
            "resource_id": r.resource_id,
            "detail": r.detail,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]
