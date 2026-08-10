"""
LightRAG 知识图谱引擎（LLD §11）

构建管线（Celery 离线）：P3 实体抽取 → Neo4j upsert → Leiden 聚类 → P5 摘要 → 写入
查询管线（在线）：select_mode() → local/global/hybrid → Cypher → Candidate 列表
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional


class GraphQueryMode(str, Enum):
    NAIVE = "naive"
    LOCAL = "local"
    GLOBAL = "global"
    HYBRID = "hybrid"


@dataclass
class GraphBuildResult:
    entity_count: int = 0
    triplet_count: int = 0
    community_count: int = 0
    summary_count: int = 0
    quality_score: float = 0.0
    errors: int = 0


@dataclass
class GraphEntity:
    name: str
    type: str  # Company, FinancialMetric, FiscalYear, ReportSection, Value
    value: str = ""
    context: str = ""


class KnowledgeGraphService:
    """知识图谱领域服务"""

    def __init__(
        self,
        neo4j_client=None,
        deepseek_client=None,
        prompt_manager=None,
    ) -> None:
        self._neo4j = neo4j_client
        self._llm = deepseek_client
        self._prompts = prompt_manager

    # ── 离线管线：图谱构建 ──

    async def build_graph(
        self,
        doc_id: str,
        project_id: str,
        p3_batches: list,
    ) -> GraphBuildResult:
        """图谱构建主流程"""
        all_entities: list[dict] = []
        all_triplets: list[dict] = []
        errors = 0

        # Step 1: 逐批次 P3 实体抽取
        for ctx in p3_batches:
            try:
                if self._prompts:
                    rendered = self._prompts.render_p3(ctx, trace_id=doc_id)
                    if rendered.layer == "layer3_hard_fallback":
                        errors += 1
                        continue
                if self._llm:
                    resp = await self._llm.chat(
                        self._prompts.render_p3(ctx).user if self._prompts else "",
                        temperature=0.0,
                    )
                    entities, triplets = self._parse_p3_response(resp.text)
                    all_entities.extend(entities)
                    all_triplets.extend(triplets)
            except Exception:
                errors += 1

        # Step 2: 实体去重 + upsert
        unique_entities = self._deduplicate_entities(all_entities)
        entity_count = 0
        if self._neo4j and unique_entities:
            entity_count = await self._neo4j.upsert_entities(unique_entities, doc_id, project_id)

        # Step 3: 关系 upsert
        unique_triplets = self._deduplicate_triplets(all_triplets)
        triplet_count = 0
        if self._neo4j and unique_triplets:
            triplet_count = await self._neo4j.upsert_relationships(unique_triplets, doc_id)

        # Step 4-6: 社区聚类 + P5 摘要（简化实现）
        quality = 0.0
        if p3_batches:
            expected_min = len(p3_batches) * 3
            actual = len(all_entities)
            quality = min(1.0, actual / max(expected_min, 1))

        return GraphBuildResult(
            entity_count=entity_count,
            triplet_count=triplet_count,
            quality_score=quality,
            errors=errors,
        )

    # ── 在线管线：图谱查询 ──

    async def query_graph(
        self, query: str, project_id: str, mode: GraphQueryMode = GraphQueryMode.HYBRID
    ) -> list:
        """图谱查询入口"""
        if not self._neo4j:
            return []

        entities = self._extract_query_entities(query)

        if mode == GraphQueryMode.LOCAL:
            return await self._neo4j.query_local(entities, project_id)
        elif mode == GraphQueryMode.GLOBAL:
            return await self._neo4j.query_global([], project_id)
        elif mode == GraphQueryMode.HYBRID:
            return await self._neo4j.query_hybrid(entities, [], project_id)
        else:
            # NAIVE: 直接匹配实体名
            return await self._neo4j.query_local(entities, project_id, top_k=5)

    # ── 增量更新 ──

    async def increment_update(
        self, doc_id: str, project_id: str, entities: list[dict], triplets: list[dict]
    ) -> None:
        """增量更新实体和关系（新文档入库时调用）"""
        if self._neo4j:
            if entities:
                await self._neo4j.upsert_entities(entities, doc_id, project_id)
            if triplets:
                await self._neo4j.upsert_relationships(triplets, doc_id)

    # ── 模式选择 ──

    @staticmethod
    def select_mode(intent, query: str) -> Optional[GraphQueryMode]:
        """根据意图权重选择图谱查询模式"""
        weight = getattr(intent, "graph_weight", 0.0)
        if weight < 0.2:
            return None
        category = getattr(intent, "category", None)
        if category and str(category) == "attribution":
            return GraphQueryMode.HYBRID
        if category and str(category) == "comparison":
            return GraphQueryMode.LOCAL
        return GraphQueryMode.GLOBAL

    # ── 内部方法 ──

    def _parse_p3_response(self, text: str) -> tuple[list[dict], list[dict]]:
        """解析 P3 LLM 响应，提取 entities 和 triplets"""
        import json
        import re

        try:
            match = re.search(r"\{[\s\S]*\}", text)
            if match:
                data = json.loads(match.group(0))
                return data.get("entities", []), data.get("triplets", [])
        except (json.JSONDecodeError, KeyError):
            pass
        return [], []

    def _deduplicate_entities(self, entities: list[dict]) -> list[dict]:
        """实体去重：同 name+type 合并，value 取最后一次"""
        seen: dict[str, dict] = {}
        for e in entities:
            key = f"{e.get('name', '')}:{e.get('type', '')}"
            seen[key] = e
        return list(seen.values())

    def _deduplicate_triplets(self, triplets: list[dict]) -> list[dict]:
        """关系去重：同 (head, rel, tail) 只保留一条"""
        seen: set[str] = set()
        result = []
        for t in triplets:
            key = f"{t.get('head_name','')}:{t.get('rel_type','')}:{t.get('tail_name','')}"
            if key not in seen:
                seen.add(key)
                result.append(t)
        return result

    @staticmethod
    def _extract_query_entities(query: str) -> list[str]:
        """从查询中简单提取可能的实体名（基于常见财务关键词）"""
        import re

        # 简单规则：提取中文名词（2-8 字词）
        words = re.findall(r"[一-鿿]{2,8}", query)
        # 过滤纯数字和常见停用词
        stop_words = {"为什么", "是什么", "怎么样", "多少", "对比", "比较", "分析", "请问", "如何"}
        return [w for w in words if w not in stop_words]
