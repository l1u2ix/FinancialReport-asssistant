"""
MilvusClient 单元测试（LLD §9.3）。

所有外部依赖（pymilvus）通过 unittest.mock.MagicMock 完全 Mock，
无需真实 Milvus 实例。

测试覆盖：
- MilvusConfig 默认值 / 自定义值
- connect() 连接参数
- create_text_collection() ── 12 字段 Schema + 1024d HNSW 索引
- create_visual_collection() ── 7 字段 Schema + 128d HNSW 索引
- ensure_partition() ── p_{year} 分区命名与幂等
- insert_child_chunks() ── 批量写入、分区路由、data 结构
- ann_search() ── expr 注入 project_id、分区路由、结果格式化
- delete_by_doc_id() / count_by_doc_id() / release_collection()
"""

from __future__ import annotations

import asyncio
from unittest.mock import MagicMock, patch

import pytest
from pymilvus import DataType

from src.infrastructure.clients.milvus_client import MilvusClient, MilvusConfig


# ═════════════════════════════════════════════════════════════════════════════
# helpers
# ═════════════════════════════════════════════════════════════════════════════

def _run(coro):
    """Synchronously run an async coroutine."""
    return asyncio.run(coro)


def _make_search_hit(child_chunk_id="chk_001", score=0.95):
    """Construct a MagicMock mimicking a pymilvus search hit."""
    hit = MagicMock()
    hit.score = score
    hit.entity.get.side_effect = {
        "child_chunk_id": child_chunk_id,
        "parent_chunk_id": "pchunk_001",
        "doc_id": "doc_a1b2c3d4e5f6a7b8",
        "page_num": 5,
    }.get
    return hit


def _make_chunks(count, fiscal_year=2024, doc_id="doc_001"):
    """Generate test child-chunk dicts."""
    return [
        {
            "child_chunk_id": f"chunk_{i:04d}",
            "parent_chunk_id": f"pchunk_{i // 5:04d}",
            "doc_id": doc_id,
            "chunk_type": "text",
            "page_num": i + 1,
            "fiscal_year": fiscal_year,
            "company_id": "company_test",
            "project_id": "proj_test",
            "token_count": 200,
            "doc_version": 1,
        }
        for i in range(count)
    ]


def _make_embeddings(count, dim=1024):
    """Generate test embedding vectors."""
    return [[0.1] * dim for _ in range(count)]


# ═════════════════════════════════════════════════════════════════════════════
# MilvusConfig
# ═════════════════════════════════════════════════════════════════════════════


class TestMilvusConfig:
    def test_default_values(self):
        cfg = MilvusConfig()
        assert cfg.host == "localhost"
        assert cfg.port == 19530
        assert cfg.collection_text == "text_child_chunks"
        assert cfg.collection_visual == "visual_chunks"
        assert cfg.index_type == "HNSW"
        assert cfg.hnsw_m == 16
        assert cfg.hnsw_ef_construction == 200
        assert cfg.search_ef == 64
        assert cfg.cache_size_mb == 256
        assert cfg.insert_batch_size == 100
        assert cfg.dim == 1024

    def test_custom_values(self):
        cfg = MilvusConfig(host="remote", port=19531, dim=768, insert_batch_size=50)
        assert cfg.host == "remote"
        assert cfg.port == 19531
        assert cfg.dim == 768
        assert cfg.insert_batch_size == 50
        # 未指定的保持默认值
        assert cfg.collection_text == "text_child_chunks"


# ═════════════════════════════════════════════════════════════════════════════
# connect
# ═════════════════════════════════════════════════════════════════════════════


class TestConnect:
    def test_connect_default_alias(self):
        cfg = MilvusConfig()
        client = MilvusClient(cfg)
        with patch("src.infrastructure.clients.milvus_client.connections") as m:
            _run(client.connect())
            m.connect.assert_called_once_with(
                alias="default", host="localhost", port=19530
            )

    def test_connect_custom_host_port(self):
        cfg = MilvusConfig(host="milvus.internal", port=19531)
        client = MilvusClient(cfg)
        with patch("src.infrastructure.clients.milvus_client.connections") as m:
            _run(client.connect())
            m.connect.assert_called_once_with(
                alias="default", host="milvus.internal", port=19531
            )


