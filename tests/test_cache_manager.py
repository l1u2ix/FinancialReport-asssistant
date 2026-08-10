"""
CacheManager 三级缓存单元测试。

完全 Mock Redis，覆盖 L1/L2/L3 读写往返、Key 格式、TTL、优雅降级、
invalidate_project_recall 清理逻辑和 stats 统计。
"""

import json
import hashlib
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.infrastructure.cache.cache_manager import CacheManager, CacheLayer


# ──────────────────────────────────────────────────────────────
# Fixtures
# ──────────────────────────────────────────────────────────────

@pytest.fixture
def config() -> dict:
    """标准缓存配置（对齐 config.yaml §cache）。"""
    return {
        "recall": {"ttl_seconds": 3600, "max_keys": 5000},
        "answer": {"ttl_seconds": 86400, "max_keys": 2000},
        "session": {"ttl_seconds": 7200, "max_keys": 1000},
    }


@pytest.fixture
def mock_redis():
    """返回一个完全 mock 的 Redis 异步客户端。"""
    redis = MagicMock()
    # 默认行为：get 返回 None（未命中）
    redis.get = AsyncMock(return_value=None)
    # setex 成功
    redis.setex = AsyncMock(return_value=True)
    # smembers 返回空列表
    redis.smembers = AsyncMock(return_value=[])
    # sadd / expire
    redis.sadd = AsyncMock(return_value=1)
    redis.expire = AsyncMock(return_value=True)
    # pipeline
    pipe = MagicMock()
    pipe.delete = MagicMock(return_value=pipe)
    pipe.execute = AsyncMock(return_value=[])
    redis.pipeline = MagicMock(return_value=pipe)
    return redis


@pytest.fixture
def cache(mock_redis, config) -> CacheManager:
    """创建 CacheManager 实例。"""
    return CacheManager(redis_client=mock_redis, config=config)


# ──────────────────────────────────────────────────────────────
# Key 格式正确性
# ──────────────────────────────────────────────────────────────

class TestKeyFormat:
    """验证各层缓存 Key 生成格式。"""

    def test_recall_key_format(self):
        """L1 Key 格式: recall:{project_id}:{md5(query)[:16]}"""
        query = "2024年净利润是多少？"
        project_id = "proj_001"
        key = CacheManager._recall_key(query, project_id)

        expected_hash = hashlib.md5(query.encode("utf-8")).hexdigest()[:16]
        expected_key = f"recall:{project_id}:{expected_hash}"

        assert key == expected_key
        assert key.startswith("recall:")
        assert len(key) == len("recall:") + len(project_id) + 1 + 16  # recall: + proj + : + 16chars

    def test_answer_key_format(self):
        """L2 Key 格式: answer:{md5(query)[:12]}:{md5(sorted_doc_ids)[:12]}"""
        query = "2024年营收增长率？"
        doc_ids = ["doc_b", "doc_a", "doc_c"]
        key = CacheManager._answer_key(query, doc_ids)

        q_hash = hashlib.md5(query.encode("utf-8")).hexdigest()[:12]
        # doc_ids should be sorted internally
        sorted_ids = "".join(sorted(doc_ids))
        d_hash = hashlib.md5(sorted_ids.encode("utf-8")).hexdigest()[:12]
        expected_key = f"answer:{q_hash}:{d_hash}"

        assert key == expected_key
        assert key.startswith("answer:")

    def test_answer_key_reproducible(self):
        """L2 Key 对相同 doc_ids 的不同顺序产生相同的 key。"""
        key1 = CacheManager._answer_key("test query", ["b", "a", "c"])
        key2 = CacheManager._answer_key("test query", ["a", "b", "c"])
        key3 = CacheManager._answer_key("test query", ["c", "b", "a"])

        assert key1 == key2 == key3

    def test_recall_key_different_queries_different_keys(self):
        """不同 query 应产生不同的 L1 key。"""
        k1 = CacheManager._recall_key("净利润", "proj_001")
        k2 = CacheManager._recall_key("营收增长率", "proj_001")
        k3 = CacheManager._recall_key("净利润", "proj_002")

        assert k1 != k2  # 不同 query
        assert k1 != k3  # 不同 project


# ──────────────────────────────────────────────────────────────
# L1/L2/L3 get/set 往返测试
# ──────────────────────────────────────────────────────────────

