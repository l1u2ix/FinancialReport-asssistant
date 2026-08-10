"""
多级缓存管理器（三级缓存防御策略）。

对应 LLD §6.1-§6.3。
提供 L1（召回候选集）/ L2（LLM 答案）/ L3（会话上下文）三级缓存，
支持优雅降级、project 级主动失效和内存命中计数。

缓存 Key 格式：
  - L1: recall:{project_id}:{md5(query)[:16]}
  - L2: answer:{md5(query)[:12]}:{md5(sorted_doc_ids)[:12]}
  - L3: session:{session_id}
"""

from __future__ import annotations

import json
import logging
from enum import Enum
from typing import Optional, Any
import hashlib

logger = logging.getLogger(__name__)


class CacheLayer(str, Enum):
    """缓存层级定义。

    淘汰优先级：L1 > L3 > L2
    - L1 召回候选集 TTL=1h（最先淘汰）
    - L2 LLM 答案    TTL=24h（最后淘汰）
    - L3 会话上下文  TTL=2h
    """

    L1_RECALL = "recall"
    L2_ANSWER = "answer"
    L3_SESSION = "session"


class CacheManager:
    """多级缓存管理器。

    Args:
        redis_client: Redis 异步客户端（需支持 aio-redis 或 redis-py 异步接口）。
        config: 字典形式的缓存配置，需包含：
            - recall.ttl_seconds
            - answer.ttl_seconds
            - session.ttl_seconds
    """

    def __init__(self, redis_client: Any, config: dict) -> None:
        self._redis = redis_client
        self._cfg = config

        # 解析各层 TTL
        self._recall_ttl: int = config.get("recall", {}).get("ttl_seconds", 3600)
        self._answer_ttl: int = config.get("answer", {}).get("ttl_seconds", 86400)
        self._session_ttl: int = config.get("session", {}).get("ttl_seconds", 7200)

        # 内存命中统计
        self._local_stats: dict[str, int] = {"hits": 0, "misses": 0, "evictions": 0}

    # ────────────────────────────────────────────────────────
    # L1 召回缓存
    # ────────────────────────────────────────────────────────

    async def get_recall(self, query: str, project_id: str) -> Optional[list]:
        """读取 L1 召回候选集缓存。

        Key: recall:{project_id}:{md5(query)[:16]}
        """
        key = self._recall_key(query, project_id)
        return await self._get(CacheLayer.L1_RECALL, key)

    async def set_recall(self, query: str, project_id: str, candidates: list) -> None:
        """写入 L1 召回候选集，同时维护 project→keys 映射 Set。

        写入流程：
        1. 缓存序列化后的候选集到 Redis（带 TTL）
        2. 将 key 加入 project 映射 Set（用于批量失效）
        3. 为映射 Set 设置过期时间（比缓存多 300s 缓冲）
        """
        key = self._recall_key(query, project_id)
        await self._set(CacheLayer.L1_RECALL, key, candidates, self._recall_ttl)

        # 维护 project→recall_keys 映射集合
        try:
            set_key = f"cache:project:{project_id}:recall_keys"
            await self._redis.sadd(set_key, key)
            await self._redis.expire(set_key, self._recall_ttl + 300)
        except Exception:
            pass  # 映射维护失败不影响主流程

    # ────────────────────────────────────────────────────────
    # L2 答案缓存
    # ────────────────────────────────────────────────────────

    async def get_answer(self, query: str, doc_ids: list[str]) -> Optional[str]:
        """读取 L2 LLM 答案缓存。

        Key: answer:{md5(query)[:12]}:{md5(sorted_doc_ids)[:12]}
        """
        key = self._answer_key(query, doc_ids)
        result = await self._get(CacheLayer.L2_ANSWER, key)
        if result is not None:
            return str(result)
        return None

    async def set_answer(self, query: str, doc_ids: list[str], answer: str) -> None:
        """写入 L2 LLM 答案缓存。"""
        key = self._answer_key(query, doc_ids)
        await self._set(CacheLayer.L2_ANSWER, key, answer, self._answer_ttl)

    # ────────────────────────────────────────────────────────
    # L3 会话缓存
    # ────────────────────────────────────────────────────────

    async def get_session(self, session_id: str) -> Optional[dict]:
        """读取 L3 会话上下文缓存。

        Key: session:{session_id}
        """
        key = f"session:{session_id}"
        return await self._get(CacheLayer.L3_SESSION, key)

    async def set_session(self, session_id: str, context: dict) -> None:
        """写入 L3 会话上下文缓存。"""
        key = f"session:{session_id}"
        await self._set(CacheLayer.L3_SESSION, key, context, self._session_ttl)

    # ────────────────────────────────────────────────────────
    # 项目级缓存失效
    # ────────────────────────────────────────────────────────

    async def invalidate_project_recall(self, project_id: str) -> int:
        """清除指定项目所有 L1 召回缓存，O(N) 无需 SCAN。

        通过 Redis Set 维护 project→keys 映射。
        触发点：index_document 任务完成后。

        Returns:
            实际删除的 key 数量。
        """
        set_key = f"cache:project:{project_id}:recall_keys"
        try:
            keys = await self._redis.smembers(set_key)
            deleted = 0
            if keys:
                pipe = self._redis.pipeline()
                for key in keys:
                    pipe.delete(key)
                pipe.delete(set_key)
                results = await pipe.execute()
                # 仅统计实际 recall keys 的删除数，不包含 set_key 自身
                deleted = sum(1 for r in results[:-1] if r) if len(results) > 1 else 0

            logger.info(
                "项目 %s L1 缓存已失效，清除 %d 条召回缓存",
                project_id,
                deleted,
            )
            self._local_stats["evictions"] += deleted
            return deleted
        except Exception:
            logger.warning("项目 %s 缓存失效操作失败（Redis 不可用）", project_id)
            return 0

    # ────────────────────────────────────────────────────────
    # 监控统计
    # ────────────────────────────────────────────────────────

    def stats(self) -> dict:
        """返回内存缓存命中统计（非 Redis 查询）。"""
        total = self._local_stats["hits"] + self._local_stats["misses"]
        hit_rate = self._local_stats["hits"] / max(total, 1)
        return {
            "hits": self._local_stats["hits"],
            "misses": self._local_stats["misses"],
            "hit_rate": round(hit_rate, 3),
            "evictions": self._local_stats["evictions"],
        }

    # ────────────────────────────────────────────────────────
    # 内部：统一读写
    # ────────────────────────────────────────────────────────

    async def _get(self, layer: CacheLayer, key: str) -> Optional[Any]:
        """统一缓存读取 + 命中计数。

        Redis 不可用时优雅降级：返回 None，不抛异常。
        """
        try:
            raw = await self._redis.get(key)
            if raw is not None:
                self._local_stats["hits"] += 1
                # 如果是 bytes，尝试 JSON 反序列化
                return self._deserialize(raw)
            self._local_stats["misses"] += 1
            return None
        except Exception:
            # Redis 不可用 → 降级：跳过缓存，不阻塞主流程
            self._local_stats["misses"] += 1
            return None

    async def _set(self, layer: CacheLayer, key: str, value: Any, ttl_s: int) -> None:
        """统一缓存写入。

        写入失败不影响主流程（优雅降级）。
        """
        try:
            serialized = json.dumps(value, ensure_ascii=False, default=str)
            await self._redis.setex(key, ttl_s, serialized)
        except Exception:
            pass  # 缓存写入失败不阻塞主流程

    # ────────────────────────────────────────────────────────
    # 内部：Key 生成
    # ────────────────────────────────────────────────────────

    @staticmethod
    def _recall_key(query: str, project_id: str) -> str:
        """生成 L1 召回缓存 Key。

        格式: recall:{project_id}:{md5(query)[:16]}
        """
        q_hash = hashlib.md5(query.encode("utf-8")).hexdigest()[:16]
        return f"recall:{project_id}:{q_hash}"

    @staticmethod
    def _answer_key(query: str, doc_ids: list[str]) -> str:
        """生成 L2 答案缓存 Key。

        格式: answer:{md5(query)[:12]}:{md5(sorted_doc_ids)[:12]}
        """
        q_hash = hashlib.md5(query.encode("utf-8")).hexdigest()[:12]
        sorted_ids = "".join(sorted(doc_ids))
        d_hash = hashlib.md5(sorted_ids.encode("utf-8")).hexdigest()[:12]
        return f"answer:{q_hash}:{d_hash}"

    # ────────────────────────────────────────────────────────
    # 内部：序列化
    # ────────────────────────────────────────────────────────

    @staticmethod
    def _deserialize(raw: Any) -> Any:
        """反序列化 Redis 返回值。

        兼容 redis 返回 str 或 bytes 两种场景。
        """
        if isinstance(raw, bytes):
            return json.loads(raw.decode("utf-8"))
        return json.loads(raw)
