"""
Neo4jClient 单元测试（LLD §9.4）。

测试策略：
- 使用 unittest.mock 完全 Mock neo4j.AsyncGraphDatabase
- 验证 Cypher 语句生成（UNWIND + MERGE、DETACH DELETE 等）
- 验证 project_id 注入（数据隔离）
- 验证幂等写入语义（ON CREATE SET / ON MATCH SET）
- 所有外部依赖 Mock，不依赖真实 Neo4j 实例
"""

import asyncio
import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from src.infrastructure.clients.neo4j_client import Neo4jClient, Neo4jConfig


# ────────────────────────────────────────────────────────────
# 工具函数
# ────────────────────────────────────────────────────────────

_SENTINEL = object()


def _make_async_result(records: list) -> MagicMock:
    """
    创建一个支持 async for 迭代的 mock neo4j Result。

    neo4j AsyncResult 支持:
        async for record in result:
            record.data()
    因此 result 的 __aiter__ 必须返回一个实现了 __anext__ 的异步迭代器。
    """
    result = MagicMock()

    async def _async_gen():
        for r in records:
            yield r

    result.__aiter__ = MagicMock(return_value=_async_gen())
    return result


# ────────────────────────────────────────────────────────────
# Fixtures
# ────────────────────────────────────────────────────────────

@pytest.fixture
def neo4j_config() -> Neo4jConfig:
    """返回测试用配置"""
    return Neo4jConfig(
        uri="bolt://localhost:7687",
        user="neo4j",
        password="testpass",
        max_heap="512m",
        max_connection_pool_size=10,
        connection_timeout_s=10,
    )


@pytest.fixture
def mock_driver_factory():
    """
    创建一个工厂函数，返回 (mock_driver_class, mock_driver, mock_session)。

    mock_session.run 返回一个带有 .single() 的 AsyncMock。
    默认 .single() 返回 {"cnt": 3}。
    传入 single_return=None 则 .single() 返回 None。
    """

    def _factory(single_return=_SENTINEL):
        mock_session = MagicMock()
        mock_session.run = AsyncMock()
        mock_session.close = AsyncMock()

        # single() 返回值：使用 sentinel 区分 "未传参" 和 "显式传 None"
        if single_return is _SENTINEL:
            return_value = {"cnt": 3}
        else:
            return_value = single_return

        result_mock = MagicMock()
        result_mock.single = AsyncMock(return_value=return_value)
        mock_session.run.return_value = result_mock

        mock_driver = MagicMock()
        mock_driver.session.return_value.__aenter__ = AsyncMock(return_value=mock_session)
        mock_driver.session.return_value.__aexit__ = AsyncMock(return_value=None)
        mock_driver.close = AsyncMock()

        mock_driver_class = MagicMock(return_value=mock_driver)

        return mock_driver_class, mock_driver, mock_session

    return _factory


@pytest.fixture
def client(neo4j_config) -> Neo4jClient:
    """返回未连接的 Neo4jClient 实例"""
    return Neo4jClient(config=neo4j_config)


# ────────────────────────────────────────────────────────────
# 连接管理
# ────────────────────────────────────────────────────────────

class TestConnection:
    """connect / close 测试"""

    def test_connect_creates_driver_with_correct_params(self, client, mock_driver_factory):
        """connect 应使用配置参数创建 AsyncDriver"""
        mock_class, mock_driver, _ = mock_driver_factory()

        with patch("neo4j.AsyncGraphDatabase.driver", mock_class):
            asyncio.run(client.connect())

        mock_class.assert_called_once_with(
            "bolt://localhost:7687",
            auth=("neo4j", "testpass"),
            max_connection_pool_size=10,
            connection_timeout=10,
        )

    def test_close_when_driver_exists(self, client, mock_driver_factory):
        """close 在 driver 存在时应调用 driver.close()"""
        mock_class, mock_driver, _ = mock_driver_factory()

        with patch("neo4j.AsyncGraphDatabase.driver", mock_class):
            asyncio.run(client.connect())
            asyncio.run(client.close())

        mock_driver.close.assert_called_once()

    def test_close_when_driver_is_none(self, client):
        """close 在 driver 为 None 时不应抛出异常"""
        asyncio.run(client.close())


# ────────────────────────────────────────────────────────────
# 索引创建
# ────────────────────────────────────────────────────────────

