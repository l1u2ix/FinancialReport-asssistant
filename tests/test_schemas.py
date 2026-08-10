"""测试数据模型层（Phase 1 Schema）。

覆盖范围：
- DocIdSchema 正则校验
- ChatQueryRequest 长度限制
- HealthResponse.overall 枚举值
- Citation 序列化/反序列化
- MinerUOutput 嵌套模型
- PromptContext._retry_mode 不参与序列化
- ErrorCode 枚举值完整性
- DocumentStatusResponse progress_pct 范围
"""

from __future__ import annotations

import json

import unittest

from pydantic import ValidationError

from src.schemas.common import (
    ChunkIdSchema,
    DocIdSchema,
    ErrorCode,
    ProjectIdSchema,
    SessionIdSchema,
)
from src.schemas.api_schemas import (
    ChatQueryRequest,
    ChatQueryResponse,
    Citation,
    ComponentStatus,
    DocumentStatusResponse,
    DocumentUploadResponse,
    HealthResponse,
    PaginatedResponse,
)
from src.schemas.es_mappings import ESParentChunkDocument
from src.schemas.milvus_mappings import MilvusChildChunkSchema
from src.schemas.mineru_schema import (
    MinerUFigure,
    MinerUOutput,
    MinerUSection,
    MinerUTable,
)
from src.schemas.prompt_schema import PromptContext


# ============================================================
# DocIdSchema 正则校验
# ============================================================

class TestDocIdSchema(unittest.TestCase):
    """验证 DocIdSchema 的正则表达式校验。"""

    def test_valid_doc_id_passes(self):
        """有效 doc_id（doc_ + 16位hex）应通过校验。"""
        schema = DocIdSchema(doc_id="doc_a1b2c3d4e5f6a7b8")
        assert schema.doc_id == "doc_a1b2c3d4e5f6a7b8"

    def test_invalid_doc_id_rejected(self):
        """无效 doc_id 应抛出 ValidationError。"""
        with self.assertRaises(ValidationError) as ctx:
            DocIdSchema(doc_id="bad_id")
        msg = str(ctx.exception).lower()
        assert "string_pattern" in msg or "pattern" in msg

    def test_doc_id_too_short(self):
        """doc_id 长度不足 16 位 hex 应被拒绝。"""
        with self.assertRaises(ValidationError):
            DocIdSchema(doc_id="doc_abc123")

    def test_doc_id_invalid_chars(self):
        """doc_id 包含非法字符应被拒绝。"""
        with self.assertRaises(ValidationError):
            DocIdSchema(doc_id="doc_ghijklmnopqrstuv")


# ============================================================
# ChunkIdSchema, ProjectIdSchema, SessionIdSchema
# ============================================================

class TestOtherIdSchemas(unittest.TestCase):
    """验证其他主键类型的基础校验。"""

    def test_chunk_id_accepts_valid(self):
        schema = ChunkIdSchema(chunk_id="doc_a1b2c3d4e5f6a7b8_p0")
        assert "doc_a1b2c3d4e5f6a7b8_p0" in schema.chunk_id

    def test_project_id_rejects_empty(self):
        with self.assertRaises(ValidationError):
            ProjectIdSchema(project_id="")

    def test_project_id_rejects_too_long(self):
        with self.assertRaises(ValidationError):
            ProjectIdSchema(project_id="a" * 65)

    def test_project_id_accepts_bounds(self):
        schema_min = ProjectIdSchema(project_id="x")
        schema_max = ProjectIdSchema(project_id="a" * 64)
        assert schema_min.project_id == "x"
        assert schema_max.project_id == "a" * 64

    def test_session_id_rejects_empty(self):
        with self.assertRaises(ValidationError):
            SessionIdSchema(session_id="")


# ============================================================
# ChatQueryRequest 长度限制
# ============================================================

