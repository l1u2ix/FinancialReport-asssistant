"""
DocumentService 领域服务单元测试。

覆盖范围:
- DocId.generate  格式与唯一性
- ContentFingerprint.from_bytes 确定性
- upload: PDF 校验 / 大小限制 / 去重逻辑 / 正常流程
- get_status: 各状态加权进度计算
- delete: SOFT_DELETED 标记 + 权限校验
- get_retrievable_docs: COMPLETED 过滤
"""

import re
import uuid
import hashlib
from datetime import datetime

import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from src.domain.services.document_service import (
    # 值对象
    DocId,
    ContentFingerprint,
    DocStatus,
    # 聚合根
    Document,
    # DTO
    UploadResult,
    DocumentStatusVO,
    # 领域服务
    DocumentService,
    # 异常
    InvalidFileTypeError,
    FileTooLargeError,
    DuplicateDocumentError,
    # 协议
    IDocumentRepository,
    IFileStore,
)


# ============================================================
# Fixtures
# ============================================================

@pytest.fixture
def doc_repo() -> AsyncMock:
    """Mock IDocumentRepository，所有方法为 AsyncMock。"""
    repo = AsyncMock(spec=IDocumentRepository)
    repo.list_by_project.return_value = ([], 0)
    repo.get_meta.return_value = None
    return repo


@pytest.fixture
def file_store() -> AsyncMock:
    """Mock IFileStore，所有方法为 AsyncMock。"""
    store = AsyncMock(spec=IFileStore)
    store.save.return_value = "/fake/path/doc_xxxx.pdf"
    return store


@pytest.fixture
def service(doc_repo: AsyncMock, file_store: AsyncMock) -> DocumentService:
    """注入 mock 依赖的 DocumentService 实例。"""
    return DocumentService(doc_repo=doc_repo, file_store=file_store)


@pytest.fixture
def valid_pdf_content() -> bytes:
    """最小有效 PDF 字节（包含 %PDF- 魔术字节）。"""
    return b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\nxref\n0 1\ntrailer\n<<>>\n%%EOF"


@pytest.fixture
def non_pdf_content() -> bytes:
    """非 PDF 文件内容（PNG header）。"""
    return b"\x89PNG\r\n\x1a\nThis is a PNG file"


@pytest.fixture
def sample_project_id() -> str:
    return "proj_test_001"


@pytest.fixture
def sample_user_id() -> str:
    return "user_test_001"


@pytest.fixture
def sample_document(sample_project_id: str, sample_user_id: str) -> Document:
    """构造一个 COMPLETED 状态的测试文档。"""
    return Document(
        doc_id=DocId("doc_a1b2c3d4e5f6a7b8"),
        project_id=sample_project_id,
        user_id=sample_user_id,
        original_filename="test_annual_report.pdf",
        file_size_bytes=1024,
        fingerprint=ContentFingerprint(
            hashlib.sha256(b"%PDF-1.4 test").hexdigest()
        ),
        status=DocStatus.COMPLETED,
        page_count=10,
        title="测试年报 2024",
        company_name="测试公司",
        fiscal_year=2024,
        doc_type="annual_report",
    )


# ============================================================
# DocId 单元测试
# ============================================================