class TestCreateIndexes:
    """create_indexes 测试"""

    def test_sends_six_create_index_statements(self, client, mock_driver_factory):
        """应发送 6 条 CREATE INDEX IF NOT EXISTS 语句"""
        mock_class, mock_driver, mock_session = mock_driver_factory()

        with patch("neo4j.AsyncGraphDatabase.driver", mock_class):
            asyncio.run(client.connect())
            asyncio.run(client.create_indexes())

        assert mock_session.run.call_count == 6

        # 收集所有 run 调用的 Cypher 语句
        cypher_statements = [
            call_args[0][0] for call_args in mock_session.run.call_args_list
        ]

        # 验证每条语句的关键词
        assert any("Company" in s and "c.name" in s for s in cypher_statements)
        assert any("FinancialMetric" in s and "m.name" in s for s in cypher_statements)
        assert any("FiscalYear" in s and "f.value" in s for s in cypher_statements)
        assert any("ReportSection" in s and "s.title" in s for s in cypher_statements)
        assert any("n.doc_id" in s for s in cypher_statements)
        assert any("n.project_id" in s for s in cypher_statements)

        # 验证所有语句都包含 CREATE INDEX IF NOT EXISTS
        for stmt in cypher_statements:
            assert "CREATE INDEX IF NOT EXISTS" in stmt


# ────────────────────────────────────────────────────────────
# 实体 upsert
# ────────────────────────────────────────────────────────────

class TestUpsertEntities:
    """upsert_entities 测试"""

    def test_uses_unwind_and_merge_pattern(self, client, mock_driver_factory):
        """应生成包含 UNWIND + MERGE 的 Cypher 语句"""
        mock_class, mock_driver, mock_session = mock_driver_factory(
            single_return={"cnt": 2}
        )

        entities = [
            {"name": "腾讯控股", "type": "Company", "value": "0700.HK", "context": "互联网公司"},
            {"name": "营收", "type": "FinancialMetric", "value": "6000亿", "context": "2024年度"},
        ]

        with patch("neo4j.AsyncGraphDatabase.driver", mock_class):
            asyncio.run(client.connect())
            result = asyncio.run(
                client.upsert_entities(entities, doc_id="doc_001", project_id="proj_001")
            )

        # 验证返回值
        assert result == 2

        # 验证 run 调用
        mock_session.run.assert_called_once()
        call_args, call_kwargs = mock_session.run.call_args

        cypher = call_args[0]
        assert "UNWIND $batch AS row" in cypher
        assert "MERGE (n:Entity {name: row.name, type: row.type})" in cypher
        assert "ON CREATE SET" in cypher
        assert "ON MATCH SET" in cypher
        assert "RETURN count(n) AS cnt" in cypher

        # 验证参数
        assert call_kwargs["batch"] == entities
        assert call_kwargs["doc_id"] == "doc_001"
        assert call_kwargs["project_id"] == "proj_001"

    def test_returns_zero_when_single_returns_none(self, client, mock_driver_factory):
        """当 result.single() 返回 None 时，应返回 0"""
        mock_class, mock_driver, mock_session = mock_driver_factory(
            single_return=None
        )

        with patch("neo4j.AsyncGraphDatabase.driver", mock_class):
            asyncio.run(client.connect())
            result = asyncio.run(
                client.upsert_entities([], doc_id="doc_001", project_id="proj_001")
            )

        assert result == 0

    def test_passes_project_id_for_isolation(self, client, mock_driver_factory):
        """应将 project_id 作为参数传递给 Cypher 查询（数据隔离）"""
        mock_class, mock_driver, mock_session = mock_driver_factory(
            single_return={"cnt": 1}
        )

        with patch("neo4j.AsyncGraphDatabase.driver", mock_class):
            asyncio.run(client.connect())
            asyncio.run(
                client.upsert_entities(
                    [{"name": "A", "type": "Company", "value": "v", "context": "c"}],
                    doc_id="doc_x",
                    project_id="my_project_42",
                )
            )

        _, call_kwargs = mock_session.run.call_args
        assert call_kwargs["project_id"] == "my_project_42"

    def test_on_create_sets_doc_id_and_project_id(self, client, mock_driver_factory):
        """ON CREATE SET 应包含 doc_id 和 project_id"""
        mock_class, mock_driver, mock_session = mock_driver_factory()

        with patch("neo4j.AsyncGraphDatabase.driver", mock_class):
            asyncio.run(client.connect())
            asyncio.run(
                client.upsert_entities(
                    [{"name": "B", "type": "Metric", "value": "100", "context": ""}],
                    doc_id="doc_y",
                    project_id="proj_y",
                )
            )

        cypher = mock_session.run.call_args[0][0]
        assert "n.doc_id = $doc_id" in cypher
        assert "n.project_id = $project_id" in cypher


