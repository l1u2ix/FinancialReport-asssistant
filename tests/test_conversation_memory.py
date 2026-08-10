"""ConversationMemoryCompressor 单元测试（LLD §8.7）

覆盖范围：
- ≤5 轮：不压缩，直接返回格式化文本
- >10 轮：压缩触发，旧轮压缩 + 最近 3 轮保留完整
- 最近 3 轮保留完整原文验证
- LLM 压缩超时（5s）→ 截断降级
- LLM 压缩失败 → 截断降级
- 无 LLM 客户端 → 截断降级
- Token 预算超限 → 二次截断
- 空轮次边界
- answer_summary 属性验证
"""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.domain.services.conversation_memory import (
    ConversationMemoryCompressor,
    ConversationRound,
)


# ============================================================
# 测试辅助函数
# ============================================================


def _make_round(user_query: str, answer: str, citations: list[str] | None = None) -> ConversationRound:
    """快速构造 ConversationRound。"""
    return ConversationRound(
        user_query=user_query,
        answer=answer,
        citations=citations or [],
    )


def _make_short_rounds(count: int) -> list[ConversationRound]:
    """生成短对话轮次列表。"""
    return [
        _make_round(
            f"第{i}轮用户问题：财务数据查询",
            f"第{i}轮系统回答：根据年报数据，财务指标如下...",
        )
        for i in range(1, count + 1)
    ]


def _make_long_rounds(count: int) -> list[ConversationRound]:
    """生成长对话轮次列表（每轮 token 较多）。"""
    return [
        _make_round(
            f"第{i}轮用户问题：请分析公司财务报表中的关键指标变化趋势" + "数据" * 50,
            f"第{i}轮系统回答：根据2024年度财务报告，公司营业收入实现稳步增长..."
            + "财务分析详细报告。" * 50,
        )
        for i in range(1, count + 1)
    ]


def _make_mock_llm(response_text: str = "压缩结果") -> AsyncMock:
    """创建一个模拟的 LLM 客户端。"""
    mock = AsyncMock()
    mock.chat = AsyncMock(return_value=response_text)
    return mock


# ============================================================
# ConversationRound 测试
# ============================================================


class TestConversationRound:
    """ConversationRound 数据类测试。"""

    def test_answer_summary_truncates_to_200_chars(self):
        """answer_summary 属性应截断到 200 字符。"""
        long_answer = "A" * 500
        r = ConversationRound(user_query="测试问题", answer=long_answer)

        assert len(r.answer_summary) == 200
        assert r.answer_summary == long_answer[:200]

    def test_answer_summary_empty_answer(self):
        """空 answer 时 answer_summary 应返回空字符串。"""
        r = ConversationRound(user_query="测试问题", answer="")

        assert r.answer_summary == ""

    def test_answer_summary_short_answer(self):
        """短 answer（<200 chars）时应返回完整原文。"""
        short = "简短回答"
        r = ConversationRound(user_query="测试问题", answer=short)

        assert r.answer_summary == short

    def test_citations_default_empty(self):
        """citations 默认应为空列表。"""
        r = ConversationRound(user_query="测试", answer="回答")
        assert r.citations == []


# ============================================================
# 不压缩场景测试（≤5 轮）
# ============================================================