class TestDocId:
    """DocId 值对象测试。"""

    def test_generate_format(self):
        """DocId.generate 输出格式应为 doc_{16 hex chars} 且不含大写。"""
        doc_id = DocId.generate("proj_001", "report.pdf")
        pattern = r"^doc_[0-9a-f]{16}$"
        assert re.match(pattern, str(doc_id)), \
            f"DocId 格式不符合预期: {doc_id}，期望匹配 {pattern}"
        assert str(doc_id) == doc_id.value

    def test_generate_uniqueness(self):
        """连续生成多个 DocId 应全部不同（随机熵保证）。"""
        ids = {DocId.generate("proj_001", "report.pdf") for _ in range(100)}
        assert len(ids) == 100, "DocId.generate 应生成 100 个不同值"

    def test_generate_different_inputs_yield_different_ids(self):
        """不同 project_id 或 filename 应产生不同 DocId。"""
        id1 = DocId.generate("proj_A", "file.pdf")
        id2 = DocId.generate("proj_B", "file.pdf")
        id3 = DocId.generate("proj_A", "other.pdf")
        assert id1 != id2
        assert id1 != id3
        assert id2 != id3

    def test_equality_same_value(self):
        """相同 value 的 DocId 应相等。"""
        a = DocId("doc_abc123")
        b = DocId("doc_abc123")
        assert a == b
        assert hash(a) == hash(b)

    def test_equality_different_value(self):
        """不同 value 的 DocId 应不相等。"""
        a = DocId("doc_abc123")
        b = DocId("doc_def456")
        assert a != b

    def test_equality_non_docid(self):
        """与非 DocId 类型比较应返回 NotImplemented（即 !=）。"""
        a = DocId("doc_abc123")
        assert a != "doc_abc123"
        assert a != 42

    def test_str_conversion(self):
        """str(DocId) 应返回 value。"""
        doc_id = DocId("doc_test")
        assert str(doc_id) == "doc_test"

    def test_hash_consistency(self):
        """相同 value 的 DocId hash 应相同，可用于 set/dict。"""
        a = DocId("doc_xyz")
        b = DocId("doc_xyz")
        s = {a}
        assert b in s


class TestContentFingerprint:
    """ContentFingerprint 值对象测试。"""

    def test_from_bytes_deterministic(self):
        """相同输入应产生相同指纹。"""
        data = b"hello world " * 100
        fp1 = ContentFingerprint.from_bytes(data)
        fp2 = ContentFingerprint.from_bytes(data)
        assert fp1 == fp2
        assert fp1.sha256 == fp2.sha256

    def test_from_bytes_different_inputs(self):
        """不同输入应产生不同指纹。"""
        fp1 = ContentFingerprint.from_bytes(b"content A")
        fp2 = ContentFingerprint.from_bytes(b"content B")
        assert fp1 != fp2

    def test_sha256_format(self):
        """指纹应为 64 位十六进制字符串。"""
        fp = ContentFingerprint.from_bytes(b"test")
        assert len(fp.sha256) == 64
        assert re.match(r"^[0-9a-f]{64}$", fp.sha256), \
            f"指纹格式不正确: {fp.sha256}"

    def test_known_hash(self):
        """验证已知输入的 SHA-256 哈希值。"""
        fp = ContentFingerprint.from_bytes(b"test")
        expected = hashlib.sha256(b"test").hexdigest()
        assert fp.sha256 == expected


# ============================================================
# Document 聚合根测试
# ============================================================

class TestDocument:
    """Document 聚合根测试。"""

    def test_is_retrievable_completed(self, sample_document: Document):
        """COMPLETED 状态的文档应可检索。"""
        assert sample_document.is_retrievable is True

    def test_is_retrievable_other_statuses(self, sample_document: Document):
        """非 COMPLETED 状态的文档不可检索。"""
        non_retrievable = [
            DocStatus.UPLOADED,
            DocStatus.QUEUED,
            DocStatus.PARSING,
            DocStatus.CHUNKING,
            DocStatus.INDEXING,
            DocStatus.FAILED,
            DocStatus.REPAIRING,
            DocStatus.SOFT_DELETED,
        ]
        for status in non_retrievable:
            sample_document.status = status
            assert sample_document.is_retrievable is False, \
                f"状态 {status} 不应可检索"

    def test_default_status_is_uploaded(self):
        """新 Document 默认状态应为 UPLOADED。"""
        doc = Document(
            doc_id=DocId("doc_test"),
            project_id="proj_001",
            user_id="user_001",
            original_filename="report.pdf",
            file_size_bytes=100,
            fingerprint=ContentFingerprint("a" * 64),
        )
        assert doc.status == DocStatus.UPLOADED

    def test_default_uploaded_at(self):
        """uploaded_at 应自动填充当前时间。"""
        before = datetime.utcnow()
        doc = Document(
            doc_id=DocId("doc_test"),
            project_id="proj_001",
            user_id="user_001",
            original_filename="report.pdf",
            file_size_bytes=100,
            fingerprint=ContentFingerprint("a" * 64),
        )
        after = datetime.utcnow()
        assert before <= doc.uploaded_at <= after


# ============================================================
# DocumentService.upload 测试
# ============================================================

