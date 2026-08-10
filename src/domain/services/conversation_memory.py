"""对话记忆压缩器。

LLD §8.7 — ConversationMemoryCompressor 负责将长篇对话历史压缩为结构化摘要。

关键决策（已确认）：
- Q2: 同步压缩——在当前问答请求中阻塞执行，压缩完成后注入 P6
- 最近 3 轮保留完整原文（不压缩）
- 旧轮次调用 LLM 压缩为："用户意图 | 关键实体 | 回答概要"
- 总记忆 token 预算：800
- 压缩超时 5s，失败 → 截断降级
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)


# ============================================================
# ConversationRound
# ============================================================

@dataclass
class ConversationRound:
    """单轮对话记录。

    Attributes:
        user_query: 用户问题原文
        answer: 系统回答原文
        citations: 引用列表
    """

    user_query: str
    answer: str
    citations: list[str] = field(default_factory=list)

    @property
    def answer_summary(self) -> str:
        """回答概要（取前 200 字符作为摘要）。"""
        return self.answer[:200] if self.answer else ""


# ============================================================
# ConversationMemoryCompressor
# ============================================================

class ConversationMemoryCompressor:
    """对话记忆压缩器（Q2 已确认：同步执行）。

    压缩策略：
    - 最近 3 轮保留完整原文（不压缩）
    - 3 轮之前：调用 DeepSeek Chat 生成压缩摘要
    - 每轮压缩为 1-2 句: "{用户意图} | {关键实体} | {回答概要}"
    - 总记忆 token 预算：800（来源 config.yaml §session.max_memory_tokens）
    - 压缩超时 5s，失败 → 截断降级
    """

    def __init__(
        self,
        config: dict | None = None,
        deepseek_client=None,
    ) -> None:
        """初始化压缩器。

        Args:
            config: 可选配置字典，可包含：
                - max_recent_rounds: int (default 3) — 最近 N 轮保留完整原文
                - max_memory_tokens: int (default 800) — 总记忆 token 预算
                - compress_trigger_rounds: int (default 5) — 触发压缩的轮次阈值
                - compress_timeout_s: float (default 5.0) — 压缩 LLM 调用超时
            deepseek_client: DeepSeekClient 实例（或兼容的 LLM 客户端），
                             需要支持 chat(messages, temperature, max_tokens) 异步方法。
                             为 None 时压缩总是走截断降级路径。
        """
        cfg = config or {}
        self._max_recent_rounds: int = cfg.get("max_recent_rounds", 3)
        self._max_memory_tokens: int = cfg.get("max_memory_tokens", 800)
        self._compress_trigger_rounds: int = cfg.get("compress_trigger_rounds", 5)
        self._compress_timeout_s: float = float(cfg.get("compress_timeout_s", 5.0))
        self._llm = deepseek_client

    async def compress(self, rounds: list[ConversationRound]) -> str:
        """同步压缩对话历史（在当前请求中阻塞执行，延迟 +2-3s）。

        压缩规则：
        - 轮次数 <= max_recent_rounds: 不压缩，返回完整格式化文本
        - 轮次数 > compress_trigger_rounds 或 token 估算 > max_memory_tokens: 触发压缩
        - 最近 max_recent_rounds 轮保留完整原文
        - 旧轮次调用 LLM 压缩为结构化摘要
        - 若总记忆超 max_memory_tokens → 进一步截断压缩部分

        Args:
            rounds: 全量对话轮次（按时间升序）

        Returns:
            注入 P6 {{ conversation_memory }} 的结构化文本
        """
        if not rounds:
            return ""

        total_tokens = self._estimate_tokens(
            "".join(r.user_query + r.answer for r in rounds)
        )

        # 判断是否需要压缩：轮次超过触发阈值 或 token 超预算
        needs_compress = (
            len(rounds) > self._compress_trigger_rounds
            or total_tokens > self._max_memory_tokens
        )

        if not needs_compress:
            # 不压缩，直接返回全部轮次格式化文本
            return self._format_recent(rounds)

        # 分割：最近 N 轮 vs 需要压缩的旧轮次
        split_idx = max(0, len(rounds) - self._max_recent_rounds)
        recent = rounds[split_idx:]
        old = rounds[:split_idx]

        # 调用 LLM 压缩旧轮次（带超时和失败降级）
        compressed = await self._compress_old_rounds(old)

        # 拼接：压缩摘要 + 最近 N 轮完整原文
        memory = "## 对话历史（已压缩）\n" + compressed + "\n\n"
        memory += "## 最近对话（完整）\n"
        memory += self._format_recent(recent)

        # Token 预算校验：若超 budget → 截断压缩部分
        if self._estimate_tokens(memory) > self._max_memory_tokens:
            compressed_short = compressed[: len(compressed) // 2] + "..."
            memory = (
                "## 对话历史（已压缩）\n" + compressed_short + "\n\n"
                "## 最近对话（完整）\n"
                + self._format_recent(recent)
            )

        return memory

    async def _compress_old_rounds(self, rounds: list[ConversationRound]) -> str:
        """LLM 压缩旧轮次为结构化摘要。

        内部压缩 Prompt（极简，不暴露模板）：
        "将以下对话轮次压缩为一行摘要，格式：
         [轮次N] 用户意图:{意图} | 关键实体:{实体列表} | 回答概要:{1句概要}"

        超时 5s，失败 → 返回截断降级文本。

        Args:
            rounds: 需要压缩的旧轮次列表

        Returns:
            压缩后的摘要文本，或降级的截断文本
        """
        if not rounds:
            return "（无历史对话）"

        # 构建压缩输入
        formatted_lines = []
        for i, r in enumerate(rounds):
            q = r.user_query[:300]  # 截断过长的问题
            a = r.answer_summary  # 前 200 字符
            formatted_lines.append(f"[轮次{i + 1}] 用户: {q} | 系统: {a}")
        formatted = "\n".join(formatted_lines)

        # 如果没有 LLM 客户端，直接降级到截断
        if self._llm is None:
            logger.warning("ConversationMemoryCompressor: 无 LLM 客户端，使用截断降级")
            return self._fallback_truncate(rounds)

        # 调用 LLM 压缩
        compression_prompt = (
            "将以下对话轮次压缩为一行摘要，格式: "
            "[轮次N] 用户意图:xxx | 关键实体:xxx | 回答概要:xxx\n\n"
            + formatted
        )

        try:
            resp = await asyncio.wait_for(
                self._llm.chat(
                    compression_prompt,
                    temperature=0.0,
                    max_tokens=300,
                ),
                timeout=self._compress_timeout_s,
            )
            return resp if resp else self._fallback_truncate(rounds)
        except asyncio.TimeoutError:
            logger.warning(
                "ConversationMemoryCompressor: LLM 压缩超时 (%.1fs)，降级到截断",
                self._compress_timeout_s,
            )
            return self._fallback_truncate(rounds)
        except Exception:
            logger.exception(
                "ConversationMemoryCompressor: LLM 压缩失败，降级到截断"
            )
            return self._fallback_truncate(rounds)

    def _format_recent(self, rounds: list[ConversationRound]) -> str:
        """格式化最近 N 轮完整对话（不压缩）。

        Args:
            rounds: 对话轮次列表

        Returns:
            格式化的对话文本，每行一轮
        """
        if not rounds:
            return "（无对话记录）"

        lines: list[str] = []
        for i, r in enumerate(rounds):
            q = r.user_query[:200]
            a = r.answer_summary
            lines.append(
                f"- [第{i + 1}轮] 用户询问：{q} | 系统回答涉及：{a}"
            )
        return "\n".join(lines)

    def _fallback_truncate(self, rounds: list[ConversationRound]) -> str:
        """压缩失败时的截断降级策略。

        将每轮对话截断为单行摘要，不调用 LLM。

        Args:
            rounds: 需要压缩的旧轮次列表

        Returns:
            截断后的纯文本摘要
        """
        if not rounds:
            return "（无历史对话）"

        lines: list[str] = []
        for i, r in enumerate(rounds):
            q = r.user_query[:100]
            a = r.answer_summary[:100]
            lines.append(f"[轮次{i + 1}] 用户意图: {q} | 关键实体: (未提取) | 回答概要: {a}")
        return "\n".join(lines)

    @staticmethod
    def _estimate_tokens(text: str) -> int:
        """估算 token 数（中文粗略估算：len(text)//2）。

        优先尝试 tiktoken，不可用时回退到字符数/2。

        Args:
            text: 待估算文本

        Returns:
            估算的 token 数
        """
        if not text:
            return 0
        try:
            import tiktoken

            enc = tiktoken.get_encoding("cl100k_base")
            return len(enc.encode(text))
        except Exception:
            return max(1, len(text) // 2)
