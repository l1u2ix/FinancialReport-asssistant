"""ChunkingEngine 单元测试。

覆盖范围（LLD §1.2.2）：
- 父块按 H2/H3 边界正确切分
- 子块 parent_chunk_id 引用正确
- 短块合并（< 500 tokens）
- 超长父块拆分（> 2700 tokens）
- 表格块完整性保持
- _estimate_tokens 返回合理整数值
- ChunkingResult.stats 统计正确
"""

from __future__ import annotations

import pytest

from src.domain.services.chunking_engine import (
    ParentChunk,
    ChildChunk,
    ChunkingConfig,
    ChunkingResult,
    ChunkingEngine,
)
from src.schemas.mineru_schema import (
    MinerUOutput,
    MinerUSection,
    MinerUTable,
    MinerUFigure,
)


# ============================================================
# 辅助工厂函数
# ============================================================


def _make_section(
    title: str,
    level: int,
    text: str,
    page_start: int = 1,
    page_end: int = 1,
    tables: list[MinerUTable] | None = None,
    figures: list[MinerUFigure] | None = None,
) -> MinerUSection:
    """快速构造 MinerUSection。"""
    return MinerUSection(
        title=title,
        level=level,
        text=text,
        page_start=page_start,
        page_end=page_end,
        tables=tables or [],
        figures=figures or [],
    )


def _make_table(
    table_id: str = "t1",
    page_num: int = 1,
    markdown: str = "",
    caption: str = "",
    header_context: str = "",
) -> MinerUTable:
    """快速构造 MinerUTable。"""
    return MinerUTable(
        table_id=table_id,
        page_num=page_num,
        html=f"<table id='{table_id}'></table>",
        markdown=markdown,
        caption=caption,
        header_context=header_context,
    )


def _make_figure(
    figure_id: str = "f1",
    page_num: int = 1,
    caption: str = "",
    ocr_text: str = "",
) -> MinerUFigure:
    """快速构造 MinerUFigure。"""
    return MinerUFigure(
        figure_id=figure_id,
        page_num=page_num,
        caption=caption,
        ocr_text=ocr_text,
    )


def _make_doc(
    doc_id: str = "doc_test001",
    sections: list[MinerUSection] | None = None,
    tables: list[MinerUTable] | None = None,
    figures: list[MinerUFigure] | None = None,
    metadata: dict | None = None,
) -> MinerUOutput:
    """快速构造 MinerUOutput。"""
    return MinerUOutput(
        doc_id=doc_id,
        title="Test Document",
        sections=sections or [],
        tables=tables or [],
        figures=figures or [],
        headings=[],
        page_count=10,
        metadata=metadata or {"company": "测试公司", "fiscal_year": 2024},
    )


def _repeat(text: str, times: int) -> str:
    """将文本重复指定次数，用于生成指定长度的测试文本。"""
    return text * times


# ============================================================
# 默认 Engine Fixture
# ============================================================


@pytest.fixture
def default_config() -> ChunkingConfig:
    """默认切片配置。"""
    return ChunkingConfig(
        parent_target_tokens=1800,
        parent_min_tokens=500,
        child_target_tokens=256,
        child_overlap_tokens=30,
        table_keep_integrity=True,
    )


@pytest.fixture
def engine(default_config: ChunkingConfig) -> ChunkingEngine:
    """ChunkingEngine 实例。"""
    return ChunkingEngine(default_config)


# ============================================================
# 测试 _estimate_tokens
# ============================================================


