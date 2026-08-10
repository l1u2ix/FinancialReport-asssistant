"""
意图路由器（LLD §5.1）— 查询意图分类与动态权重分配。

流程：本地规则预判 → LLM P1 分类 → 返回 IntentWeights 权重
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional


class QueryCategory(str, Enum):
    NUMERIC = "numeric"  # 数值查询
    ATTRIBUTION = "attribution"  # 归因推理
    COMPARISON = "comparison"  # 跨期/跨公司对比
    FACTUAL = "factual"  # 事实/定义查询
    VISUAL = "visual"  # 图表视觉查询
    UNKNOWN = "unknown"  # 兜底分类（HLD §8.5 Layer1）


@dataclass
class IntentWeights:
    """意图→检索权重映射（HLD §2.3.3 意图路由器）"""

    category: QueryCategory
    bm25_weight: float  # BM25 权重
    dense_weight: float  # BGE-M3 稠密检索权重
    graph_weight: float  # LightRAG 图谱查询权重
    visual_weight: float  # ColPali 视觉检索权重
    confidence: float = 0.5  # [0, 1]
    reasoning: str = ""


# 默认权重表（LLD §5.1）
DEFAULT_WEIGHTS: dict[QueryCategory, IntentWeights] = {
    QueryCategory.NUMERIC: IntentWeights(
        category=QueryCategory.NUMERIC,
        bm25_weight=0.8,
        dense_weight=0.2,
        graph_weight=0.3,
        visual_weight=0.0,
    ),
    QueryCategory.ATTRIBUTION: IntentWeights(
        category=QueryCategory.ATTRIBUTION,
        bm25_weight=0.3,
        dense_weight=0.7,
        graph_weight=0.5,
        visual_weight=0.0,
    ),
    QueryCategory.COMPARISON: IntentWeights(
        category=QueryCategory.COMPARISON,
        bm25_weight=0.5,
        dense_weight=0.5,
        graph_weight=0.5,
        visual_weight=0.0,
    ),
    QueryCategory.FACTUAL: IntentWeights(
        category=QueryCategory.FACTUAL,
        bm25_weight=0.7,
        dense_weight=0.3,
        graph_weight=0.2,
        visual_weight=0.0,
    ),
    QueryCategory.VISUAL: IntentWeights(
        category=QueryCategory.VISUAL,
        bm25_weight=0.2,
        dense_weight=0.3,
        graph_weight=0.1,
        visual_weight=0.8,
    ),
    QueryCategory.UNKNOWN: IntentWeights(
        category=QueryCategory.UNKNOWN,
        bm25_weight=0.5,
        dense_weight=0.5,
        graph_weight=0.3,
        visual_weight=0.0,
    ),
}


class IntentRouter:
    """意图路由器 — 本地规则先匹配，置信度 ≥ 0.9 跳过 LLM"""

    def __init__(self, deepseek_client=None, prompt_manager=None) -> None:
        self._llm = deepseek_client
        self._prompts = prompt_manager
        self._local_rules = self._build_local_rules()

    async def classify(self, query: str, conversation_ctx: str = "") -> IntentWeights:
        """分类入口：本地规则 → LLM → 兜底 UNKNOWN"""
        # Step 1: 本地快速预判
        local_result = self._local_predict(query)
        if local_result.confidence >= 0.9:
            return local_result

        # Step 2: LLM P1 分类（如果有 LLM 客户端）
        if self._llm is not None and self._prompts is not None:
            llm_result = await self._llm_classify(query, conversation_ctx)
            if llm_result.confidence >= 0.5:
                return llm_result

        # Step 3: 兜底 UNKNOWN
        return DEFAULT_WEIGHTS[QueryCategory.UNKNOWN]

    def _build_local_rules(self) -> list[dict]:
        """本地规则集（按优先级从高到低）。

        [适配] confidence 均 >= 0.92，使本地正则规则命中时直接返回、
        跳过 LLM P1 分类（Ollama 分类延迟高且结果不稳定）。
        LLM P1 仅作为 UNKNOWN 兜底使用。
        """
        return [
            {
                "pattern": r"(走势图|图表|趋势线|柱状图|饼图|折线|颜色变化|图形|K线)",
                "category": QueryCategory.VISUAL,
                "confidence": 0.95,
            },
            {
                "pattern": r"(vs\.?|对比|比较|差异|变化|同比|环比|与.*相比)",
                "category": QueryCategory.COMPARISON,
                "confidence": 0.95,
            },
            {
                "pattern": r"(为什么|原因|导致|影响|因素|驱动|引起|造成)",
                "category": QueryCategory.ATTRIBUTION,
                "confidence": 0.94,
            },
            {
                "pattern": r"(多少|是多少|多少钱|数值|金额|利润|收入|成本|费用|毛利|净利|ROE|ROA|EBITDA)",
                "category": QueryCategory.NUMERIC,
                "confidence": 0.93,
            },
        ]

    def _local_predict(self, query: str) -> IntentWeights:
        """执行本地规则匹配，返回最佳匹配的权重"""
        for rule in self._build_local_rules():
            if re.search(rule["pattern"], query, re.IGNORECASE):
                weights = DEFAULT_WEIGHTS[rule["category"]]
                weights.confidence = rule["confidence"]
                weights.reasoning = f"本地规则命中: {rule['pattern']}"
                return weights

        return IntentWeights(
            category=QueryCategory.UNKNOWN,
            bm25_weight=0.5,
            dense_weight=0.5,
            graph_weight=0.3,
            visual_weight=0.0,
            confidence=0.0,
        )

    async def _llm_classify(self, query: str, ctx: str) -> IntentWeights:
        """调用 DeepSeek Chat 执行 P1 分类"""
        try:
            from src.schemas.prompt_schema import PromptContext

            prompt_ctx = PromptContext(query=query, conversation_history=ctx)
            if self._prompts:
                rendered = self._prompts.render_p1(prompt_ctx, trace_id="")
                prompt_text = rendered.user
            else:
                prompt_text = self._build_fallback_p1_prompt(query, ctx)

            for attempt in range(2):
                try:
                    temperature = 0.0 if attempt == 0 else 0.3
                    resp = await self._llm.chat(prompt_text, temperature=temperature, max_tokens=200)
                    data = json.loads(self._extract_json(resp.text))
                    return IntentWeights(
                        category=QueryCategory(data.get("category", "unknown")),
                        bm25_weight=data.get("bm25_weight", 0.5),
                        dense_weight=data.get("dense_weight", 0.5),
                        graph_weight=data.get("graph_weight", 0.3),
                        visual_weight=data.get("visual_weight", 0.0),
                        confidence=data.get("confidence", 0.5),
                        reasoning=data.get("reasoning", ""),
                    )
                except (json.JSONDecodeError, KeyError):
                    if attempt == 1:
                        raise
        except Exception:
            pass
        return DEFAULT_WEIGHTS[QueryCategory.UNKNOWN]

    @staticmethod
    def _extract_json(text: str) -> str:
        """从 LLM 响应中提取 JSON 块"""
        match = re.search(r"\{[^}]+\}", text, re.DOTALL)
        return match.group(0) if match else "{}"

    @staticmethod
    def _build_fallback_p1_prompt(query: str, ctx: str) -> str:
        """无 PromptManager 时的兜底 P1 prompt"""
        return f"""分析以下金融查询的意图类别。
类别: NUMERIC(数值), ATTRIBUTION(归因), COMPARISON(对比), FACTUAL(事实), VISUAL(视觉), UNKNOWN(未知)
对话上下文: {ctx or '无'}
用户问题: {query}
输出 JSON: {{"category": "...", "confidence": 0.0-1.0, "reasoning": "..."}}"""

    @staticmethod
    def select_mode(intent: IntentWeights, query: str) -> Optional[str]:
        """根据意图权重选择图谱查询模式"""
        if intent.graph_weight < 0.2:
            return None
        if intent.category == QueryCategory.ATTRIBUTION:
            return "hybrid"
        if intent.category == QueryCategory.COMPARISON:
            return "local"
        return "global"