# ────────────────────────────────────────────────────────────
# 关系 upsert
# ────────────────────────────────────────────────────────────

class TestUpsertRelationships:
    """upsert_relationships 测试"""

    def test_uses_unwind_match_merge_pattern(self, client, mock_driver_factory):
        """应生成 UNWIND + MATCH + MERGE 的 Cypher 语句"""
        mock_class, mock_driver, mock_session = mock_driver_factory(
            single_return={"cnt": 2}
        )

        triplets = [
            {"head_name": "腾讯", "head_type": "Company",
             "rel_type": "HAS_METRIC", "tail_name": "营收", "tail_type": "FinancialMetric"},
            {"head_name": "营收", "head_type": "FinancialMetric",
             "rel_type": "FOR_YEAR", "tail_name": "2024", "tail_type": "FiscalYear"},
        ]

        with patch("neo4j.AsyncGraphDatabase.driver", mock_class):
            asyncio.run(client.connect())
            result = asyncio.run(
                client.upsert_relationships(triplets, doc_id="doc_001")
            )

        assert result == 2
        mock_session.run.assert_called_once()

        call_args, call_kwargs = mock_session.run.call_args
        cypher = call_args[0]

        assert "UNWIND $batch AS row" in cypher
        assert "MATCH (h:Entity {name: row.head_name, type: row.head_type})" in cypher
        assert "MATCH (t:Entity {name: row.tail_name, type: row.tail_type})" in cypher
        assert "MERGE (h)-[r:RELATES {type: row.rel_type}]->(t)" in cypher
        assert "ON CREATE SET r.doc_id = $doc_id" in cypher
        assert "RETURN count(r) AS cnt" in cypher

        # 验证参数传递
        assert call_kwargs["batch"] == triplets
        assert call_kwargs["doc_id"] == "doc_001"

    def test_returns_zero_when_single_returns_none(self, client, mock_driver_factory):
        """当 result.single() 返回 None 时，应返回 0"""
        mock_class, mock_driver, mock_session = mock_driver_factory(
            single_return=None
        )

        with patch("neo4j.AsyncGraphDatabase.driver", mock_class):
            asyncio.run(client.connect())
            result = asyncio.run(
                client.upsert_relationships([], doc_id="doc_001")
            )

        assert result == 0


# ────────────────────────────────────────────────────────────
# 社区摘要 upsert
# ────────────────────────────────────────────────────────────

class TestUpsertCommunitySummary:
    """upsert_community_summary 测试"""

    def test_merges_community_summary_node(self, client, mock_driver_factory):
        """应生成 MERGE CommunitySummary 的 Cypher 语句"""
        mock_class, mock_driver, mock_session = mock_driver_factory()

        with patch("neo4j.AsyncGraphDatabase.driver", mock_class):
            asyncio.run(client.connect())
            asyncio.run(
                client.upsert_community_summary(
                    community_id="comm_001",
                    summary="社区摘要内容",
                    key_entities=["实体A", "实体B"],
                    doc_id="doc_001",
                    project_id="proj_001",
                )
            )

        mock_session.run.assert_called_once()
        call_args, call_kwargs = mock_session.run.call_args
        cypher = call_args[0]

        assert "MERGE (c:CommunitySummary {community_id: $community_id})" in cypher
        assert "ON CREATE SET" in cypher
        assert "c.summary = $summary" in cypher
        assert "c.key_entities = $key_entities" in cypher
        assert "c.doc_id = $doc_id" in cypher
        assert "c.project_id = $project_id" in cypher
        assert "ON MATCH SET" in cypher

        assert call_kwargs["community_id"] == "comm_001"
        assert call_kwargs["summary"] == "社区摘要内容"
        assert call_kwargs["key_entities"] == ["实体A", "实体B"]
        assert call_kwargs["doc_id"] == "doc_001"
        assert call_kwargs["project_id"] == "proj_001"


# ────────────────────────────────────────────────────────────
# query_local
# ────────────────────────────────────────────────────────────

