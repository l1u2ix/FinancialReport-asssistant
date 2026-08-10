"""
DeepSeekClient 单元测试（LLD §9.1）

覆盖范围：
- 正常 chat() JSON 响应
- 5xx 自动重试（验证重试次数）
- 4xx 不重试（直接抛异常）
- Fallback 端点切换（连续 3 次 5xx → 切换到 fallback）
- 恢复切换（连续 2 次成功 → 切回 primary）
- chat_stream() SSE 解析
- health_check() 连通性检测
- 连接池、超时参数验证

所有外部依赖完全 Mock（httpx.AsyncClient、Redis），禁止真实网络连接。
"""

import asyncio
import json
from unittest.mock import AsyncMock, MagicMock, patch, call

import httpx
import pytest

from src.infrastructure.clients.deepseek_client import (
    APIEndpoint,
    LLMConfig,
    LLMResponse,
    LLMClientError,
    DeepSeekClient,
)


# ============================================================
# 工具类：Mock SSE 流式响应
# ============================================================


class _MockStreamResponse:
    """模拟 httpx 流式响应的异步上下文管理器"""

    def __init__(self, status_code: int = 200, lines: list[str] | None = None):
        self.status_code = status_code
        self._lines = lines or []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass

    async def aiter_lines(self):
        for line in self._lines:
            yield line


# ============================================================
# 工具函数：构建标准成功响应
# ============================================================


def _make_success_response(
    text: str = "test response",
    model: str = "deepseek-chat",
    finish_reason: str = "stop",
    prompt_tokens: int = 10,
    completion_tokens: int = 20,
    total_tokens: int = 30,
) -> MagicMock:
    """构建一个模拟的 httpx 200 Response"""
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = {
        "choices": [
            {
                "message": {"content": text},
                "finish_reason": finish_reason,
            }
        ],
        "model": model,
        "usage": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": total_tokens,
        },
    }
    return resp


def _make_error_response(status_code: int, text: str = "") -> MagicMock:
    """构建一个模拟的 httpx 错误 Response"""
    resp = MagicMock()
    resp.status_code = status_code
    resp.text = text
    return resp


# ============================================================
# Fixtures
# ============================================================


@pytest.fixture
def llm_config() -> LLMConfig:
    """提供一份完整的 LLMConfig（含 fallback 配置）"""
    return LLMConfig(
        primary_base_url="https://api.deepseek.com",
        primary_api_key="sk-test-primary",
        primary_model="deepseek-chat",
        fallback_base_url="https://fallback.deepseek.com",
        fallback_api_key="sk-test-fallback",
        fallback_model="deepseek-chat",
        max_retries=2,
        timeout_seconds=30.0,
        max_output_tokens=1500,
        temperature=0.0,
    )


@pytest.fixture
def mock_redis() -> MagicMock:
    """Mock Redis 客户端"""
    redis = MagicMock()
    redis.hincrby = MagicMock()
    return redis


@pytest.fixture
def mock_httpx_client() -> AsyncMock:
    """创建一个 AsyncMock 替代 httpx.AsyncClient"""
    client = AsyncMock()
    return client


def _make_client(
    config: LLMConfig, redis: MagicMock, httpx_mock: AsyncMock
) -> DeepSeekClient:
    """工厂：创建 DeepSeekClient 并注入预构造的 httpx mock"""
    client = DeepSeekClient(config, redis)
    client._client = httpx_mock
    return client


# ============================================================
# 测试：正常调用
# ============================================================