# ═════════════════════════════════════════════════════════════════════════════
# create_text_collection ── Schema 定义验证
# ═════════════════════════════════════════════════════════════════════════════


class TestCreateTextCollection:
    """验证 create_text_collection() 的 Schema（12 字段、1024d、HNSW COSINE）。"""

    # ── 字段数量 ──

    def test_field_count_is_12(self):
        """文本 Collection 应有 12 个字段（id + 10 标量/向量 + embedding）。"""
        cfg = MilvusConfig()
        client = MilvusClient(cfg)
        with patch("src.infrastructure.clients.milvus_client.utility") as mu, \
             patch("src.infrastructure.clients.milvus_client.Collection") as mc, \
             patch("src.infrastructure.clients.milvus_client.FieldSchema") as mfs, \
             patch("src.infrastructure.clients.milvus_client.CollectionSchema"):
            mu.has_collection.return_value = False
            mc.return_value = MagicMock()

            client.create_text_collection()
            assert mfs.call_count == 12, (
                f"应有 12 个字段，实际 {mfs.call_count}"
            )

    # ── 字段逐个验证 ──

    def test_field_id_auto_pk(self):
        cfg = MilvusClient(MilvusConfig())
        with patch("src.infrastructure.clients.milvus_client.utility") as mu, \
             patch("src.infrastructure.clients.milvus_client.Collection") as mc, \
             patch("src.infrastructure.clients.milvus_client.FieldSchema") as mfs, \
             patch("src.infrastructure.clients.milvus_client.CollectionSchema"):
            mu.has_collection.return_value = False
            mc.return_value = MagicMock()
            cfg.create_text_collection()
            kw = mfs.call_args_list[0][1]
            assert kw["name"] == "id"
            assert kw["dtype"] == DataType.INT64
            assert kw["is_primary"] is True
            assert kw["auto_id"] is True

    def test_field_child_chunk_id(self):
        cfg = MilvusClient(MilvusConfig())
        with patch("src.infrastructure.clients.milvus_client.utility") as mu, \
             patch("src.infrastructure.clients.milvus_client.Collection") as mc, \
             patch("src.infrastructure.clients.milvus_client.FieldSchema") as mfs, \
             patch("src.infrastructure.clients.milvus_client.CollectionSchema"):
            mu.has_collection.return_value = False
            mc.return_value = MagicMock()
            cfg.create_text_collection()
            kw = mfs.call_args_list[1][1]
            assert kw["name"] == "child_chunk_id"
            assert kw["dtype"] == DataType.VARCHAR
            assert kw["max_length"] == 64

    def test_field_parent_chunk_id(self):
        cfg = MilvusClient(MilvusConfig())
        with patch("src.infrastructure.clients.milvus_client.utility") as mu, \
             patch("src.infrastructure.clients.milvus_client.Collection") as mc, \
             patch("src.infrastructure.clients.milvus_client.FieldSchema") as mfs, \
             patch("src.infrastructure.clients.milvus_client.CollectionSchema"):
            mu.has_collection.return_value = False
            mc.return_value = MagicMock()
            cfg.create_text_collection()
            kw = mfs.call_args_list[2][1]
            assert kw["name"] == "parent_chunk_id"
            assert kw["dtype"] == DataType.VARCHAR
            assert kw["max_length"] == 64

    def test_field_doc_id(self):
        cfg = MilvusClient(MilvusConfig())
        with patch("src.infrastructure.clients.milvus_client.utility") as mu, \
             patch("src.infrastructure.clients.milvus_client.Collection") as mc, \
             patch("src.infrastructure.clients.milvus_client.FieldSchema") as mfs, \
             patch("src.infrastructure.clients.milvus_client.CollectionSchema"):
            mu.has_collection.return_value = False
            mc.return_value = MagicMock()
            cfg.create_text_collection()
            kw = mfs.call_args_list[3][1]
            assert kw["name"] == "doc_id"
            assert kw["dtype"] == DataType.VARCHAR
            assert kw["max_length"] == 24

    def test_embedding_dim_1024(self):
        """embedding 字段维度必须为 1024（BGE-M3 输出维度）。"""
        cfg = MilvusClient(MilvusConfig())
        with patch("src.infrastructure.clients.milvus_client.utility") as mu, \
             patch("src.infrastructure.clients.milvus_client.Collection") as mc, \
             patch("src.infrastructure.clients.milvus_client.FieldSchema") as mfs, \
             patch("src.infrastructure.clients.milvus_client.CollectionSchema"):
            mu.has_collection.return_value = False
            mc.return_value = MagicMock()
            cfg.create_text_collection()
            kw = mfs.call_args_list[4][1]
            assert kw["name"] == "embedding"
            assert kw["dtype"] == DataType.FLOAT_VECTOR
            assert kw["dim"] == 1024, "BGE-M3 输出维度应为 1024"

    def test_field_chunk_type(self):
        cfg = MilvusClient(MilvusConfig())
        with patch("src.infrastructure.clients.milvus_client.utility") as mu, \
             patch("src.infrastructure.clients.milvus_client.Collection") as mc, \
             patch("src.infrastructure.clients.milvus_client.FieldSchema") as mfs, \
             patch("src.infrastructure.clients.milvus_client.CollectionSchema"):
            mu.has_collection.return_value = False
            mc.return_value = MagicMock()
            cfg.create_text_collection()
            kw = mfs.call_args_list[5][1]
            assert kw["name"] == "chunk_type"
            assert kw["dtype"] == DataType.VARCHAR
            assert kw["max_length"] == 10

    def test_field_page_num(self):
        cfg = MilvusClient(MilvusConfig())
        with patch("src.infrastructure.clients.milvus_client.utility") as mu, \
             patch("src.infrastructure.clients.milvus_client.Collection") as mc, \
             patch("src.infrastructure.clients.milvus_client.FieldSchema") as mfs, \
             patch("src.infrastructure.clients.milvus_client.CollectionSchema"):
            mu.has_collection.return_value = False
            mc.return_value = MagicMock()
            cfg.create_text_collection()
            kw = mfs.call_args_list[6][1]
            assert kw["name"] == "page_num"
            assert kw["dtype"] == DataType.INT32

    def test_fiscal_year_int64_partition_key(self):
        """fiscal_year 必须是 INT64 分区键（pymilvus >= 3.0 要求）。"""
        cfg = MilvusClient(MilvusConfig())
        with patch("src.infrastructure.clients.milvus_client.utility") as mu, \
             patch("src.infrastructure.clients.milvus_client.Collection") as mc, \
             patch("src.infrastructure.clients.milvus_client.FieldSchema") as mfs, \
             patch("src.infrastructure.clients.milvus_client.CollectionSchema"):
            mu.has_collection.return_value = False
            mc.return_value = MagicMock()
            cfg.create_text_collection()
            kw = mfs.call_args_list[7][1]
            assert kw["name"] == "fiscal_year"
            assert kw["dtype"] == DataType.INT64, (
                "pymilvus >= 3.0 要求分区键类型为 INT64 或 VARCHAR"
            )
            assert kw["is_partition_key"] is True

    def test_field_company_id(self):
        cfg = MilvusClient(MilvusConfig())
        with patch("src.infrastructure.clients.milvus_client.utility") as mu, \
             patch("src.infrastructure.clients.milvus_client.Collection") as mc, \
             patch("src.infrastructure.clients.milvus_client.FieldSchema") as mfs, \
             patch("src.infrastructure.clients.milvus_client.CollectionSchema"):
            mu.has_collection.return_value = False
            mc.return_value = MagicMock()
            cfg.create_text_collection()
            kw = mfs.call_args_list[8][1]
            assert kw["name"] == "company_id"
            assert kw["dtype"] == DataType.VARCHAR
            assert kw["max_length"] == 64

    def test_field_project_id(self):
        cfg = MilvusClient(MilvusConfig())
        with patch("src.infrastructure.clients.milvus_client.utility") as mu, \
             patch("src.infrastructure.clients.milvus_client.Collection") as mc, \
             patch("src.infrastructure.clients.milvus_client.FieldSchema") as mfs, \
             patch("src.infrastructure.clients.milvus_client.CollectionSchema"):
            mu.has_collection.return_value = False
            mc.return_value = MagicMock()
            cfg.create_text_collection()
            kw = mfs.call_args_list[9][1]
            assert kw["name"] == "project_id"
            assert kw["dtype"] == DataType.VARCHAR
            assert kw["max_length"] == 64

    def test_field_token_count(self):
        cfg = MilvusClient(MilvusConfig())
        with patch("src.infrastructure.clients.milvus_client.utility") as mu, \
             patch("src.infrastructure.clients.milvus_client.Collection") as mc, \
             patch("src.infrastructure.clients.milvus_client.FieldSchema") as mfs, \
             patch("src.infrastructure.clients.milvus_client.CollectionSchema"):
            mu.has_collection.return_value = False
            mc.return_value = MagicMock()
            cfg.create_text_collection()
            kw = mfs.call_args_list[10][1]
            assert kw["name"] == "token_count"
            assert kw["dtype"] == DataType.INT32

    def test_field_doc_version(self):
        cfg = MilvusClient(MilvusConfig())
        with patch("src.infrastructure.clients.milvus_client.utility") as mu, \
             patch("src.infrastructure.clients.milvus_client.Collection") as mc, \
             patch("src.infrastructure.clients.milvus_client.FieldSchema") as mfs, \
             patch("src.infrastructure.clients.milvus_client.CollectionSchema"):
            mu.has_collection.return_value = False
            mc.return_value = MagicMock()
            cfg.create_text_collection()
            kw = mfs.call_args_list[11][1]
            assert kw["name"] == "doc_version"
            assert kw["dtype"] == DataType.INT32

    # ── 索引 ──

    def test_hnsw_index_params(self):
        """验证 HNSW 索引参数: COSINE, M=16, efConstruction=200。"""
        cfg = MilvusClient(MilvusConfig())
        with patch("src.infrastructure.clients.milvus_client.utility") as mu, \
             patch("src.infrastructure.clients.milvus_client.Collection") as mc, \
             patch("src.infrastructure.clients.milvus_client.FieldSchema"), \
             patch("src.infrastructure.clients.milvus_client.CollectionSchema"):
            mu.has_collection.return_value = False
            mock_col = MagicMock()
            mc.return_value = mock_col

            cfg.create_text_collection()

            mock_col.create_index.assert_called_once()
            idx_kw = mock_col.create_index.call_args[1]
            assert idx_kw["field_name"] == "embedding"
            assert idx_kw["index_params"]["index_type"] == "HNSW"
            assert idx_kw["index_params"]["metric_type"] == "COSINE"
            assert idx_kw["index_params"]["params"]["M"] == 16
            assert idx_kw["index_params"]["params"]["efConstruction"] == 200

    # ── 幂等 ──

    def test_returns_existing_when_collection_exists(self):
        """已存在时直接返回 Collection，不创建 Schema。"""
        cfg = MilvusClient(MilvusConfig())
        with patch("src.infrastructure.clients.milvus_client.utility") as mu, \
             patch("src.infrastructure.clients.milvus_client.Collection") as mc, \
             patch("src.infrastructure.clients.milvus_client.FieldSchema") as mfs, \
             patch("src.infrastructure.clients.milvus_client.CollectionSchema") as mcs:
            mu.has_collection.return_value = True
            existing = MagicMock()
            mc.return_value = existing

            result = cfg.create_text_collection()

            mcs.assert_not_called()
            mfs.assert_not_called()
            mc.assert_called_once_with("text_child_chunks")
            assert result is existing