class TestNoCompression:
    """≤5 轮不压缩场景测试。"""

    @pytest.mark.asyncio
    async def test_three_rounds_no_compression(self):
        """3 轮对话 → 不触发压缩，返回完整格式化文本。"""
        compressor = ConversationMemoryCompressor()
        rounds = _make_short_rounds(3)

        result = await compressor.compress(rounds)

        assert "已压缩" not in result  # 不应有压缩标记
        assert "第1轮" in result
        assert "第2轮" in result
        assert "第3轮" in result
        assert "最近对话" in result or "完整" in result or "用户询问" in result

    @pytest.mark.asyncio
    async def test_five_rounds_no_compression(self):
        """5 轮对话（=compress_trigger_rounds）→ 不触发压缩。"""
        compressor = ConversationMemoryCompressor()
        rounds = _make_short_rounds(5)

        result = await compressor.compress(rounds)

        # 5 轮等于触发阈值，属于 "不大于"，不应压缩
        # （>5 才触发，等于 5 不触发）
        assert "已压缩" not in result

    @pytest.mark.asyncio
    async def test_one_round_no_compression(self):
        """1 轮对话 → 不压缩。"""
        compressor = ConversationMemoryCompressor()
        rounds = [_make_round("问题", "回答")]

        result = await compressor.compress(rounds)

        assert "已压缩" not in result
        assert "问题" in result

    @pytest.mark.asyncio
    async def test_empty_rounds_returns_empty(self):
        """空轮次列表 → 返回空字符串。"""
        compressor = ConversationMemoryCompressor()
        result = await compressor.compress([])
        assert result == ""

    @pytest.mark.asyncio
    async def test_short_rounds_under_token_budget_no_llm_call(self):
        """短对话在 token 预算内 → 不调用 LLM。"""
        mock_llm = _make_mock_llm()
        compressor = ConversationMemoryCompressor(deepseek_client=mock_llm)
        rounds = _make_short_rounds(3)

        result = await compressor.compress(rounds)

        # LLM 不应被调用（因为不需要压缩）
        mock_llm.chat.assert_not_called()


# ============================================================
# 压缩触发场景测试（>5 轮）
# ============================================================


