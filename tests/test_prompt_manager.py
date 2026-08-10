"""
PromptManager 单元测试与集成测试（LLD §8.2-§8.6）。

测试范围：
- render_p1~p7 全部返回 RenderedPrompt
- 三层兜底逻辑（Layer1 → Layer2_retry → Layer3_hard_fallback）
- P6 _validate_output 缺少引用标记时触发 Layer2 重试
- A/B 路由确定性（相同输入 → 相同版本）
- validate_all() 加载全部模板并校验三段式结构
- 最小 PromptContext() 验证各模板渲染不报错
"""

from __future__ import annotations

from unittest.mock import patch

import pytest

from src.infrastructure.prompt.prompt_manager import PromptManager, RenderedPrompt
from src.schemas.prompt_schema import PromptContext


# ============================================================
# Fixtures
# ============================================================

@pytest.fixture(scope="module")
def pm() -> PromptManager:
    """创建 PromptManager 实例（使用真实模板文件）。"""
    return PromptManager(
        template_dir="src/prompts",
        prompts_config_path="src/config/prompts.yaml",
    )


@pytest.fixture
def ctx() -> PromptContext:
    """最小 PromptContext — 全部使用默认值。"""
    return PromptContext()


@pytest.fixture
def ctx_rich() -> PromptContext:
    """包含示例数据的 PromptContext。"""
    return PromptContext(
        query="2024年Q3净利润是多少？",
        user_role="financial_analyst",
        doc_name="2024年度报告",
        company_name="贵州茅台",
        fiscal_year=2024,
        retrieval_context="2024年Q3净利润为120亿元，同比增长15%。",
        conversation_history="用户之前询问了Q2的营收情况。",
        graph_context="茅台→{净利润}→120亿元",
        visual_context="Q3利润柱状图显示持续增长",
        entity_list=["贵州茅台", "净利润", "120亿元"],
        batch_budget_tokens=1800,
        max_output_tokens=4096,
        rejection_reason="no_results",
        suggested_questions=["Q3毛利率是多少？", "Q4预测如何？"],
    )


# ============================================================
# 1. render_p1 ~ render_p7 全部返回 RenderedPrompt
# ============================================================

class TestRenderAllPrompts:
    """验证所有 6 个 Prompt 的渲染方法返回正确的 RenderedPrompt。"""

    def test_render_p1_returns_rendered_prompt(self, pm: PromptManager, ctx: PromptContext):
        result = pm.render_p1(ctx)
        assert isinstance(result, RenderedPrompt)
        assert result.layer == "layer1"
        assert result.version == "v1"
        assert len(result.system) > 0
        assert len(result.user) > 0

    def test_render_p2_returns_rendered_prompt(self, pm: PromptManager, ctx: PromptContext):
        result = pm.render_p2(ctx)
        assert isinstance(result, RenderedPrompt)
        assert result.layer == "layer1"
        assert len(result.system) > 0
        assert len(result.user) > 0

    def test_render_p3_returns_rendered_prompt(self, pm: PromptManager, ctx: PromptContext):
        result = pm.render_p3(ctx)
        assert isinstance(result, RenderedPrompt)
        assert result.layer == "layer1"
        assert len(result.system) > 0
        assert len(result.user) > 0

    def test_render_p5_returns_rendered_prompt(self, pm: PromptManager, ctx: PromptContext):
        result = pm.render_p5(ctx)
        assert isinstance(result, RenderedPrompt)
        assert result.layer == "layer1"
        assert len(result.system) > 0
        assert len(result.user) > 0

    def test_render_p6_returns_rendered_prompt(self, pm: PromptManager, ctx: PromptContext):
        result = pm.render_p6(ctx)
        assert isinstance(result, RenderedPrompt)
        assert result.layer == "layer1"
        assert len(result.system) > 0
        assert len(result.user) > 0

    def test_render_p7_returns_rendered_prompt(self, pm: PromptManager, ctx: PromptContext):
        result = pm.render_p7(ctx)
        assert isinstance(result, RenderedPrompt)
        assert result.layer == "layer1"
        assert len(result.system) > 0
        assert len(result.user) > 0

    def test_generic_render_routes_correctly(self, pm: PromptManager, ctx: PromptContext):
        """通用 render() 方法按 prompt_key 正确路由到对应模板。"""
        for key in ["p1_intent_classifier", "p2_query_rewrite", "p3_entity_extraction",
                     "p5_community_summary", "p6_rag_answer", "p7_fallback"]:
            result = pm.render(key, ctx)
            assert isinstance(result, RenderedPrompt), f"{key} 返回类型错误"
            assert result.layer == "layer1", f"{key} layer 不正确: {result.layer}"


