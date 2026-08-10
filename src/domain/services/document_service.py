"""
DocumentService --- 文档生命周期管理领域服务。

职责:
- 上传校验: MIME 校验 → 指纹去重 → 存储 → 元数据持久化
- 状态查询: 加权进度计算 (parsing × 0.6 + chunking × 0.15 + indexing × 0.25)
- 级联删除: 标记 SOFT_DELETED（异步物理清理由 Celery Worker 处理）
- 可检索文档查询: 返回 COMPLETED 状态的文档列表

参考: LLD §1.2.1（详细设计文档.md 行52-227）
"""

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Protocol, Optional
import hashlib
import uuid


# ============================================================
# 自定义异常
# ============================================================

class InvalidFileTypeError(Exception):
    """文件类型不符合要求（仅接受 PDF）。"""
    pass


class FileTooLargeError(Exception):
    """文件大小超出 100MB 限制。"""
    pass


class DuplicateDocumentError(Exception):
    """文档内容指纹重复，拒绝重复入库。"""
    pass


# ============================================================
# 枚举
# ============================================================

class DocStatus(str, Enum):
    """文档处理状态枚举（对应 Celery 任务状态机）。"""
    UPLOADED     = "uploaded"       # 原始文件已保存
    QUEUED       = "queued"         # 已入 Celery 队列，待分配 Worker
    PARSING      = "parsing"        # MinerU 解析中（GPU 按需区占用）
    CHUNKING     = "chunking"       # 切片 + Embedding 生成中
    INDEXING     = "indexing"       # ES + Milvus + Neo4j 索引入库中
    COMPLETED    = "completed"      # 全链路完成，可检索
    FAILED       = "failed"         # 处理失败，需人工介入
    REPAIRING    = "repairing"      # admin_repair 脚本重建中
    SOFT_DELETED = "soft_deleted"   # 用户删除，待物理清理


# ============================================================
# 值对象（Value Objects）
# ============================================================

@dataclass(frozen=True)
class DocId:
    """全链路主键值对象。不可变。

    格式: doc_{sha256[:16]}
    贯穿 ES、Milvus、Neo4j、FileStore 所有存储层（HLD §4.4）。
    """
    value: str

    @staticmethod
    def generate(project_id: str, filename: str) -> "DocId":
        """基于 project_id + filename + 随机熵生成唯一 DocId。

        流程:
          1. 拼接原始素材: {project_id}:{filename}:{uuid4[:12]}
          2. SHA-256 哈希取前 16 字符
          3. 添加 doc_ 前缀
        """
        raw = f"{project_id}:{filename}:{uuid.uuid4().hex[:12]}"
        doc_hash = hashlib.sha256(raw.encode()).hexdigest()[:16]
        return DocId(f"doc_{doc_hash}")

    def __str__(self) -> str:
        return self.value

    def __eq__(self, other) -> bool:
        if isinstance(other, DocId):
            return self.value == other.value
        return NotImplemented

    def __hash__(self) -> int:
        return hash(self.value)


@dataclass(frozen=True)
class ContentFingerprint:
    """内容指纹（SHA-256），防重复入库（HLD §2.3.7）。"""
    sha256: str

    @staticmethod
    def from_bytes(data: bytes) -> "ContentFingerprint":
        """对原始字节数据计算 SHA-256 指纹。"""
        return ContentFingerprint(hashlib.sha256(data).hexdigest())


# ============================================================
# 仓储接口（Repository Pattern，面向接口编程）
# ============================================================

class IDocumentRepository(Protocol):
    """文档元数据持久化接口。"""
    async def save_meta(self, doc: "Document") -> None: ...
    async def get_meta(self, doc_id: DocId) -> Optional["Document"]: ...
    async def update_status(self, doc_id: DocId, status: DocStatus, error_msg: str = "") -> None: ...
    async def list_by_project(self, project_id: str, page: int, page_size: int) -> tuple[list["Document"], int]: ...
    async def soft_delete(self, doc_id: DocId) -> None: ...


class IFileStore(Protocol):
    """原始文件存储接口。"""
    async def save(self, doc_id: DocId, content: bytes, filename: str) -> str: ...
    async def read(self, doc_id: DocId) -> Optional[bytes]: ...
    async def delete(self, doc_id: DocId) -> None: ...


# ============================================================
# 聚合根（Aggregate Root）
# ============================================================