class TestChatQueryRequest(unittest.TestCase):
    """验证 ChatQueryRequest 的字段约束。"""

    def test_valid_request_passes(self):
        req = ChatQueryRequest(
            session_id="sess_001",
            question="2024年净利润是多少？",
            project_id="proj_001",
        )
        assert req.question == "2024年净利润是多少？"

    def test_question_over_2000_chars_rejected(self):
        """question 超过 2000 字符应被拒绝。"""
        long_question = "x" * 2001
        with self.assertRaises(ValidationError) as ctx:
            ChatQueryRequest(
                session_id="sess_001",
                question=long_question,
                project_id="proj_001",
            )
        assert "at most 2000" in str(ctx.exception) or "2000" in str(ctx.exception)

    def test_question_exactly_2000_chars_passes(self):
        """question 恰好 2000 字符应通过。"""
        question = "x" * 2000
        req = ChatQueryRequest(
            session_id="sess_001",
            question=question,
            project_id="proj_001",
        )
        assert len(req.question) == 2000

    def test_empty_question_rejected(self):
        with self.assertRaises(ValidationError):
            ChatQueryRequest(
                session_id="sess_001",
                question="",
                project_id="proj_001",
            )

    def test_empty_session_id_rejected(self):
        with self.assertRaises(ValidationError):
            ChatQueryRequest(
                session_id="",
                question="valid question",
                project_id="proj_001",
            )

    def test_optional_doc_ids(self):
        req = ChatQueryRequest(
            session_id="sess_001",
            question="valid",
            project_id="proj_001",
            doc_ids=["doc_a1b2c3d4e5f6a7b8"],
            fiscal_year=2024,
        )
        assert req.doc_ids == ["doc_a1b2c3d4e5f6a7b8"]
        assert req.fiscal_year == 2024

    def test_optional_fields_none(self):
        req = ChatQueryRequest(
            session_id="sess_001",
            question="valid",
            project_id="proj_001",
        )
        assert req.doc_ids is None
        assert req.fiscal_year is None


# ============================================================
# HealthResponse.overall 枚举值
# ============================================================

class TestHealthResponse(unittest.TestCase):
    """验证 HealthResponse 的 overall 字段约束。"""

    def test_valid_overall_values(self):
        for val in ("healthy", "degraded", "unhealthy"):
            resp = HealthResponse(
                overall=val,
                components=[],
                system_memory_pct=45.0,
                gpu_vram_used_mb=1024.0,
                gpu_vram_total_mb=8192.0,
                disk_free_gb=500.0,
            )
            assert resp.overall == val

    def test_invalid_overall_rejected(self):
        """非法的 overall 值应被拒绝。"""
        with self.assertRaises(ValidationError) as ctx:
            HealthResponse(
                overall="broken",
                components=[],
                system_memory_pct=45.0,
                gpu_vram_used_mb=1024.0,
                gpu_vram_total_mb=8192.0,
                disk_free_gb=500.0,
            )
        assert "healthy" in str(ctx.exception) or "Literal" in str(ctx.exception)

    def test_component_status_serialization(self):
        comp = ComponentStatus(name="elasticsearch", healthy=True, latency_ms=12.5)
        data = comp.model_dump()
        assert data["name"] == "elasticsearch"
        assert data["healthy"] is True
        assert data["latency_ms"] == 12.5


# ============================================================
# Citation 序列化/反序列化
# ============================================================

class TestCitation(unittest.TestCase):
    """验证 Citation 的序列化与反序列化。"""

    def test_citation_creation(self):
        cit = Citation(
            index=1,
            doc_id="doc_a1b2c3d4e5f6a7b8",
            doc_title="2024年度报告",
            page_num=42,
            snippet="公司实现营收快速增长...",
        )
        assert cit.index == 1
        assert cit.doc_title == "2024年度报告"

    def test_citation_serialize_deserialize(self):
        """验证 Citation 的完整序列化/反序列化往返。"""
        cit = Citation(
            index=2,
            doc_id="doc_a1b2c3d4e5f6a7b8",
            doc_title="2024年度报告",
            page_num=15,
            snippet="净利润同比增长15.3%",
        )
        json_str = cit.model_dump_json()
        data = json.loads(json_str)
        assert data["index"] == 2
        assert data["snippet"] == "净利润同比增长15.3%"

        cit2 = Citation.model_validate_json(json_str)
        assert cit2 == cit

    def test_citation_index_maps_to_caret_N_marker(self):
        """index 字段对应回答中的 [^N] 标记。"""
        cit = Citation(
            index=3,
            doc_id="doc_a1b2c3d4e5f6a7b8",
            doc_title="报告",
            page_num=1,
            snippet="text",
        )
        assert cit.index == 3  # maps to [^3]