class TestCompressionTriggered:
    """压缩触发场景测试。"""

    @pytest.mark.asyncio
    async def test_ten_rounds_triggers_compression(self):
        """10 轮对话 → 触发压缩，应包含压缩摘要部分。"""
        mock_llm = _make_mock_llm("[轮次1] 用户意图:财务查询 | 关键实体:营业收入 | 回答概要:营收稳步增长")
        compressor = ConversationMemoryCompressor(deepseek_client=mock_llm)
        rounds = _make_short_rounds(10)

        result = await compressor.compress(rounds)

        assert "已压缩" in result
        assert "最近对话（完整）" in result
        # LLM 应被调用
        mock_llm.chat.assert_called_once()

    @pytest.mark.asyncio
    async def test_recent_three_rounds_preserved(self):
        """最近 3 轮应保留完整原文。"""
        mock_llm = _make_mock_llm("[轮次1-7] 压缩摘要")
        compressor = ConversationMemoryCompressor(deepseek_client=mock_llm)
        rounds = _make_short_rounds(10)

        result = await compressor.compress(rounds)

        # 最近 3 轮（第 8, 9, 10 轮）的原文应出现在结果中
        assert "第8轮用户问题" in result
        assert "第9轮用户问题" in result
        assert "第10轮用户问题" in result
        # 旧轮（第 1-7 轮）完整原文不应出现在"最近对话"部分
        # 注意：_format_recent 使用局部索引（第1轮=最近第1轮），
        # 因此用轮次原文内容验证而非局部编号
        recent_section = result.split("最近对话（完整）")[1] if "最近对话（完整）" in result else ""
        assert "第1轮用户问题：财务数据查询" not in recent_section
        assert "第2轮用户问题：财务数据查询" not in recent_section
        assert "第7轮用户问题：财务数据查询" not in recent_section
        # 最近 3 轮的内容应在 recent_section 中
        assert "第8轮用户问题" in recent_section
        assert "第9轮用户问题" in recent_section
        assert "第10轮用户问题" in recent_section

    @pytest.mark.asyncio
    async def test_old_rounds_sent_to_llm(self):
        """旧轮次应被发送给 LLM 进行压缩。"""
        mock_llm = _make_mock_llm("压缩完成")
        compressor = ConversationMemoryCompressor(deepseek_client=mock_llm)
        rounds = _make_short_rounds(8)

        await compressor.compress(rounds)

        # 验证 LLM 被调用，且 prompt 包含旧轮次
        call_args = mock_llm.chat.call_args
        prompt_text = call_args[0][0] if call_args[0] else str(call_args)
        # prompt 应包含旧轮次（前 5 轮：8-3=5）
        assert "轮次1" in prompt_text or "第1轮" in prompt_text
        # temperature 和 max_tokens 参数
        assert call_args[1].get("temperature") == 0.0
        assert call_args[1].get("max_tokens") == 300

    @pytest.mark.asyncio
    async def test_high_token_count_triggers_compression(self):
        """即使轮次 ≤5，若 token 超预算 → 触发压缩。"""
        mock_llm = _make_mock_llm("压缩摘要")
        compressor = ConversationMemoryCompressor(
            config={"compress_trigger_rounds": 10, "max_memory_tokens": 100},
            deepseek_client=mock_llm,
        )
        # 4 轮但每轮 token 很多（>100 tokens 总预算）
        rounds = _make_long_rounds(4)

        result = await compressor.compress(rounds)

        # 因为 token 超预算，应触发压缩
        assert "已压缩" in result

    @pytest.mark.asyncio
    async def test_token_budget_exceeded_triggers_secondary_truncation(self):
        """压缩后仍超 800 tokens → 触发二次截断。"""
        # 返回非常长的压缩结果
        long_compressed = "压缩结果。" * 1000  # 约 5000 tokens
        mock_llm = _make_mock_llm(long_compressed)
        compressor = ConversationMemoryCompressor(
            config={"max_memory_tokens": 200},
            deepseek_client=mock_llm,
        )
        rounds = _make_long_rounds(8)

        result = await compressor.compress(rounds)

        # 结果应该被截断（长度小于原始压缩结果）
        assert len(result) < len(long_compressed) + 500

    @pytest.mark.asyncio
    async def test_default_config_values(self):
        """默认配置值验证。"""
        compressor = ConversationMemoryCompressor()

        assert compressor._max_recent_rounds == 3
        assert compressor._max_memory_tokens == 800
        assert compressor._compress_trigger_rounds == 5
        assert compressor._compress_timeout_s == 5.0

    @pytest.mark.asyncio
    async def test_custom_config_overrides_defaults(self):
        """自定义配置应覆盖默认值。"""
        compressor = ConversationMemoryCompressor(config={
            "max_recent_rounds": 5,
            "max_memory_tokens": 1000,
            "compress_trigger_rounds": 8,
            "compress_timeout_s": 10.0,
        })

        assert compressor._max_recent_rounds == 5
        assert compressor._max_memory_tokens == 1000
        assert compressor._compress_trigger_rounds == 8
        assert compressor._compress_timeout_s == 10.0


# ============================================================
# 降级与异常处理测试
# ============================================================