# ═════════════════════════════════════════════════════════════════════════════
# create_visual_collection ── 128d Schema 验证
# ═════════════════════════════════════════════════════════════════════════════


class TestCreateVisualCollection:
    """验证 create_visual_collection() 的 Schema（7 字段、128d）。"""

    def test_field_count_is_7(self):
        cfg = MilvusClient(MilvusConfig())
        with patch("src.infrastructure.clients.milvus_client.utility") as mu, \
             patch("src.infrastructure.clients.milvus_client.Collection") as mc, \
             patch("src.infrastructure.clients.milvus_client.FieldSchema") as mfs, \
             patch("src.infrastructure.clients.milvus_client.CollectionSchema"):
            mu.has_collection.return_value = False
            mc.return_value = MagicMock()

            cfg.create_visual_collection()
            assert mfs.call_count == 7, (
                f"视觉 Collection 应有 7 个字段，实际 {mfs.call_count}"
            )

    def test_embedding_dim_128(self):
        """视觉向量维度必须为 128（ColPali patch 输出维度）。"""
        cfg = MilvusClient(MilvusConfig())
        with patch("src.infrastructure.clients.milvus_client.utility") as mu, \
             patch("src.infrastructure.clients.milvus_client.Collection") as mc, \
             patch("src.infrastructure.clients.milvus_client.FieldSchema") as mfs, \
             patch("src.infrastructure.clients.milvus_client.CollectionSchema"):
            mu.has_collection.return_value = False
            mc.return_value = MagicMock()

            cfg.create_visual_collection()
            kw = mfs.call_args_list[4][1]
            assert kw["name"] == "embedding"
            assert kw["dtype"] == DataType.FLOAT_VECTOR
            assert kw["dim"] == 128, "ColPali patch 输出维度应为 128"

    def test_fiscal_year_int64_partition_key(self):
        cfg = MilvusClient(MilvusConfig())
        with patch("src.infrastructure.clients.milvus_client.utility") as mu, \
             patch("src.infrastructure.clients.milvus_client.Collection") as mc, \
             patch("src.infrastructure.clients.milvus_client.FieldSchema") as mfs, \
             patch("src.infrastructure.clients.milvus_client.CollectionSchema"):
            mu.has_collection.return_value = False
            mc.return_value = MagicMock()

            cfg.create_visual_collection()
            kw = mfs.call_args_list[5][1]
            assert kw["name"] == "fiscal_year"
            assert kw["dtype"] == DataType.INT64, (
                "pymilvus >= 3.0 要求分区键为 INT64"
            )
            assert kw["is_partition_key"] is True

    def test_visual_hnsw_index_params(self):
        """视觉向量 HNSW 索引: COSINE, M=8, efConstruction=100。"""
        cfg = MilvusClient(MilvusConfig())
        with patch("src.infrastructure.clients.milvus_client.utility") as mu, \
             patch("src.infrastructure.clients.milvus_client.Collection") as mc, \
             patch("src.infrastructure.clients.milvus_client.FieldSchema"), \
             patch("src.infrastructure.clients.milvus_client.CollectionSchema"):
            mu.has_collection.return_value = False
            mock_col = MagicMock()
            mc.return_value = mock_col

            cfg.create_visual_collection()

            idx_kw = mock_col.create_index.call_args[1]
            assert idx_kw["index_params"]["params"]["M"] == 8
            assert idx_kw["index_params"]["params"]["efConstruction"] == 100

    def test_returns_existing_visual_collection(self):
        cfg = MilvusClient(MilvusConfig())
        with patch("src.infrastructure.clients.milvus_client.utility") as mu, \
             patch("src.infrastructure.clients.milvus_client.Collection") as mc, \
             patch("src.infrastructure.clients.milvus_client.FieldSchema") as mfs:
            mu.has_collection.return_value = True
            existing = MagicMock()
            mc.return_value = existing

            result = cfg.create_visual_collection()
            mfs.assert_not_called()
            assert result is existing


