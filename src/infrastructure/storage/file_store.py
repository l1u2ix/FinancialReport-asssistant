"""
本地文件存储适配器（LocalFileStore）。

实现 IFileStore Protocol，将原始文件存储到本地文件系统。
存储路径格式：{file_root}/{project_id}/{doc_id}/v1/original.pdf

模块职责：
- IFileStore: 领域层依赖的存储接口协议
- FileStoreConfig: 存储配置值对象
- LocalFileStore: 本地文件系统存储实现
"""

import os
import logging
from dataclasses import dataclass
from typing import Protocol, Optional

import aiofiles

logger = logging.getLogger(__name__)


# ============================================================
# 类型别名（Protocol 引用的领域类型占位）
# ============================================================

# DocId 在领域层是 frozen dataclass，这里用 str 作为 Protocol 的类型标注
# 以便领域层可以注入任意 DocId 实现
type DocId = str


# ============================================================
# IFileStore Protocol（供领域层依赖）
# ============================================================

class IFileStore(Protocol):
    """原始文件存储接口（Protocol，供领域层依赖）"""

    async def save(self, doc_id: DocId, content: bytes, filename: str) -> str: ...

    async def read(self, doc_id: DocId) -> Optional[bytes]: ...

    async def delete(self, doc_id: DocId) -> None: ...


# ============================================================
# 配置
# ============================================================

@dataclass
class FileStoreConfig:
    """本地文件存储配置"""
    file_root: str  # "D:/FinancialReport-Assistant/data/files"


# ============================================================
# LocalFileStore
# ============================================================

class LocalFileStore:
    """实现 IFileStore Protocol，存储到本地文件系统。

    存储路径固定为 {file_root}/{project_id}/{doc_id}/v1/original.pdf，
    文件名硬编码为 original.pdf，不暴露原始文件名。
    自动创建父目录，文件不存在时 read 返回 None、delete 空操作。
    """

    def __init__(self, config: FileStoreConfig) -> None:
        self._file_root = config.file_root

    # ---- 公开接口 ----

    async def save(
        self, project_id: str, doc_id: str, content: bytes, filename: str
    ) -> str:
        """保存文件到 {file_root}/{project_id}/{doc_id}/v1/original.pdf

        Args:
            project_id: 项目 ID
            doc_id: 文档 ID（如 doc_abc123）
            content: 文件字节内容
            filename: 原始文件名（仅用于日志，不用于路径）

        Returns:
            完整的文件存储路径
        """
        file_path = self._build_path(project_id, doc_id)
        os.makedirs(os.path.dirname(file_path), exist_ok=True)

        async with aiofiles.open(file_path, "wb") as f:
            await f.write(content)

        logger.info(
            "File saved: original_name=%s, path=%s, size=%d bytes",
            filename, file_path, len(content),
        )
        return file_path

    async def read(self, project_id: str, doc_id: str) -> Optional[bytes]:
        """读取文件内容。文件不存在返回 None，不抛异常。"""
        file_path = self._build_path(project_id, doc_id)

        if not os.path.isfile(file_path):
            logger.debug("File not found: %s", file_path)
            return None

        async with aiofiles.open(file_path, "rb") as f:
            return await f.read()

    async def delete(self, project_id: str, doc_id: str) -> None:
        """删除文件。文件不存在不抛异常（空操作）。"""
        file_path = self._build_path(project_id, doc_id)

        try:
            os.remove(file_path)
            logger.info("File deleted: %s", file_path)
        except FileNotFoundError:
            logger.debug("File not found for deletion (no-op): %s", file_path)

    # ---- 内部方法 ----

    def _build_path(self, project_id: str, doc_id: str) -> str:
        """构建完整路径：{file_root}/{project_id}/{doc_id}/v1/original.pdf"""
        return os.path.join(self._file_root, project_id, doc_id, "v1", "original.pdf")