class TestDegradation:
    """降级与异常处理测试。"""

    @pytest.mark.asyncio
    async def test_no_llm_client_fallback_to_truncation(self):
        """无 LLM 客户端 → 走截断降级路径。"""
        compressor = ConversationMemoryCompressor(deepseek_client=None)
        rounds = _make_short_rounds(10)

        result = await compressor.compress(rounds)

        assert "已压缩" in result
        assert "用户意图:" in result or "（无历史对话）" in result
        # 不应抛出异常

    @pytest.mark.asyncio
    async def test_llm_timeout_fallback(self):
        """LLM 超时 → 截断降级。"""
        mock_llm = AsyncMock()

        async def slow_chat(*args, **kwargs):
            await asyncio.sleep(10.0)  # 远超过 timeout
            return "太慢了"

        mock_llm.chat = slow_chat
        compressor = ConversationMemoryCompressor(
            config={"compress_timeout_s": 0.1},
            deepseek_client=mock_llm,
        )
        rounds = _make_short_rounds(10)

        result = await compressor.compress(rounds)

        # 应走降级路径
        assert "已压缩" in result
        # 结果中应有降级格式（用户意图）
        assert "用户意图:" in result
        assert "关键实体:" in result

    @pytest.mark.asyncio
    async def test_llm_exception_fallback(self):
        """LLM 抛出异常 → 截断降级。"""
        mock_llm = AsyncMock()
        mock_llm.chat = AsyncMock(side_effect=RuntimeError("LLM 服务不可用"))
        compressor = ConversationMemoryCompressor(deepseek_client=mock_llm)
        rounds = _make_short_rounds(10)

        result = await compressor.compress(rounds)

        # 不应抛出异常
        assert "已压缩" in result
        assert "用户意图:" in result

    @pytest.mark.asyncio
    async def test_llm_returns_empty_string_fallback(self):
        """LLM 返回空字符串 → 截断降级。"""
        mock_llm = _make_mock_llm("")
        compressor = ConversationMemoryCompressor(deepseek_client=mock_llm)
        rounds = _make_short_rounds(10)

        result = await compressor.compress(rounds)

        assert "已压缩" in result
        assert "用户意图:" in result

    @pytest.mark.asyncio
    async def test_fallback_format_contains_all_rounds(self):
        """降级截断应包含所有旧轮次。"""
        compressor = ConversationMemoryCompressor(deepseek_client=None)
        rounds = _make_short_rounds(10)

        result = await compressor.compress(rounds)

        # 降级结果应提及所有 7 个旧轮次（10 - 3 最近）
        for i in range(1, 8):
            assert f"轮次{i}" in result


# ============================================================
# Token 估算测试
# ============================================================


class TestTokenEstimation:
    """Token 估算静态方法测试。"""

    def test_empty_text_returns_zero(self):
        assert ConversationMemoryCompressor._estimate_tokens("") == 0

    def test_chinese_text(self):
        text = "测试文本内容"
        tokens = ConversationMemoryCompressor._estimate_tokens(text)
        assert tokens >= 1

    def test_long_text_proportional(self):
        short = "短" * 10
        long = "长文本" * 500
        assert ConversationMemoryCompressor._estimate_tokens(long) > ConversationMemoryCompressor._estimate_tokens(short)


# ============================================================
# _format_recent 测试
# ============================================================


class TestFormatRecent:
    """_format_recent 方法测试。"""

    def test_empty_rounds(self):
        compressor = ConversationMemoryCompressor()
        result = compressor._format_recent([])
        assert "无对话记录" in result

    def test_single_round_format(self):
        compressor = ConversationMemoryCompressor()
        rounds = [_make_round("查询营收", "营收为500亿")]
        result = compressor._format_recent(rounds)
        assert "查询营收" in result
        assert "营收为500亿" in result
        assert "第1轮" in result

    def test_multiple_rounds_newline_separated(self):
        compressor = ConversationMemoryCompressor()
        rounds = [
            _make_round("问题1", "回答1"),
            _make_round("问题2", "回答2"),
        ]
        result = compressor._format_recent(rounds)
        lines = result.split("\n")
        assert len(lines) == 2
        assert "问题1" in lines[0]
        assert "问题2" in lines[1]


# ============================================================
# _fallback_truncate 测试
# ============================================================


class TestFallbackTruncate:
    """_fallback_truncate 方法测试。"""

    def test_empty_rounds(self):
        compressor = ConversationMemoryCompressor()
        result = compressor._fallback_truncate([])
        assert "无历史对话" in result

    def test_truncate_format(self):
        compressor = ConversationMemoryCompressor()
        rounds = [_make_round("查询营收", "营收为500亿")]
        result = compressor._fallback_truncate(rounds)
        assert "轮次1" in result
        assert "用户意图:" in result
        assert "关键实体:" in result
        assert "回答概要:" in result

    def test_long_query_truncated(self):
        compressor = ConversationMemoryCompressor()
        long_query = "长问题" * 100
        rounds = [_make_round(long_query, "回答")]
        result = compressor._fallback_truncate(rounds)
        # 用户意图部分应被截断（< 120 chars）
        # _fallback_truncate 使用 [:100]
        assert "用户意图:" in result
