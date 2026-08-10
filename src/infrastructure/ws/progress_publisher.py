"""
进度发布器（Celery 侧调用）

publish() 将进度写入 Redis（SET + PUBLISH 双写）
"""

from __future__ import annotations

import json
import logging
from typing import Optional

logger = logging.getLogger(__name__)

# 全局 Redis 客户端引用（由 Celery Worker 初始化时注入）
_redis_client: Optional[object] = None


def init_publisher(redis_client) -> None:
    """初始化进度发布器（Celery Worker 启动时调用）"""
    global _redis_client
    _redis_client = redis_client


async def publish(task_chain_id: str, status: str, progress_pct: float, current_stage: str,
                  error_message: str = "") -> None:
    """发布进度更新（SET + PUBLISH 双写）

    Args:
        task_chain_id: Celery 任务链 ID
        status: 当前状态 (parsing/chunking/indexing/completed/failed)
        progress_pct: 进度百分比 0.0-100.0
        current_stage: 当前阶段描述
        error_message: 错误信息（仅 failed 状态）
    """
    if _redis_client is None:
        return

    payload = json.dumps({
        "task_chain_id": task_chain_id,
        "status": status,
        "progress_pct": progress_pct,
        "current_stage": current_stage,
        "error_message": error_message,
    })

    try:
        # SET: 键值存储（供 WebSocket 连接时读取最新快照）
        key = f"progress:{task_chain_id}"
        await _redis_client.set(key, payload, ex=3600)  # TTL 1h

        # PUBLISH: 实时推送
        channel = f"progress:{task_chain_id}"
        await _redis_client.publish(channel, payload)
    except Exception as e:
        logger.warning("进度发布失败: %s", e)
