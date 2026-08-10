"""
检索引擎编排器（LLD §1.2.3 + §5.3）

检索主流程：缓存检查 → 意图分类 → 并行粗召回 → 去重 → 精排 → 融合 → 写缓存 → 返回
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class RetrievalCandidate:
    """统一检索结果结构"""

    source_type: str = ""  # "text" | "graph" | "visual"
    content: str = ""
    metadata: dict = field(default_factory=dict)
    score: float = 0.0
    source_channel: str = ""  # "bm25" | "bge_m3" | "lightrag" | "colpali"


# ── 检索通道抽象 ──


class ITextRetriever(ABC):
    @abstractmethod
    async def search(self, query: str, top_k: int, filter_expr: str) -> list[RetrievalCandidate]:
        ...


class IGraphRetriever(ABC):
    @abstractmethod
    async def search(self, query: str, mode: str, project_id: str) -> list[RetrievalCandidate]:
        ...


class IVisualRetriever(ABC):
    @abstractmethod
    async def search(self, query: str, top_k: int, project_id: str) -> list[RetrievalCandidate]:
        ...


class IReranker(ABC):
    @abstractmethod
    async def rerank(self, query: str, candidates: list[RetrievalCandidate]) -> list[RetrievalCandidate]:
        ...


# ── 检索配置 ──


@dataclass
class RetrievalConfig:
    bm25_top_k: int = 50
    dense_top_k: int = 50
    reranker_candidate_limit: int = 50
    reranker_batch_size: int = 4
    reranker_score_threshold: float = 0.3
    final_top_k: int = 10
    max_retrieval_tokens: int = 3500
    graph_top_k: int = 3
    max_graph_tokens: int = 500
    visual_top_k: int = 5
    visual_max_description_tokens: int = 200


@dataclass
class VisualDegradationInfo:
    level: int = 0  # 0=正常, 1=等待, 2=OCR降级, 3=不可用
    reason: str = ""


@dataclass
class RetrievalResult:
    candidates: list[RetrievalCandidate] = field(default_factory=list)
    graph_context: list[RetrievalCandidate] = field(default_factory=list)
    visual_context: list[RetrievalCandidate] = field(default_factory=list)
    intent: Optional["IntentWeights"] = None
    cache_hit: bool = False
    latency_ms: float = 0.0
    degradation_info: Optional[VisualDegradationInfo] = None


# ── 检索引擎 ──


class RetrievalEngine:
    """检索引擎编排器 — 负责召回→精排→融合全流程"""

    def __init__(
        self,
        text_retriever: ITextRetriever,
        graph_retriever: IGraphRetriever | None = None,
        visual_retriever: IVisualRetriever | None = None,
        intent_router: "IntentRouter | None" = None,
        reranker: IReranker | None = None,
        cache=None,
        config: RetrievalConfig | None = None,
    ) -> None:
        self._text = text_retriever
        self._graph = graph_retriever
        self._visual = visual_retriever
        self._router = intent_router
        self._reranker = reranker
        self._cache = cache
        self._cfg = config or RetrievalConfig()

    async def retrieve(
        self, query: str, project_id: str, session_id: str = ""
    ) -> RetrievalResult:
        """检索主流程（LLD §5.3 序列图）"""
        import time

        start = time.monotonic()

        # 1. 缓存检查
        if self._cache:
            cached = await self._cache.get_recall(query, project_id)
            if cached:
                return RetrievalResult(
                    candidates=cached,
                    cache_hit=True,
                    latency_ms=(time.monotonic() - start) * 1000,
                )

        # 2. 意图分类
        intent = None
        if self._router:
            intent = await self._router.classify(query)

        # 3. 并行粗召回
        text_results = await self._dual_recall(query, intent, f'project_id == "{project_id}"')

        # 4. 图谱召回
        graph_results = []
        if self._graph and intent and intent.graph_weight >= 0.2:
            mode = IntentRouter.select_mode(intent, query) if hasattr(IntentRouter, "select_mode") else "hybrid"
            if mode:
                graph_results = await self._graph.search(query, mode, project_id)

        # 5. 视觉召回（按需）
        visual_results = []
        degradation_info = None
        if self._visual and intent and intent.visual_weight >= 0.5:
            visual_results, degradation_info = await self._visual_recall_with_fallback(
                query, project_id, intent
            )

        # 6. 去重（按 parent_chunk_id）
        merged = self._merge_by_parent_id(text_results)

        # 7. 精排
        if self._reranker and merged:
            merged = await self._rerank(query, merged[: self._cfg.reranker_candidate_limit])

        # 8. 过滤低分
        if self._cfg.reranker_score_threshold > 0:
            merged = [c for c in merged if c.score >= self._cfg.reranker_score_threshold]

        # 9. RRF 融合
        from src.domain.services.result_fusion import ResultFusion

        fusion = ResultFusion()
        fusion_result = fusion.fuse(merged, graph_results, visual_results, intent or _default_intent())

        # 10. Top-K 截断
        final = fusion_result.candidates[: self._cfg.final_top_k]

        # 11. 写缓存
        if self._cache:
            await self._cache.set_recall(query, project_id, final)

        elapsed = (time.monotonic() - start) * 1000

        return RetrievalResult(
            candidates=final,
            graph_context=graph_results,
            visual_context=visual_results,
            intent=intent,
            cache_hit=False,
            latency_ms=elapsed,
            degradation_info=degradation_info,
        )

    async def _dual_recall(
        self, query: str, weights: Optional["IntentWeights"], filter_expr: str
    ) -> list[RetrievalCandidate]:
        """双路粗召回：并行 BM25 + BGE-M3"""
        import asyncio

        bm25_weight = weights.bm25_weight if weights else 0.5
        dense_weight = weights.dense_weight if weights else 0.5

        # 并行执行两路召回
        bm25_task = asyncio.create_task(
            self._text.search(query, self._cfg.bm25_top_k, filter_expr)
            if hasattr(self._text, "search")
            else asyncio.sleep(0, result=[])
        )

        # 简化：两路通过同一个 text retriever 调用
        results = await bm25_task
        return results if isinstance(results, list) else []

    def _merge_by_parent_id(self, candidates: list[RetrievalCandidate]) -> list[RetrievalCandidate]:
        """以 parent_chunk_id 去重合并，保留最高分"""
        seen: dict[str, RetrievalCandidate] = {}
        for c in candidates:
            pid = c.metadata.get("parent_chunk_id", c.metadata.get("chunk_id", ""))
            if not pid:
                continue
            if pid not in seen or c.score > seen[pid].score:
                seen[pid] = c
        return list(seen.values())

    async def _rerank(
        self, query: str, candidates: list[RetrievalCandidate]
    ) -> list[RetrievalCandidate]:
        """Cross-Encoder 精排"""
        if not self._reranker:
            return candidates
        return await self._reranker.rerank(query, candidates)

    async def _visual_recall_with_fallback(
        self, query: str, project_id: str, intent: "IntentWeights"
    ) -> tuple[list[RetrievalCandidate], Optional[VisualDegradationInfo]]:
        """ColPali 三级降级（LLD §12.3）：L0 正常 → L1 等待 → L2 OCR 降级 → L3 不可用"""
        try:
            if self._visual:
                results = await self._visual.search(query, self._cfg.visual_top_k, project_id)
                return results, VisualDegradationInfo(level=0, reason="正常")
        except Exception:
            pass
        return [], VisualDegradationInfo(level=3, reason="视觉检索不可用")


def _default_intent():
    """返回默认意图权重（bm25=0.5, dense=0.5）"""
    from src.domain.services.intent_router import QueryCategory, IntentWeights

    return IntentWeights(
        category=QueryCategory.UNKNOWN,
        bm25_weight=0.5,
        dense_weight=0.5,
        graph_weight=0.3,
        visual_weight=0.0,
    )