class TestL1RecallCache:
    """L1 召回候选集缓存读写。"""

    @pytest.mark.asyncio
    async def test_set_then_get_returns_same_value(self, cache, mock_redis):
        """set_recall 后 get_recall 返回相同值。"""
        mock_redis.get = AsyncMock(return_value=json.dumps([{"doc_id": "d1"}, {"doc_id": "d2"}]).encode("utf-8"))

        await cache.set_recall("净利润 2024", "proj_001", [{"doc_id": "d1"}, {"doc_id": "d2"}])
        result = await cache.get_recall("净利润 2024", "proj_001")

        assert result == [{"doc_id": "d1"}, {"doc_id": "d2"}]

    @pytest.mark.asyncio
    async def test_get_miss_returns_none(self, cache, mock_redis):
        """缓存未命中时返回 None。"""
        mock_redis.get = AsyncMock(return_value=None)

        result = await cache.get_recall("无缓存查询", "proj_001")

        assert result is None

    @pytest.mark.asyncio
    async def test_set_maintains_project_mapping(self, cache, mock_redis):
        """set_recall 应维护 project→keys 映射 Set。"""
        await cache.set_recall("净利润 2024", "proj_001", [{"doc": "d1"}])

        set_key = "cache:project:proj_001:recall_keys"
        mock_redis.sadd.assert_called_once()
        mock_redis.expire.assert_called_once_with(
            set_key,
            cache._recall_ttl + 300,  # TTL + 300s 缓冲
        )

    @pytest.mark.asyncio
    async def test_set_uses_correct_ttl(self, cache, mock_redis):
        """set_recall 写入时使用 L1 TTL（3600s）。"""
        await cache.set_recall("测试", "proj_x", ["candidate1"])

        # 验证 setex 被调用且 TTL 参数正确
        mock_redis.setex.assert_called_once()
        args, kwargs = mock_redis.setex.call_args
        assert args[1] == 3600  # TTL in seconds


class TestL2AnswerCache:
    """L2 LLM 答案缓存读写。"""

    @pytest.mark.asyncio
    async def test_set_then_get_returns_same_value(self, cache, mock_redis):
        """set_answer 后 get_answer 返回相同值。"""
        mock_redis.get = AsyncMock(return_value=json.dumps("2024年净利润为50亿元").encode("utf-8"))

        await cache.set_answer("净利润 2024", ["doc_a", "doc_b"], "2024年净利润为50亿元")
        result = await cache.get_answer("净利润 2024", ["doc_a", "doc_b"])

        assert result == "2024年净利润为50亿元"

    @pytest.mark.asyncio
    async def test_get_miss_returns_none(self, cache, mock_redis):
        """缓存未命中时返回 None。"""
        mock_redis.get = AsyncMock(return_value=None)

        result = await cache.get_answer("无缓存查询", ["doc_a"])

        assert result is None

    @pytest.mark.asyncio
    async def test_set_uses_correct_ttl(self, cache, mock_redis):
        """set_answer 写入时使用 L2 TTL（86400s）。"""
        await cache.set_answer("测试", ["doc_1"], "答案内容")

        mock_redis.setex.assert_called_once()
        args, _ = mock_redis.setex.call_args
        assert args[1] == 86400  # TTL in seconds

    @pytest.mark.asyncio
    async def test_different_doc_ids_different_keys(self, cache, mock_redis):
        """不同 doc_ids 应写入不同 key。"""
        mock_redis.get = AsyncMock(return_value=None)

        await cache.set_answer("净利润", ["doc_a"], "答案A")
        await cache.set_answer("净利润", ["doc_b"], "答案B")

        # 两次 setex 调用应使用不同的 key
        assert mock_redis.setex.call_count == 2
        key1 = mock_redis.setex.call_args_list[0][0][0]
        key2 = mock_redis.setex.call_args_list[1][0][0]
        assert key1 != key2


class TestL3SessionCache:
    """L3 会话上下文缓存读写。"""

    @pytest.mark.asyncio
    async def test_set_then_get_returns_same_value(self, cache, mock_redis):
        """set_session 后 get_session 返回相同值。"""
        session_data = {"user": "分析师A", "history": ["q1", "a1"]}
        mock_redis.get = AsyncMock(return_value=json.dumps(session_data).encode("utf-8"))

        await cache.set_session("sess_abc", session_data)
        result = await cache.get_session("sess_abc")

        assert result == session_data

    @pytest.mark.asyncio
    async def test_get_miss_returns_none(self, cache, mock_redis):
        """会话缓存未命中时返回 None。"""
        mock_redis.get = AsyncMock(return_value=None)

        result = await cache.get_session("no_such_session")

        assert result is None

    @pytest.mark.asyncio
    async def test_set_uses_correct_ttl(self, cache, mock_redis):
        """set_session 写入时使用 L3 TTL（7200s）。"""
        await cache.set_session("sess_xyz", {"key": "value"})

        mock_redis.setex.assert_called_once()
        args, _ = mock_redis.setex.call_args
        assert args[1] == 7200  # TTL in seconds

    @pytest.mark.asyncio
    async def test_session_key_format(self, cache, mock_redis):
        """set_session 生成的 key 以 session: 开头。"""
        mock_redis.get = AsyncMock(return_value=None)

        await cache.set_session("my_session_id", {"test": True})

        # 验证 Redis key 格式
        mock_redis.setex.assert_called_once()
        key = mock_redis.setex.call_args[0][0]
        assert key == "session:my_session_id"
        assert key.startswith("session:")