# ═════════════════════════════════════════════════════════════════════════════
# ensure_partition ── 分区命名 p_{year}
# ═════════════════════════════════════════════════════════════════════════════


class TestEnsurePartition:
    def test_creates_partition_p_2024(self):
        """分区不存在时应创建 p_{fiscal_year}。"""
        cfg = MilvusClient(MilvusConfig())
        mock_col = MagicMock()
        mock_col.has_partition.return_value = False
        cfg.ensure_partition(mock_col, 2024)
        mock_col.create_partition.assert_called_once_with("p_2024")

    def test_skips_when_exists(self):
        """分区已存在时不应重复创建。"""
        cfg = MilvusClient(MilvusConfig())
        mock_col = MagicMock()
        mock_col.has_partition.return_value = True
        cfg.ensure_partition(mock_col, 2023)
        mock_col.create_partition.assert_not_called()

    def test_partition_naming_p_format(self):
        """所有财年分区命名均为 p_{year}。"""
        cfg = MilvusClient(MilvusConfig())
        for year in (2022, 2023, 2024, 2025):
            mock_col = MagicMock()
            mock_col.has_partition.return_value = False
            cfg.ensure_partition(mock_col, year)
            mock_col.create_partition.assert_called_with(f"p_{year}")


# ═════════════════════════════════════════════════════════════════════════════
# insert_child_chunks ── 批量写入 + 分区路由
# ═════════════════════════════════════════════════════════════════════════════


