"""API 请求/响应 Schema。

§4.4 — 文档上传、问答、Health Check 的请求与响应模型。
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


# ============================================================
# 文档上传
# ============================================================

class DocumentUploadResponse(BaseModel):
    """文档上传成功响应。

    后续通过 task_chain_id 轮询处理进度（DocumentStatusResponse）。
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "doc_id": "doc_a1b2c3d4e5f6a7b8",
                "task_chain_id": "chain_9x8y7z...",
                "fingerprint": "sha256:e3b0c442...",
                "status": "queued",
            }
        }
    )

    doc_id: str
    task_chain_id: str
    fingerprint: str
    status: str
    is_duplicate: bool = False


class DocumentStatusResponse(BaseModel):
    """文档处理状态响应。

    status 取值：uploaded|queued|parsing|chunking|indexing|completed|failed
    """

    doc_id: str
    status: str  # uploaded|queued|parsing|chunking|indexing|completed|failed
    progress_pct: float = Field(ge=0.0, le=100.0)
    current_stage: str
    error_message: str = ""
    graph_quality_score: float | None = None


# ============================================================
# 问答
# ============================================================

class ChatQueryRequest(BaseModel):
    """用户问答请求。

    doc_ids 与 fiscal_year 为可选过滤条件，用于限定搜索范围。
    """

    session_id: str = Field(..., min_length=1)
    question: str = Field(..., min_length=1, max_length=2000)
    project_id: str
    # 可选：限定搜索范围
    doc_ids: list[str] | None = None  # 限定具体文档
    fiscal_year: int | None = None    # 限定年份分区


class Citation(BaseModel):
    """引用来源（HLD §3.1.4 answer_final）。

    index 对应回答文本中的 [^N] 标记。
    """

    index: int = Field(description="引用序号，对应回答中的 [^N]")
    doc_id: str
    doc_title: str
    page_num: int
    snippet: str = Field(description="原始文本片段，最多 300 字符")

    @field_validator("snippet")
    @classmethod
    def validate_snippet_length(cls, v: str) -> str:
        if len(v) > 300:
            raise ValueError(f"snippet 超过 300 字符限制（当前 {len(v)} 字符）")
        return v


class ChatQueryResponse(BaseModel):
    """问答响应，包含答案、引用与性能指标。"""

    answer: str
    citations: list[Citation]
    intent: str  # numeric|attribution|comparison|factual
    retrieval_latency_ms: float
    llm_latency_ms: float
    total_latency_ms: float
    cache_hit: bool = False


# ============================================================
# Health Check
# ============================================================

class ComponentStatus(BaseModel):
    """单个组件的健康状态。"""

    name: str
    healthy: bool
    latency_ms: float
    detail: str = ""


class HealthResponse(BaseModel):
    """系统整体健康状态。"""

    overall: Literal["healthy", "degraded", "unhealthy"]
    components: list[ComponentStatus]
    system_memory_pct: float
    gpu_vram_used_mb: float
    gpu_vram_total_mb: float
    disk_free_gb: float


# ============================================================
# 分页
# ============================================================

class PaginatedResponse(BaseModel):
    """统一分页响应（HLD §3.3）。"""

    page: int
    page_size: int
    total: int
    items: list