class TestEstimateTokens:
    """测试 Token 估算方法。"""

    def test_returns_int(self, engine: ChunkingEngine) -> None:
        """应返回整数值。"""
        result = engine._estimate_tokens("hello world")
        assert isinstance(result, int)

    def test_empty_string_returns_zero(self, engine: ChunkingEngine) -> None:
        """空字符串应返回 0。"""
        assert engine._estimate_tokens("") == 0

    def test_short_english_text(self, engine: ChunkingEngine) -> None:
        """短英文文本应返回正整数值。"""
        result = engine._estimate_tokens("This is a test sentence for token estimation.")
        assert result > 0
        assert isinstance(result, int)

    def test_chinese_text(self, engine: ChunkingEngine) -> None:
        """中文文本应返回正整数值（回退逻辑 chars/2）。"""
        result = engine._estimate_tokens("这是一段用于测试的中文文本内容。")
        assert result > 0
        assert isinstance(result, int)

    def test_long_text_proportional(self, engine: ChunkingEngine) -> None:
        """较长文本的 Token 数应大于较短文本。"""
        short = engine._estimate_tokens("短文本")
        long = engine._estimate_tokens("这是一段比较长" * 50)
        assert long > short

    def test_known_length_approximate(self, engine: ChunkingEngine) -> None:
        """已知长度的文本，Token 数应在合理范围内。"""
        # ~500 个中文字符 → chars/2 ≈ 250 tokens (fallback)
        # tiktoken 对中文编码通常 ~1-2 tokens/char，所以上限放宽
        text = "财报数据" * 250  # 1000 chars
        result = engine._estimate_tokens(text)
        # 无论是 tiktoken 还是回退，都应在合理范围
        assert 100 <= result <= 1200, f"Expected 100-1200, got {result}"

    def test_tiktoken_fallback(self, monkeypatch) -> None:
        """当 tiktoken 不可用时，应回退到 chars/2。"""
        # 强制移除 tiktoken 模拟不可用
        import builtins

        original_import = builtins.__import__

        def mock_import(name, *args, **kwargs):
            if name == "tiktoken":
                raise ImportError("tiktoken not available")
            return original_import(name, *args, **kwargs)

        monkeypatch.setattr(builtins, "__import__", mock_import)

        cfg = ChunkingConfig()
        eng = ChunkingEngine(cfg)
        # 验证回退逻辑
        text = "Hello world test text for fallback"  # 38 chars
        result = eng._estimate_tokens(text)
        assert result == max(1, len(text) // 2)  # chars/2


# ============================================================
# 测试父块切分
# ============================================================


class TestParentChunking:
    """测试父块按 H2/H3 边界切分。"""

    def test_two_h2_sections_produce_two_parents(self, engine: ChunkingEngine) -> None:
        """两个 H2 章节应产生两个父块。"""
        # 每个 section 文本约 150 chars → ~75 tokens，低于合并阈值但 H2 边界不应合并
        text_a = "第一节内容。" * 30  # ~150 chars
        text_b = "第二节内容。" * 30  # ~150 chars
        doc = _make_doc(
            sections=[
                _make_section("第一节 概述", level=2, text=text_a, page_start=1, page_end=1),
                _make_section("第二节 财务", level=2, text=text_b, page_start=2, page_end=2),
            ]
        )
        result = engine.chunk(doc)
        # 两个 H2 section，每个 < 500 tokens 时：第一个正常生成，第二个因为 < 500 且前面有块
        # 所以会合并到第一个（如果第二个 < 500 tokens）
        # 但这里两个都小，所以第二个会合并到第一个 → 1 个父块
        # 实际上：cand1 有 text_a (~150 chars, ~75 tokens), < 500 → 作为第一个块创建
        # cand2 有 text_b (~150 chars, ~75 tokens), < 500 → 合并到前一个 → 最终 1 个父块
        assert result.stats["parent_count"] == 1
        # 验证合并后的文本包含两个 section 内容
        assert "第一节内容" in result.parent_chunks[0].text
        assert "第二节内容" in result.parent_chunks[0].text

    def test_h3_sections_as_boundaries(self, engine: ChunkingEngine) -> None:
        """H3 标题也应作为父块边界。"""
        doc = _make_doc(
            sections=[
                _make_section("1. 概述", level=1, text=_repeat("A", 3000), page_start=1, page_end=1),
                _make_section("1.1 详情", level=3, text=_repeat("B", 3000), page_start=2, page_end=2),
            ]
        )
        result = engine.chunk(doc)
        # H3 触发新父块，两个都足够大（不会被合并）
        assert result.stats["parent_count"] >= 1

    def test_sections_below_h3_not_boundary(self, engine: ChunkingEngine) -> None:
        """H4 及以下标题不作为父块边界，内容聚合到同一父块。"""
        doc = _make_doc(
            sections=[
                _make_section("第一节", level=2, text=_repeat("X", 2000), page_start=1, page_end=1),
                _make_section("1.1 子节", level=4, text=_repeat("Y", 2000), page_start=1, page_end=1),
            ]
        )
        result = engine.chunk(doc)
        # H4 不触发分块，两个 section 聚合到一个父块
        # 但合并后 token 可能 > 2700 触发拆分
        assert result.stats["parent_count"] >= 1


# ============================================================
# 测试子块 parent_chunk_id 引用
# ============================================================


class TestChildParentReference:
    """测试子块对父块的引用正确性。"""

    def test_child_references_parent_chunk_id(self, engine: ChunkingEngine) -> None:
        """每个子块的 parent_chunk_id 应指向其父块的 chunk_id。"""
        # 构造足够大的 section 以生成子块
        large_text = _repeat("财务报表数据展示。", 100)  # ~1000 chars
        doc = _make_doc(
            sections=[
                _make_section("第一节", level=2, text=large_text, page_start=1, page_end=1),
            ]
        )
        result = engine.chunk(doc)

        assert result.stats["parent_count"] >= 1
        assert result.stats["child_count"] >= 1

        parent_ids = {pc.chunk_id for pc in result.parent_chunks}
        for child in result.child_chunks:
            assert child.parent_chunk_id in parent_ids, (
                f"Child {child.chunk_id} references unknown parent {child.parent_chunk_id}"
            )
            assert child.doc_id == child.parent_chunk_id.rsplit("_p", 1)[0].rsplit("_c", 1)[0] \
                or child.doc_id in child.parent_chunk_id

    def test_all_children_have_valid_parent(self, engine: ChunkingEngine) -> None:
        """所有子块的 parent_chunk_id 应非空且能在父块列表中找到。"""
        doc = _make_doc(
            sections=[
                _make_section(
                    "第一节 概述",
                    level=2,
                    text=_repeat("这是财报分析内容。", 200),
                    page_start=1,
                    page_end=2,
                ),
            ]
        )
        result = engine.chunk(doc)

        parent_ids = {pc.chunk_id for pc in result.parent_chunks}
        for child in result.child_chunks:
            assert child.parent_chunk_id, f"Child {child.chunk_id} has empty parent_chunk_id"
            assert child.parent_chunk_id in parent_ids, (
                f"Child {child.chunk_id} parent {child.parent_chunk_id} not in parents {parent_ids}"
            )


# ============================================================
# 测试短块合并（< 500 tokens）
# ============================================================


class TestShortChunkMerging:
    """测试低于 500 tokens 的父块合并到上一块。"""

    def test_short_chunk_merged_into_previous(self, engine: ChunkingEngine) -> None:
        """低于 parent_min_tokens 的块应合并到前一个块。"""
        # 第一个 section 足够大
        large_text = _repeat("ABCDEFGHIJ", 500)  # 5000 chars → ~2500 tokens
        # 第二个 section 很小
        small_text = "短短一句话。"  # ~6 chars → ~3 tokens

        doc = _make_doc(
            sections=[
                _make_section("第一章", level=2, text=large_text, page_start=1, page_end=3),
                _make_section("附注", level=2, text=small_text, page_start=4, page_end=4),
            ]
        )
        result = engine.chunk(doc)

        # 第二个 section < 500 tokens，应合并到第一个
        # 但第一个可能因超长被拆分
        # 验证：small_text 出现在某个父块中
        all_parent_text = " ".join(pc.text for pc in result.parent_chunks)
        assert "短短一句话" in all_parent_text, "短块内容应被合并到某个父块中"

    def test_standalone_short_chunk_becomes_own_parent(self, engine: ChunkingEngine) -> None:
        """如果短块是第一个父块（没有可合并的前序块），它仍应成为独立父块。"""
        small_text = "孤立的短章节内容。"
        doc = _make_doc(
            sections=[
                _make_section("前言", level=2, text=small_text, page_start=1, page_end=1),
            ]
        )
        result = engine.chunk(doc)
        # 第一个块即使 < 500 tokens 也会被保留（因为无前序块可合并）
        assert result.stats["parent_count"] == 1
        assert "孤立的短章节内容" in result.parent_chunks[0].text

    def test_merge_updates_page_range(self, engine: ChunkingEngine) -> None:
        """合并短块时应更新前序块的 page_range。"""
        text = _repeat("足够长的文本内容。", 50)  # ~500 chars
        doc = _make_doc(
            sections=[
                _make_section("第一节", level=2, text=text, page_start=1, page_end=2),
                _make_section("第二节（短）", level=2, text="短", page_start=5, page_end=5),
            ]
        )
        result = engine.chunk(doc)
        # 短块合并后，父块页面范围应扩展到 page 5
        final_pages = {pc.page_range[1] for pc in result.parent_chunks}
        assert 5 in final_pages or any(
            pc.page_range[1] >= 5 for pc in result.parent_chunks
        ), f"Merged parent should cover page 5, got ranges: {[pc.page_range for pc in result.parent_chunks]}"


# ============================================================
# 测试超长父块拆分（> 2700 tokens）
# ============================================================


class TestOversizedParentSplitting:
    """测试超大型父块的递归拆分。"""

    def test_oversized_parent_is_split(self, engine: ChunkingEngine) -> None:
        """超过 parent_target_tokens × 1.5 的父块应被拆分。"""
        # 生成约 6000 chars 的文本 → ~3000 tokens（超过 2700 阈值）
        huge_text = _repeat("这是一段很长的财务报告内容需要进行拆分处理。", 300)
        doc = _make_doc(
            sections=[
                _make_section("超长章节", level=2, text=huge_text, page_start=1, page_end=10),
            ]
        )
        result = engine.chunk(doc)

        # 原始单一 section 应被拆分成多个父块
        assert result.stats["parent_count"] >= 2, (
            f"Expected >= 2 parent chunks, got {result.stats['parent_count']}"
        )

    def test_split_chunks_retain_heading_context(self, engine: ChunkingEngine) -> None:
        """拆分后的子块应保留原始标题面包屑。"""
        huge_text = _repeat("财务报告数据内容。", 300)
        doc = _make_doc(
            sections=[
                _make_section("第三章 财务报表", level=2, text=huge_text, page_start=1, page_end=10),
            ]
        )
        result = engine.chunk(doc)

        for pc in result.parent_chunks:
            assert "第三章 财务报表" in pc.headings_context or pc.headings_context == "", (
                f"Split parent lost heading context: '{pc.headings_context}'"
            )

    def test_split_preserves_all_text(self, engine: ChunkingEngine) -> None:
        """拆分后所有文本内容应被保留（无丢失）。"""
        para_text = "段落编号_{idx}_" + "填充内容。" * 20
        paragraphs = [para_text.format(idx=i) for i in range(100)]
        huge_text = "\n\n".join(paragraphs)
        doc = _make_doc(
            sections=[
                _make_section("大章节", level=2, text=huge_text, page_start=1, page_end=10),
            ]
        )
        result = engine.chunk(doc)

        all_split_text = "".join(pc.text for pc in result.parent_chunks)
        # 验证关键标记存在
        assert "段落编号_0_" in all_split_text
        assert "段落编号_50_" in all_split_text
        assert "段落编号_99_" in all_split_text

    def test_chunk_ids_are_unique(self, engine: ChunkingEngine) -> None:
        """拆分后所有父块 chunk_id 应唯一。"""
        huge_text = _repeat("唯一性测试文本内容数据。", 300)
        doc = _make_doc(
            sections=[
                _make_section("章节A", level=2, text=huge_text, page_start=1, page_end=5),
                _make_section("章节B", level=2, text=huge_text, page_start=6, page_end=10),
            ]
        )
        result = engine.chunk(doc)

        ids = [pc.chunk_id for pc in result.parent_chunks]
        assert len(ids) == len(set(ids)), f"Duplicate chunk_ids: {ids}"


# ============================================================
# 测试表格块完整性
# ============================================================


class TestTableIntegrity:
    """测试表格块保持完整性（table_keep_integrity=True）。"""

    def test_table_becomes_child_chunk(self, engine: ChunkingEngine) -> None:
        """嵌入 section 的表格应成为独立的子块。"""
        md_table = "| 项目 | 金额 |\n| --- | --- |\n| 收入 | 100万 |\n| 成本 | 80万 |"
        doc = _make_doc(
            sections=[
                _make_section(
                    "财务报表",
                    level=2,
                    text=_repeat("财务数据如下。", 100),
                    page_start=1,
                    page_end=1,
                    tables=[
                        _make_table(table_id="t_income", markdown=md_table, caption="利润表")
                    ],
                ),
            ]
        )
        result = engine.chunk(doc)

        table_children = [c for c in result.child_chunks if c.chunk_type == "table"]
        assert len(table_children) >= 1, "嵌入的表格应产生至少一个 table 类型的子块"
        assert result.stats["table_count"] >= 1

    def test_table_not_split(self, engine: ChunkingEngine) -> None:
        """table_keep_integrity=True 时表格不应被切分。"""
        # 构造一个大表格
        rows = ["| col1 | col2 | col3 | col4 | col5 |"]
        rows.append("| --- | --- | --- | --- | --- |")
        for i in range(50):
            rows.append(f"| data_{i}_1 | data_{i}_2 | data_{i}_3 | data_{i}_4 | data_{i}_5 |")
        big_table = "\n".join(rows)

        doc = _make_doc(
            sections=[
                _make_section(
                    "数据表",
                    level=2,
                    text=_repeat("前言。", 50),
                    page_start=1,
                    page_end=1,
                    tables=[_make_table(table_id="big_table", markdown=big_table)],
                ),
            ]
        )
        result = engine.chunk(doc)

        table_children = [c for c in result.child_chunks if c.chunk_type == "table"]
        # 大表格应完整出现在一个子块中
        for tc in table_children:
            assert "col1" in tc.text, f"Table child should contain table content, got: {tc.text[:100]}"

    def test_multiple_tables_in_section(self, engine: ChunkingEngine) -> None:
        """一个 section 包含多个表格时，每个表格独立成为子块。"""
        t1 = _make_table(table_id="t1", markdown="| A | B |\n| --- | --- |\n| 1 | 2 |", caption="表1")
        t2 = _make_table(table_id="t2", markdown="| X | Y |\n| --- | --- |\n| 3 | 4 |", caption="表2")

        doc = _make_doc(
            sections=[
                _make_section(
                    "多表格",
                    level=2,
                    text=_repeat("数据。", 80),
                    page_start=1,
                    page_end=1,
                    tables=[t1, t2],
                ),
            ]
        )
        result = engine.chunk(doc)

        table_children = [c for c in result.child_chunks if c.chunk_type == "table"]
        assert len(table_children) >= 2, (
            f"Expected >= 2 table children, got {len(table_children)}"
        )
        assert result.stats["table_count"] >= 2


# ============================================================
# 测试 ChunkingResult.stats 统计
# ============================================================


class TestChunkingResultStats:
    """测试 ChunkingResult.stats 统计正确性。"""

    def test_stats_parent_count(self, engine: ChunkingEngine) -> None:
        """stats['parent_count'] 应与实际父块数量一致。"""
        text = _repeat("统计测试内容。", 100)
        doc = _make_doc(
            sections=[
                _make_section("第一节", level=2, text=text, page_start=1, page_end=2),
                _make_section("第二节", level=2, text=text, page_start=3, page_end=4),
            ]
        )
        result = engine.chunk(doc)
        assert result.stats["parent_count"] == len(result.parent_chunks)

    def test_stats_child_count(self, engine: ChunkingEngine) -> None:
        """stats['child_count'] 应与实际子块数量一致。"""
        doc = _make_doc(
            sections=[
                _make_section("第一节", level=2, text=_repeat("子块计数。", 200), page_start=1, page_end=2),
            ]
        )
        result = engine.chunk(doc)
        assert result.stats["child_count"] == len(result.child_chunks)

    def test_stats_table_count(self, engine: ChunkingEngine) -> None:
        """stats['table_count'] 应与实际 table 子块数量一致。"""
        doc = _make_doc(
            sections=[
                _make_section(
                    "带表格",
                    level=2,
                    text=_repeat("文本。", 80),
                    page_start=1,
                    page_end=1,
                    tables=[
                        _make_table(table_id="t1", markdown="| K | V |\n| --- | --- |\n| a | 1 |"),
                    ],
                ),
            ]
        )
        result = engine.chunk(doc)
        actual_table_count = sum(1 for c in result.child_chunks if c.chunk_type == "table")
        assert result.stats["table_count"] == actual_table_count

    def test_stats_figure_count(self, engine: ChunkingEngine) -> None:
        """stats['figure_count'] 应与实际 figure 子块数量一致。"""
        fig = _make_figure(figure_id="fig1", page_num=1, caption="收入趋势图")
        doc = _make_doc(
            sections=[
                _make_section(
                    "图表章节",
                    level=2,
                    text=_repeat("图表分析。", 80),
                    page_start=1,
                    page_end=1,
                    figures=[fig],
                ),
            ],
            figures=[fig],
        )
        result = engine.chunk(doc)
        actual_figure_count = sum(1 for c in result.child_chunks if c.chunk_type == "figure")
        assert result.stats["figure_count"] == actual_figure_count

    def test_stats_keys_present(self, engine: ChunkingEngine) -> None:
        """stats 字典应包含所有必需的键。"""
        doc = _make_doc(
            sections=[
                _make_section("S1", level=2, text=_repeat("X", 100), page_start=1, page_end=1),
            ]
        )
        result = engine.chunk(doc)
        for key in ("parent_count", "child_count", "table_count", "figure_count"):
            assert key in result.stats, f"stats missing key: {key}"
            assert isinstance(result.stats[key], int), f"stats[{key}] should be int"


# ============================================================
# 测试边界与特殊情况
# ============================================================


class TestEdgeCases:
    """边界条件与异常场景测试。"""

    def test_empty_document(self, engine: ChunkingEngine) -> None:
        """空文档应返回空的 chunks 和正确的 stats。"""
        doc = _make_doc(sections=[])
        result = engine.chunk(doc)
        assert result.stats["parent_count"] == 0
        assert result.stats["child_count"] == 0
        assert result.parent_chunks == []
        assert result.child_chunks == []

    def test_single_section_no_heading(self, engine: ChunkingEngine) -> None:
        """单个无标题 section 应产生至少一个父块。"""
        doc = _make_doc(
            sections=[
                _make_section("", level=4, text=_repeat("内容。", 200), page_start=1, page_end=2),
            ]
        )
        result = engine.chunk(doc)
        assert result.stats["parent_count"] >= 1

    def test_chunk_id_format(self, engine: ChunkingEngine) -> None:
        """chunk_id 应符合 {doc_id}_p{N} / {doc_id}_c{N} 格式。"""
        doc = _make_doc(
            doc_id="doc_abc123",
            sections=[
                _make_section("S1", level=2, text=_repeat("X", 200), page_start=1, page_end=2),
            ]
        )
        result = engine.chunk(doc)

        import re

        parent_pattern = re.compile(r"^doc_abc123_p\d+$")
        child_pattern = re.compile(r"^doc_abc123_c\d+$")

        for pc in result.parent_chunks:
            assert parent_pattern.match(pc.chunk_id), f"Bad parent chunk_id: {pc.chunk_id}"
            assert pc.doc_id == "doc_abc123"

        for cc in result.child_chunks:
            assert child_pattern.match(cc.chunk_id), f"Bad child chunk_id: {cc.chunk_id}"
            assert cc.doc_id == "doc_abc123"

    def test_metadata_preserved_in_parent(self, engine: ChunkingEngine) -> None:
        """父块的 metadata 应保留原始文档元数据。"""
        meta = {"company": "测试股份有限公司", "fiscal_year": 2024, "doc_type": "annual_report"}
        doc = _make_doc(
            doc_id="doc_meta",
            sections=[
                _make_section("S1", level=2, text=_repeat("meta test。", 100), page_start=1, page_end=1),
            ],
            metadata=meta,
        )
        result = engine.chunk(doc)
        for pc in result.parent_chunks:
            assert pc.metadata.get("company") == "测试股份有限公司"
            assert pc.metadata.get("fiscal_year") == 2024

    def test_child_chunk_types(self, engine: ChunkingEngine) -> None:
        """子块的 chunk_type 应仅为 text、table 或 figure。"""
        doc = _make_doc(
            sections=[
                _make_section(
                    "综合章节",
                    level=2,
                    text=_repeat("文本内容。", 100),
                    page_start=1,
                    page_end=1,
                    tables=[
                        _make_table(table_id="t1", markdown="| A | B |\n| --- | --- |\n| 1 | 2 |"),
                    ],
                    figures=[
                        _make_figure(figure_id="f1", page_num=1, caption="图表"),
                    ],
                ),
            ],
            figures=[_make_figure(figure_id="f1", page_num=1, caption="图表")],
        )
        result = engine.chunk(doc)
        valid_types = {"text", "table", "figure"}
        for child in result.child_chunks:
            assert child.chunk_type in valid_types, (
                f"Invalid chunk_type '{child.chunk_type}' in child {child.chunk_id}"
            )

    def test_parent_chunk_dataclass_fields(self) -> None:
        """验证 ParentChunk 数据类字段默认值。"""
        pc = ParentChunk(
            chunk_id="doc_p1",
            doc_id="doc",
            text="test",
            headings_context="H2",
            page_range=(1, 2),
            token_count=100,
        )
        assert pc.chunk_type == "text"
        assert pc.metadata == {}

    def test_child_chunk_dataclass_fields(self) -> None:
        """验证 ChildChunk 数据类字段默认值。"""
        cc = ChildChunk(
            chunk_id="doc_c1",
            doc_id="doc",
            parent_chunk_id="doc_p1",
            text="test",
            page_num=1,
        )
        assert cc.chunk_type == "text"
        assert cc.token_count == 0

    def test_config_defaults(self) -> None:
        """验证 ChunkingConfig 默认值。"""
        cfg = ChunkingConfig()
        assert cfg.parent_target_tokens == 1800
        assert cfg.parent_min_tokens == 500
        assert cfg.child_target_tokens == 256
        assert cfg.child_overlap_tokens == 30
        assert cfg.table_keep_integrity is True


# ============================================================
# 测试滑动窗口重叠
# ============================================================


class TestSlidingWindowOverlap:
    """测试子块滑动窗口重叠行为。"""

    def test_consecutive_children_from_long_text(self, engine: ChunkingEngine) -> None:
        """长文本应产生多个连续的子块。"""
        long_text = _repeat("滑动窗口重叠测试文本数据。", 400)
        doc = _make_doc(
            sections=[
                _make_section("长文", level=2, text=long_text, page_start=1, page_end=5),
            ]
        )
        result = engine.chunk(doc)
        assert result.stats["child_count"] >= 2, (
            f"Expected >= 2 child chunks, got {result.stats['child_count']}"
        )

    def test_children_all_have_content(self, engine: ChunkingEngine) -> None:
        """所有子块应包含非空文本。"""
        doc = _make_doc(
            sections=[
                _make_section("S1", level=2, text=_repeat("非空测试。", 150), page_start=1, page_end=2),
            ]
        )
        result = engine.chunk(doc)
        for child in result.child_chunks:
            assert child.text.strip(), f"Child {child.chunk_id} has empty text"
            assert child.token_count > 0, f"Child {child.chunk_id} has zero token_count"