class TestInsertChildChunks:
    def test_insert_single_batch_with_partition(self):
        """单批次写入时应调用 insert 并指定 partition_name。"""
        cfg = MilvusClient(MilvusConfig())
        chunks = _make_chunks(50, fiscal_year=2024)
        embeddings = _make_embeddings(50)

        with patch("src.infrastructure.clients.milvus_client.Collection") as mc:
            mock_col = MagicMock()
            mc.return_value = mock_col

            total = _run(cfg.insert_child_chunks(chunks, embeddings))

            assert total == 50
            mock_col.insert.assert_called_once()
            insert_kw = mock_col.insert.call_args[1]
            assert insert_kw["partition_name"] == "p_2024"
            mock_col.flush.assert_called_once()

    def test_insert_multiple_batches(self):
        """250 条按 batch_size=100 应分 3 批写入。"""
        cfg = MilvusClient(MilvusConfig())
        chunks = _make_chunks(250, fiscal_year=2024)
        embeddings = _make_embeddings(250)

        with patch("src.infrastructure.clients.milvus_client.Collection") as mc:
            mock_col = MagicMock()
            mc.return_value = mock_col

            total = _run(cfg.insert_child_chunks(chunks, embeddings))

            assert total == 250
            assert mock_col.insert.call_count == 3, (
                f"250 条 batch_size=100 应分 3 批，实际 {mock_col.insert.call_count}"
            )

    def test_insert_groups_by_fiscal_year(self):
        """不同 fiscal_year 写入不同分区。"""
        cfg = MilvusClient(MilvusConfig())
        chunks_2023 = _make_chunks(30, fiscal_year=2023, doc_id="doc_2023")
        chunks_2024 = _make_chunks(40, fiscal_year=2024, doc_id="doc_2024")
        chunks = chunks_2023 + chunks_2024
        embeddings = _make_embeddings(70)

        with patch("src.infrastructure.clients.milvus_client.Collection") as mc:
            mock_col = MagicMock()
            mc.return_value = mock_col

            total = _run(cfg.insert_child_chunks(chunks, embeddings))

            assert total == 70
            assert mock_col.insert.call_count == 2  # 两个分区各一批
            partition_names = sorted(
                c[1]["partition_name"] for c in mock_col.insert.call_args_list
            )
            assert partition_names == ["p_2023", "p_2024"]

    def test_insert_data_structure(self):
        """insert 的 data 结构: 11 列（不含 auto_id），顺序正确。"""
        cfg = MilvusClient(MilvusConfig())
        chunks = _make_chunks(5, fiscal_year=2024)
        embeddings = _make_embeddings(5)

        with patch("src.infrastructure.clients.milvus_client.Collection") as mc:
            mock_col = MagicMock()
            mc.return_value = mock_col

            _run(cfg.insert_child_chunks(chunks, embeddings))

            data = mock_col.insert.call_args[0][0]
            assert len(data) == 11, f"应有 11 个字段列，实际 {len(data)}"

            # child_chunk_id（列 0）
            assert data[0] == [
                "chunk_0000", "chunk_0001", "chunk_0002", "chunk_0003", "chunk_0004"
            ]
            # parent_chunk_id（列 1）
            assert data[1] == [
                "pchunk_0000", "pchunk_0000", "pchunk_0000", "pchunk_0000", "pchunk_0000"
            ]
            # embedding（列 3）
            assert data[3] == [[0.1] * 1024] * 5
            # chunk_type（列 4）
            assert data[4] == ["text"] * 5
            # fiscal_year（列 6）
            assert data[6] == [2024] * 5
            # company_id（列 7）
            assert data[7] == ["company_test"] * 5