# ============================================================
# 2. 三层兜底逻辑
# ============================================================

class TestThreeLayerFallback:
    """验证 Layer1 → Layer2_retry → Layer3_hard_fallback 完整链路。"""

    def test_layer1_succeeds_normally(self, pm: PromptManager, ctx: PromptContext):
        """正常渲染走 Layer1 并校验通过。"""
        result = pm.render_p1(ctx)
        assert result.layer == "layer1"
        assert result.version == "v1"
        assert result.system != ""
        assert result.user != ""

    def test_layer2_retry_succeeds_after_layer1_fails(
        self, pm: PromptManager, ctx: PromptContext
    ):
        """
        P6 Layer1 渲染缺少引用标记 → Layer2 重试成功。

        模拟：第一次 _render_blocks 返回无引用标记的文本，
        第二次返回含引用标记的文本。
        """
        bad_system = "系统提示：请分析财报数据。"
        bad_user = "用户问题：净利润是多少？请回答。"
        good_system = "系统提示：请分析财报数据。"
        good_user = "用户问题：净利润是多少？\n\n根据财报数据，Q3净利润为120亿元[^1]，同比增长15%[^2]。"

        with patch.object(
            pm, '_render_blocks', side_effect=[
                (bad_system, bad_user),
                (good_system, good_user),
            ]
        ) as mock_render:
            result = pm.render_p6(ctx)
            assert result.layer == "layer2_retry"
            assert "[^1]" in result.user
            assert mock_render.call_count == 2

    def test_layer3_hard_fallback_when_both_layers_fail(
        self, pm: PromptManager, ctx_rich: PromptContext
    ):
        """
        两次渲染都校验失败 → 触发 Layer3 硬编码兜底。

        模拟：_render_blocks 两次都返回不含引用标记的文本。
        """
        bad_system = "无引用标记的系统提示"
        bad_user = "无引用标记的用户问题"

        with patch.object(
            pm, '_render_blocks', side_effect=[
                (bad_system, bad_user),
                (bad_system, bad_user),
            ]
        ):
            result = pm.render_p6(ctx_rich)
            assert result.layer == "layer3_hard_fallback"
            assert result.version == "fallback"
            assert len(result.user) > 0
            # 兜底话术应包含道歉/提示性语言
            assert "抱歉" in result.user or "暂时" in result.user or "不可用" in result.user

    def test_layer3_fallback_for_p6_missing_citation_twice(
        self, pm: PromptManager, ctx_rich: PromptContext
    ):
        """P6 两次渲染均缺少引用标记 → Layer3 硬兜底。"""
        bad_system = "sys without citation"
        bad_user = "user without citation"

        with patch.object(
            pm, '_render_blocks', side_effect=[
                (bad_system, bad_user),
                (bad_system, bad_user),
            ]
        ):
            result = pm.render_p6(ctx_rich)
            assert result.layer == "layer3_hard_fallback"
            assert result.version == "fallback"
            assert "抱歉" in result.user or "暂时" in result.user or "不可用" in result.user


# ============================================================
# 3. P6 _validate_output 检测引用标记
# ============================================================