# ============================================================
# ChatQueryResponse 完整测试
# ============================================================

class TestChatQueryResponse(unittest.TestCase):
    """验证 ChatQueryResponse 的序列化。"""

    def test_full_response_serialization(self):
        citations = [
            Citation(
                index=1, doc_id="doc_a1b2c3d4e5f6a7b8",
                doc_title="年报", page_num=10, snippet="营收增长10%",
            ),
        ]
        resp = ChatQueryResponse(
            answer="2024年净利润为100亿元。",
            citations=citations,
            intent="numeric",
            retrieval_latency_ms=45.2,
            llm_latency_ms=1200.5,
            total_latency_ms=1245.7,
            cache_hit=True,
        )
        data = resp.model_dump()
        assert data["intent"] == "numeric"
        assert data["cache_hit"] is True
        assert len(data["citations"]) == 1


# ============================================================
# DocumentUploadResponse / DocumentStatusResponse
# ============================================================

class TestDocumentResponses(unittest.TestCase):
    """验证文档相关响应 Schema。"""

    def test_upload_response_defaults(self):
        resp = DocumentUploadResponse(
            doc_id="doc_a1b2c3d4e5f6a7b8",
            task_chain_id="chain_test",
            fingerprint="sha256:abc",
            status="queued",
        )
        assert resp.is_duplicate is False

    def test_progress_pct_in_range_passes(self):
        for val in (0.0, 50.0, 100.0):
            resp = DocumentStatusResponse(
                doc_id="doc_a1b2c3d4e5f6a7b8",
                status="parsing",
                progress_pct=val,
                current_stage="parsing",
            )
            assert resp.progress_pct == val

    def test_progress_pct_out_of_range_rejected(self):
        """progress_pct 超出 [0.0, 100.0] 应被拒绝。"""
        with self.assertRaises(ValidationError):
            DocumentStatusResponse(
                doc_id="doc_a1b2c3d4e5f6a7b8",
                status="parsing",
                progress_pct=150.0,
                current_stage="parsing",
            )

    def test_progress_pct_negative_rejected(self):
        with self.assertRaises(ValidationError):
            DocumentStatusResponse(
                doc_id="doc_a1b2c3d4e5f6a7b8",
                status="parsing",
                progress_pct=-1.0,
                current_stage="parsing",
            )

    def test_graph_quality_score_optional(self):
        resp = DocumentStatusResponse(
            doc_id="doc_a1b2c3d4e5f6a7b8",
            status="completed",
            progress_pct=100.0,
            current_stage="completed",
            graph_quality_score=0.85,
        )
        assert resp.graph_quality_score == 0.85

        resp_no_score = DocumentStatusResponse(
            doc_id="doc_a1b2c3d4e5f6a7b8",
            status="completed",
            progress_pct=100.0,
            current_stage="completed",
        )
        assert resp_no_score.graph_quality_score is None


# ============================================================
# PaginatedResponse
# ============================================================

class TestPaginatedResponse(unittest.TestCase):
    """验证分页响应 Schema。"""

    def test_pagination_structure(self):
        resp = PaginatedResponse(
            page=1,
            page_size=20,
            total=100,
            items=[{"id": 1}, {"id": 2}],
        )
        data = resp.model_dump()
        assert data["page"] == 1
        assert data["page_size"] == 20
        assert data["total"] == 100
        assert len(data["items"]) == 2


# ============================================================
# ErrorCode 枚举值完整性
# ============================================================