class TestDeepSeekClientChat:
    """chat() 方法测试"""

    @pytest.mark.asyncio
    async def test_chat_normal_response(
        self, llm_config: LLMConfig, mock_redis: MagicMock
    ):
        """正常 JSON 响应：返回 LLMResponse 含完整字段"""
        httpx_mock = AsyncMock()
        httpx_mock.post = AsyncMock(return_value=_make_success_response(text="你好"))

        client = _make_client(llm_config, mock_redis, httpx_mock)
        result = await client.chat("ping")

        assert isinstance(result, LLMResponse)
        assert result.text == "你好"
        assert result.model == "deepseek-chat"
        assert result.endpoint_used == "primary"
        assert result.latency_ms >= 0
        assert result.token_usage == {
            "prompt_tokens": 10,
            "completion_tokens": 20,
            "total_tokens": 30,
        }
        assert result.finish_reason == "stop"

        # 验证请求参数
        call_args = httpx_mock.post.call_args
        assert call_args is not None

    @pytest.mark.asyncio
    async def test_chat_custom_temperature_and_max_tokens(
        self, llm_config: LLMConfig, mock_redis: MagicMock
    ):
        """自定义 temperature / max_tokens 覆盖 config 默认值"""
        httpx_mock = AsyncMock()
        httpx_mock.post = AsyncMock(return_value=_make_success_response())

        client = _make_client(llm_config, mock_redis, httpx_mock)
        await client.chat("test", temperature=0.8, max_tokens=500)

        # 提取请求体
        _, kwargs = httpx_mock.post.call_args
        body = kwargs["json"]
        assert body["temperature"] == 0.8
        assert body["max_tokens"] == 500

    @pytest.mark.asyncio
    async def test_chat_stream_param_is_always_false(
        self, llm_config: LLMConfig, mock_redis: MagicMock
    ):
        """chat() 的 stream 参数不影响 _request，始终传 stream=False"""
        httpx_mock = AsyncMock()
        httpx_mock.post = AsyncMock(return_value=_make_success_response())

        client = _make_client(llm_config, mock_redis, httpx_mock)
        await client.chat("test", stream=True)

        _, kwargs = httpx_mock.post.call_args
        assert kwargs["json"]["stream"] is False


# ============================================================
# 测试：5xx 重试
# ============================================================


class TestDeepSeekClientRetry:
    """5xx / 网络错误自动重试测试"""

    @pytest.mark.asyncio
    async def test_5xx_retry_then_success(
        self, llm_config: LLMConfig, mock_redis: MagicMock
    ):
        """前 2 次 500 → 第 3 次 200：验证共调用 3 次"""
        httpx_mock = AsyncMock()
        httpx_mock.post = AsyncMock(
            side_effect=[
                _make_error_response(500),
                _make_error_response(503),
                _make_success_response(text="recovered"),
            ]
        )

        client = _make_client(llm_config, mock_redis, httpx_mock)
        result = await client.chat("test")

        assert result.text == "recovered"
        assert httpx_mock.post.call_count == 3

    @pytest.mark.asyncio
    async def test_5xx_all_retries_exhausted(
        self, llm_config: LLMConfig, mock_redis: MagicMock
    ):
        """全部 3 次尝试均返回 5xx → 抛出 LLMClientError"""
        httpx_mock = AsyncMock()
        httpx_mock.post = AsyncMock(return_value=_make_error_response(500))

        client = _make_client(llm_config, mock_redis, httpx_mock)

        with pytest.raises(LLMClientError) as exc_info:
            await client.chat("test")

        assert exc_info.value.status_code == 500
        assert httpx_mock.post.call_count == 3  # max_retries=2 → 共 3 次

    @pytest.mark.asyncio
    async def test_network_error_retry(
        self, llm_config: LLMConfig, mock_redis: MagicMock
    ):
        """网络错误（TimeoutException）→ 重试后成功"""
        httpx_mock = AsyncMock()
        httpx_mock.post = AsyncMock(
            side_effect=[
                httpx.TimeoutException("connect timeout"),
                _make_success_response(text="after network error"),
            ]
        )

        client = _make_client(llm_config, mock_redis, httpx_mock)
        result = await client.chat("test")

        assert result.text == "after network error"
        assert httpx_mock.post.call_count == 2

    @pytest.mark.asyncio
    async def test_retry_backoff_timing(
        self, llm_config: LLMConfig, mock_redis: MagicMock
    ):
        """验证指数退避时间：第 1 次重试等待 ~2s，第 2 次 ~4s"""
        httpx_mock = AsyncMock()
        httpx_mock.post = AsyncMock(
            side_effect=[
                _make_error_response(500),
                _make_error_response(500),
                _make_error_response(500),
            ]
        )

        client = _make_client(llm_config, mock_redis, httpx_mock)

        with patch("asyncio.sleep", new_callable=AsyncMock) as mock_sleep:
            with pytest.raises(LLMClientError):
                await client.chat("test")

            assert mock_sleep.call_count == 2
            # attempt=0 → sleep(2), attempt=1 → sleep(4)
            mock_sleep.assert_has_calls([call(2), call(4)])


# ============================================================
# 测试：4xx 不重试
# ============================================================


