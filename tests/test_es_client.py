"""
测试 ESClient — Elasticsearch 适配器（LLD §9.2）。

全部使用 unittest.mock.AsyncMock Mock elasticsearch.AsyncElasticsearch，
禁止真实 ES 连接。
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.infrastructure.clients.es_client import ESClient, ESConfig


# ============================================================
# Fixtures
# ============================================================


@pytest.fixture
def es_config() -> ESConfig:
    """默认配置实例"""
    return ESConfig()


@pytest.fixture
def es_config_custom() -> ESConfig:
    """自定义配置：验证非默认值被传递"""
    return ESConfig(
        url="http://es-custom:9200",
        index_prefix="custom_prefix",
        bulk_chunk_size=50,
        bulk_timeout_s=15,
        default_top_k=30,
        analyzer="ik_max_word",
    )


@pytest.fixture
def mock_es_conn() -> AsyncMock:
    """返回一个完全 Mock 的 AsyncElasticsearch 实例"""
    conn = AsyncMock()
    conn.indices = AsyncMock()
    conn.indices.exists = AsyncMock(return_value=False)
    conn.indices.create = AsyncMock(return_value={"acknowledged": True})
    conn.indices.close = AsyncMock(return_value={"acknowledged": True})
    conn.bulk = AsyncMock(return_value={"errors": False, "items": []})
    conn.search = AsyncMock(
        return_value={
            "hits": {
                "total": {"value": 2},
                "hits": [
                    {
                        "_score": 3.5,
                        "_source": {
                            "doc_id": "doc_abc",
                            "parent_chunk_id": "doc_abc_p1",
                            "text": "text content",
                            "page_num": 1,
                            "headings_context": "heading",
                        },
                    },
                    {
                        "_score": 1.2,
                        "_source": {
                            "doc_id": "doc_abc",
                            "parent_chunk_id": "doc_abc_p2",
                            "text": "another text",
                            "page_num": 2,
                            "headings_context": "heading2",
                        },
                    },
                ],
            }
        }
    )
    conn.delete_by_query = AsyncMock(return_value={"deleted": 5})
    conn.count = AsyncMock(return_value={"count": 10})
    return conn


@pytest.fixture
def client(es_config: ESConfig, mock_es_conn: AsyncMock) -> ESClient:
    """构造已注入 Mock 连接的 ESClient"""
    c = ESClient(es_config)
    c._conn = mock_es_conn
    return c


@pytest.fixture
def client_custom(es_config_custom: ESConfig) -> ESClient:
    """使用自定义配置的 ESClient"""
    return ESClient(es_config_custom)


# ============================================================
# ESConfig 数据类测试
# ============================================================


class TestESConfig:
    def test_default_values(self):
        cfg = ESConfig()
        assert cfg.url == "http://localhost:9200"
        assert cfg.heap_size == "1g"
        assert cfg.index_prefix == "project"
        assert cfg.bulk_chunk_size == 100
        assert cfg.bulk_timeout_s == 30
        assert cfg.default_top_k == 50
        assert cfg.analyzer == "ik_smart"

    def test_custom_values(self, es_config_custom: ESConfig):
        cfg = es_config_custom
        assert cfg.url == "http://es-custom:9200"
        assert cfg.index_prefix == "custom_prefix"
        assert cfg.bulk_chunk_size == 50
        assert cfg.bulk_timeout_s == 15
        assert cfg.default_top_k == 30
        assert cfg.analyzer == "ik_max_word"

    def test_dataclass_is_mutable(self):
        cfg = ESConfig()
        cfg.bulk_chunk_size = 200
        assert cfg.bulk_chunk_size == 200


# ============================================================
# index_name() 命名规则测试
# ============================================================


class TestIndexName:
    def test_default_prefix(self, client: ESClient):
        assert client.index_name("proj_001") == "project_proj_001_docs"

    def test_custom_prefix(self, client_custom: ESClient):
        assert client_custom.index_name("proj_001") == "custom_prefix_proj_001_docs"

    def test_uuid_project_id(self, client: ESClient):
        idx = client.index_name("a1b2c3d4-e5f6-7890-abcd-ef1234567890")
        assert idx.startswith("project_")
        assert idx.endswith("_docs")

    def test_no_trailing_underscore_issues(self, client: ESClient):
        """验证 project_id 含特殊字符时不会产生非法格式"""
        idx = client.index_name("test-project_v2")
        assert idx == "project_test-project_v2_docs"


# ============================================================
# create_index() 测试
# ============================================================


class TestCreateIndex:
    async def test_creates_index_when_not_exists(
        self, client: ESClient, mock_es_conn: AsyncMock
    ):
        mock_es_conn.indices.exists.return_value = False

        await client.create_index("proj_001")

        mock_es_conn.indices.exists.assert_called_once_with(
            index="project_proj_001_docs"
        )
        mock_es_conn.indices.create.assert_called_once()

    async def test_skips_creation_when_index_already_exists(
        self, client: ESClient, mock_es_conn: AsyncMock
    ):
        mock_es_conn.indices.exists.return_value = True

        await client.create_index("proj_001")

        mock_es_conn.indices.exists.assert_called_once()
        mock_es_conn.indices.create.assert_not_called()

    async def test_settings_passed_correctly(
        self, client: ESClient, mock_es_conn: AsyncMock
    ):
        mock_es_conn.indices.exists.return_value = False

        await client.create_index("proj_001")

        call_kwargs = mock_es_conn.indices.create.call_args
        _, kwargs = call_kwargs
        assert kwargs["index"] == "project_proj_001_docs"
        body = kwargs["body"]
        settings = body["settings"]
        assert settings["number_of_shards"] == 1
        assert settings["number_of_replicas"] == 0
        assert settings["refresh_interval"] == "5s"

    async def test_mappings_passed_correctly(
        self, client: ESClient, mock_es_conn: AsyncMock
    ):
        mock_es_conn.indices.exists.return_value = False

        await client.create_index("proj_001")

        _, kwargs = mock_es_conn.indices.create.call_args
        body = kwargs["body"]
        props = body["mappings"]["properties"]

        # keyword fields
        assert props["doc_id"]["type"] == "keyword"
        assert props["parent_chunk_id"]["type"] == "keyword"
        assert props["chunk_type"]["type"] == "keyword"
        assert props["project_id"]["type"] == "keyword"
        assert props["company"]["type"] == "keyword"

        # text fields with ik_smart
        assert props["text"]["type"] == "text"
        assert props["text"]["analyzer"] == "ik_smart"
        assert props["text"]["search_analyzer"] == "ik_smart"
        assert props["text"]["index_options"] == "positions"

        assert props["headings_context"]["type"] == "text"
        assert props["headings_context"]["analyzer"] == "ik_smart"

        assert props["doc_title"]["type"] == "text"
        assert props["doc_title"]["analyzer"] == "ik_smart"

        # integer_range
        assert props["page_range"]["type"] == "integer_range"

        # integer fields
        assert props["token_count"]["type"] == "integer"
        assert props["fiscal_year"]["type"] == "integer"
        assert props["page_num"]["type"] == "integer"
        assert props["doc_version"]["type"] == "integer"

        # date
        assert props["created_at"]["type"] == "date"

    async def test_lazy_connection_created(
        self, es_config: ESConfig
    ):
        """验证 _ensure_conn 在未预先注入连接时创建新连接"""
        with patch(
            "src.infrastructure.clients.es_client.AsyncElasticsearch"
        ) as mock_cls:
            mock_instance = AsyncMock()
            mock_instance.indices = AsyncMock()
            mock_instance.indices.exists = AsyncMock(return_value=True)
            mock_cls.return_value = mock_instance

            c = ESClient(es_config)
            await c.create_index("proj_001")

            mock_cls.assert_called_once_with(
                ["http://localhost:9200"],
                sniff_on_start=False,
                sniff_on_connection_fail=False,
            )


# ============================================================
# close_index() 测试
# ============================================================


class TestCloseIndex:
    async def test_closes_index(
        self, client: ESClient, mock_es_conn: AsyncMock
    ):
        await client.close_index("proj_001")

        mock_es_conn.indices.close.assert_called_once_with(
            index="project_proj_001_docs"
        )


# ============================================================
# bulk_index_parents() 测试
# ============================================================


class TestBulkIndexParents:
    @pytest.fixture
    def sample_chunk(self) -> dict:
        """最小有效的父块 dict"""
        return {
            "doc_id": "doc_abc",
            "parent_chunk_id": "doc_abc_p1",
            "text": "这是一段测试文本内容",
            "headings_context": "第一章 公司概况",
            "page_range": {"gte": 1, "lte": 3},
            "token_count": 128,
            "chunk_type": "text",
            "project_id": "proj_001",
            "company": "测试公司",
            "fiscal_year": 2024,
            "page_num": 1,
            "doc_version": 1,
        }

    async def test_single_batch_writes(
        self, client: ESClient, mock_es_conn: AsyncMock, sample_chunk: dict
    ):
        """少于 bulk_chunk_size 时只发一批"""
        chunks = [sample_chunk] * 50
        mock_es_conn.bulk.return_value = {"errors": False}

        result = await client.bulk_index_parents(chunks)

        assert result == 50
        mock_es_conn.bulk.assert_called_once()

    async def test_multi_batch_splits_correctly(
        self, client: ESClient, mock_es_conn: AsyncMock, sample_chunk: dict
    ):
        """150 条 -> 2 批（100 + 50）"""
        chunks = []
        for i in range(150):
            c = dict(sample_chunk)
            c["parent_chunk_id"] = f"doc_abc_p{i}"
            chunks.append(c)

        mock_es_conn.bulk.return_value = {"errors": False}

        result = await client.bulk_index_parents(chunks)

        assert result == 150
        assert mock_es_conn.bulk.call_count == 2

    async def test_batch_sizes_on_boundary(
        self, client: ESClient, mock_es_conn: AsyncMock, sample_chunk: dict
    ):
        """刚好 100 条 -> 1 批"""
        chunks = []
        for i in range(100):
            c = dict(sample_chunk)
            c["parent_chunk_id"] = f"doc_abc_p{i}"
            chunks.append(c)

        mock_es_conn.bulk.return_value = {"errors": False}

        result = await client.bulk_index_parents(chunks)

        assert result == 100
        assert mock_es_conn.bulk.call_count == 1

    async def test_batch_sizes_101(
        self, client: ESClient, mock_es_conn: AsyncMock, sample_chunk: dict
    ):
        """101 条 -> 2 批"""
        chunks = []
        for i in range(101):
            c = dict(sample_chunk)
            c["parent_chunk_id"] = f"doc_abc_p{i}"
            chunks.append(c)

        mock_es_conn.bulk.return_value = {"errors": False}

        result = await client.bulk_index_parents(chunks)

        assert result == 101
        assert mock_es_conn.bulk.call_count == 2

    async def test_empty_chunks(
        self, client: ESClient, mock_es_conn: AsyncMock
    ):
        """空列表不触发 bulk 调用"""
        result = await client.bulk_index_parents([])
        assert result == 0
        mock_es_conn.bulk.assert_not_called()

    async def test_bulk_body_contains_idempotent_id(
        self, client: ESClient, mock_es_conn: AsyncMock, sample_chunk: dict
    ):
        """验证 _id=parent_chunk_id 保证幂等"""
        await client.bulk_index_parents([sample_chunk])

        call_args = mock_es_conn.bulk.call_args
        body = call_args.kwargs["body"]
        # body[0] is the index action, body[1] is the document
        assert body[0]["index"]["_id"] == "doc_abc_p1"

    async def test_bulk_body_includes_all_fields(
        self, client: ESClient, mock_es_conn: AsyncMock, sample_chunk: dict
    ):
        """验证 body 包含全部必需字段"""
        await client.bulk_index_parents([sample_chunk])

        body = mock_es_conn.bulk.call_args.kwargs["body"]
        doc = body[1]
        assert doc["doc_id"] == "doc_abc"
        assert doc["parent_chunk_id"] == "doc_abc_p1"
        assert doc["text"] == "这是一段测试文本内容"
        assert doc["headings_context"] == "第一章 公司概况"
        assert doc["page_range"]["gte"] == 1
        assert doc["page_range"]["lte"] == 3
        assert doc["token_count"] == 128
        assert doc["chunk_type"] == "text"
        assert doc["project_id"] == "proj_001"
        assert doc["company"] == "测试公司"
        assert doc["fiscal_year"] == 2024
        assert doc["page_num"] == 1
        assert doc["doc_version"] == 1

    async def test_bulk_body_index_name_uses_project_id(
        self, client: ESClient, mock_es_conn: AsyncMock, sample_chunk: dict
    ):
        """验证 _index 从 chunk['project_id'] 派生"""
        await client.bulk_index_parents([sample_chunk])

        body = mock_es_conn.bulk.call_args.kwargs["body"]
        assert body[0]["index"]["_index"] == "project_proj_001_docs"

    async def test_bulk_errors_not_counted(
        self, client: ESClient, mock_es_conn: AsyncMock, sample_chunk: dict
    ):
        """bulk 返回 errors=True 时不计入 indexed"""
        mock_es_conn.bulk.return_value = {"errors": True}

        result = await client.bulk_index_parents([sample_chunk])
        assert result == 0

    async def test_default_values_for_missing_keys(
        self, client: ESClient, mock_es_conn: AsyncMock
    ):
        """验证缺失可选字段时使用默认值"""
        minimal_chunk = {
            "doc_id": "doc_min",
            "parent_chunk_id": "doc_min_p1",
            "text": "minimal text",
            "page_range": {"gte": 1, "lte": 1},
            "chunk_type": "text",
            "project_id": "proj_001",
        }
        await client.bulk_index_parents([minimal_chunk])

        body = mock_es_conn.bulk.call_args.kwargs["body"]
        doc = body[1]
        assert doc["headings_context"] == ""
        assert doc["token_count"] == 0
        assert doc["company"] == ""
        assert doc["fiscal_year"] == 0
        assert doc["page_num"] == 0
        assert doc["doc_version"] == 1

    async def test_timeout_propagated(
        self, client: ESClient, mock_es_conn: AsyncMock, sample_chunk: dict
    ):
        """验证 timeout 参数传递到 bulk 调用"""
        await client.bulk_index_parents([sample_chunk])

        assert "timeout" in mock_es_conn.bulk.call_args.kwargs
        assert mock_es_conn.bulk.call_args.kwargs["timeout"] == "30s"

    async def test_custom_bulk_size(
        self, es_config_custom: ESConfig, mock_es_conn: AsyncMock, sample_chunk: dict
    ):
        """自定义 bulk_chunk_size=50 时，51 条应分成 2 批"""
        client_cust = ESClient(es_config_custom)
        client_cust._conn = mock_es_conn

        chunks = []
        for i in range(51):
            c = dict(sample_chunk)
            c["parent_chunk_id"] = f"doc_abc_p{i}"
            chunks.append(c)

        mock_es_conn.bulk.return_value = {"errors": False}

        result = await client_cust.bulk_index_parents(chunks)
        assert result == 51
        assert mock_es_conn.bulk.call_count == 2


# ============================================================
# bm25_search() 测试
# ============================================================


class TestBM25Search:
    async def test_basic_search_returns_results(
        self, client: ESClient, mock_es_conn: AsyncMock
    ):
        results = await client.bm25_search("营收增长", "proj_001")
        assert len(results) == 2
        assert results[0]["score"] == 3.5
        assert results[0]["doc_id"] == "doc_abc"
        assert results[0]["text"] == "text content"

    async def test_default_top_k(self, client: ESClient, mock_es_conn: AsyncMock):
        """未指定 top_k 时使用 default_top_k=50"""
        await client.bm25_search("query", "proj_001")

        _, kwargs = mock_es_conn.search.call_args
        assert kwargs["body"]["size"] == 50

    async def test_custom_top_k(self, client: ESClient, mock_es_conn: AsyncMock):
        """指定 top_k 应传递到 size"""
        await client.bm25_search("query", "proj_001", top_k=10)

        _, kwargs = mock_es_conn.search.call_args
        assert kwargs["body"]["size"] == 10

    async def test_search_uses_correct_index(
        self, client: ESClient, mock_es_conn: AsyncMock
    ):
        await client.bm25_search("query", "proj_001")

        _, kwargs = mock_es_conn.search.call_args
        assert kwargs["index"] == "project_proj_001_docs"

    async def test_query_dsl_structure(
        self, client: ESClient, mock_es_conn: AsyncMock
    ):
        """验证 DSM 结构: bool(must + filter)"""
        await client.bm25_search("营收增长", "proj_001")

        _, kwargs = mock_es_conn.search.call_args
        query = kwargs["body"]["query"]
        assert "bool" in query
        assert "must" in query["bool"]
        assert "filter" in query["bool"]

    async def test_multi_match_fields(
        self, client: ESClient, mock_es_conn: AsyncMock
    ):
        """验证 multi_match 的 fields 权重"""
        await client.bm25_search("营收增长", "proj_001")

        _, kwargs = mock_es_conn.search.call_args
        mm = kwargs["body"]["query"]["bool"]["must"][0]["multi_match"]
        assert mm["query"] == "营收增长"
        assert "text^2" in mm["fields"]
        assert "headings_context" in mm["fields"]
        assert mm["type"] == "best_fields"

    async def test_project_id_filter_injected(
        self, client: ESClient, mock_es_conn: AsyncMock
    ):
        """验证 project_id 强制注入 bool filter（数据隔离）"""
        await client.bm25_search("query", "proj_001")

        _, kwargs = mock_es_conn.search.call_args
        filters = kwargs["body"]["query"]["bool"]["filter"]
        assert {"term": {"project_id": "proj_001"}} in filters

    async def test_no_optional_filters_by_default(
        self, client: ESClient, mock_es_conn: AsyncMock
    ):
        """不传 fiscal_year 和 company 时只有 project_id filter"""
        await client.bm25_search("query", "proj_001")

        _, kwargs = mock_es_conn.search.call_args
        filters = kwargs["body"]["query"]["bool"]["filter"]
        assert len(filters) == 1
        assert filters[0] == {"term": {"project_id": "proj_001"}}

    async def test_fiscal_year_filter(self, client: ESClient, mock_es_conn: AsyncMock):
        await client.bm25_search("query", "proj_001", filter_fiscal_year=2024)

        _, kwargs = mock_es_conn.search.call_args
        filters = kwargs["body"]["query"]["bool"]["filter"]
        expected = [
            {"term": {"project_id": "proj_001"}},
            {"term": {"fiscal_year": 2024}},
        ]
        assert filters == expected

    async def test_company_filter(self, client: ESClient, mock_es_conn: AsyncMock):
        await client.bm25_search(
            "query", "proj_001", filter_company="贵州茅台"
        )

        _, kwargs = mock_es_conn.search.call_args
        filters = kwargs["body"]["query"]["bool"]["filter"]
        expected = [
            {"term": {"project_id": "proj_001"}},
            {"term": {"company": "贵州茅台"}},
        ]
        assert filters == expected

    async def test_both_optional_filters(
        self, client: ESClient, mock_es_conn: AsyncMock
    ):
        await client.bm25_search(
            "query", "proj_001",
            filter_fiscal_year=2024,
            filter_company="贵州茅台",
        )

        _, kwargs = mock_es_conn.search.call_args
        filters = kwargs["body"]["query"]["bool"]["filter"]
        expected = [
            {"term": {"project_id": "proj_001"}},
            {"term": {"fiscal_year": 2024}},
            {"term": {"company": "贵州茅台"}},
        ]
        assert filters == expected

    async def test_source_fields(self, client: ESClient, mock_es_conn: AsyncMock):
        """验证 _source 限制返回字段"""
        await client.bm25_search("query", "proj_001")

        _, kwargs = mock_es_conn.search.call_args
        source = kwargs["body"]["_source"]
        assert "doc_id" in source
        assert "parent_chunk_id" in source
        assert "text" in source
        assert "page_num" in source
        assert "headings_context" in source

    async def test_empty_results(self, client: ESClient, mock_es_conn: AsyncMock):
        """ES 返回 0 条命中"""
        mock_es_conn.search.return_value = {
            "hits": {"total": {"value": 0}, "hits": []}
        }
        results = await client.bm25_search("no_match", "proj_001")
        assert results == []

    async def test_score_merged_into_source(
        self, client: ESClient, mock_es_conn: AsyncMock
    ):
        """验证 _score 合并到返回 dict 的 score 字段"""
        results = await client.bm25_search("query", "proj_001")
        assert results[0]["score"] == 3.5
        assert results[1]["score"] == 1.2


# ============================================================
# delete_by_doc_id() 测试
# ============================================================


class TestDeleteByDocId:
    async def test_deletes_by_doc_id(
        self, client: ESClient, mock_es_conn: AsyncMock
    ):
        result = await client.delete_by_doc_id("proj_001", "doc_target")

        assert result == 5
        mock_es_conn.delete_by_query.assert_called_once()
        _, kwargs = mock_es_conn.delete_by_query.call_args
        assert kwargs["index"] == "project_proj_001_docs"
        assert kwargs["body"]["query"]["term"]["doc_id"] == "doc_target"
        assert kwargs["conflicts"] == "proceed"

    async def test_zero_deleted(self, client: ESClient, mock_es_conn: AsyncMock):
        mock_es_conn.delete_by_query.return_value = {"deleted": 0}
        result = await client.delete_by_doc_id("proj_001", "doc_noexist")
        assert result == 0

    async def test_missing_deleted_key(self, client: ESClient, mock_es_conn: AsyncMock):
        mock_es_conn.delete_by_query.return_value = {}
        result = await client.delete_by_doc_id("proj_001", "doc_abc")
        assert result == 0


# ============================================================
# count_by_doc_id() 测试
# ============================================================


class TestCountByDocId:
    async def test_counts_documents(self, client: ESClient, mock_es_conn: AsyncMock):
        result = await client.count_by_doc_id("proj_001", "doc_target")

        assert result == 10
        mock_es_conn.count.assert_called_once()
        _, kwargs = mock_es_conn.count.call_args
        assert kwargs["index"] == "project_proj_001_docs"
        assert kwargs["body"]["query"]["term"]["doc_id"] == "doc_target"

    async def test_zero_count(self, client: ESClient, mock_es_conn: AsyncMock):
        mock_es_conn.count.return_value = {"count": 0}
        result = await client.count_by_doc_id("proj_001", "doc_noexist")
        assert result == 0

    async def test_missing_count_key(self, client: ESClient, mock_es_conn: AsyncMock):
        mock_es_conn.count.return_value = {}
        result = await client.count_by_doc_id("proj_001", "doc_abc")
        assert result == 0


# ============================================================
# 初始化与连接测试
# ============================================================


class TestInitialization:
    def test_stores_config(self, es_config: ESConfig):
        c = ESClient(es_config)
        assert c._cfg is es_config

    def test_conn_is_none_initially(self, es_config: ESConfig):
        c = ESClient(es_config)
        assert c._conn is None

    async def test_ensure_conn_creates_async_elasticsearch(self, es_config: ESConfig):
        """验证首次调用 _ensure_conn 时创建真正的 AsyncElasticsearch"""
        with patch(
            "src.infrastructure.clients.es_client.AsyncElasticsearch"
        ) as mock_cls:
            mock_instance = AsyncMock()
            mock_cls.return_value = mock_instance

            c = ESClient(es_config)
            conn = await c._ensure_conn()

            assert conn is not None
            mock_cls.assert_called_once_with(
                ["http://localhost:9200"],
                sniff_on_start=False,
                sniff_on_connection_fail=False,
            )
            assert c._conn is mock_instance

    async def test_ensure_conn_reuses_existing_connection(
        self, es_config: ESConfig
    ):
        """验证第二次调用 _ensure_conn 不创建新连接"""
        with patch(
            "src.infrastructure.clients.es_client.AsyncElasticsearch"
        ) as mock_cls:
            mock_instance = AsyncMock()
            mock_cls.return_value = mock_instance

            c = ESClient(es_config)
            conn1 = await c._ensure_conn()
            conn2 = await c._ensure_conn()

            assert conn1 is conn2
            mock_cls.assert_called_once()
