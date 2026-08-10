"""全链路主键 Pydantic 模型与错误码定义。

§4.1 — 基础主键类型
§3.3 (HLD) — 标准错误码枚举
"""

from __future__ import annotations

import enum

from pydantic import BaseModel, Field, field_validator


# ============================================================
# 基础主键类型
# ============================================================

class DocIdSchema(BaseModel):
    """文档全链路主键（HLD §4.4），格式 doc_{sha256[:16]}"""

    doc_id: str = Field(
        ...,
        pattern=r"^doc_[a-f0-9]{16}$",
        description="文档唯一标识，贯穿 ES/Milvus/Neo4j/文件系统",
    )


class ChunkIdSchema(BaseModel):
    """块主键"""

    chunk_id: str = Field(
        ...,
        description="格式: {doc_id}_p{父序号} 或 {doc_id}_c{子序号}",
    )


class ProjectIdSchema(BaseModel):
    """项目主键"""

    project_id: str = Field(..., min_length=1, max_length=64)


class SessionIdSchema(BaseModel):
    """会话主键"""

    session_id: str = Field(..., min_length=1, max_length=64)


# ============================================================
# 标准错误码（HLD §3.3）
# ============================================================

class ErrorCode(enum.IntEnum):
    """统一错误码枚举。

    HTTP 状态码遵循语义：4xx 客户端错误，5xx 服务端错误。
    """

    # ── 成功 ──
    SUCCESS = 0

    # ── 客户端错误 (1xxx) ──
    INVALID_REQUEST = 1001
    UNAUTHORIZED = 1002
    FORBIDDEN = 1003
    NOT_FOUND = 1004

    # ── 文件/文档错误 (2xxx) ──
    FILE_TOO_LARGE = 2001
    INVALID_FILE_TYPE = 2002
    DUPLICATE_DOCUMENT = 2003
    DOCUMENT_PROCESSING_FAILED = 2004
    DOCUMENT_NOT_READY = 2005

    # ── LLM 调用错误 (3xxx) ──
    LLM_API_ERROR = 3001
    LLM_TIMEOUT = 3002
    LLM_RESPONSE_PARSE_ERROR = 3003

    # ── 检索引擎错误 (4xxx) ──
    RETRIEVAL_FAILED = 4001
    CACHE_ERROR = 4002

    # ── 基础设施错误 (5xxx) ──
    GPU_OVERLOAD = 5001
    SYSTEM_OVERLOAD = 5002

    # ── 未知错误 ──
    INTERNAL_ERROR = 9999
