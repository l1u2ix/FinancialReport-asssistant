"""
BGEReranker — 基于 bge-reranker-v2-m3 的 CrossEncoder 精排。

实现 IReranker 接口，供 RetrievalEngine.retrieve() 第 7 步精排调用。
- 延迟加载 CrossEncoder（GPU，进程内单例）
- score 用 sigmoid 归一化到 [0,1]，匹配 reranker_score_threshold 语义
- 查询与候选文本逐对打分，降序返回
"""

from __future__ import annotations

import asyncio
import logging
import os
from typing import Optional

from src.domain.services.retrieval_engine import IReranker, RetrievalCandidate

logger = logging.getLogger(__name__)

DEFAULT_MODEL = os.getenv("RERANKER_MODEL", "BAAI/bge-reranker-v2-m3")


class BGEReranker(IReranker):
    """bge-reranker-v2-m3 CrossEncoder 精排器。"""

    def __init__(self, model_name: str = DEFAULT_MODEL) -> None:
        self._model_name = model_name
        self._model = None

    async def rerank(
        self, query: str, candidates: list[RetrievalCandidate]
    ) -> list[RetrievalCandidate]:
        """对候选块按相关性重排（sigmoid 分数降序）。

        - 空候选直接返回
        - 模型加载 + 推理在线程池执行（避免阻塞事件循环）
        - score 覆盖为 sigmoid 归一化值 [0,1]
        """
        if not candidates:
            return candidates

        model = await asyncio.to_thread(self._ensure_model)

        # 构建 (query, candidate) 对；空文本用占位符避免模型报错
        pairs = [(query, (c.content or " ").strip() or " ") for c in candidates]

        try:
            scores = await asyncio.to_thread(model.predict, pairs)
        except Exception as e:
            logger.warning("Reranker 推理失败，跳过精排: %s", e)
            return candidates

        # sigmoid 归一化到 [0,1]
        import numpy as np

        probs = 1.0 / (1.0 + np.exp(-np.asarray(scores, dtype=float)))

        for c, p in zip(candidates, probs):
            c.score = float(p)

        # 按精排分数降序
        candidates.sort(key=lambda c: c.score, reverse=True)

        logger.info("Reranker 精排: %d 候选 → top=%s (%.3f)",
                    len(candidates), candidates[0].metadata.get("parent_chunk_id", "")[:20] if candidates else "-",
                    candidates[0].score if candidates else 0)
        return candidates

    def _ensure_model(self):
        """延迟加载 CrossEncoder 模型（GPU 单例）。

        [修复] 显式指定 device=cuda，避免 CrossEncoder 默认 CPU 推理。
        predict 时模型 .to(_target_device) 会自动迁移到 GPU。
        """
        if self._model is None:
            import torch
            from sentence_transformers import CrossEncoder

            # [修复] 强制离线加载，避免无外网时联网检查阻塞
            os.environ.setdefault("HF_HUB_OFFLINE", "1")
            os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

            device = "cuda" if torch.cuda.is_available() else "cpu"
            # [优化] fp16 半精度推理，显著加速长文本打分
            automodel_args = {"torch_dtype": torch.float16} if device == "cuda" else {}
            logger.info("加载 Reranker 模型: %s (device=%s, offline)", self._model_name, device)
            self._model = CrossEncoder(self._model_name, device=device, automodel_args=automodel_args)
            logger.info("Reranker 模型加载完成")
        return self._model