@dataclass
class Document:
    """文档聚合根——封装文档全生命周期状态。"""
    doc_id: DocId
    project_id: str
    user_id: str
    original_filename: str
    file_size_bytes: int
    fingerprint: ContentFingerprint
    status: DocStatus = DocStatus.UPLOADED
    # 解析结果元数据（MinerU 完成回写）
    page_count: int = 0
    title: str = ""
    company_name: str = ""       # 来源: {{ doc_metadata.company_name }} HLD §8.3.3
    fiscal_year: int = 0         # 来源: {{ doc_metadata.fiscal_year }}
    doc_type: str = ""           # annual_report | research_note | prospectus
    # 索引统计（回写）
    parent_chunk_count: int = 0
    child_chunk_count: int = 0
    graph_entity_count: int = 0
    graph_quality_score: float = 0.0  # 实体抽取覆盖率（HLD §8.3.3 兜底）
    # 时间戳
    uploaded_at: datetime = field(default_factory=datetime.utcnow)
    completed_at: Optional[datetime] = None
    error_message: str = ""

    @property
    def is_retrievable(self) -> bool:
        """只有 COMPLETED 状态的文档参与检索。"""
        return self.status == DocStatus.COMPLETED


# ============================================================
# 数据传输对象（DTO）
# ============================================================

@dataclass
class UploadResult:
    """上传操作结果。"""
    doc_id: DocId
    task_chain_id: str  # Celery chain 的根 task_id，供前端轮询进度
    fingerprint: ContentFingerprint
    is_duplicate: bool = False


@dataclass
class DocumentStatusVO:
    """前端展示用文档状态视图对象。"""
    doc_id: str
    status: DocStatus
    progress_pct: float       # 0.0 - 100.0，各阶段加权估算
    current_stage: str        # "PDF解析中..." / "向量化中..." / "完成"
    error_message: str = ""
    graph_quality_score: float = 0.0


# ============================================================
# 领域服务（Domain Service）
# ============================================================

