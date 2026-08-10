"""Milvus 子块向量 Schema。

§4.3 — Milvus Collection Schema（HLD §4.2.3）
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, Field, field_validator


# ============================================================
# Milvus Collection Schema（HLD §4.2.3）
# ============================================================

class MilvusChildChunkSchema(BaseModel):
    """Milvus `text_child_chunks` Collection 的字段映射。

    分区策略（HLD §4.2.3）：fiscal_year 物理分区 + company_id 路由字段。
    索引类型：HNSW (M=16, efConstruction=200)；小数据量可切换 IVF_FLAT。
    """

    # --- 主键与关联 ---
    id: int                           # INT64 自增主键（Milvus 自动生成）
    child_chunk_id: str               # VARCHAR(64), unique
    parent_chunk_id: str              # VARCHAR(64), index
    doc_id: str                       # VARCHAR(24), index

    # --- 向量字段 ---
    embedding: Annotated[
        list[float],
        Field(description="BGE-M3 1024d FP16 向量"),
    ]

    @field_validator("embedding")
    @classmethod
    def validate_embedding_dim(cls, v: list[float]) -> list[float]:
        if len(v) != 1024:
            raise ValueError(f"embedding 必须为 1024 维，当前为 {len(v)} 维")
        return v

    # --- 标量过滤字段 ---
    chunk_type: Literal["text", "table", "figure"] = "text"  # VARCHAR(10)
    page_num: int = 0                 # INT32
    fiscal_year: int = 0              # INT32, 分区键
    company_id: str = ""              # VARCHAR(64), 路由字段
    project_id: str = ""              # VARCHAR(64)
    token_count: int = 0              # INT32
    doc_version: int = 1              # INT32