class TestDeepSeekClient4xx:
    """4xx 错误不重试测试"""

    @pytest.mark.asyncio
    async def test_401_no_retry(
        self, llm_config: LLMConfig, mock_redis: MagicMock
    ):
        """401 Unauthorized → 直接抛出，不重试"""
        httpx_mock = AsyncMock()
        httpx_mock.post = AsyncMock(
            return_value=_make_error_response(401, "Invalid API Key")
        )

        client = _make_client(llm_config, mock_redis, httpx_mock)

        with pytest.raises(LLMClientError) as exc_info:
            await client.chat("test")

        assert exc_info.value.status_code == 401
        assert "401" in str(exc_info.value)
        assert httpx_mock.post.call_count == 1  # 不重试

    @pytest.mark.asyncio
    async def test_429_no_retry(
        self, llm_config: LLMConfig, mock_redis: MagicMock
    ):
        """429 Rate Limit → 直接抛出（4xx 一律不重试）"""
        httpx_mock = AsyncMock()
        httpx_mock.post = AsyncMock(
            return_value=_make_error_response(429, "Rate limited")
        )

        client = _make_client(llm_config, mock_redis, httpx_mock)

        with pytest.raises(LLMClientError) as exc_info:
            await client.chat("test")

        assert exc_info.value.status_code == 429
        assert httpx_mock.post.call_count == 1

    @pytest.mark.asyncio
    async def test_400_no_retry(
        self, llm_config: LLMConfig, mock_redis: MagicMock
    ):
        """400 Bad Request → 直接抛出"""
        httpx_mock = AsyncMock()
        httpx_mock.post = AsyncMock(
            return_value=_make_error_response(400, "Bad request")
        )

        client = _make_client(llm_config, mock_redis, httpx_mock)

        with pytest.raises(LLMClientError) as exc_info:
            await client.chat("test")

        assert exc_info.value.status_code == 400
        assert httpx_mock.post.call_count == 1


# ============================================================
# 测试：Fallback 切换
# ============================================================


class TestDeepSeekClientFallback:
    """备选端点切换测试（HLD §6.5）"""

    @pytest.mark.asyncio
    async def test_fallback_switch_after_3_consecutive_5xx(
        self, llm_config: LLMConfig, mock_redis: MagicMock
    ):
        """连续 3 次 5xx → 切换至 fallback 端点"""
        httpx_mock = AsyncMock()
        # 第 1 次 chat(): 3 次 500 → 全部失败，触发切换
        httpx_mock.post = AsyncMock(return_value=_make_error_response(500))

        client = _make_client(llm_config, mock_redis, httpx_mock)

        with pytest.raises(LLMClientError):
            await client.chat("test")

        # 3 次调用后 _consecutive_failures >= 3 → 切换
        assert client._active_endpoint == "fallback"
        assert client._consecutive_failures == 0  # 切换后重置

        # 第 2 次 chat(): 使用 fallback URL
        httpx_mock.post = AsyncMock(
            return_value=_make_success_response(text="fallback ok")
        )

        result = await client.chat("test")
        assert result.endpoint_used == "fallback"
        assert result.text == "fallback ok"

    @pytest.mark.asyncio
    async def test_fallback_request_uses_fallback_url_and_key(
        self, llm_config: LLMConfig, mock_redis: MagicMock
    ):
        """验证 fallback 请求使用 fallback URL 和 API Key"""
        httpx_mock = AsyncMock()
        httpx_mock.post = AsyncMock(return_value=_make_success_response())

        client = _make_client(llm_config, mock_redis, httpx_mock)
        # 手动切换到 fallback
        client._active_endpoint = "fallback"

        await client.chat("test")

        # 验证请求参数
        args, kwargs = httpx_mock.post.call_args
        url = args[0] if args else kwargs.get("url", "")
        assert "fallback.deepseek.com" in url
        assert kwargs["headers"]["Authorization"] == "Bearer sk-test-fallback"
        assert kwargs["json"]["model"] == "deepseek-chat"

    @pytest.mark.asyncio
    async def test_no_fallback_configured_stays_on_primary(
        self, llm_config: LLMConfig, mock_redis: MagicMock
    ):
        """未配置 fallback_base_url → 即使连续失败也不切换"""
        config_no_fallback = LLMConfig(
            primary_base_url="https://api.deepseek.com",
            primary_api_key="sk-test",
            fallback_base_url="",  # 无备选
        )

        httpx_mock = AsyncMock()
        httpx_mock.post = AsyncMock(return_value=_make_error_response(500))

        client = _make_client(config_no_fallback, mock_redis, httpx_mock)

        for _ in range(5):
            with pytest.raises(LLMClientError):
                await client.chat("test")

        # 始终停留在 primary
        assert client._active_endpoint == "primary"


