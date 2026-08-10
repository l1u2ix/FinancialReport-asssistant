"""
DeepSeek API 客户端（HLD §2.1 + §6.5 备选地址切换）。

职责：
- 封装 HTTP 请求（httpx AsyncClient）
- 支持普通 JSON 响应 + SSE 流式响应
- 自动重试（max_retries=2，HLD §8.3.5）
- 备选地址自动切换（连续 3 次失败，HLD §6.5）
- Token 消耗计量（每次调用后写入 Redis 计数器，HLD §7.3.2）
- API Key 从环境变量注入（HLD §5.3）
"""

import asyncio
import json
import logging
import time
from dataclasses import dataclass
from enum import Enum
from typing import Optional, AsyncIterator

import httpx

logger = logging.getLogger(__name__)


# ============================================================
# 配置与数据类
# ============================================================


class APIEndpoint(str, Enum):
    CHAT_COMPLETIONS = "/chat/completions"  # DeepSeek Chat API


@dataclass
class LLMConfig:
    """来源 config.yaml §llm"""

    primary_base_url: str  # https://api.deepseek.com
    primary_api_key: str  # ${DEEPSEEK_API_KEY}
    primary_model: str = "deepseek-chat"
    fallback_base_url: str = ""  # ${DEEPSEEK_FALLBACK_URL}
    fallback_api_key: str = ""
    fallback_model: str = "deepseek-chat"
    max_retries: int = 2
    timeout_seconds: float = 30.0
    max_output_tokens: int = 1500
    temperature: float = 0.0


@dataclass
class LLMResponse:
    """LLM 响应（统一封装）"""

    text: str
    model: str
    endpoint_used: str  # primary / fallback
    latency_ms: float
    token_usage: dict  # {prompt_tokens, completion_tokens, total_tokens}
    finish_reason: str = "stop"


class LLMClientError(Exception):
    """LLM API 客户端异常"""

    def __init__(self, message: str, status_code: int = 0) -> None:
        super().__init__(message)
        self.status_code = status_code


# ============================================================
# 客户端实现
# ============================================================