# ──────────────────────────────────────────────────────────────
# Redis 连接失败 → 优雅降级
# ──────────────────────────────────────────────────────────────

class TestGracefulDegradation:
    """Redis 不可用时所有操作应优雅降级，不抛异常。"""

    @pytest.fixture
    def broken_redis(self):
        """返回一个总是抛异常的 Redis mock。"""
        redis = MagicMock()
        redis.get = AsyncMock(side_effect=ConnectionError("Redis connection refused"))
        redis.setex = AsyncMock(side_effect=ConnectionError("Redis connection refused"))
        redis.sadd = AsyncMock(side_effect=ConnectionError("Redis connection refused"))
        redis.expire = AsyncMock(side_effect=ConnectionError("Redis connection refused"))
        redis.smembers = AsyncMock(side_effect=ConnectionError("Redis connection refused"))
        redis.pipeline = MagicMock(side_effect=ConnectionError("Redis connection refused"))
        return redis

    @pytest.fixture
    def broken_cache(self, broken_redis, config):
        return CacheManager(redis_client=broken_redis, config=config)

    @pytest.mark.asyncio
    async def test_get_recall_returns_none_on_failure(self, broken_cache):
        """Redis 不可用时 get_recall 返回 None，不抛异常。"""
        result = await broken_cache.get_recall("任意查询", "proj_001")
        assert result is None

    @pytest.mark.asyncio
    async def test_set_recall_does_not_raise(self, broken_cache):
        """Redis 不可用时 set_recall 不抛异常。"""
        # 不应抛出异常
        await broken_cache.set_recall("任意查询", "proj_001", ["candidate"])

    @pytest.mark.asyncio
    async def test_get_answer_returns_none_on_failure(self, broken_cache):
        """Redis 不可用时 get_answer 返回 None，不抛异常。"""
        result = await broken_cache.get_answer("任意查询", ["doc_a"])
        assert result is None

    @pytest.mark.asyncio
    async def test_set_answer_does_not_raise(self, broken_cache):
        """Redis 不可用时 set_answer 不抛异常。"""
        await broken_cache.set_answer("任意查询", ["doc_a"], "答案")

    @pytest.mark.asyncio
    async def test_get_session_returns_none_on_failure(self, broken_cache):
        """Redis 不可用时 get_session 返回 None，不抛异常。"""
        result = await broken_cache.get_session("sess_123")
        assert result is None

    @pytest.mark.asyncio
    async def test_set_session_does_not_raise(self, broken_cache):
        """Redis 不可用时 set_session 不抛异常。"""
        await broken_cache.set_session("sess_123", {"key": "value"})

    @pytest.mark.asyncio
    async def test_invalidate_returns_zero_on_failure(self, broken_cache):
        """Redis 不可用时 invalidate_project_recall 返回 0，不抛异常。"""
        result = await broken_cache.invalidate_project_recall("proj_001")
        assert result == 0


# ──────────────────────────────────────────────────────────────
# invalidate_project_recall 清理逻辑
# ──────────────────────────────────────────────────────────────