# ============================================================
# 测试：恢复切换
# ============================================================


class TestDeepSeekClientRecovery:
    """恢复切换测试（HLD §6.5 备选 → 主地址恢复）"""

    @pytest.mark.asyncio
    async def test_recovery_after_2_consecutive_successes(
        self, llm_config: LLMConfig, mock_redis: MagicMock
    ):
        """连续 2 次 fallback 成功 → 切回 primary"""
        httpx_mock = AsyncMock()
        httpx_mock.post = AsyncMock(return_value=_make_success_response())

        client = _make_client(llm_config, mock_redis, httpx_mock)
        client._active_endpoint = "fallback"
        client._consecutive_successes = 0

        # 第 1 次成功（fallback）
        resp1 = await client.chat("test")
        assert resp1.endpoint_used == "fallback"
        assert client._consecutive_successes == 1
        assert client._active_endpoint == "fallback"

        # 第 2 次成功（fallback）→ 触发恢复
        resp2 = await client.chat("test")
        # endpoint_used 为 "primary" 是因为 recovery 在 _record_success 中触发
        # 在返回 LLMResponse 之前 _active_endpoint 已切回 primary
        assert resp2.endpoint_used == "primary"
        assert client._active_endpoint == "primary"
        assert client._consecutive_successes == 0  # 切换后重置

    @pytest.mark.asyncio
    async def test_recovery_reset_on_failure(
        self, llm_config: LLMConfig, mock_redis: MagicMock
    ):
        """fallback 上成功 1 次后失败 → success 计数重置，不触发恢复"""
        httpx_mock = AsyncMock()
        httpx_mock.post = AsyncMock(
            side_effect=[
                _make_success_response(),  # 第 1 次调用：成功
                _make_error_response(500),  # 第 2 次调用 attempt 0：500
                _make_error_response(500),  # 第 2 次调用 attempt 1：500（重试）
                _make_error_response(500),  # 第 2 次调用 attempt 2：500（重试）
            ]
        )

        client = _make_client(llm_config, mock_redis, httpx_mock)
        client._active_endpoint = "fallback"

        await client.chat("test")
        assert client._consecutive_successes == 1

        with pytest.raises(LLMClientError):
            await client.chat("test")

        assert client._consecutive_successes == 0  # 被重置
        assert client._active_endpoint == "fallback"  # 未触发恢复


# ============================================================
# 测试：SSE 流式解析
# ============================================================


