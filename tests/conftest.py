"""
Pytest 共享 fixtures 与全局配置。

覆盖范围：
- 异步测试支持（pytest-asyncio auto 模式）
- 常用 Mock 对象（Dependency Injection 容器、Redis、ES、Milvus、Neo4j、DeepSeek）
- ConfigLoader fixture（从测试专用配置加载）
- 临时文件/目录 fixture
"""
import pytest
import pytest_asyncio
from unittest.mock import AsyncMock, MagicMock, patch
from pathlib import Path
from datetime import datetime
from typing import Any

# ============================================================
# 异步测试配置
# ============================================================

pytest_plugins = ("pytest_asyncio",)


@pytest.fixture(scope="session")
def project_root() -> Path:
    """项目根目录"""
    return Path(__file__).parent.parent


@pytest.fixture(scope="session")
def test_config_path(project_root: Path) -> Path:
    """config.yaml 路径"""
    return project_root / "src" / "config" / "config.yaml"


# ============================================================
# 时间与 ID 工具
# ============================================================

@pytest.fixture
def fake_now() -> datetime:
    """固定的"当前时间"（2026-07-30T12:00:00），便于断言"""
    return datetime(2026, 7, 30, 12, 0, 0)


@pytest.fixture
def sample_doc_id() -> str:
    """符合 doc_id 格式的测试用主键"""
    return "doc_a1b2c3d4e5f6a7b8"


@pytest.fixture
def sample_project_id() -> str:
    return "proj_test_001"


@pytest.fixture
def sample_session_id() -> str:
    return "sess_test_001"


# ============================================================
# 通用 AsyncMock 工厂
# ============================================================

@pytest.fixture
def async_mock() -> AsyncMock:
    """返回一个 AsyncMock 实例"""
    return AsyncMock()


# ============================================================
# Mock 基础设施客户端（所有 sub-Agent 的测试共享）
# ============================================================

@pytest.fixture
def mock_redis() -> MagicMock:
    """Mock Redis 客户端"""
    with patch("redis.Redis", autospec=True) as mock:
        client = mock.return_value
        client.ping.return_value = True
        client.get.return_value = None
        client.set.return_value = True
        client.delete.return_value = 1
        client.pipeline.return_value = MagicMock()
        # Async mock methods for redis asyncio
        client.aget = AsyncMock(return_value=None)
        client.aset = AsyncMock(return_value=True)
        client.adelete = AsyncMock(return_value=1)
        yield client


@pytest.fixture
def mock_elasticsearch() -> MagicMock:
    """Mock Elasticsearch 客户端"""
    with patch("elasticsearch.AsyncElasticsearch", autospec=True) as mock:
        client = mock.return_value
        client.ping = AsyncMock(return_value=True)
        client.indices.create = AsyncMock(return_value={"acknowledged": True})
        client.bulk = AsyncMock(return_value={"items": []})
        client.search = AsyncMock(return_value={"hits": {"total": {"value": 0}, "hits": []}})
        client.delete_by_query = AsyncMock(return_value={"deleted": 0})
        client.count = AsyncMock(return_value={"count": 0})
        yield client


@pytest.fixture
def mock_milvus() -> MagicMock:
    """Mock Milvus 客户端"""
    with patch("pymilvus.MilvusClient", autospec=True) as mock:
        client = mock.return_value
        client.create_collection = MagicMock()
        client.has_collection = MagicMock(return_value=True)
        client.insert = MagicMock(return_value={"insert_count": 0})
        client.search = MagicMock(return_value=[[]])
        client.delete = MagicMock(return_value={"delete_count": 0})
        client.query = MagicMock(return_value=[])
        yield client


@pytest.fixture
def mock_neo4j() -> MagicMock:
    """Mock Neo4j 客户端"""
    driver_mock = MagicMock()
    session_mock = MagicMock()

    async def mock_run(query, **kwargs):
        return MagicMock(data=MagicMock(return_value=[]), single=MagicMock(return_value=None))

    session_mock.run = AsyncMock(side_effect=mock_run)
    session_mock.close = AsyncMock()

    async def mock_session():
        return session_mock

    driver_mock.session = mock_session
    driver_mock.close = AsyncMock()

    with patch("neo4j.AsyncGraphDatabase.driver", return_value=driver_mock) as mock_driver:
        yield mock_driver


@pytest.fixture
def mock_httpx() -> MagicMock:
    """Mock HTTPX 异步客户端（DeepSeek API 调用）"""
    with patch("httpx.AsyncClient", autospec=True) as mock:
        client = mock.return_value
        client.__aenter__ = AsyncMock(return_value=client)
        client.__aexit__ = AsyncMock(return_value=None)

        # 默认成功响应
        response = MagicMock()
        response.status_code = 200
        response.json.return_value = {
            "choices": [{"message": {"content": "test response"}}],
            "usage": {"total_tokens": 100},
        }
        response.raise_for_status = MagicMock()
        client.post = AsyncMock(return_value=response)

        yield client


# ============================================================
# 临时文件与数据
# ============================================================

@pytest.fixture
def tmp_pdf(tmp_path: Path) -> bytes:
    """生成一个最小的假 PDF 内容"""
    return b"%PDF-1.4\n%%EOF"


@pytest.fixture
def sample_mineru_output(sample_doc_id: str) -> dict:
    """最小 MinerU 解析结果样本"""
    return {
        "doc_id": sample_doc_id,
        "title": "测试年报 2024",
        "sections": [
            {
                "title": "第一节 公司概况",
                "level": 1,
                "text": "这是一段关于公司概况的描述文本。" * 10,
                "page_start": 1,
                "page_end": 3,
                "tables": [],
                "figures": [],
            },
        ],
        "tables": [],
        "figures": [],
        "headings": [],
        "page_count": 3,
        "metadata": {"company": "测试公司", "fiscal_year": 2024},
    }


@pytest.fixture
def sample_prompt_context() -> dict:
    """最小 PromptContext 数据"""
    return {
        "query": "2024年净利润是多少？",
        "user_role": "financial_analyst",
        "doc_name": "测试年报.pdf",
        "company_name": "测试公司",
        "fiscal_year": 2024,
        "retrieval_context": "",
        "conversation_history": "",
        "graph_context": "",
        "visual_context": "",
        "entity_list": [],
        "batch_budget_tokens": 1800,
        "max_output_tokens": 4096,
    }
