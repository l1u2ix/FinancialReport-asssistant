"""Elasticsearch 父块索引 Mapping。

§4.2 — ES 父块文档 Schema（HLD §4.2.2）
"""

from __future__ import annotations

from pydantic import BaseModel, Field


# ============================================================
# Elasticsearch 父块文档 Schema（HLD §4.2.2）
# ============================================================

class ESParentChunkDocument(BaseModel):
    """ES 索引 `project_{project_id}_docs` 中的父块文档结构。

    ES 侧 Mapping 要点（参考 HLD §4.2.2）：
    - text: IK 中文分词器, index_options=positions
    - headings_context: 同上
    - doc_id/company/fiscal_year: keyword 类型，用于 Boolean filter
    """

    # _id = chunk_id（作为 ES document ID，不重复索引）
    doc_id: str                    # keyword
    parent_chunk_id: str           # keyword
    text: str                      # text (ik_smart, positions)
    headings_context: str = ""     # text (ik_smart)
    page_range: tuple[int, int] = (0, 0)  # integer_range
    token_count: int = 0           # integer
    chunk_type: str = "text"       # keyword: text|table|figure
    # --- 可过滤维度（HLD §4.2.2） ---
    project_id: str                # keyword
    company: str = ""              # keyword
    fiscal_year: int = 0           # integer
    doc_title: str = ""            # text (ik_smart)
    # --- 溯源元数据（HLD §4.1 强制携带） ---
    doc_version: int = 1           # integer
    page_num: int = 0              # integer
    created_at: str = ""           # date