class TestInvalidateProjectRecall:
    """测试 project 级 L1 缓存失效机制。"""

    @pytest.mark.asyncio
    async def test_invalidate_deletes_all_recall_keys(self, cache, mock_redis):
        """invalidate_project_recall 应删除所有映射的 recall keys。"""
        keys = {b"recall:proj_x:abc123", b"recall:proj_x:def456"}
        mock_redis.smembers = AsyncMock(return_value=keys)

        pipe = mock_redis.pipeline.return_value
        pipe.execute = AsyncMock(return_value=[1, 1, 1])  # 两个 delete + 一个 del set_key

        result = await cache.invalidate_project_recall("proj_x")

        assert result == 2  # 2 recall keys deleted (第3个1是del set_key)
        mock_redis.smembers.assert_called_once_with("cache:project:proj_x:recall_keys")
        mock_redis.pipeline.assert_called_once()

    @pytest.mark.asyncio
    async def test_invalidate_empty_project_returns_zero(self, cache, mock_redis):
        """无 recall 缓存时返回 0。"""
        mock_redis.smembers = AsyncMock(return_value=[])

        result = await cache.invalidate_project_recall("empty_project")

        assert result == 0

    @pytest.mark.asyncio
    async def test_invalidate_called_during_pipeline(self, cache, mock_redis):
        """验证失效操作使用 pipeline 批量删除。"""
        keys = {b"recall:proj_x:k1", b"recall:proj_x:k2", b"recall:proj_x:k3"}
        mock_redis.smembers = AsyncMock(return_value=keys)
        pipe = mock_redis.pipeline.return_value
        pipe.execute = AsyncMock(return_value=[1, 1, 1, 1])  # 3 recall keys + 1 set key

        await cache.invalidate_project_recall("proj_x")

        # 验证 pipeline 中 delete 调用次数：3 个 recall key + 1 个 set key
        assert pipe.delete.call_count == len(keys) + 1  # recall keys + set_key itself

    @pytest.mark.asyncio
    async def test_invalidate_updates_eviction_stats(self, cache, mock_redis):
        """invalidate 应更新 evictions 统计。"""
        keys = {b"recall:proj_x:k1", b"recall:proj_x:k2"}
        mock_redis.smembers = AsyncMock(return_value=keys)
        pipe = mock_redis.pipeline.return_value
        pipe.execute = AsyncMock(return_value=[1, 1, 1])

        await cache.invalidate_project_recall("proj_x")

        stats = cache.stats()
        assert stats["evictions"] == 2


# ──────────────────────────────────────────────────────────────
# stats() 统计
# ──────────────────────────────────────────────────────────────

class TestStats:
    """测试内存命中/未命中计数器。"""

    def test_initial_stats_all_zero(self, cache):
        """新实例统计值全为 0。"""
        stats = cache.stats()
        assert stats["hits"] == 0
        assert stats["misses"] == 0
        assert stats["hit_rate"] == 0.0
        assert stats["evictions"] == 0

    @pytest.mark.asyncio
    async def test_hit_increments_counter(self, cache, mock_redis):
        """命中时 hits 计数增加。"""
        mock_redis.get = AsyncMock(return_value=json.dumps([1, 2, 3]).encode("utf-8"))

        await cache.get_recall("查询", "proj_x")
        await cache.get_recall("查询2", "proj_x")

        stats = cache.stats()
        assert stats["hits"] == 2
        assert stats["misses"] == 0
        assert stats["hit_rate"] == 1.0

    @pytest.mark.asyncio
    async def test_miss_increments_counter(self, cache, mock_redis):
        """未命中时 misses 计数增加。"""
        mock_redis.get = AsyncMock(return_value=None)

        await cache.get_recall("查询A", "proj_x")
        await cache.get_answer("查询B", ["doc_a"])
        await cache.get_session("sess_c")

        stats = cache.stats()
        assert stats["hits"] == 0
        assert stats["misses"] == 3
        assert stats["hit_rate"] == 0.0

    @pytest.mark.asyncio
    async def test_hit_rate_calculation(self, cache, mock_redis):
        """hit_rate = hits / (hits + misses)"""
        # 2 hits, 3 misses → hit_rate = 0.4
        mock_redis.get = AsyncMock(return_value=json.dumps("val").encode("utf-8"))

        await cache.get_recall("q1", "proj")  # hit
        await cache.get_answer("q2", ["doc"])  # hit

        mock_redis.get = AsyncMock(return_value=None)
        await cache.get_recall("q3", "proj")  # miss
        await cache.get_session("s4")  # miss
        await cache.get_answer("q5", ["doc"])  # miss

        stats = cache.stats()
        assert stats["hits"] == 2
        assert stats["misses"] == 3
        assert stats["hit_rate"] == round(2 / 5, 3)

    @pytest.mark.asyncio
    async def test_miss_count_incremented_on_redis_failure(self, cache, mock_redis):
        """Redis 异常时 misses 计数也增加（优雅降级不跳过统计）。"""
        mock_redis.get = AsyncMock(side_effect=ConnectionError("fail"))

        await cache.get_recall("test", "proj_x")

        stats = cache.stats()
        assert stats["misses"] == 1


# ──────────────────────────────────────────────────────────────
# CacheLayer 枚举
# ──────────────────────────────────────────────────────────────

class TestCacheLayer:
    """CacheLayer 枚举值验证。"""

    def test_layer_values(self):
        assert CacheLayer.L1_RECALL == "recall"
        assert CacheLayer.L2_ANSWER == "answer"
        assert CacheLayer.L3_SESSION == "session"

    def test_layer_is_string(self):
        assert isinstance(CacheLayer.L1_RECALL, str)


