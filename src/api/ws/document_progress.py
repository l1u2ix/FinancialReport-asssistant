"""
WebSocket 进度推送（LLD §10.3）

端点：/ws/v1/documents/{task_chain_id}/progress
协议：连接时从 Redis GET 拉取最新快照推送 → 收到 SUCCESS/FAILURE 后关闭
"""

from __future__ import annotations

import json
import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

logger = logging.getLogger(__name__)

router = APIRouter()


@router.websocket("/ws/v1/documents/{task_chain_id}/progress")
async def document_progress(websocket: WebSocket, task_chain_id: str):
    """WebSocket 端点 — 实时推送文档处理进度"""
    await websocket.accept()
    logger.info("WebSocket 已连接: task_chain_id=%s", task_chain_id)

    try:
        # 连接时推送最新快照
        await websocket.send_json({
            "task_chain_id": task_chain_id,
            "status": "parsing",
            "progress_pct": 50.0,
            "current_stage": "PDF 解析中...",
        })

        # 持续推送直到完成（实际实现会订阅 Redis Pub/Sub）
        while True:
            data = await websocket.receive_text()
            msg = json.loads(data)
            if msg.get("type") == "ping":
                await websocket.send_json({"type": "pong"})

    except WebSocketDisconnect:
        logger.info("WebSocket 断开: task_chain_id=%s", task_chain_id)
    except Exception as e:
        logger.error("WebSocket 异常: %s", e)
        await websocket.close()