class TestDeepSeekClientStream:
    """chat_stream() SSE 解析测试"""

    @pytest.mark.asyncio
    async def test_chat_stream_normal_sse(
        self, llm_config: LLMConfig, mock_redis: MagicMock
    ):
        """正常 SSE 流：逐 token yield"""
        sse_lines = [
            'data: {"choices":[{"delta":{"content":"Hello"}}]}\n',
            'data: {"choices":[{"delta":{"content":" World"}}]}\n',
            'data: {"choices":[{"delta":{"content":"!"}}]}\n',
            "data: [DONE]\n",
        ]

        mock_stream = _MockStreamResponse(status_code=200, lines=sse_lines)
        httpx_mock = AsyncMock()
        httpx_mock.stream = MagicMock(return_value=mock_stream)

        client = _make_client(llm_config, mock_redis, httpx_mock)

        tokens = []
        async for token in client.chat_stream("test"):
            tokens.append(token)

        assert tokens == ["Hello", " World", "!"]

    @pytest.mark.asyncio
    async def test_chat_stream_empty_delta(
        self, llm_config: LLMConfig, mock_redis: MagicMock
    ):
        """delta content 为空字符串 → 不 yield"""
        sse_lines = [
            'data: {"choices":[{"delta":{"content":""}}]}\n',
            'data: {"choices":[{"delta":{"content":"valid"}}]}\n',
            "data: [DONE]\n",
        ]

        mock_stream = _MockStreamResponse(status_code=200, lines=sse_lines)
        httpx_mock = AsyncMock()
        httpx_mock.stream = MagicMock(return_value=mock_stream)

        client = _make_client(llm_config, mock_redis, httpx_mock)

        tokens = []
        async for token in client.chat_stream("test"):
            tokens.append(token)

        assert tokens == ["valid"]

    @pytest.mark.asyncio
    async def test_chat_stream_malformed_json(
        self, llm_config: LLMConfig, mock_redis: MagicMock
    ):
        """畸形的 JSON 行 → 跳过，不影响后续 token"""
        sse_lines = [
            "data: not valid json\n",
            'data: {"choices":[{"delta":{"content":"after error"}}]}\n',
            "data: [DONE]\n",
        ]

        mock_stream = _MockStreamResponse(status_code=200, lines=sse_lines)
        httpx_mock = AsyncMock()
        httpx_mock.stream = MagicMock(return_value=mock_stream)

        client = _make_client(llm_config, mock_redis, httpx_mock)

        tokens = []
        async for token in client.chat_stream("test"):
            tokens.append(token)

        assert tokens == ["after error"]

    @pytest.mark.asyncio
    async def test_chat_stream_missing_choices_key(
        self, llm_config: LLMConfig, mock_redis: MagicMock
    ):
        """JSON 缺少 choices 键 → 跳过"""
        sse_lines = [
            'data: {"no_choices_here": true}\n',
            'data: {"choices":[{"delta":{"content":"ok"}}]}\n',
            "data: [DONE]\n",
        ]

        mock_stream = _MockStreamResponse(status_code=200, lines=sse_lines)
        httpx_mock = AsyncMock()
        httpx_mock.stream = MagicMock(return_value=mock_stream)

        client = _make_client(llm_config, mock_redis, httpx_mock)

        tokens = []
        async for token in client.chat_stream("test"):
            tokens.append(token)

        assert tokens == ["ok"]

    @pytest.mark.asyncio
    async def test_chat_stream_4xx_error(
        self, llm_config: LLMConfig, mock_redis: MagicMock
    ):
        """流式请求遇到 4xx → yield 空字符串并返回"""
        mock_stream = _MockStreamResponse(status_code=401, lines=[])
        httpx_mock = AsyncMock()
        httpx_mock.stream = MagicMock(return_value=mock_stream)

        client = _make_client(llm_config, mock_redis, httpx_mock)

        tokens = []
        async for token in client.chat_stream("test"):
            tokens.append(token)

        assert tokens == [""]

    @pytest.mark.asyncio
    async def test_chat_stream_network_error(
        self, llm_config: LLMConfig, mock_redis: MagicMock
    ):
        """流式请求网络错误 → yield 空字符串"""
        httpx_mock = AsyncMock()
        httpx_mock.stream = MagicMock(
            side_effect=httpx.TimeoutException("stream timeout")
        )

        client = _make_client(llm_config, mock_redis, httpx_mock)

        tokens = []
        async for token in client.chat_stream("test"):
            tokens.append(token)

        assert tokens == [""]

    @pytest.mark.asyncio
    async def test_chat_stream_ignores_non_data_lines(
        self, llm_config: LLMConfig, mock_redis: MagicMock
    ):
        """不以 'data: ' 开头的行 → 忽略"""
        sse_lines = [
            ": comment line\n",
            "",
            'data: {"choices":[{"delta":{"content":"only"}}]}\n',
            "data: [DONE]\n",
        ]

        mock_stream = _MockStreamResponse(status_code=200, lines=sse_lines)
        httpx_mock = AsyncMock()
        httpx_mock.stream = MagicMock(return_value=mock_stream)

        client = _make_client(llm_config, mock_redis, httpx_mock)

        tokens = []
        async for token in client.chat_stream("test"):
            tokens.append(token)

        assert tokens == ["only"]


# ============================================================
# 测试：health_check
# ============================================================


class TestDeepSeekClientHealthCheck:
    """health_check() 测试"""

    @pytest.mark.asyncio
    async def test_health_check_success(
        self, llm_config: LLMConfig, mock_redis: MagicMock
    ):
        """health_check 返回 True"""
        httpx_mock = AsyncMock()
        httpx_mock.post = AsyncMock(return_value=_make_success_response(text="pong"))

        client = _make_client(llm_config, mock_redis, httpx_mock)
        result = await client.health_check()
        assert result is True

    @pytest.mark.asyncio
    async def test_health_check_failure(
        self, llm_config: LLMConfig, mock_redis: MagicMock
    ):
        """health_check 失败返回 False（不抛异常）"""
        httpx_mock = AsyncMock()
        httpx_mock.post = AsyncMock(return_value=_make_error_response(500))

        client = _make_client(llm_config, mock_redis, httpx_mock)
        result = await client.health_check()
        assert result is False


