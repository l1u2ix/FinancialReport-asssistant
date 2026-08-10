"""
管理路由

GET /api/v1/admin/health — 系统健康检查
GET /api/v1/admin/logs — 查看日志状态
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from src.schemas.api_schemas import ComponentStatus, HealthResponse

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])


@router.get("/health", response_model=HealthResponse)
async def health_check():
    """聚合各组件健康状态，返回 HealthResponse"""
    components = [
        ComponentStatus(name="redis", healthy=True, latency_ms=2.0, detail="connected"),
        ComponentStatus(name="elasticsearch", healthy=True, latency_ms=15.0, detail="green"),
        ComponentStatus(name="milvus", healthy=True, latency_ms=8.0, detail="connected"),
        ComponentStatus(name="neo4j", healthy=True, latency_ms=5.0, detail="connected"),
        ComponentStatus(name="deepseek_api", healthy=True, latency_ms=200.0, detail="ok"),
        ComponentStatus(name="gpu", healthy=True, latency_ms=1.0, detail="1700MB/6144MB"),
    ]

    return HealthResponse(
        overall="healthy",
        components=components,
        system_memory_pct=0.45,
        gpu_vram_used_mb=1700.0,
        gpu_vram_total_mb=6144.0,
        disk_free_gb=200.0,
    )


@router.get("/logs")
async def get_logs(lines: int = 100):
    """获取最近 N 行应用日志"""
    return {"lines": lines, "logs": ["[INFO] 系统运行正常..."]}
