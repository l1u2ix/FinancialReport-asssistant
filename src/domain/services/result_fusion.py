"""
多路结果融合算法（LLD §5.2）— RRF (Reciprocal Rank Fusion) 归一化

三路结果（Text / Graph / Visual）归一化后送入 LLM。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

# RRF 平滑参数（标准值 60）
RRF_K = 60


@dataclass
class RetrievalCandidate:
    """统一检索结果结构"""

    source_type: str = ""  # "text" | "graph" | "visual"
    content: str = ""
    metadata: dict = field(default_factory=dict)
    score: float = 0.0
    source_channel: str = ""  # "bm25" | "bge_m3" | "lightrag" | "colpali"


@dataclass
class FusionResult:
    """融合结果"""

    candidates: list[RetrievalCandidate]
    rrf_scores: dict[str, float] = field(default_factory=dict)
    channel_weights: Optional["IntentWeights"] = None
    channel_counts: dict = field(default_factory=dict)


class ResultFusion:
    """多路融合器：RRF 归一化 + Token 预算截断"""

    def fuse(
        self,
        text_results: list[RetrievalCandidate],
        graph_results: list[RetrievalCandidate],
        visual_results: list[RetrievalCandidate],
        weights: "IntentWeights",
        max_tokens: int = 3500,
    ) -> FusionResult:
        """
        三路 RRF 融合：
        1. 每路按 score 降序排名（rank 1 = 最高分）
        2. RRF: score = Σ w_channel / (k + rank_channel), k=60
        3. 按 RRF 分数降序排列
        4. Token 预算截断（≤3500）
        """
        # 收集所有 chunk_id
        all_candidates = text_results + graph_results + visual_results
        if not all_candidates:
            return FusionResult(candidates=[], channel_counts={"text": 0, "graph": 0, "visual": 0})

        # 构建每路的 rank 字典
        text_ranks = self._rank_dict(text_results)
        graph_ranks = self._rank_dict(graph_results)
        visual_ranks = self._rank_dict(visual_results)

        # 构建 chunk_id → candidate 映射
        candidate_map: dict[str, RetrievalCandidate] = {}
        for c in all_candidates:
            cid = c.metadata.get("chunk_id", c.metadata.get("parent_chunk_id", ""))
            if cid:
                candidate_map[cid] = c

        # RRF 融合打分
        all_ids = set(candidate_map.keys())
        fused_scores: dict[str, float] = {}
        for cid in all_ids:
            score = 0.0
            if cid in text_ranks:
                score += weights.bm25_weight / (RRF_K + text_ranks[cid])
            if cid in graph_ranks:
                score += weights.graph_weight / (RRF_K + graph_ranks[cid])
            if cid in visual_ranks:
                score += weights.visual_weight / (RRF_K + visual_ranks[cid])
            fused_scores[cid] = score

        # 按 RRF 分数降序排列
        sorted_items = sorted(fused_scores.items(), key=lambda x: x[1], reverse=True)

        # Token 预算截断
        final_candidates = self._truncate_by_token_budget(sorted_items, candidate_map, max_tokens)

        return FusionResult(
            candidates=final_candidates,
            rrf_scores=fused_scores,
            channel_weights=weights,
            channel_counts={
                "text": len(text_results),
                "graph": len(graph_results),
                "visual": len(visual_results),
            },
        )

    def _rank_dict(self, results: list[RetrievalCandidate]) -> dict[str, int]:
        """构建 rank 字典：按 score 降序，rank 1 = 最高分。同分取首次出现排名。"""
        sorted_results = sorted(results, key=lambda r: r.score, reverse=True)
        rank_dict: dict[str, int] = {}
        for i, r in enumerate(sorted_results):
            cid = r.metadata.get("chunk_id", r.metadata.get("parent_chunk_id", ""))
            if cid and cid not in rank_dict:
                rank_dict[cid] = i + 1  # rank 从 1 开始
        return rank_dict

    def _truncate_by_token_budget(
        self,
        ranked: list[tuple[str, float]],
        candidate_map: dict[str, RetrievalCandidate],
        max_tokens: int = 3500,
    ) -> list[RetrievalCandidate]:
        """Token 预算截断：按 RRF 排名累加 Token 直到上限。单块 >1000 token 截断标注。"""
        selected: list[RetrievalCandidate] = []
        token_sum = 0

        for cid, _ in ranked:
            if token_sum >= max_tokens:
                break
            candidate = candidate_map.get(cid)
            if candidate is None:
                continue
            est_tokens = len(candidate.content) // 2  # 中文约 2 chars/token
            if est_tokens > 1000:
                candidate.content = candidate.content[:2000] + "\n[...已截断，剩余内容省略...]"
                est_tokens = 1000
            if token_sum + est_tokens > max_tokens:
                continue
            token_sum += est_tokens
            selected.append(candidate)

        return selected