# ============================================================
# 测试：LLMClientError
# ============================================================


class TestLLMClientError:
    """LLMClientError 异常类测试"""

    def test_error_with_status_code(self):
        err = LLMClientError("test message", status_code=404)
        assert err.status_code == 404
        assert str(err) == "test message"

    def test_error_default_status_code(self):
        err = LLMClientError("no status")
        assert err.status_code == 0


# ============================================================
# 测试：连接池与配置
# ============================================================


class TestDeepSeekClientConfiguration:
    """连接池、超时等配置验证"""

    @pytest.mark.asyncio
    async def test_client_lazy_initialization(
        self, llm_config: LLMConfig, mock_redis: MagicMock
    ):
        """_client 在首次 _ensure_client 调用前为 None"""
        client = DeepSeekClient(llm_config, mock_redis)
        assert client._client is None

    @pytest.mark.asyncio
    async def test_client_pool_limits(
        self, llm_config: LLMConfig, mock_redis: MagicMock
    ):
        """验证 connect / read / write 超时参数和连接池限制"""
        with patch("httpx.AsyncClient") as mock_httpx_cls:
            mock_instance = AsyncMock()
            mock_httpx_cls.return_value = mock_instance

            client = DeepSeekClient(llm_config, mock_redis)
            await client._ensure_client()

            call_kwargs = mock_httpx_cls.call_args[1]
            timeout = call_kwargs["timeout"]
            limits = call_kwargs["limits"]

            assert timeout.connect == 10.0
            assert timeout.read == 30.0
            assert timeout.write == 10.0
            assert timeout.pool == 10.0
            assert limits.max_connections == 20
            assert limits.max_keepalive_connections == 10

    @pytest.mark.asyncio
    async def test_build_request_primary(
        self, llm_config: LLMConfig, mock_redis: MagicMock
    ):
        """验证 primary 请求的 URL 和 Headers"""
        client = DeepSeekClient(llm_config, mock_redis)
        url, headers = client._build_request()

        assert url == "https://api.deepseek.com/chat/completions"
        assert headers["Authorization"] == "Bearer sk-test-primary"

    @pytest.mark.asyncio
    async def test_build_request_fallback(
        self, llm_config: LLMConfig, mock_redis: MagicMock
    ):
        """验证 fallback 请求的 URL 和 Headers"""
        client = DeepSeekClient(llm_config, mock_redis)
        client._active_endpoint = "fallback"
        url, headers = client._build_request()

        assert url == "https://fallback.deepseek.com/chat/completions"
        assert headers["Authorization"] == "Bearer sk-test-fallback"

    @pytest.mark.asyncio
    async def test_current_model_primary(
        self, llm_config: LLMConfig, mock_redis: MagicMock
    ):
        client = DeepSeekClient(llm_config, mock_redis)
        assert client._current_model() == "deepseek-chat"

    @pytest.mark.asyncio
    async def test_current_model_fallback(
        self, llm_config: LLMConfig, mock_redis: MagicMock
    ):
        client = DeepSeekClient(llm_config, mock_redis)
        client._active_endpoint = "fallback"
        assert client._current_model() == "deepseek-chat"

    @pytest.mark.asyncio
    async def test_aclose_closes_client(
        self, llm_config: LLMConfig, mock_redis: MagicMock
    ):
        """aclose() 关闭 HTTP 客户端连接池"""
        httpx_mock = AsyncMock()
        client = _make_client(llm_config, mock_redis, httpx_mock)

        await client.aclose()
        httpx_mock.aclose.assert_awaited_once()
        assert client._client is None

    @pytest.mark.asyncio
    async def test_aclose_when_client_is_none(
        self, llm_config: LLMConfig, mock_redis: MagicMock
    ):
        """client 为 None 时 aclose() 不报错"""
        client = DeepSeekClient(llm_config, mock_redis)
        await client.aclose()  # 不应抛异常

    @pytest.mark.asyncio
    async def test_context_manager(
        self, llm_config: LLMConfig, mock_redis: MagicMock
    ):
        """__aenter__ / __aexit__ 测试"""
        with patch("httpx.AsyncClient") as mock_httpx_cls:
            mock_instance = AsyncMock()
            mock_httpx_cls.return_value = mock_instance

            client = DeepSeekClient(llm_config, mock_redis)
            result = await client.__aenter__()
            assert result is client
            assert client._client is not None

            await client.__aexit__(None, None, None)
            mock_instance.aclose.assert_awaited_once()