class TestErrorCode(unittest.TestCase):
    """验证 ErrorCode 枚举的完整性（HLD 3.3）。"""

    def test_all_expected_codes_exist(self):
        expected = {
            "SUCCESS": 0,
            "INVALID_REQUEST": 1001,
            "UNAUTHORIZED": 1002,
            "FORBIDDEN": 1003,
            "NOT_FOUND": 1004,
            "FILE_TOO_LARGE": 2001,
            "INVALID_FILE_TYPE": 2002,
            "DUPLICATE_DOCUMENT": 2003,
            "DOCUMENT_PROCESSING_FAILED": 2004,
            "DOCUMENT_NOT_READY": 2005,
            "LLM_API_ERROR": 3001,
            "LLM_TIMEOUT": 3002,
            "LLM_RESPONSE_PARSE_ERROR": 3003,
            "RETRIEVAL_FAILED": 4001,
            "CACHE_ERROR": 4002,
            "GPU_OVERLOAD": 5001,
            "SYSTEM_OVERLOAD": 5002,
            "INTERNAL_ERROR": 9999,
        }
        for name, code in expected.items():
            member = getattr(ErrorCode, name, None)
            assert member is not None, f"ErrorCode.{name} is missing"
            assert member.value == code, (
                f"ErrorCode.{name} expected {code}, got {member.value}"
            )

    def test_no_unexpected_codes(self):
        """确保没有超出规范的额外错误码。"""
        expected_names = {
            "SUCCESS", "INVALID_REQUEST", "UNAUTHORIZED", "FORBIDDEN",
            "NOT_FOUND", "FILE_TOO_LARGE", "INVALID_FILE_TYPE",
            "DUPLICATE_DOCUMENT", "DOCUMENT_PROCESSING_FAILED",
            "DOCUMENT_NOT_READY", "LLM_API_ERROR", "LLM_TIMEOUT",
            "LLM_RESPONSE_PARSE_ERROR", "RETRIEVAL_FAILED", "CACHE_ERROR",
            "GPU_OVERLOAD", "SYSTEM_OVERLOAD", "INTERNAL_ERROR",
        }
        actual_names = set(ErrorCode.__members__.keys())
        assert actual_names == expected_names

    def test_error_code_is_int_enum(self):
        assert issubclass(ErrorCode, int)
        assert ErrorCode.SUCCESS == 0
        assert ErrorCode.INTERNAL_ERROR > ErrorCode.SUCCESS


# ============================================================
# ESParentChunkDocument
# ============================================================

class TestESParentChunkDocument(unittest.TestCase):
    """验证 ES 父块文档 Schema。"""

    def test_default_values(self):
        doc = ESParentChunkDocument(
            doc_id="doc_a1b2c3d4e5f6a7b8",
            parent_chunk_id="doc_a1b2c3d4e5f6a7b8_p0",
            text="文本内容",
            headings_context="第一节",
            page_range=(1, 3),
            token_count=512,
            project_id="proj_001",
        )
        assert doc.chunk_type == "text"
        assert doc.company == ""
        assert doc.fiscal_year == 0
        assert doc.doc_title == ""
        assert doc.doc_version == 1
        assert doc.page_num == 0
        assert doc.created_at == ""

    def test_full_document(self):
        doc = ESParentChunkDocument(
            doc_id="doc_a1b2c3d4e5f6a7b8",
            parent_chunk_id="doc_a1b2c3d4e5f6a7b8_p2",
            text="文本内容" * 100,
            headings_context="## 第二节",
            page_range=(5, 7),
            token_count=1024,
            chunk_type="table",
            project_id="proj_001",
            company="测试公司",
            fiscal_year=2024,
            doc_title="年报2024",
            doc_version=2,
            page_num=6,
            created_at="2026-07-30T00:00:00",
        )
        data = doc.model_dump()
        assert data["chunk_type"] == "table"
        assert data["fiscal_year"] == 2024


# ============================================================
# MilvusChildChunkSchema
# ============================================================