class TestUpload:
    """DocumentService.upload 方法测试。"""

    async def test_valid_pdf_upload(
        self,
        service: DocumentService,
        doc_repo: AsyncMock,
        file_store: AsyncMock,
        valid_pdf_content: bytes,
        sample_project_id: str,
        sample_user_id: str,
    ):
        """上传有效 PDF 时应成功返回 UploadResult。"""
        doc_repo.list_by_project.return_value = ([], 0)

        result = await service.upload(
            project_id=sample_project_id,
            user_id=sample_user_id,
            filename="annual_report_2024.pdf",
            content=valid_pdf_content,
        )

        # 验证返回值类型
        assert isinstance(result, UploadResult)
        assert isinstance(result.doc_id, DocId)
        assert isinstance(result.fingerprint, ContentFingerprint)
        assert isinstance(result.task_chain_id, str)
        assert result.is_duplicate is False

        # 验证 doc_id 格式
        assert re.match(r"^doc_[0-9a-f]{16}$", str(result.doc_id))

        # 验证 task_chain_id 是合法 UUID
        uuid.UUID(result.task_chain_id)

        # 验证调用了 file_store.save
        file_store.save.assert_awaited_once()
        call_args = file_store.save.call_args
        assert call_args[0][0] == result.doc_id
        assert call_args[0][1] == valid_pdf_content
        assert call_args[0][2] == "annual_report_2024.pdf"

        # 验证调用了 doc_repo.save_meta
        doc_repo.save_meta.assert_awaited_once()
        saved_doc = doc_repo.save_meta.call_args[0][0]
        assert isinstance(saved_doc, Document)
        assert saved_doc.doc_id == result.doc_id
        assert saved_doc.project_id == sample_project_id
        assert saved_doc.user_id == sample_user_id
        assert saved_doc.original_filename == "annual_report_2024.pdf"
        assert saved_doc.file_size_bytes == len(valid_pdf_content)
        assert saved_doc.status == DocStatus.UPLOADED

    async def test_reject_non_pdf(
        self,
        service: DocumentService,
        non_pdf_content: bytes,
        sample_project_id: str,
        sample_user_id: str,
    ):
        """上传非 PDF 文件应抛出 InvalidFileTypeError。"""
        with pytest.raises(InvalidFileTypeError) as exc_info:
            await service.upload(
                project_id=sample_project_id,
                user_id=sample_user_id,
                filename="image.png",
                content=non_pdf_content,
            )
        assert "仅接受 PDF" in str(exc_info.value)

    async def test_reject_pdf_without_magic_bytes(
        self,
        service: DocumentService,
        sample_project_id: str,
        sample_user_id: str,
    ):
        """即使文件名为 .pdf，缺少 %PDF- 魔术字节也应拒绝。"""
        fake_pdf = b"This is not a real PDF file"
        with pytest.raises(InvalidFileTypeError):
            await service.upload(
                project_id=sample_project_id,
                user_id=sample_user_id,
                filename="fake.pdf",
                content=fake_pdf,
            )

    async def test_reject_oversized_file(
        self,
        service: DocumentService,
        doc_repo: AsyncMock,
        sample_project_id: str,
        sample_user_id: str,
    ):
        """文件大小超过 100MB 应抛出 FileTooLargeError。"""
        huge_content = b"%PDF-1.4\n" + b"x" * (DocumentService.MAX_FILE_SIZE + 1)

        with pytest.raises(FileTooLargeError) as exc_info:
            await service.upload(
                project_id=sample_project_id,
                user_id=sample_user_id,
                filename="huge_report.pdf",
                content=huge_content,
            )
        assert "100" in str(exc_info.value)

        # 验证没有进行后续存储操作
        doc_repo.save_meta.assert_not_awaited()

    async def test_accept_file_at_exact_limit(
        self,
        service: DocumentService,
        doc_repo: AsyncMock,
        file_store: AsyncMock,
        sample_project_id: str,
        sample_user_id: str,
    ):
        """恰好 100MB 的文件应被接受。"""
        doc_repo.list_by_project.return_value = ([], 0)
        exact_limit_content = b"%PDF-1.4\n" + b"x" * (
            DocumentService.MAX_FILE_SIZE - len(b"%PDF-1.4\n")
        )

        result = await service.upload(
            project_id=sample_project_id,
            user_id=sample_user_id,
            filename="exact_limit.pdf",
            content=exact_limit_content,
        )
        assert result is not None
        doc_repo.save_meta.assert_awaited_once()

    async def test_deduplication_rejects_identical_fingerprint(
        self,
        service: DocumentService,
        doc_repo: AsyncMock,
        valid_pdf_content: bytes,
        sample_project_id: str,
        sample_user_id: str,
    ):
        """相同内容的文档应触发去重，抛出 DuplicateDocumentError。"""
        # 计算将要产生的指纹
        fingerprint = ContentFingerprint.from_bytes(valid_pdf_content)

        # 构造一个已存在的文档，指纹相同
        existing_doc = Document(
            doc_id=DocId("doc_existing123456"),
            project_id=sample_project_id,
            user_id="other_user",
            original_filename="already_uploaded.pdf",
            file_size_bytes=len(valid_pdf_content),
            fingerprint=fingerprint,
        )
        doc_repo.list_by_project.return_value = ([existing_doc], 1)

        with pytest.raises(DuplicateDocumentError) as exc_info:
            await service.upload(
                project_id=sample_project_id,
                user_id=sample_user_id,
                filename="duplicate_report.pdf",
                content=valid_pdf_content,
            )
        assert "重复" in str(exc_info.value)
        assert "already_uploaded" in str(exc_info.value)

        # 去重命中后不应执行 store 和 save_meta
        file_store_arg = None
        # 确认 save_meta 没被调用
        doc_repo.save_meta.assert_not_awaited()

    async def test_no_dedup_when_fingerprints_different(
        self,
        service: DocumentService,
        doc_repo: AsyncMock,
        file_store: AsyncMock,
        valid_pdf_content: bytes,
        sample_project_id: str,
        sample_user_id: str,
    ):
        """不同内容的文档不应被去重拦截。"""
        # 构造一个不同指纹的已有文档
        existing_doc = Document(
            doc_id=DocId("doc_existing123456"),
            project_id=sample_project_id,
            user_id="other_user",
            original_filename="other_report.pdf",
            file_size_bytes=500,
            fingerprint=ContentFingerprint.from_bytes(b"completely different content"),
        )
        doc_repo.list_by_project.return_value = ([existing_doc], 1)

        result = await service.upload(
            project_id=sample_project_id,
            user_id=sample_user_id,
            filename="new_report.pdf",
            content=valid_pdf_content,
        )
        assert result is not None
        doc_repo.save_meta.assert_awaited_once()


