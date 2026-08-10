"""
FastAPI Lifespan 启动编排（LLD §12.1）

启动顺序（HLD §7.1.3）：
  t=0s  Redis → t=3s ES → t=5s Neo4j → t=8s Milvus → t=15s GPU(常驻模型) → t=25s 就绪
"""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """FastAPI 应用生命周期管理"""
    logger.info("=" * 60)
    logger.info("启动顺序：Redis → ES → Neo4j → Milvus → GPU → 就绪")

    health_status = {"overall": "starting", "components": {}}

    # t=0s: Redis
    logger.info("[t=0s] 连接 Redis...")
    redis_ok = await _try_connect("Redis", app, "cache_manager", timeout=3)

    # t=3s: Elasticsearch
    logger.info("[t=3s] 连接 Elasticsearch...")
    es_ok = await _try_connect("ES", app, "es_client", timeout=5)

    # t=5s: Neo4j
    logger.info("[t=5s] 连接 Neo4j...")
    neo4j_ok = await _try_connect("Neo4j", app, "neo4j_client", timeout=5)

    # t=8s: Milvus
    logger.info("[t=8s] 连接 Milvus...")
    milvus_ok = await _try_connect("Milvus", app, "milvus_client", timeout=5)

    # t=15s: GPU 常驻模型
    logger.info("[t=15s] 加载 GPU 常驻模型...")
    gpu_ok = False
    try:
        gpu_mgr = getattr(app.state, "gpu_manager", None)
        if gpu_mgr:
            await gpu_mgr.initialize()
            gpu_ok = True
            logger.info("GPU 常驻模型加载完成")
    except Exception as e:
        logger.warning("GPU 初始化失败（将降级运行）: %s", e)

    # t=16s: 预热 Celery broker 连接
    # 首次 apply_async 建立 broker 连接实测阻塞 60s+，
    # 启动时预热使首次上传派发不再慢。
    logger.info("[t=16s] 预热 Celery broker 连接...")
    try:
        from src.app import celery_app  # 延迟导入避免循环依赖
        conn = celery_app.connection()
        conn.ensure_connection(timeout=5)
        conn.release()
        logger.info("Celery broker 连接预热完成")
    except Exception as e:
        logger.warning("Celery broker 预热失败（上传将走同步处理降级）: %s", e)

    # 汇总健康状态
    all_ok = all([redis_ok, es_ok, neo4j_ok, milvus_ok])
    app.state.health = "healthy" if all_ok else "degraded"
    if not redis_ok:
        app.state.health = "degraded"

    logger.info("FastAPI 就绪 (health=%s)", app.state.health)
    logger.info("=" * 60)

    yield  # ← 应用运行中

    # ── 关闭阶段 ──
    logger.info("正在关闭...")
    neo4j = getattr(app.state, "neo4j_client", None)
    if neo4j:
        try:
            await neo4j.close()
        except Exception:
            pass
    logger.info("已关闭")


async def _try_connect(name: str, app: FastAPI, attr: str, timeout: int = 5) -> bool:
    """尝试连接组件，超时则标记为降级"""
    try:
        client = getattr(app.state, attr, None)
        if client is None:
            logger.warning("%s 未配置，跳过", name)
            return False
        if hasattr(client, "connect"):
            await asyncio.wait_for(client.connect(), timeout=timeout)
        logger.info("%s 连接成功", name)
        return True
    except asyncio.TimeoutError:
        logger.warning("%s 连接超时 (%ds)", name, timeout)
        return False
    except Exception as e:
        logger.warning("%s 连接失败: %s", name, e)
        return False