class TestMilvusChildChunkSchema(unittest.TestCase):
    """验证 Milvus 子块向量 Schema。"""

    def test_valid_schema(self):
        chunk = MilvusChildChunkSchema(
            id=1,
            child_chunk_id="doc_a1b2c3d4e5f6a7b8_c0",
            parent_chunk_id="doc_a1b2c3d4e5f6a7b8_p0",
            doc_id="doc_a1b2c3d4e5f6a7b8",
            embedding=[0.1] * 1024,
            chunk_type="text",
            page_num=1,
            fiscal_year=2024,
            company_id="company_001",
            project_id="proj_001",
            token_count=256,
        )
        assert chunk.doc_version == 1
        assert len(chunk.embedding) == 1024

    def test_chunk_type_enum_values(self):
        for ctype in ("text", "table", "figure"):
            chunk = MilvusChildChunkSchema(
                id=1,
                child_chunk_id=f"doc_a1b2c3d4e5f6a7b8_c0_{ctype}",
                parent_chunk_id="doc_a1b2c3d4e5f6a7b8_p0",
                doc_id="doc_a1b2c3d4e5f6a7b8",
                embedding=[0.1] * 1024,
                chunk_type=ctype,
                page_num=1,
                fiscal_year=2024,
                company_id="company_001",
                project_id="proj_001",
                token_count=256,
            )
            assert chunk.chunk_type == ctype

    def test_invalid_chunk_type_rejected(self):
        with self.assertRaises(ValidationError):
            MilvusChildChunkSchema(
                id=1,
                child_chunk_id="doc_a1b2c3d4e5f6a7b8_c0",
                parent_chunk_id="doc_a1b2c3d4e5f6a7b8_p0",
                doc_id="doc_a1b2c3d4e5f6a7b8",
                embedding=[0.1] * 1024,
                chunk_type="invalid",
                page_num=1,
                fiscal_year=2024,
                company_id="company_001",
                project_id="proj_001",
                token_count=256,
            )


# ============================================================
# MinerUOutput 嵌套模型
# ============================================================

class TestMinerUSchemas(unittest.TestCase):
    """验证 MinerU 输出的嵌套模型结构。"""

    def test_section_creation(self):
        section = MinerUSection(
            title="第一节 公司概况",
            level=1,
            text="这是公司概况的文本内容。",
            page_start=1,
            page_end=3,
        )
        assert section.level == 1
        assert section.tables == []
        assert section.figures == []

    def test_section_level_range(self):
        """验证 MinerUSection.level 必须在 1-6 之间。"""
        s1 = MinerUSection(title="H1", level=1, text="text", page_start=1, page_end=1)
        assert s1.level == 1

        s6 = MinerUSection(title="H6", level=6, text="text", page_start=1, page_end=1)
        assert s6.level == 6

        with self.assertRaises(ValidationError):
            MinerUSection(title="H0", level=0, text="text", page_start=1, page_end=1)

        with self.assertRaises(ValidationError):
            MinerUSection(title="H7", level=7, text="text", page_start=1, page_end=1)

    def test_table_with_header_context(self):
        table = MinerUTable(
            table_id="table_001",
            page_num=5,
            html="<table><tr><td>A</td></tr></table>",
            markdown="| A |\n|---|",
            caption="表1: 财务指标",
            header_context="合并利润表",
        )
        assert table.header_context == "合并利润表"

    def test_figure_defaults(self):
        fig = MinerUFigure(figure_id="fig_001", page_num=3)
        assert fig.caption == ""
        assert fig.ocr_text == ""
        assert fig.bbox == (0, 0, 0, 0)

    def test_full_mineru_output(self):
        """验证完整的 MinerUOutput 嵌套结构。"""
        section = MinerUSection(
            title="第一节",
            level=1,
            text="文本内容",
            page_start=1,
            page_end=2,
            tables=[MinerUTable(
                table_id="t1", page_num=1,
                html="<table></table>", markdown="|...|",
            )],
            figures=[MinerUFigure(figure_id="f1", page_num=1, caption="图1")],
        )
        output = MinerUOutput(
            doc_id="doc_a1b2c3d4e5f6a7b8",
            title="年度报告",
            sections=[section],
            tables=[MinerUTable(
                table_id="t1", page_num=1,
                html="<table></table>", markdown="|...|",
            )],
            figures=[MinerUFigure(figure_id="f1", page_num=1)],
            headings=[{"title": "第一节", "level": 1, "page_num": 1}],
            page_count=120,
            metadata={"company": "测试公司", "fiscal_year": 2024},
        )
        assert len(output.sections) == 1
        assert len(output.tables) == 1
        assert len(output.figures) == 1
        assert output.page_count == 120
        assert output.metadata["company"] == "测试公司"

    def test_mineru_output_serialization(self):
        output = MinerUOutput(
            doc_id="doc_a1b2c3d4e5f6a7b8",
            title="测试报告",
            page_count=10,
        )
        data = output.model_dump()
        assert data["sections"] == []
        assert data["tables"] == []
        assert data["figures"] == []


