"""动态上下文组装器。

LLD §8.3.2-§8.3.3 — PromptContextBuilder 负责从各数据源构建 PromptContext。

职责：
- P3 实体抽取批次聚合：将 MinerU 章节按 3-5 个相邻章节合并为一批
- P6 检索上下文 XML 序列化：将 FusionResult 序列化为结构化 XML
- Token 估算与截断控制
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from src.schemas.mineru_schema import MinerUSection
from src.schemas.prompt_schema import PromptContext


# ============================================================
# 内部数据结构（供 FusionResult 使用，不在 schema 层定义）
# ============================================================

@dataclass
class RetrievalCandidate:
    """检索候选块。"""
    content: str
    score: float = 0.0
    metadata: dict = field(default_factory=dict)
    source_channel: str = ""  # "bm25" | "dense" | "hybrid"


@dataclass
class FusionResult:
    """多路融合结果（简化表示，完整定义见检索管线）。

    用于 PromptContextBuilder.build_p6_context() 的输入。
    """
    candidates: list[RetrievalCandidate] = field(default_factory=list)
    graph_candidates: list[RetrievalCandidate] = field(default_factory=list)
    visual_candidates: list[RetrievalCandidate] = field(default_factory=list)
    intent: Optional[dict] = None


# ============================================================
# PromptContextBuilder
# ============================================================

class PromptContextBuilder:
    """动态上下文组装器。

    关键决策（已确认）：
    - Q3: P3 实体抽取按父块聚合——3-5 个相邻章节合并为一批
    - Q4: P6 retrieval_context 使用 XML 标记包裹
    """

    def __init__(self, chunking_config: dict | None = None) -> None:
        """chunking_config 可选，包含 p3 批次参数。

        Args:
            chunking_config: 可选配置字典，可包含：
                - p3_min_sections: int (default 3)
                - p3_max_sections: int (default 5)
                - p3_target_tokens: int (default 1800)
        """
        cfg = chunking_config or {}
        self._p3_min_sections: int = cfg.get("p3_min_sections", 3)
        self._p3_max_sections: int = cfg.get("p3_max_sections", 5)
        self._p3_target_tokens: int = cfg.get("p3_target_tokens", 1800)

    # ── P3 批次构建 ──

    def build_p3_batches(
        self,
        sections: list[MinerUSection],
        doc_meta: dict,
    ) -> list[PromptContext]:
        """P3 实体抽取批次聚合：3-5 个相邻章节合并为一批，目标 1800 tokens/批。

        聚合策略：
        1. 按章节在原文中的顺序遍历
        2. 累计 token 数（用 tiktoken/fallback 估算）
        3. 当累计 token 达到 target_tokens 或累积章节数达到 max_sections → 切为一批
           （仅在累积章节数 >= min_sections 时切分）
        4. 最后 1-2 个章节合并到前一批（不留孤儿批次）

        Args:
            sections: MinerU 输出的章节列表（按原文顺序）
            doc_meta: 文档元数据 {company_name, fiscal_year, doc_type, ...}

        Returns:
            PromptContext 列表，每个对应一次 P3 LLM 调用。
            每个 ctx 的 section_text 字段填充聚合后的章节文本。
        """
        if not sections:
            return []

        batches: list[list[MinerUSection]] = []
        current_sections: list[MinerUSection] = []
        current_tokens: int = 0

        for section in sections:
            est_tokens = self._estimate_tokens(section.text)
            current_sections.append(section)
            current_tokens += est_tokens

            should_cut = (
                current_tokens >= self._p3_target_tokens
                or len(current_sections) >= self._p3_max_sections
            )
            if should_cut and len(current_sections) >= self._p3_min_sections:
                batches.append(current_sections)
                current_sections = []
                current_tokens = 0

        # 收尾：剩余章节不足 min_sections 个 → 合并到最后一批
        if current_sections:
            if batches and len(current_sections) < self._p3_min_sections:
                batches[-1].extend(current_sections)
            else:
                batches.append(current_sections)

        # 构建 PromptContext 列表
        return [
            PromptContext(
                section_title=batch[0].title,
                section_text="\n\n".join(
                    s.title + "\n" + s.text for s in batch
                ),
                doc_metadata=doc_meta,
                batch_index=idx,
                total_batches=len(batches),
            )
            for idx, batch in enumerate(batches)
        ]

    # ── P6 检索上下文组装 ──

    def build_p6_context(
        self,
        fusion_result: FusionResult,
        conversation_memory: str,
        user_query: str,
        max_xml_tokens: int = 3500,
    ) -> PromptContext:
        """P6 主 RAG 上下文组装。

        生成 XML 格式检索上下文：
        <retrieval_context>
          <text_results>
            <document doc_id="..." page="..." score="...">...</document>
          </text_results>
          <graph_results>...</graph_results>
          <visual_results>...</visual_results>
        </retrieval_context>

        Args:
            fusion_result: 多路融合结果，包含 candidates, graph_candidates, visual_candidates
            conversation_memory: §8.7 压缩后的记忆文本
            user_query: 当前用户问题
            max_xml_tokens: XML 上下文最大 token 数（来源 config.yaml §retrieval.max_retrieval_tokens）

        Returns:
            PromptContext，其中 retrieval_context 字段填充 XML，conversation_history
            填充记忆，query 填充用户问题。
        """
        xml = self._serialize_retrieval_context(fusion_result, max_xml_tokens)
        return PromptContext(
            retrieval_context=xml,
            conversation_history=conversation_memory,
            query=user_query,
        )

    # ── XML 序列化 ──

    def _serialize_retrieval_context(
        self,
        fusion: FusionResult,
        max_tokens: int,
    ) -> str:
        """将融合结果序列化为 XML 格式检索上下文。

        优先级：text_results → graph_results → visual_results
        单块 >1000 tokens → 截断并标注 [...已截断，剩余内容省略...]
        CDATA 包裹防止 XML 特殊字符

        Token 预算截断（来源 config.yaml §retrieval.max_retrieval_tokens: 3500）：
        - 按 text_results → graph_results → visual_results 优先级依次填充
        - 每个 <document> 累计 token 不超 max_tokens
        - 单个 <document> 超过 1000 token → 截断并追加 ... [已截断]

        Args:
            fusion: 多路融合结果
            max_tokens: XML 上下文最大 token 预算

        Returns:
            格式化后的 XML 字符串
        """
        SINGLE_CHUNK_MAX_TOKENS = 1000
        GRAPH_MAX_TOKENS = 500
        VISUAL_MAX_CHARS_PER_FIGURE = 400

        xml_parts: list[str] = ["<retrieval_context>"]
        token_used: int = 0

        # ── text_results（最高优先级） ──
        xml_parts.append("  <text_results>")
        for idx, candidate in enumerate(fusion.candidates, start=1):
            chunk_id = candidate.metadata.get("parent_chunk_id", "")
            source = candidate.metadata.get("source", "")
            page = candidate.metadata.get("page_num", "?")
            score = candidate.score
            channel = candidate.source_channel
            doc_id = candidate.metadata.get("doc_id", "")

            content = candidate.content
            est_tokens = self._estimate_tokens(content)

            # 单块截断
            if est_tokens > SINGLE_CHUNK_MAX_TOKENS:
                # 按 1000 tokens ≈ 2000 chars 截断
                truncate_chars = SINGLE_CHUNK_MAX_TOKENS * 2
                content = content[:truncate_chars] + "... [已截断，剩余内容省略...]"
                est_tokens = SINGLE_CHUNK_MAX_TOKENS

            # Token 预算检查
            if token_used + est_tokens > max_tokens:
                break

            # CDATA 包裹防止 XML 特殊字符破坏结构
            # [优化] 注入 doc_id 属性，配合 P6 Prompt 的【文档报告期说明】区分报告期
            # [修复] 注入显式 index 属性（= citations 列表索引），LLM 引用时直接用该值，
            # 不再依赖"数第几个 <document>"——此前数错导致营收引用挂到无关块。
            xml_parts.append(
                f'    <document index="{idx}" '
                f'chunk_id="{self._xml_escape_attr(chunk_id)}" '
                f'doc_id="{self._xml_escape_attr(doc_id)}" '
                f'source="{self._xml_escape_attr(source)}" page="{page}" '
                f'score="{score:.4f}" channel="{self._xml_escape_attr(channel)}">'
                f"<![CDATA[{content}]]></document>"
            )
            token_used += est_tokens
        xml_parts.append("  </text_results>")

        # ── graph_results ──
        if fusion.graph_candidates:
            xml_parts.append("  <graph_results>")
            graph_tokens = 0
            for gc in fusion.graph_candidates[:3]:
                est = self._estimate_tokens(gc.content)
                if graph_tokens + est > GRAPH_MAX_TOKENS:
                    break
                entry_type = gc.metadata.get("type", "")
                entities = gc.metadata.get("entities", "")
                xml_parts.append(
                    f'    <graph_entry type="{self._xml_escape_attr(entry_type)}" '
                    f'entities="{self._xml_escape_attr(entities)}">'
                    f"<![CDATA[{gc.content}]]></graph_entry>"
                )
                graph_tokens += est
            xml_parts.append("  </graph_results>")

        # ── visual_results（最低优先级） ──
        if fusion.visual_candidates:
            xml_parts.append("  <visual_results>")
            for vc in fusion.visual_candidates[:3]:
                desc = vc.content[:VISUAL_MAX_CHARS_PER_FIGURE]
                page_num = vc.metadata.get("page_num", "?")
                caption = vc.metadata.get("caption", "")
                xml_parts.append(
                    f'    <figure page="{page_num}" '
                    f'caption="{self._xml_escape_attr(caption)}" '
                    f'score="{vc.score:.4f}">'
                    f"<![CDATA[{desc}]]></figure>"
                )
            xml_parts.append("  </visual_results>")

        xml_parts.append("</retrieval_context>")
        return "\n".join(xml_parts)

    # ── Token 估算 ──

    def _estimate_tokens(self, text: str) -> int:
        """tiktoken 估算，回退到 len(text)//2。

        优先使用 tiktoken cl100k_base 编码（DeepSeek 兼容），
        若不可用则回退到 len(text)//2 的粗略估算。

        Args:
            text: 待估算文本

        Returns:
            估算的 token 数
        """
        if not text:
            return 0
        try:
            import tiktoken

            enc = tiktoken.get_encoding("cl100k_base")
            return len(enc.encode(text))
        except Exception:
            return max(1, len(text) // 2)

    # ── XML 工具 ──

    @staticmethod
    def _xml_escape_attr(value: str) -> str:
        """转义 XML 属性值中的特殊字符。

        Args:
            value: 原始属性值

        Returns:
            转义后的字符串
        """
        if not value:
            return ""
        return (
            value.replace("&", "&amp;")
            .replace('"', "&quot;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
            .replace("\n", " ")
            .replace("\r", " ")
        )
