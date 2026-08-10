"""
LocalFileStore 单元测试。

使用 tmp_path fixture 创建临时目录，对真实文件系统进行测试，
不依赖 Mock。
"""

import os
import pytest
from pathlib import Path

from src.infrastructure.storage.file_store import (
    LocalFileStore,
    FileStoreConfig,
)


# ============================================================
# Fixtures
# ============================================================

@pytest.fixture
def file_root(tmp_path: Path) -> str:
    """临时文件根目录"""
    return str(tmp_path / "data" / "files")


@pytest.fixture
def store(file_root: str) -> LocalFileStore:
    """创建 LocalFileStore 实例"""
    config = FileStoreConfig(file_root=file_root)
    return LocalFileStore(config)


@pytest.fixture
def sample_content() -> bytes:
    """模拟 PDF 文件内容"""
    return b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF"


# ============================================================
# _build_path 测试
# ============================================================

class TestBuildPath:
    """_build_path 路径格式测试"""

    def test_path_format(self, store: LocalFileStore):
        """验证路径格式：{file_root}/{project_id}/{doc_id}/v1/original.pdf"""
        path = store._build_path("proj_001", "doc_abc123")

        expected_suffix = os.path.join(
            "proj_001", "doc_abc123", "v1", "original.pdf"
        )
        assert path.endswith(expected_suffix), f"Expected suffix {expected_suffix}, got {path}"

    def test_path_contains_file_root(self, store: LocalFileStore, file_root: str):
        """验证路径以 file_root 开头"""
        path = store._build_path("proj_x", "doc_y")
        assert path.startswith(file_root), f"Expected path to start with {file_root}"

    def test_different_ids_produce_different_paths(self, store: LocalFileStore):
        """不同 project_id / doc_id 产生不同路径"""
        path1 = store._build_path("proj_a", "doc_a")
        path2 = store._build_path("proj_b", "doc_b")
        assert path1 != path2


# ============================================================
# save → read 往返测试
# ============================================================

class TestSaveAndRead:
    """写入后读取的完整性测试"""

    @pytest.mark.asyncio
    async def test_save_returns_path(self, store: LocalFileStore, sample_content: bytes):
        """save 返回完整的存储路径"""
        saved_path = await store.save("proj_001", "doc_001", sample_content, "年报2024.pdf")
        assert os.path.isabs(saved_path)
        assert saved_path.endswith(os.path.join("v1", "original.pdf"))

    @pytest.mark.asyncio
    async def test_save_and_read_roundtrip(
        self, store: LocalFileStore, sample_content: bytes
    ):
        """写入后能正确读取：内容完全一致"""
        await store.save("proj_001", "doc_001", sample_content, "年报2024.pdf")
        read_content = await store.read("proj_001", "doc_001")

        assert read_content == sample_content, (
            f"Round-trip mismatch: wrote {len(sample_content)} bytes, "
            f"read {len(read_content)} bytes"
        )

    @pytest.mark.asyncio
    async def test_save_creates_parent_directories(
        self, store: LocalFileStore, file_root: str, sample_content: bytes
    ):
        """save 自动创建父目录（即使深层目录不存在）"""
        deep_project = "nested" * 4  # 路径不存在
        deep_doc = "doc_deep"

        await store.save(deep_project, deep_doc, sample_content, "test.pdf")

        # 确认目录被创建
        expected_dir = os.path.dirname(
            os.path.join(file_root, deep_project, deep_doc, "v1", "original.pdf")
        )
        assert os.path.isdir(expected_dir), f"Directory was not created: {expected_dir}"

    @pytest.mark.asyncio
    async def test_save_overwrites_existing_file(
        self, store: LocalFileStore
    ):
        """第二次 save 覆盖已有文件"""
        content_v1 = b"Version 1 content"
        content_v2 = b"Version 2 content - updated"

        await store.save("proj_001", "doc_overwrite", content_v1, "report.pdf")
        await store.save("proj_001", "doc_overwrite", content_v2, "report.pdf")

        read_back = await store.read("proj_001", "doc_overwrite")
        assert read_back == content_v2, "File was not overwritten with new content"


# ============================================================
# 边界 / 异常行为测试
# ============================================================

class TestEdgeCases:
    """文件不存在、空操作等边界场景"""

    @pytest.mark.asyncio
    async def test_read_nonexistent_returns_none(self, store: LocalFileStore):
        """read 不存在的文件返回 None，不抛异常"""
        result = await store.read("no_project", "no_doc")
        assert result is None

    @pytest.mark.asyncio
    async def test_delete_nonexistent_no_error(self, store: LocalFileStore):
        """delete 不存在的文件不抛异常（空操作）"""
        # 不应抛出异常
        await store.delete("no_project", "no_doc")

    @pytest.mark.asyncio
    async def test_delete_then_read_returns_none(
        self, store: LocalFileStore, sample_content: bytes
    ):
        """先保存再删除，read 应返回 None"""
        await store.save("proj_001", "doc_del", sample_content, "x.pdf")

        # 确认写入成功
        assert await store.read("proj_001", "doc_del") is not None

        # 删除
        await store.delete("proj_001", "doc_del")

        # 再读应返回 None
        assert await store.read("proj_001", "doc_del") is None

    @pytest.mark.asyncio
    async def test_save_empty_content(self, store: LocalFileStore):
        """保存空内容（0 字节文件）也能正确读写"""
        empty = b""
        await store.save("proj_001", "doc_empty", empty, "empty.pdf")
        read_back = await store.read("proj_001", "doc_empty")
        assert read_back == b""

    @pytest.mark.asyncio
    async def test_save_with_special_chars_in_project_id(
        self, store: LocalFileStore, sample_content: bytes
    ):
        """project_id 含特殊字符（中文、空格等）仍可正常存储"""
        pid = "项目_2024 Q4"
        doc_id = "doc_special"
        saved = await store.save(pid, doc_id, sample_content, "测试.pdf")
        assert os.path.isfile(saved)
        read_back = await store.read(pid, doc_id)
        assert read_back == sample_content