# ============================================================
# DocumentService.get_status 测试
# ============================================================

class TestGetStatus:
    """DocumentService.get_status 方法测试。"""

    @pytest.mark.parametrize("status, expected_pct, expected_stage", [
        (DocStatus.UPLOADED,      0.0,   "文件已上传"),
        (DocStatus.QUEUED,        0.0,   "排队等待中"),
        (DocStatus.PARSING,      60.0,   "PDF解析中..."),
        (DocStatus.CHUNKING,     75.0,   "向量化中..."),
        (DocStatus.INDEXING,    100.0,   "索引构建中..."),
        (DocStatus.COMPLETED,   100.0,   "完成"),
        (DocStatus.FAILED,        0.0,   "处理失败"),
        (DocStatus.REPAIRING,     0.0,   "修复中..."),
        (DocStatus.SOFT_DELETED,  0.0,   "已删除"),
    ])
    async def test_progress_for_each_status(
        self,
        service: DocumentService,
        doc_repo: AsyncMock,
        status: DocStatus,
        expected_pct: float,
        expected_stage: str,
    ):
        """各状态应返回正确的加权进度与阶段文本。"""
        doc = Document(
            doc_id=DocId("doc_progress_test01"),
            project_id="proj_x",
            user_id="user_x",
            original_filename="test.pdf",
            file_size_bytes=100,
            fingerprint=ContentFingerprint("a" * 64),
            status=status,
            error_message="some error" if status == DocStatus.FAILED else "",
            graph_quality_score=0.85 if status == DocStatus.COMPLETED else 0.0,
        )
        doc_repo.get_meta.return_value = doc

        vo = await service.get_status(DocId("doc_progress_test01"))

        assert isinstance(vo, DocumentStatusVO)
        assert vo.doc_id == "doc_progress_test01"
        assert vo.status == status
        assert vo.progress_pct == expected_pct, \
            f"状态 {status}: 期望进度 {expected_pct}, 实际 {vo.progress_pct}"
        assert vo.current_stage == expected_stage, \
            f"状态 {status}: 期望阶段 '{expected_stage}', 实际 '{vo.current_stage}'"

        # 验证 error_message 和 graph_quality_score 穿透
        if status == DocStatus.FAILED:
            assert vo.error_message == "some error"
        if status == DocStatus.COMPLETED:
            assert vo.graph_quality_score == 0.85

    async def test_get_status_not_found(
        self,
        service: DocumentService,
        doc_repo: AsyncMock,
    ):
        """查询不存在的文档应抛出 LookupError。"""
        doc_repo.get_meta.return_value = None
        with pytest.raises(LookupError) as exc_info:
            await service.get_status(DocId("doc_nonexistent"))
        assert "不存在" in str(exc_info.value)

    async def test_get_status_returns_error_message(
        self,
        service: DocumentService,
        doc_repo: AsyncMock,
    ):
        """FAILED 状态的 error_message 应正确返回。"""
        doc = Document(
            doc_id=DocId("doc_failed"),
            project_id="proj_x",
            user_id="user_x",
            original_filename="corrupt.pdf",
            file_size_bytes=100,
            fingerprint=ContentFingerprint("b" * 64),
            status=DocStatus.FAILED,
            error_message="MinerU 解析超时",
        )
        doc_repo.get_meta.return_value = doc

        vo = await service.get_status(DocId("doc_failed"))
        assert vo.error_message == "MinerU 解析超时"
        assert vo.progress_pct == 0.0
        assert vo.current_stage == "处理失败"