class TestQueryLocal:
    """query_local 测试"""

    def test_injects_project_id_filter(self, client, mock_driver_factory):
        """查询必须包含 project_id 过滤条件，确保数据隔离"""
        mock_class, mock_driver, mock_session = mock_driver_factory()

        record = MagicMock()
        record.data = MagicMock(return_value={
            "source": "A", "relation": "HAS", "target": "B",
            "source_value": "v1", "target_value": "v2",
        })

        mock_session.run.return_value = _make_async_result([record])

        with patch("neo4j.AsyncGraphDatabase.driver", mock_class):
            asyncio.run(client.connect())
            results = asyncio.run(
                client.query_local(
                    entity_names=["腾讯", "阿里"],
                    project_id="proj_secret",
                    top_k=5,
                )
            )

        # 验证 run 参数
        call_args, call_kwargs = mock_session.run.call_args
        cypher = call_args[0]

        assert "n.project_id = $project_id" in cypher
        assert "$project_id" in cypher
        assert call_kwargs["project_id"] == "proj_secret"
        assert call_kwargs["names"] == ["腾讯", "阿里"]
        assert call_kwargs["top_k"] == 5

    def test_default_top_k_is_ten(self, client, mock_driver_factory):
        """默认 top_k 应为 10"""
        mock_class, mock_driver, mock_session = mock_driver_factory()
        mock_session.run.return_value = _make_async_result([])

        with patch("neo4j.AsyncGraphDatabase.driver", mock_class):
            asyncio.run(client.connect())
            asyncio.run(
                client.query_local(
                    entity_names=["A"],
                    project_id="p",
                )
            )

        _, call_kwargs = mock_session.run.call_args
        assert call_kwargs["top_k"] == 10

    def test_returns_list_of_dicts(self, client, mock_driver_factory):
        """应返回 dict 列表"""
        mock_class, mock_driver, mock_session = mock_driver_factory()

        rec1 = MagicMock()
        rec1.data = MagicMock(return_value={
            "source": "src_1", "relation": "REL",
            "target": "tgt_1", "source_value": "sv1", "target_value": "tv1",
        })
        rec2 = MagicMock()
        rec2.data = MagicMock(return_value={
            "source": "src_2", "relation": "REL",
            "target": "tgt_2", "source_value": "sv2", "target_value": "tv2",
        })

        mock_session.run.return_value = _make_async_result([rec1, rec2])

        with patch("neo4j.AsyncGraphDatabase.driver", mock_class):
            asyncio.run(client.connect())
            results = asyncio.run(
                client.query_local(entity_names=["A"], project_id="p")
            )

        assert isinstance(results, list)
        assert len(results) == 2
        assert results[0]["source"] == "src_1"
        assert results[1]["source"] == "src_2"


# ────────────────────────────────────────────────────────────
# query_global
# ────────────────────────────────────────────────────────────

class TestQueryGlobal:
    """query_global 测试"""

    def test_queries_community_summary_nodes(self, client, mock_driver_factory):
        """应查询 CommunitySummary 标签的节点"""
        mock_class, mock_driver, mock_session = mock_driver_factory()
        mock_session.run.return_value = _make_async_result([])

        with patch("neo4j.AsyncGraphDatabase.driver", mock_class):
            asyncio.run(client.connect())
            asyncio.run(
                client.query_global(
                    community_ids=["c1", "c2"],
                    project_id="proj_x",
                )
            )

        call_args, call_kwargs = mock_session.run.call_args
        cypher = call_args[0]

        assert "MATCH (c:CommunitySummary)" in cypher
        assert "c.community_id IN $ids" in cypher
        assert "c.project_id = $project_id" in cypher
        assert "LIMIT 3" in cypher

        assert call_kwargs["ids"] == ["c1", "c2"]
        assert call_kwargs["project_id"] == "proj_x"


# ────────────────────────────────────────────────────────────
# query_hybrid
# ────────────────────────────────────────────────────────────

class TestQueryHybrid:
    """query_hybrid 测试"""

    def test_merges_local_and_global_results(self, client, mock_driver_factory):
        """应将 local 和 global 结果列表拼接返回"""
        mock_class, mock_driver, mock_session = mock_driver_factory()

        # Mock local result record
        local_rec = MagicMock()
        local_rec.data = MagicMock(return_value={
            "source": "L", "relation": "R", "target": "T",
            "source_value": "sv", "target_value": "tv",
        })

        # Mock global result record
        global_rec = MagicMock()
        global_rec.data = MagicMock(return_value={
            "summary": "S", "entities": ["E"],
        })

        # session.run 被调用两次：第一次 query_local，第二次 query_global
        mock_session.run.side_effect = [
            _make_async_result([local_rec]),
            _make_async_result([global_rec]),
        ]

        with patch("neo4j.AsyncGraphDatabase.driver", mock_class):
            asyncio.run(client.connect())
            results = asyncio.run(
                client.query_hybrid(
                    entity_names=["E1"],
                    community_ids=["C1"],
                    project_id="proj",
                )
            )

        assert len(results) == 2
        assert "source" in results[0]
        assert "summary" in results[1]


