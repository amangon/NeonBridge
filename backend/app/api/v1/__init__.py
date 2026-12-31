from fastapi import APIRouter

from app.api.v1 import (
    admin,
    analytics,
    api_keys,
    auth,
    connections,
    distribution,
    explorer,
    gateway,
    logical_db,
    schemas,
    search,
    sql_workspace,
)

def build_v1_router(prefix: str = "/v1") -> APIRouter:
    router = APIRouter(prefix=prefix)
    router.include_router(auth.router)
    router.include_router(connections.router)
    router.include_router(distribution.router)
    router.include_router(api_keys.router)
    router.include_router(analytics.router)
    router.include_router(admin.router)
    router.include_router(explorer.router)
    router.include_router(sql_workspace.router)
    router.include_router(search.router)
    router.include_router(schemas.router)
    router.include_router(gateway.router)
    router.include_router(logical_db.router)
    return router


api_router = build_v1_router("/v1")
api_v1_alias_router = build_v1_router("/api/v1")