# ═════════════════════════════════════════════════════════════════════════════
# ann_search ── expr 构建 + 分区路由 + 结果格式化
# ═════════════════════════════════════════════════════════════════════════════


class TestAnnSearch:
    def test_expr_injects_project_id(self):
        """expr 强制注入 project_id 过滤。"""
        cfg = MilvusClient(MilvusConfig())
        with patch("src.infrastructure.clients.milvus_client.Collection") as mc:
            mock_col = MagicMock()
            mock_col.search.return_value = [[]]
            mc.return_value = mock_col

            _run(cfg.ann_search([0.1] * 1024, project_id="proj_abc"))

            expr = mock_col.search.call_args[1]["expr"]
            assert expr == 'project_id == "proj_abc"'

    def test_expr_combines_project_and_company(self):
        """同时指定 project_id 和 company_id 时 expr 应 && 连接。"""
        cfg = MilvusClient(MilvusConfig())
        with patch("src.infrastructure.clients.milvus_client.Collection") as mc:
            mock_col = MagicMock()
            mock_col.search.return_value = [[]]
            mc.return_value = mock_col

            _run(cfg.ann_search(
                [0.1] * 1024, project_id="proj_abc", company_id="company_xyz"
            ))

            expr = mock_col.search.call_args[1]["expr"]
            assert expr == 'project_id == "proj_abc" && company_id == "company_xyz"'

    def test_expr_without_company_id(self):
        """未指定 company_id 时 expr 只包含 project_id。"""
        cfg = MilvusClient(MilvusConfig())
        with patch("src.infrastructure.clients.milvus_client.Collection") as mc:
            mock_col = MagicMock()
            mock_col.search.return_value = [[]]
            mc.return_value = mock_col

            _run(cfg.ann_search([0.1] * 1024, project_id="proj_abc"))

            expr = mock_col.search.call_args[1]["expr"]
            assert "company_id" not in expr
            assert "project_id" in expr

    def test_partition_routing_with_fiscal_year(self):
        """指定 fiscal_year 时限定搜索分区 p_{year}。"""
        cfg = MilvusClient(MilvusConfig())
        with patch("src.infrastructure.clients.milvus_client.Collection") as mc:
            mock_col = MagicMock()
            mock_col.search.return_value = [[]]
            mc.return_value = mock_col

            _run(cfg.ann_search(
                [0.1] * 1024, project_id="proj_abc", fiscal_year=2024
            ))

            assert mock_col.search.call_args[1]["partition_names"] == ["p_2024"]

    def test_partition_routing_without_fiscal_year(self):
        """未指定 fiscal_year 时 partition_names 为 None。"""
        cfg = MilvusClient(MilvusConfig())
        with patch("src.infrastructure.clients.milvus_client.Collection") as mc:
            mock_col = MagicMock()
            mock_col.search.return_value = [[]]
            mc.return_value = mock_col

            _run(cfg.ann_search([0.1] * 1024, project_id="proj_abc"))

            assert mock_col.search.call_args[1]["partition_names"] is None

    def test_search_result_formatting(self):
        """搜索结果应格式化为指定字段的字典列表。"""
        cfg = MilvusClient(MilvusConfig())
        hit = _make_search_hit("chk_abc", score=0.88)
        with patch("src.infrastructure.clients.milvus_client.Collection") as mc:
            mock_col = MagicMock()
            mock_col.search.return_value = [[hit]]
            mc.return_value = mock_col

            results = _run(cfg.ann_search([0.1] * 1024, project_id="proj_abc", top_k=5))

            assert len(results) == 1
            assert results[0] == {
                "child_chunk_id": "chk_abc",
                "parent_chunk_id": "pchunk_001",
                "doc_id": "doc_a1b2c3d4e5f6a7b8",
                "page_num": 5,
                "score": 0.88,
            }

    def test_search_params_defaults(self):
        """验证 search 参数: metric, ef, limit, output_fields。"""
        cfg = MilvusClient(MilvusConfig())
        with patch("src.infrastructure.clients.milvus_client.Collection") as mc:
            mock_col = MagicMock()
            mock_col.search.return_value = [[]]
            mc.return_value = mock_col

            _run(cfg.ann_search([0.1] * 1024, project_id="proj_abc", top_k=30))

            kw = mock_col.search.call_args[1]
            assert kw["data"] == [[0.1] * 1024]
            assert kw["anns_field"] == "embedding"
            assert kw["param"]["metric_type"] == "COSINE"
            assert kw["param"]["params"]["ef"] == 64
            assert kw["limit"] == 30
            assert "child_chunk_id" in kw["output_fields"]
            assert "fiscal_year" in kw["output_fields"]

    def test_col_load_called_before_search(self):
        """ann_search 应先 load Collection 再 search。"""
        cfg = MilvusClient(MilvusConfig())
        with patch("src.infrastructure.clients.milvus_client.Collection") as mc:
            mock_col = MagicMock()
            mock_col.search.return_value = [[]]
            mc.return_value = mock_col

            _run(cfg.ann_search([0.1] * 1024, project_id="proj_abc"))

            mock_col.load.assert_called_once()
            mock_col.search.assert_called_once()