# ============================================================
# PromptContext
# ============================================================

class TestPromptContext(unittest.TestCase):
    """验证 PromptContext 的字段与序列化行为。"""

    def test_default_values(self):
        ctx = PromptContext()
        assert ctx.query == ""
        assert ctx.user_role == "financial_analyst"
        assert ctx.batch_budget_tokens == 1800
        assert ctx.max_output_tokens == 4096
        assert ctx.entity_list == []
        assert ctx.suggested_questions == []

    def test_full_context_creation(self):
        ctx = PromptContext(
            query="2024年净利润是多少？",
            user_role="financial_analyst",
            doc_name="年报2024.pdf",
            company_name="测试公司",
            fiscal_year=2024,
            retrieval_context="<context>文本</context>",
            conversation_history="对话历史",
            graph_context="社区摘要",
            visual_context="图表描述",
            entity_list=["贵州茅台", "2024"],
            batch_budget_tokens=2000,
            max_output_tokens=8192,
            rejection_reason="",
            suggested_questions=["毛利率是多少？", "同比变化如何？"],
        )
        assert ctx.query == "2024年净利润是多少？"
        assert ctx.fiscal_year == 2024

    def test_retry_mode_not_in_serialization(self):
        """验证 _retry_mode (PrivateAttr) 不参与序列化。"""
        ctx = PromptContext(query="test")
        data = ctx.model_dump()
        assert "_retry_mode" not in data
        assert "retry_mode" not in data

    def test_retry_mode_not_in_json(self):
        """验证 _retry_mode 不出现在 JSON 输出中。"""
        ctx = PromptContext(query="test")
        json_str = ctx.model_dump_json()
        data = json.loads(json_str)
        assert "_retry_mode" not in data
        assert "retry_mode" not in data

    def test_retry_mode_accessible(self):
        """验证 _retry_mode 仍可在 Python 代码中访问（但不序列化）。"""
        ctx = PromptContext(query="test")
        assert ctx._retry_mode is False
        ctx._retry_mode = True
        assert ctx._retry_mode is True
        # After modification, still not in serialization
        data = ctx.model_dump()
        assert "_retry_mode" not in data

    def test_fiscal_year_optional(self):
        ctx = PromptContext(query="test", fiscal_year=None)
        data = ctx.model_dump()
        assert data["fiscal_year"] is None

        ctx2 = PromptContext(query="test", fiscal_year=2024)
        assert ctx2.fiscal_year == 2024


# ============================================================
# 跨模块一致性
# ============================================================

class TestCrossModuleConsistency(unittest.TestCase):
    """验证跨模块的关键一致性问题。"""

    def test_doc_id_regex_matches_spec(self):
        """DocIdSchema 正则严格匹配 ^doc_[a-f0-9]{16}$"""
        valid = "doc_a1b2c3d4e5f6a7b8"
        schema = DocIdSchema(doc_id=valid)
        assert schema.doc_id == valid

        valid_exact = "doc_" + "a" * 16
        schema2 = DocIdSchema(doc_id=valid_exact)
        assert schema2.doc_id == valid_exact

    def test_chat_query_request_max_length(self):
        """ChatQueryRequest.question max_length 精确为 2000。"""
        question = "x" * 2000
        req = ChatQueryRequest(
            session_id="sess_001",
            question=question,
            project_id="proj_001",
        )
        assert len(req.question) == 2000

        with self.assertRaises(ValidationError):
            ChatQueryRequest(
                session_id="sess_001",
                question="x" * 2001,
                project_id="proj_001",
            )

    def test_health_response_literal(self):
        """overall 字段仅接受 3 个合法值。"""
        valid_vals = {"healthy", "degraded", "unhealthy"}
        for v in valid_vals:
            hr = HealthResponse(
                overall=v,
                components=[],
                system_memory_pct=0.0,
                gpu_vram_used_mb=0.0,
                gpu_vram_total_mb=0.0,
                disk_free_gb=0.0,
            )
            assert hr.overall == v