# ============================================================
# 测试：Redis 集成
# ============================================================


class TestDeepSeekClientRedisIntegration:
    """Redis 计量写入测试"""

    @pytest.mark.asyncio
    async def test_record_success_writes_to_redis(
        self, llm_config: LLMConfig, mock_redis: MagicMock
    ):
        """_record_success 写入 Redis 计数器"""
        httpx_mock = AsyncMock()
        httpx_mock.post = AsyncMock(return_value=_make_success_response())

        client = _make_client(llm_config, mock_redis, httpx_mock)
        await client.chat("test")

        mock_redis.hincrby.assert_called_once_with(
            "metrics:llm:daily", "calls:primary", 1
        )

    @pytest.mark.asyncio
    async def test_record_success_handles_redis_error(
        self, llm_config: LLMConfig, mock_redis: MagicMock
    ):
        """Redis 写入失败不影响 API 调用结果"""
        mock_redis.hincrby = MagicMock(side_effect=ConnectionError("redis down"))

        httpx_mock = AsyncMock()
        httpx_mock.post = AsyncMock(return_value=_make_success_response())

        client = _make_client(llm_config, mock_redis, httpx_mock)
        result = await client.chat("test")

        # 调用仍应成功
        assert result.text == "test response"

    @pytest.mark.asyncio
    async def test_redis_none_does_not_crash(
        self, llm_config: LLMConfig
    ):
        """redis_client=None 时 _record_success 不抛异常"""
        httpx_mock = AsyncMock()
        httpx_mock.post = AsyncMock(return_value=_make_success_response())

        client = _make_client(llm_config, None, httpx_mock)
        result = await client.chat("test")

        assert result.text == "test response"


# ============================================================
# 测试：_handle_error 与 _handle_network_error 逻辑
# ============================================================


class TestDeepSeekClientErrorHandling:
    """内部错误处理逻辑测试"""

    @pytest.mark.asyncio
    async def test_handle_error_increments_failures(
        self, llm_config: LLMConfig, mock_redis: MagicMock
    ):
        """_handle_error 递增 failure 计数并重置 success"""
        client = DeepSeekClient(llm_config, mock_redis)
        client._consecutive_successes = 5

        await client._handle_error(500)

        assert client._consecutive_failures == 1
        assert client._consecutive_successes == 0

    @pytest.mark.asyncio
    async def test_handle_network_error_delegates(
        self, llm_config: LLMConfig, mock_redis: MagicMock
    ):
        """_handle_network_error 委托给 _handle_error"""
        client = DeepSeekClient(llm_config, mock_redis)

        await client._handle_network_error(httpx.ConnectError("test"))

        assert client._consecutive_failures == 1

    @pytest.mark.asyncio
    async def test_mixed_retry_success_then_fail_counts(
        self, llm_config: LLMConfig, mock_redis: MagicMock
    ):
        """验证混合场景下 success/failure 计数正确重置"""
        httpx_mock = AsyncMock()
        httpx_mock.post = AsyncMock(
            side_effect=[
                _make_success_response(),  # 第 1 次调用：成功
                _make_error_response(500),  # 第 2 次调用 attempt 0：500
                _make_error_response(500),  # 第 2 次调用 attempt 1：500（重试）
                _make_error_response(500),  # 第 2 次调用 attempt 2：500（重试）
            ]
        )

        client = _make_client(llm_config, mock_redis, httpx_mock)

        await client.chat("test")
        assert client._consecutive_successes == 1
        assert client._consecutive_failures == 0

        with pytest.raises(LLMClientError):
            await client.chat("test")

        # 连续 3 次 5xx 触发 failover → failures 重置为 0，success 也被清零
        assert client._consecutive_successes == 0
        assert client._consecutive_failures == 0
        assert client._active_endpoint == "fallback"