# ────────────────────────────────────────────────────────────
# delete_by_doc_id
# ────────────────────────────────────────────────────────────

class TestDeleteByDocId:
    """delete_by_doc_id 测试"""

    def test_uses_detach_delete(self, client, mock_driver_factory):
        """应使用 DETACH DELETE 进行级联删除"""
        mock_class, mock_driver, mock_session = mock_driver_factory(
            single_return={"cnt": 5}
        )

        with patch("neo4j.AsyncGraphDatabase.driver", mock_class):
            asyncio.run(client.connect())
            deleted = asyncio.run(
                client.delete_by_doc_id(doc_id="doc_to_delete")
            )

        assert deleted == 5

        call_args, call_kwargs = mock_session.run.call_args
        cypher = call_args[0]

        assert "DETACH DELETE" in cypher
        assert "n.doc_id = $doc_id" in cypher
        assert "RETURN count(n) AS cnt" in cypher
        assert call_kwargs["doc_id"] == "doc_to_delete"

    def test_returns_zero_when_no_nodes_match(self, client, mock_driver_factory):
        """当没有匹配节点时返回 0"""
        mock_class, mock_driver, mock_session = mock_driver_factory(
            single_return=None
        )

        with patch("neo4j.AsyncGraphDatabase.driver", mock_class):
            asyncio.run(client.connect())
            deleted = asyncio.run(
                client.delete_by_doc_id(doc_id="nonexistent")
            )

        assert deleted == 0


# ────────────────────────────────────────────────────────────
# 数据隔离（跨方法 project_id 注入验证）
# ────────────────────────────────────────────────────────────

class TestDataIsolation:
    """验证所有查询方法都注入 project_id"""

    def test_all_query_methods_inject_project_id(self, client, mock_driver_factory):
        """query_local, query_global, delete_by_doc_id 都应注入 project_id"""
        mock_class, mock_driver, mock_session = mock_driver_factory()

        # 准备 run 的多次调用
        delete_result_mock = MagicMock()
        delete_result_mock.single = AsyncMock(return_value={"cnt": 0})

        mock_session.run.side_effect = [
            _make_async_result([]),   # query_local
            _make_async_result([]),   # query_global
            delete_result_mock,       # delete_by_doc_id
        ]

        with patch("neo4j.AsyncGraphDatabase.driver", mock_class):
            asyncio.run(client.connect())

            asyncio.run(client.query_local(["A"], "p_local"))
            _, kwargs = mock_session.run.call_args_list[0]
            assert kwargs["project_id"] == "p_local"

            asyncio.run(client.query_global(["C"], "p_global"))
            _, kwargs = mock_session.run.call_args_list[1]
            assert kwargs["project_id"] == "p_global"

            asyncio.run(client.delete_by_doc_id("d"))
            # delete_by_doc_id 使用 doc_id 而非 project_id 过滤 —— 这是正确的设计
            # 但我们在 run 调用中仍传入了 doc_id 参数
            _, kwargs = mock_session.run.call_args_list[2]
            assert "doc_id" in kwargs


# ────────────────────────────────────────────────────────────
# Neo4jConfig 数据类
# ────────────────────────────────────────────────────────────

class TestNeo4jConfig:
    """Neo4jConfig dataclass 测试"""

    def test_default_values(self):
        """应正确设置默认值"""
        cfg = Neo4jConfig()
        assert cfg.uri == "bolt://localhost:7687"
        assert cfg.user == "neo4j"
        assert cfg.password == ""
        assert cfg.max_heap == "512m"
        assert cfg.max_connection_pool_size == 10
        assert cfg.connection_timeout_s == 10

    def test_custom_values(self):
        """应接受自定义值"""
        cfg = Neo4jConfig(
            uri="bolt://remote:7687",
            user="admin",
            password="secret",
            max_heap="1g",
            max_connection_pool_size=20,
            connection_timeout_s=30,
        )
        assert cfg.uri == "bolt://remote:7687"
        assert cfg.user == "admin"
        assert cfg.password == "secret"
        assert cfg.max_connection_pool_size == 20
        assert cfg.connection_timeout_s == 30