# ============================================================
# DocumentService.delete 测试
# ============================================================

class TestDelete:
    """DocumentService.delete 方法测试。"""

    async def test_delete_calls_soft_delete(
        self,
        service: DocumentService,
        doc_repo: AsyncMock,
        sample_document: Document,
        sample_user_id: str,
    ):
        """delete 应调用 doc_repo.soft_delete。"""
        doc_repo.get_meta.return_value = sample_document

        await service.delete(sample_document.doc_id, sample_user_id)

        doc_repo.soft_delete.assert_awaited_once_with(sample_document.doc_id)

    async def test_delete_not_found(
        self,
        service: DocumentService,
        doc_repo: AsyncMock,
    ):
        """删除不存在的文档应抛出 LookupError。"""
        doc_repo.get_meta.return_value = None
        with pytest.raises(LookupError):
            await service.delete(DocId("doc_nonexistent"), "user_x")

        doc_repo.soft_delete.assert_not_awaited()

    async def test_delete_wrong_user(
        self,
        service: DocumentService,
        doc_repo: AsyncMock,
        sample_document: Document,
    ):
        """非文档所有者删除应抛出 PermissionError。"""
        doc_repo.get_meta.return_value = sample_document

        with pytest.raises(PermissionError) as exc_info:
            await service.delete(sample_document.doc_id, "another_user")
        assert "无权删除" in str(exc_info.value)

        doc_repo.soft_delete.assert_not_awaited()


# ============================================================
# DocumentService.get_retrievable_docs 测试
# ============================================================