class TestValidateOutput:
    """验证 _validate_output 的各 Prompt 校验逻辑。"""

    def test_p6_citation_present_passes(self, pm: PromptManager):
        """P6 含 [^N] 引用标记 → 校验通过。"""
        text = "根据财报数据，净利润为120亿元[^1]，同比增长15%[^2]。"
        assert pm._validate_output("p6_rag_answer", text) is None

    def test_p6_missing_citation_fails(self, pm: PromptManager):
        """P6 不含 [^N] 引用标记 → 校验失败。"""
        text = "根据财报数据，净利润为120亿元，同比增长15%。"
        err = pm._validate_output("p6_rag_answer", text)
        assert err is not None
        assert "引用标记" in err

    def test_p6_single_digit_citation_passes(self, pm: PromptManager):
        """P6 含单数字引用 [^3] → 校验通过。"""
        text = "营收增长20%[^3]。"
        assert pm._validate_output("p6_rag_answer", text) is None

    def test_p6_multi_digit_citation_passes(self, pm: PromptManager):
        """P6 含多数字引用 [^42] → 校验通过。"""
        text = "参见文档[^42]的说明。"
        assert pm._validate_output("p6_rag_answer", text) is None

    def test_p6_bracket_without_digit_fails(self, pm: PromptManager):
        """P6 含 [^N] 样式的字母而非数字 → 校验失败。"""
        text = "这是一个引用标记[^N]但N不是数字。"
        err = pm._validate_output("p6_rag_answer", text)
        assert err is not None
        assert "引用标记" in err

    def test_p1_non_empty_passes(self, pm: PromptManager):
        """P1 非空文本 → 校验通过（JSON 校验由下游 LLM 调用方负责）。"""
        text = "系统提示：请分类查询意图。用户：净利润是多少？"
        assert pm._validate_output("p1_intent_classifier", text) is None

    def test_p2_non_empty_passes(self, pm: PromptManager):
        """P2 非空文本 → 校验通过。"""
        text = "系统提示：请改写查询。用户：茅台利润？"
        assert pm._validate_output("p2_query_rewrite", text) is None

    def test_p5_non_empty_passes(self, pm: PromptManager):
        """P5 非空文本 → 校验通过。"""
        text = "该社区包含贵州茅台和五粮液两家白酒龙头企业的财务指标关联。"
        assert pm._validate_output("p5_community_summary", text) is None

    def test_empty_text_fails_all(self, pm: PromptManager):
        """空文本 → 所有 Prompt 校验均失败。"""
        for key in ["p1_intent_classifier", "p2_query_rewrite", "p6_rag_answer",
                     "p5_community_summary", "p7_fallback"]:
            err = pm._validate_output(key, "")
            assert err is not None, f"{key} 空文本应返回错误"
            assert "空" in err

    def test_whitespace_text_fails(self, pm: PromptManager):
        """纯空白文本 → 校验失败。"""
        err = pm._validate_output("p5_community_summary", "   \n\t  ")
        assert err is not None


# ============================================================
# 4. A/B 路由确定性
# ============================================================

class TestABRouting:
    """验证 _route_version 的确定性分流行为。"""

    def test_same_input_returns_same_version(self, pm: PromptManager):
        """相同 trace_id + prompt_key → 始终返回相同版本。"""
        v1 = pm._route_version("p1_intent_classifier", "trace_abc123")
        for _ in range(100):
            assert pm._route_version("p1_intent_classifier", "trace_abc123") == v1

    def test_different_trace_id_may_diverge(self, pm: PromptManager):
        """不同 trace_id 可能分流到不同版本（但前提是 ab_ratio < 1.0）。"""
        # 默认 ab_ratio=1.0，所以总是 v1
        v = pm._route_version("p1_intent_classifier", "trace_xyz")
        assert v == "v1"

    def test_route_version_deterministic_across_calls(self, pm: PromptManager):
        """确定性：相同输入在多次调用中结果一致。"""
        versions_a = [pm._route_version("p6_rag_answer", "tid_001") for _ in range(50)]
        versions_b = [pm._route_version("p6_rag_answer", "tid_001") for _ in range(50)]
        assert len(set(versions_a)) == 1
        assert versions_a[0] == versions_b[0]

    def test_route_version_with_empty_trace_id(self, pm: PromptManager):
        """空 trace_id 也能正常工作（使用默认版本）。"""
        v = pm._route_version("p1_intent_classifier", "")
        assert v == "v1"  # ab_ratio=1.0 默认走 v1

    def test_route_version_unknown_prompt_key(self, pm: PromptManager):
        """未知 prompt_key 回退到 active_version。"""
        v = pm._route_version("non_existent_prompt", "trace_123")
        assert v == "v1"

    def test_hash_distribution_is_stable(self, pm: PromptManager):
        """MD5 哈希分流在统计上稳定（不会因调用顺序改变）。"""
        results = []
        for i in range(100):
            v = pm._route_version("p1_intent_classifier", f"trace_{i:04d}")
            results.append(v)
        # ab_ratio=1.0，全部应为 v1
        assert all(v == "v1" for v in results)


# ============================================================
# 5. validate_all() 加载全部模板
# ============================================================