class DocumentService:
    """
    文档生命周期编排服务。

    职责:
      - upload:   上传校验 → 指纹去重 → 存储文件 → 保存元数据 → 返回 UploadResult
      - get_status:  加权进度查询（供 WebSocket 推送 + 轮询接口）
      - delete:      标记 SOFT_DELETED（异步物理清理由 Celery Worker 处理）
      - get_retrievable_docs: 查询项目中所有 COMPLETED 状态的文档

    不负责: 解析、切片、索引（由 Celery Worker 执行）。
    """

    # --- 上传约束 ---
    MAX_FILE_SIZE   = 100 * 1024 * 1024   # 100 MB
    PDF_SIGNATURE   = b"%PDF-"            # PDF 文件魔术字节

    # --- 进度权重（LLD 要求加权公式） ---
    WEIGHT_PARSING  = 0.60
    WEIGHT_CHUNKING = 0.15
    WEIGHT_INDEXING = 0.25

    def __init__(
        self,
        doc_repo: IDocumentRepository,
        file_store: IFileStore,
    ) -> None:
        """依赖注入：通过 FastAPI Depends 在路由层组装。"""
        self._doc_repo  = doc_repo
        self._file_store = file_store

    # ----------------------------------------------------------
    # 核心方法
    # ----------------------------------------------------------

    async def upload(
        self,
        project_id: str,
        user_id: str,
        filename: str,
        content: bytes,
    ) -> UploadResult:
        """
        文档上传入口。

        步骤:
          1. MIME 校验  —— 仅接受 PDF（魔术字节 %PDF-）
          2. 大小校验  —— 上限 100 MB
          3. 生成 DocId —— SHA-256 前 16 字符
          4. 指纹计算  —— ContentFingerprint.from_bytes
          5. 去重检查  —— 遍历项目下现有文档，比对指纹
          6. 存储文件  —— 委托 IFileStore
          7. 保存元数据 —— 委托 IDocumentRepository
          8. 返回结果  —— UploadResult（含 Celery 任务链 ID）

        Raises:
            InvalidFileTypeError:  非 PDF 文件
            FileTooLargeError:     文件大小超出 100 MB
            DuplicateDocumentError: 内容指纹重复
        """
        # 1. MIME 校验
        if not content.startswith(self.PDF_SIGNATURE):
            raise InvalidFileTypeError(
                f"仅接受 PDF 文件，不支持的文件类型: {filename}"
            )

        # 2. 大小校验
        actual_size = len(content)
        if actual_size > self.MAX_FILE_SIZE:
            raise FileTooLargeError(
                f"文件大小 {actual_size:,} 字节超出限制 "
                f"{self.MAX_FILE_SIZE:,} 字节 (100 MB)"
            )

        # 3. 生成 DocId
        doc_id = DocId.generate(project_id, filename)

        # 4. 计算内容指纹
        fingerprint = ContentFingerprint.from_bytes(content)

        # 5. 去重检查（同项目内相同指纹视为重复）
        existing_docs, _ = await self._doc_repo.list_by_project(
            project_id, page=1, page_size=10_000
        )
        for existing in existing_docs:
            if existing.fingerprint == fingerprint:
                raise DuplicateDocumentError(
                    f"文档内容重复，已存在文档: {existing.doc_id} "
                    f"({existing.original_filename})"
                )

        # 6. 保存原始文件
        await self._file_store.save(doc_id, content, filename)

        # 7. 保存元数据
        document = Document(
            doc_id=doc_id,
            project_id=project_id,
            user_id=user_id,
            original_filename=filename,
            file_size_bytes=actual_size,
            fingerprint=fingerprint,
        )
        await self._doc_repo.save_meta(document)

        # 8. 生成 Celery 任务链根 ID（前端用于轮询进度）
        task_chain_id = str(uuid.uuid4())

        return UploadResult(
            doc_id=doc_id,
            task_chain_id=task_chain_id,
            fingerprint=fingerprint,
        )

    async def get_status(self, doc_id: DocId) -> DocumentStatusVO:
        """
        查询文档处理进度（供 WebSocket 推送 + 轮询接口）。

        加权公式:
            progress_pct = parsing   × 0.60
                         + chunking  × 0.15
                         + indexing  × 0.25

        状态映射:
            UPLOADED   →   0%     "文件已上传"
            QUEUED     →   0%     "排队等待中"
            PARSING    →  60%     "PDF解析中..."
            CHUNKING   →  75%     "向量化中..."
            INDEXING   → 100%     "索引构建中..."
            COMPLETED  → 100%     "完成"
            FAILED     →   0%     "处理失败"
            REPAIRING  →   0%     "修复中..."
            SOFT_DELETED → 0%     "已删除"

        Raises:
            LookupError: 文档不存在
        """
        doc = await self._doc_repo.get_meta(doc_id)
        if doc is None:
            raise LookupError(f"文档不存在: {doc_id}")

        progress_pct = self._calculate_progress(doc.status)
        current_stage = self._stage_label(doc.status)

        return DocumentStatusVO(
            doc_id=str(doc.doc_id),
            status=doc.status,
            progress_pct=progress_pct,
            current_stage=current_stage,
            error_message=doc.error_message,
            graph_quality_score=doc.graph_quality_score,
        )

    async def delete(self, doc_id: DocId, user_id: str) -> None:
        """
        级联删除入口（HLD §4.4 最终一致性）。

        流程:
          ① 校验文档存在
          ② 校验用户权限（user_id 匹配）
          ③ 标记 SOFT_DELETED
          ④ 异步物理清理各存储层由 Celery Worker 负责

        Raises:
            LookupError:   文档不存在
            PermissionError: 用户无权删除
        """
        doc = await self._doc_repo.get_meta(doc_id)
        if doc is None:
            raise LookupError(f"文档不存在: {doc_id}")
        if doc.user_id != user_id:
            raise PermissionError(f"无权删除文档 {doc_id}: 用户 {user_id} 非文档所有者")

        await self._doc_repo.soft_delete(doc_id)

    async def get_retrievable_docs(self, project_id: str) -> list[Document]:
        """
        查询当前项目下所有可检索文档（供检索层注入过滤条件）。

        仅返回 status == COMPLETED 的文档。
        """
        docs, _ = await self._doc_repo.list_by_project(
            project_id, page=1, page_size=10_000
        )
        return [d for d in docs if d.is_retrievable]

    # ----------------------------------------------------------
    # 内部辅助方法
    # ----------------------------------------------------------

    @classmethod
    def _calculate_progress(cls, status: DocStatus) -> float:
        """根据文档状态计算加权进度百分比。"""
        progress_map = {
            DocStatus.COMPLETED:    (cls.WEIGHT_PARSING + cls.WEIGHT_CHUNKING + cls.WEIGHT_INDEXING) * 100,  # 100%
            DocStatus.INDEXING:     (cls.WEIGHT_PARSING + cls.WEIGHT_CHUNKING + cls.WEIGHT_INDEXING) * 100,  # 100%
            DocStatus.CHUNKING:     (cls.WEIGHT_PARSING + cls.WEIGHT_CHUNKING) * 100,                         # 75%
            DocStatus.PARSING:      cls.WEIGHT_PARSING * 100,                                                 # 60%
        }
        return progress_map.get(status, 0.0)

    @staticmethod
    def _stage_label(status: DocStatus) -> str:
        """将 DocStatus 映射为用户可读的中文阶段描述。"""
        labels = {
            DocStatus.UPLOADED:     "文件已上传",
            DocStatus.QUEUED:       "排队等待中",
            DocStatus.PARSING:      "PDF解析中...",
            DocStatus.CHUNKING:     "向量化中...",
            DocStatus.INDEXING:     "索引构建中...",
            DocStatus.COMPLETED:    "完成",
            DocStatus.FAILED:       "处理失败",
            DocStatus.REPAIRING:    "修复中...",
            DocStatus.SOFT_DELETED: "已删除",
        }
        return labels.get(status, "未知状态")
