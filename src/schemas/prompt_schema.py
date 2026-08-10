"""PromptContext 完整定义。

LLD §8.3.1 — 所有 Prompt 动态插槽的数据载体。
"""

from __future__ import annotations

from pydantic import BaseModel, Field, PrivateAttr


# ============================================================
# PromptContext（LLD §8.3.1）
# ============================================================

class PromptContext(BaseModel):
    """所有 Prompt 动态插槽的数据载体。

    每个字段对应一个或多个 Jinja2 模板中的 {{ variable }}。

    字段按使用场景分组：
    - P1/P2 共用：query, conversation_history
    - P3 专用：batch_budget_tokens
    - P5 专用：graph_context, entity_list
    - P6 专用：retrieval_context, user_role, doc_name, company_name, fiscal_year
    - P7 专用：rejection_reason, suggested_questions
    """

    # ── P1 / P2 公用 ──
    query: str = ""
    user_role: str = "financial_analyst"
    doc_name: str = ""
    company_name: str = ""
    fiscal_year: int | None = None

    # ── P6 主 RAG 生成（核心） ──
    retrieval_context: str = ""         # P6 XML 格式的检索上下文
    conversation_history: str = ""      # 压缩后的对话历史

    # ── P3 实体抽取（按批次注入） ──
    section_title: str = ""              # 当前批次第一个章节的 H2/H3 标题
    section_text: str = ""               # 聚合后的章节全文
    doc_metadata: dict = Field(default_factory=dict)  # {company_name, fiscal_year, doc_type}
    batch_index: int = 0                 # 当前批次数
    total_batches: int = 1               # 总批次数

    # ── P5 社区摘要 ──
    graph_context: str = ""             # 图谱社区摘要
    visual_context: str = ""            # 视觉检索结果描述
    entity_list: list[str] = []         # 上下文实体列表

    # ── Token 预算 ──
    batch_budget_tokens: int = 1800     # P3 批次 Token 预算
    max_output_tokens: int = 4096       # 最大输出 Token

    # ── P7 兜底 ──
    rejection_reason: str = ""          # P7 拒绝原因
    suggested_questions: list[str] = []  # P7 推荐问题

    # ── 内部标记（非模板变量） ──
    _retry_mode: bool = PrivateAttr(default=False)  # Layer2 重试标记（不渲染到模板）