class TestValidateAll:
    """验证 validate_all() 对所有模板的三段式结构校验。"""

    def test_validate_all_returns_no_errors(self, pm: PromptManager):
        """所有模板的三段式结构应完整无缺。"""
        errors = pm.validate_all()
        assert isinstance(errors, list)
        # 所有模板文件均包含 system / dynamic / output_hint block
        assert errors == [], f"模板校验发现错误: {errors}"

    def test_validate_all_includes_all_prompts(self, pm: PromptManager):
        """validate_all 应覆盖 config 中定义的所有 Prompt。"""
        # 通过检查不会因缺模板而报错来间接验证
        errors = pm.validate_all()
        missing_template_errors = [e for e in errors if "未找到" in e]
        assert len(missing_template_errors) == 0, f"有模板文件缺失: {missing_template_errors}"


# ============================================================
# 6. 最小 PromptContext() 验证各模板渲染不报错
# ============================================================

class TestMinimalContextRendering:
    """使用最小 PromptContext（全部默认值）验证模板渲染无异常。"""

    def test_minimal_p1_no_errors(self, pm: PromptManager):
        ctx = PromptContext()
        result = pm.render_p1(ctx)
        assert isinstance(result, RenderedPrompt)
        assert result.layer == "layer1"

    def test_minimal_p2_no_errors(self, pm: PromptManager):
        ctx = PromptContext()
        result = pm.render_p2(ctx)
        assert isinstance(result, RenderedPrompt)
        assert result.layer == "layer1"

    def test_minimal_p3_no_errors(self, pm: PromptManager):
        ctx = PromptContext()
        result = pm.render_p3(ctx)
        assert isinstance(result, RenderedPrompt)
        assert result.layer == "layer1"

    def test_minimal_p5_no_errors(self, pm: PromptManager):
        ctx = PromptContext()
        result = pm.render_p5(ctx)
        assert isinstance(result, RenderedPrompt)
        assert result.layer == "layer1"

    def test_minimal_p6_no_errors(self, pm: PromptManager):
        ctx = PromptContext()
        result = pm.render_p6(ctx)
        assert isinstance(result, RenderedPrompt)
        assert result.layer == "layer1"

    def test_minimal_p7_no_errors(self, pm: PromptManager):
        ctx = PromptContext()
        result = pm.render_p7(ctx)
        assert isinstance(result, RenderedPrompt)
        assert result.layer == "layer1"

    def test_all_prompts_handle_none_values(self, pm: PromptManager):
        """各 Prompt 在 fiscal_year 为 None 时不会崩溃。"""
        ctx = PromptContext(fiscal_year=None)
        # P3 引用 fiscal_year，应优雅降级
        result = pm.render_p3(ctx)
        assert isinstance(result, RenderedPrompt)

    def test_rich_context_renders_without_errors(self, pm: PromptManager, ctx_rich: PromptContext):
        """富上下文也能正常渲染。"""
        for method in [pm.render_p1, pm.render_p2, pm.render_p3,
                       pm.render_p5, pm.render_p6, pm.render_p7]:
            result = method(ctx_rich)
            assert isinstance(result, RenderedPrompt)
            assert result.layer == "layer1"


# ============================================================
# 7. RenderedPrompt 数据类测试
# ============================================================

class TestRenderedPrompt:
    """RenderedPrompt 数据类基础测试。"""

    def test_rendered_prompt_creation(self):
        rp = RenderedPrompt(
            system="你是一个AI助手。",
            user="请回答问题。",
            layer="layer1",
            version="v1",
        )
        assert rp.system == "你是一个AI助手。"
        assert rp.user == "请回答问题。"
        assert rp.layer == "layer1"
        assert rp.version == "v1"

    def test_rendered_prompt_layer3(self):
        rp = RenderedPrompt(
            system="",
            user="抱歉，系统暂时不可用。",
            layer="layer3_hard_fallback",
            version="fallback",
        )
        assert rp.layer == "layer3_hard_fallback"
        assert rp.version == "fallback"
        assert rp.system == ""
        assert len(rp.user) > 0


# ============================================================
# 8. _render 基础渲染测试
# ============================================================