class DeepSeekClient:
    """
    DeepSeek API 客户端（HLD §2.1 唯一 LLM 提供商）。

    关键设计：
    - 连接池：httpx.AsyncClient 复用 TCP 连接（limits: max_connections=20, max_keepalive=10）
    - 超时：connect=10s, read=30s, write=10s（write 小因为 prompt 不大）
    - 重试：仅对 5xx 和网络错误重试，4xx（含 401 鉴权失败）不重试直接抛
    - 备选切换：连续 failure_count ≥ 3 → 自动切到 fallback_base_url
    - 恢复：连续 success_count ≥ 2 → 切回 primary
    """

    def __init__(self, config: LLMConfig, redis_client=None) -> None:
        self._cfg = config
        self._redis = redis_client
        # 连接池（来源 config.yaml §llm 超时参数）
        self._client: Optional[httpx.AsyncClient] = None
        # 健康状态
        self._active_endpoint: str = "primary"
        self._consecutive_failures: int = 0
        self._consecutive_successes: int = 0
        # 阈值常量（来源 config.yaml §overload.api_consecutive_failures: 3）
        self._failover_threshold: int = 3
        self._recovery_threshold: int = 2

    async def _ensure_client(self) -> httpx.AsyncClient:
        """懒初始化 HTTP 客户端"""
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(
                    connect=10.0,
                    read=self._cfg.timeout_seconds,
                    write=10.0,
                    pool=10.0,
                ),
                limits=httpx.Limits(
                    max_connections=20,
                    max_keepalive_connections=10,
                ),
                headers={"Content-Type": "application/json"},
            )
        return self._client

    # ── 公共 API ──

    async def chat(
        self,
        prompt: str,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        stream: bool = False,
    ) -> LLMResponse:
        """
        普通 JSON 响应调用（非流式）。

        用于：P1 意图分类、P2 查询改写、P3 实体抽取、P5 社区摘要、P7 兜底
        """
        temp = temperature if temperature is not None else self._cfg.temperature
        max_tok = max_tokens if max_tokens is not None else self._cfg.max_output_tokens
        return await self._request(prompt, temp, max_tok, stream=False)

    async def chat_stream(
        self,
        prompt: str,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
    ) -> AsyncIterator[str]:
        """
        SSE 流式响应（用于 P6 主 RAG 生成）。

        返回：AsyncIterator[str]，每次 yield 一个 delta token 文本。
        调用方包装为 FastAPI StreamingResponse -> SSE 透传至前端。

        DeepSeek SSE 格式:
          data: {"choices":[{"delta":{"content":"一"}}]}
          data: {"choices":[{"delta":{"content":"般"}}]}
          data: [DONE]
        """
        temp = temperature if temperature is not None else self._cfg.temperature
        max_tok = max_tokens if max_tokens is not None else self._cfg.max_output_tokens

        client = await self._ensure_client()
        url, headers = self._build_request()

        body = {
            "model": self._current_model(),
            "messages": [{"role": "user", "content": prompt}],
            "temperature": temp,
            "max_tokens": max_tok,
            "stream": True,
        }

        start = time.monotonic()
        try:
            async with client.stream("POST", url, json=body, headers=headers) as resp:
                if resp.status_code >= 400:
                    await self._handle_error(resp.status_code)
                    yield ""
                    return

                async for line in resp.aiter_lines():
                    if line.startswith("data: "):
                        data_str = line[6:]
                        if data_str == "[DONE]":
                            break
                        try:
                            data = json.loads(data_str)
                            delta = data["choices"][0].get("delta", {})
                            content = delta.get("content", "")
                            if content:
                                yield content
                        except (json.JSONDecodeError, KeyError, IndexError):
                            continue

            self._record_success(time.monotonic() - start)

        except (httpx.TimeoutException, httpx.ConnectError, httpx.RemoteProtocolError) as e:
            await self._handle_network_error(e)
            yield ""

    # ── 内部方法 ──

    async def _request(
        self,
        prompt: str,
        temperature: float,
        max_tokens: int,
        stream: bool,
    ) -> LLMResponse:
        """核心 HTTP 请求（含重试 + 备选切换）"""
        last_error = None
        for attempt in range(self._cfg.max_retries + 1):
            try:
                client = await self._ensure_client()
                url, headers = self._build_request()
                body = {
                    "model": self._current_model(),
                    "messages": [{"role": "user", "content": prompt}],
                    "temperature": temperature,
                    "max_tokens": max_tokens,
                    "stream": stream,
                }
                start = time.monotonic()
                resp = await client.post(url, json=body, headers=headers)
                elapsed = time.monotonic() - start

                if resp.status_code == 200:
                    data = resp.json()
                    self._record_success(elapsed)
                    return LLMResponse(
                        text=data["choices"][0]["message"]["content"],
                        model=data.get("model", ""),
                        endpoint_used=self._active_endpoint,
                        latency_ms=elapsed * 1000,
                        token_usage=data.get("usage", {}),
                        finish_reason=data["choices"][0].get("finish_reason", "stop"),
                    )

                # 4xx 不重试
                if 400 <= resp.status_code < 500:
                    raise LLMClientError(
                        f"API 客户端错误 {resp.status_code}: {resp.text}",
                        status_code=resp.status_code,
                    )

                # 5xx -> 重试
                last_error = LLMClientError(
                    f"API 服务端错误 {resp.status_code}",
                    status_code=resp.status_code,
                )
                await self._handle_error(resp.status_code)

            except (httpx.TimeoutException, httpx.ConnectError) as e:
                last_error = e
                await self._handle_network_error(e)

            if attempt < self._cfg.max_retries:
                wait = (attempt + 1) * 2  # 退避：2s, 4s
                await asyncio.sleep(wait)

        raise last_error or LLMClientError("LLM API 调用失败，已达最大重试次数")

    def _build_request(self) -> tuple[str, dict]:
        """构建请求 URL 和 Headers"""
        if self._active_endpoint == "fallback" and self._cfg.fallback_base_url:
            base = self._cfg.fallback_base_url
            key = self._cfg.fallback_api_key
        else:
            base = self._cfg.primary_base_url
            key = self._cfg.primary_api_key
        return (
            f"{base.rstrip('/')}{APIEndpoint.CHAT_COMPLETIONS.value}",
            {"Authorization": f"Bearer {key}"},
        )

    def _current_model(self) -> str:
        """返回当前活跃端点对应的模型名称"""
        if self._active_endpoint == "fallback":
            return self._cfg.fallback_model
        return self._cfg.primary_model

    async def _handle_error(self, status_code: int) -> None:
        """5xx 错误计数，触发备选切换"""
        self._consecutive_failures += 1
        self._consecutive_successes = 0
        if self._consecutive_failures >= self._failover_threshold:
            if self._active_endpoint == "primary" and self._cfg.fallback_base_url:
                logger.warning("切换至备选 API: %s", self._cfg.fallback_base_url)
                self._active_endpoint = "fallback"
                self._consecutive_failures = 0

    async def _handle_network_error(self, exc: Exception) -> None:
        """网络错误计数（同 5xx 处理逻辑）"""
        await self._handle_error(0)

    def _record_success(self, elapsed_s: float) -> None:
        """成功计数 + Token 消耗计量（写入 Redis）"""
        self._consecutive_successes += 1
        self._consecutive_failures = 0
        if (
            self._active_endpoint == "fallback"
            and self._consecutive_successes >= self._recovery_threshold
        ):
            logger.info("切回主 API: %s", self._cfg.primary_base_url)
            self._active_endpoint = "primary"
            self._consecutive_successes = 0
        # 延迟计量（token_usage 在 _request 返回后由调用方补充写入）
        # 此处仅记录调用次数和延迟
        if self._redis is not None:
            try:
                self._redis.hincrby(
                    "metrics:llm:daily",
                    f"calls:{self._active_endpoint}",
                    1,
                )
            except Exception:
                pass

    async def health_check(self) -> bool:
        """连通性检测（HLD §7.1.3 启动时调用）"""
        try:
            await self._request("ping", 0.0, 10, stream=False)
            return True
        except Exception:
            return False

    # ── 资源管理 ──

    async def aclose(self) -> None:
        """关闭 HTTP 客户端连接池"""
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def __aenter__(self) -> "DeepSeekClient":
        await self._ensure_client()
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.aclose()