class TestGetRetrievableDocs:
    """DocumentService.get_retrievable_docs 方法测试。"""

    async def test_filters_completed_only(
        self,
        service: DocumentService,
        doc_repo: AsyncMock,
        sample_project_id: str,
    ):
        """应只返回 COMPLETED 状态的文档。"""
        completed_doc = Document(
            doc_id=DocId("doc_completed_aaaaaa"),
            project_id=sample_project_id,
            user_id="user_x",
            original_filename="completed.pdf",
            file_size_bytes=100,
            fingerprint=ContentFingerprint("c" * 64),
            status=DocStatus.COMPLETED,
        )
        uploading_doc = Document(
            doc_id=DocId("doc_uploading_bbbbbb"),
            project_id=sample_project_id,
            user_id="user_x",
            original_filename="uploading.pdf",
            file_size_bytes=100,
            fingerprint=ContentFingerprint("d" * 64),
            status=DocStatus.PARSING,
        )
        failed_doc = Document(
            doc_id=DocId("doc_failed_cccccc"),
            project_id=sample_project_id,
            user_id="user_x",
            original_filename="failed.pdf",
            file_size_bytes=100,
            fingerprint=ContentFingerprint("e" * 64),
            status=DocStatus.FAILED,
        )

        doc_repo.list_by_project.return_value = (
            [completed_doc, uploading_doc, failed_doc],
            3,
        )

        results = await service.get_retrievable_docs(sample_project_id)

        assert len(results) == 1
        assert results[0].doc_id == DocId("doc_completed_aaaaaa")
        assert results[0].is_retrievable is True

    async def test_empty_project(
        self,
        service: DocumentService,
        doc_repo: AsyncMock,
        sample_project_id: str,
    ):
        """空项目应返回空列表。"""
        doc_repo.list_by_project.return_value = ([], 0)

        results = await service.get_retrievable_docs(sample_project_id)
        assert results == []

    async def test_no_completed_docs(
        self,
        service: DocumentService,
        doc_repo: AsyncMock,
        sample_project_id: str,
    ):
        """项目中无 COMPLETED 文档时应返回空列表。"""
        docs = [
            Document(
                doc_id=DocId(f"doc_status_{i:02d}"),
                project_id=sample_project_id,
                user_id="user_x",
                original_filename=f"{s}.pdf",
                file_size_bytes=100,
                fingerprint=ContentFingerprint("f" * 64),
                status=s,
            )
            for i, s in enumerate([
                DocStatus.UPLOADED,
                DocStatus.QUEUED,
                DocStatus.PARSING,
                DocStatus.FAILED,
                DocStatus.SOFT_DELETED,
            ])
        ]
        doc_repo.list_by_project.return_value = (docs, len(docs))

        results = await service.get_retrievable_docs(sample_project_id)
        assert results == []


# ============================================================
# 进度计算公式验证
# ============================================================

class TestProgressFormula:
    """验证加权进度公式: parsing×0.6 + chunking×0.15 + indexing×0.25。"""

    def test_weights_sum_to_one(self):
        """三个权重之和应等于 1.0。"""
        total = (
            DocumentService.WEIGHT_PARSING
            + DocumentService.WEIGHT_CHUNKING
            + DocumentService.WEIGHT_INDEXING
        )
        assert total == 1.0, f"权重之和应为 1.0，实际: {total}"

    def test_calculate_progress_classmethod(self):
        """直接调用 _calculate_progress 验证每个阶段的数学结果。"""
        assert DocumentService._calculate_progress(DocStatus.UPLOADED) == 0.0
        assert DocumentService._calculate_progress(DocStatus.QUEUED) == 0.0
        assert DocumentService._calculate_progress(DocStatus.PARSING) == 60.0
        assert DocumentService._calculate_progress(DocStatus.CHUNKING) == 75.0
        assert DocumentService._calculate_progress(DocStatus.INDEXING) == 100.0
        assert DocumentService._calculate_progress(DocStatus.COMPLETED) == 100.0
        assert DocumentService._calculate_progress(DocStatus.FAILED) == 0.0
        assert DocumentService._calculate_progress(DocStatus.REPAIRING) == 0.0
        assert DocumentService._calculate_progress(DocStatus.SOFT_DELETED) == 0.0


# ============================================================
# UploadResult / DocumentStatusVO DTO 测试
# ============================================================

class TestDTOs:
    """DTO 结构测试。"""

    def test_upload_result_defaults(self):
        """UploadResult.is_duplicate 默认为 False。"""
        result = UploadResult(
            doc_id=DocId("doc_test"),
            task_chain_id="chain-001",
            fingerprint=ContentFingerprint("a" * 64),
        )
        assert result.is_duplicate is False

    def test_document_status_vo_defaults(self):
        """DocumentStatusVO 的 error_message 和 graph_quality_score 应有默认值。"""
        vo = DocumentStatusVO(
            doc_id="doc_001",
            status=DocStatus.COMPLETED,
            progress_pct=100.0,
            current_stage="完成",
        )
        assert vo.error_message == ""
        assert vo.graph_quality_score == 0.0