class TestRenderMethod:
    """_render 基础方法和 _render_blocks 测试。"""

    def test_render_returns_string(self, pm: PromptManager, ctx: PromptContext):
        """_render 返回完整渲染文本（str）。"""
        text = pm._render("p1_intent_classifier", ctx)
        assert isinstance(text, str)
        assert len(text) > 0
        # 应包含模板中的关键内容
        assert "意图" in text or "分类" in text or "category" in text.lower()

    def test_render_blocks_returns_tuple(self, pm: PromptManager, ctx: PromptContext):
        """_render_blocks 返回 (system_text, user_text) 元组。"""
        system_text, user_text = pm._render_blocks("p1_intent_classifier", ctx)
        assert isinstance(system_text, str)
        assert isinstance(user_text, str)
        assert len(system_text) > 0
        assert len(user_text) > 0

    def test_render_blocks_system_contains_role(self, pm: PromptManager, ctx: PromptContext):
        """system 部分应包含金融分析师角色定义。"""
        system_text, _ = pm._render_blocks("p1_intent_classifier", ctx)
        assert "金融" in system_text or "分析师" in system_text or "财务" in system_text

    def test_render_blocks_user_contains_query(self, pm: PromptManager, ctx_rich: PromptContext):
        """user 部分应包含用户的实际查询。"""
        _, user_text = pm._render_blocks("p1_intent_classifier", ctx_rich)
        assert "2024年Q3净利润" in user_text

    def test_render_with_retry_mode(self, pm: PromptManager, ctx: PromptContext):
        """_retry_mode=True 时应注入到渲染上下文。"""
        ctx._retry_mode = True
        text = pm._render("p1_intent_classifier", ctx)
        assert isinstance(text, str)
        assert len(text) > 0


# ============================================================
# 9. _layer3_fallback 兜底话术
# ============================================================

class TestLayer3Fallback:
    """Layer3 硬编码兜底话术测试。"""

    def test_p6_fallback_is_apologetic(self, pm: PromptManager, ctx: PromptContext):
        text = pm._layer3_fallback("p6_rag_answer", ctx)
        assert "抱歉" in text or "暂时" in text

    def test_p7_fallback_is_polite(self, pm: PromptManager, ctx: PromptContext):
        text = pm._layer3_fallback("p7_fallback", ctx)
        assert "抱歉" in text

    def test_p1_fallback_is_valid_json_string(self, pm: PromptManager, ctx: PromptContext):
        import json
        text = pm._layer3_fallback("p1_intent_classifier", ctx)
        try:
            parsed = json.loads(text)
            assert "category" in parsed
        except json.JSONDecodeError:
            pytest.fail(f"P1 Layer3 兜底应返回合法 JSON，实际: {text}")

    def test_p3_fallback_is_empty_array_json(self, pm: PromptManager, ctx: PromptContext):
        import json
        text = pm._layer3_fallback("p3_entity_extraction", ctx)
        parsed = json.loads(text)
        assert parsed == {"entities": [], "triplets": []}

    def test_unknown_prompt_key_fallback(self, pm: PromptManager, ctx: PromptContext):
        text = pm._layer3_fallback("nonexistent", ctx)
        assert "系统内部错误" in text or "请稍后重试" in text


# ============================================================
# 10. 并发/多次调用稳定性
# ============================================================

class TestStability:
    """验证多次调用和边界情况的稳定性。"""

    def test_repeated_renders_consistent(self, pm: PromptManager, ctx: PromptContext):
        """多次渲染结果一致（模板缓存正常工作）。"""
        results = [pm.render_p1(ctx).layer for _ in range(20)]
        assert all(r == "layer1" for r in results)

    def test_trace_id_optional_in_render_methods(self, pm: PromptManager, ctx: PromptContext):
        """trace_id 参数是可选的（默认空字符串）。"""
        r1 = pm.render_p1(ctx)
        r2 = pm.render_p1(ctx, "")
        r3 = pm.render_p1(ctx, "custom_trace")
        assert r1.layer == r2.layer == r3.layer == "layer1"

    def test_concurrent_render_access(self, pm: PromptManager, ctx: PromptContext):
        """连续快速渲染不同 Prompt 不应报错（缓存一致性）。"""
        keys = ["p1_intent_classifier", "p2_query_rewrite",
                "p6_rag_answer", "p7_fallback"]
        for key in keys * 5:  # 重复 5 次
            result = pm.render(key, ctx)
            assert isinstance(result, RenderedPrompt)