# ═════════════════════════════════════════════════════════════════════════════
# 维护方法
# ═════════════════════════════════════════════════════════════════════════════


class TestDeleteByDocId:
    def test_constructs_correct_expr(self):
        cfg = MilvusClient(MilvusConfig())
        with patch("src.infrastructure.clients.milvus_client.Collection") as mc:
            mock_col = MagicMock()
            mock_col.delete.return_value = 5
            mc.return_value = mock_col

            result = _run(cfg.delete_by_doc_id("text_child_chunks", "doc_abc123"))

            mc.assert_called_once_with("text_child_chunks")
            mock_col.delete.assert_called_once()
            expr = mock_col.delete.call_args[0][0]
            assert expr == 'doc_id == "doc_abc123"'

    def test_returns_delete_count(self):
        cfg = MilvusClient(MilvusConfig())
        with patch("src.infrastructure.clients.milvus_client.Collection") as mc:
            mock_col = MagicMock()
            mock_col.delete.return_value = 42
            mc.return_value = mock_col

            result = _run(cfg.delete_by_doc_id("visual_chunks", "doc_xyz"))
            assert result == 42


class TestCountByDocId:
    def test_returns_result_length(self):
        cfg = MilvusClient(MilvusConfig())
        with patch("src.infrastructure.clients.milvus_client.Collection") as mc:
            mock_col = MagicMock()
            mock_col.query.return_value = [{"id": 1}, {"id": 2}, {"id": 3}]
            mc.return_value = mock_col

            result = _run(cfg.count_by_doc_id("text_child_chunks", "doc_abc123"))
            assert result == 3

    def test_query_expr_contains_doc_id(self):
        cfg = MilvusClient(MilvusConfig())
        with patch("src.infrastructure.clients.milvus_client.Collection") as mc:
            mock_col = MagicMock()
            mock_col.query.return_value = []
            mc.return_value = mock_col

            _run(cfg.count_by_doc_id("text_child_chunks", "doc_xyz"))

            query_kw = mock_col.query.call_args[1]
            assert "doc_id" in str(query_kw.get("expr"))


class TestReleaseCollection:
    def test_calls_collection_release(self):
        cfg = MilvusClient(MilvusConfig())
        with patch("src.infrastructure.clients.milvus_client.Collection") as mc:
            mock_col = MagicMock()
            mc.return_value = mock_col

            _run(cfg.release_collection("visual_chunks"))

            mc.assert_called_once_with("visual_chunks")
            mock_col.release.assert_called_once()