# ──────────────────────────────────────────────────────────────
# 端到端场景
# ──────────────────────────────────────────────────────────────

class TestEndToEnd:
    """模拟真实使用场景的集成测试。"""

    @pytest.mark.asyncio
    async def test_full_flow_set_and_get_across_all_layers(self, cache, mock_redis):
        """三层缓存同时 set 然后 get 全部命中。"""
        # Setup mock to return serialized data matching key identity
        storage = {}

        async def mock_get(key):
            return storage.get(key)

        async def mock_setex(key, ttl, value):
            storage[key] = value
            return True

        mock_redis.get = AsyncMock(side_effect=mock_get)
        mock_redis.setex = AsyncMock(side_effect=mock_setex)

        # Write all layers
        await cache.set_recall("查询A", "proj_01", ["c1", "c2"])
        await cache.set_answer("查询A", ["c1", "c2"], "最终答案")
        await cache.set_session("sess_01", {"history": [{"q": "查询A", "a": "最终答案"}]})

        # Read all layers
        recall = await cache.get_recall("查询A", "proj_01")
        answer = await cache.get_answer("查询A", ["c1", "c2"])
        session = await cache.get_session("sess_01")

        assert recall == ["c1", "c2"]
        assert answer == "最终答案"
        assert session == {"history": [{"q": "查询A", "a": "最终答案"}]}

        stats = cache.stats()
        assert stats["hits"] == 3
        assert stats["misses"] == 0

    @pytest.mark.asyncio
    async def test_graceful_degradation_flow(self, cache, mock_redis, config):
        """Redis 在中途失败的场景。"""
        # 第一次正常，第二次失败
        call_count = [0]

        async def flaky_get(key):
            call_count[0] += 1
            if call_count[0] == 1:
                # L1 recall: list
                return json.dumps(["cached_data"]).encode("utf-8")
            if call_count[0] == 2:
                # L2 answer: string
                return json.dumps("cached_answer").encode("utf-8")
            raise ConnectionError("Redis down")

        mock_redis.get = AsyncMock(side_effect=flaky_get)

        # 前两次成功
        r1 = await cache.get_recall("q1", "proj1")
        r2 = await cache.get_answer("q1", ["doc"])
        assert r1 == ["cached_data"]
        assert r2 == "cached_answer"

        # 第三次失败 → 不应抛异常
        r3 = await cache.get_session("sess")
        assert r3 is None  # 降级返回 None

        stats = cache.stats()
        assert stats["hits"] == 2
        assert stats["misses"] == 1


# ──────────────────────────────────────────────────────────────
# TTL 参数传递验证
# ──────────────────────────────────────────────────────────────

class TestTTLConfiguration:
    """验证各层 TTL 值正确传递到 Redis setex 调用。"""

    @pytest.mark.asyncio
    async def test_recall_ttl_from_config(self, mock_redis, config):
        """L1 TTL 从 config 读取 3600。"""
        config["recall"]["ttl_seconds"] = 1800  # 自定义 TTL
        cm = CacheManager(redis_client=mock_redis, config=config)

        await cm.set_recall("q", "p", ["c"])
        args, _ = mock_redis.setex.call_args
        assert args[1] == 1800

    @pytest.mark.asyncio
    async def test_answer_ttl_from_config(self, mock_redis, config):
        """L2 TTL 从 config 读取。"""
        config["answer"]["ttl_seconds"] = 36000
        cm = CacheManager(redis_client=mock_redis, config=config)

        await cm.set_answer("q", ["d"], "ans")
        args, _ = mock_redis.setex.call_args
        assert args[1] == 36000

    @pytest.mark.asyncio
    async def test_session_ttl_from_config(self, mock_redis, config):
        """L3 TTL 从 config 读取。"""
        config["session"]["ttl_seconds"] = 14400
        cm = CacheManager(redis_client=mock_redis, config=config)

        await cm.set_session("s_id", {"k": "v"})
        args, _ = mock_redis.setex.call_args
        assert args[1] == 14400

    @pytest.mark.asyncio
    async def test_default_ttls_with_minimal_config(self, mock_redis):
        """最小化 config 时使用默认 TTL。"""
        cm = CacheManager(redis_client=mock_redis, config={})

        await cm.set_recall("q", "p", ["c"])
        await cm.set_answer("q", ["d"], "ans")
        await cm.set_session("s", {"k": "v"})

        assert mock_redis.setex.call_count == 3
        ttls = [call[0][1] for call in mock_redis.setex.call_args_list]
        assert ttls == [3600, 86400, 7200]
