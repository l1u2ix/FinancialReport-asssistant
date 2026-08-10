"""ChunkingEngine --- 父子块切片引擎。

LLD §1.2.2: 按 MinerU 输出章节/标题（H2/H3）边界切分父块，
内部按段落切分子块，支持表格完整性保持与滑动窗口重叠。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from src.schemas.mineru_schema import MinerUOutput, MinerUSection, MinerUTable, MinerUFigure

# ============================================================
# 数据类
# ============================================================


@dataclass
class ParentChunk:
    """父块：按 MinerU 输出的章节/标题（H2/H3）聚合，Token 预算 1500-2000"""

    chunk_id: str  # {doc_id}_p{序号}
    doc_id: str
    text: str
    headings_context: str  # 标题面包屑
    page_range: tuple[int, int]  # (start_page, end_page)
    token_count: int
    chunk_type: str = "text"
    metadata: dict = field(default_factory=dict)


@dataclass
class ChildChunk:
    """子块：按段落切分，Token 预算 ~256"""

    chunk_id: str  # {doc_id}_c{序号}
    doc_id: str
    parent_chunk_id: str
    text: str
    page_num: int
    chunk_type: str = "text"  # text|table|figure
    token_count: int = 0


@dataclass
class ChunkingConfig:
    """切片参数聚合（来源：config.yaml §chunking）"""

    parent_target_tokens: int = 1800
    parent_min_tokens: int = 500  # 低于此值合并到上一块
    child_target_tokens: int = 256
    child_overlap_tokens: int = 30  # 子块滑动窗口重叠量
    table_keep_integrity: bool = True  # True = 表格整体不切分


@dataclass
class ChunkingResult:
    """切片结果聚合"""

    parent_chunks: list[ParentChunk]
    child_chunks: list[ChildChunk]
    stats: dict  # {parent_count, child_count, table_count, figure_count}


# ============================================================
# 引擎
# ============================================================


class ChunkingEngine:
    """父子块切片引擎。

    输入：MinerU 解析完毕的 JSON（含 sections/pages/tables 结构）
    输出：ParentChunk 列表 + ChildChunk 列表
    """

    def __init__(self, config: ChunkingConfig) -> None:
        self._cfg = config
        self._encoder = None
        self._init_encoder()

    # --- 初始化 ---

    def _init_encoder(self) -> None:
        """初始化 tiktoken 编码器，不可用时设为 None 触发回退。"""
        try:
            import tiktoken

            self._encoder = tiktoken.get_encoding("cl100k_base")
        except Exception:
            self._encoder = None

    # --- Token 估算 ---

    def _estimate_tokens(self, text: str) -> int:
        """使用 tiktoken cl100k_base 编码器估算 Token 数。

        如果 tiktoken 不可用，回退到 chars/2（中文字符近似）。
        """
        if not text:
            return 0
        if self._encoder is not None:
            try:
                return len(self._encoder.encode(text))
            except Exception:
                pass
        # 回退：中英文混合场景下 ~2 chars/token 是工程上可接受的近似值
        return max(1, len(text) // 2)

    # ================================================================
    # 主流程
    # ================================================================

    def chunk(self, parsed_doc: "MinerUOutput") -> ChunkingResult:
        """主切片流程：遍历 sections → 切父块 → 超长再切 → 内部切子块 → 返回 ChunkingResult。

        步骤：
        1. 按 H2/H3 边界构建候选父块
        2. 短块合并（< parent_min_tokens）
        3. 超长块拆分（> parent_target_tokens × 1.5）
        4. 重新编号父块
        5. 在每个父块内构建子块
        6. 统计并返回
        """
        doc_id = parsed_doc.doc_id

        # ---- Step 1: 构建候选父块 ----
        candidates = self._build_candidates(parsed_doc)

        # ---- Step 2: 转换为 ParentChunk 并合并短块 ----
        parent_chunks: list[ParentChunk] = []
        for cand in candidates:
            pc = ParentChunk(
                chunk_id="",  # 暂不编号
                doc_id=doc_id,
                text=cand["text"],
                headings_context=cand["heading"],
                page_range=cand["page_range"],
                token_count=self._estimate_tokens(cand["text"]),
                metadata=dict(parsed_doc.metadata),
            )
            parent_chunks = self._merge_short_chunk(parent_chunks, pc)

        # ---- Step 3: 拆分超长块 ----
        final_parents: list[ParentChunk] = []
        for pc in parent_chunks:
            if pc.token_count > self._cfg.parent_target_tokens * 1.5:
                final_parents.extend(self._split_oversized_parent(pc))
            else:
                final_parents.append(pc)

        # ---- Step 4: 重新编号 ----
        for i, pc in enumerate(final_parents):
            pc.chunk_id = f"{doc_id}_p{i + 1}"

        # ---- Step 5: 构建子块 ----
        child_chunks: list[ChildChunk] = []
        table_count = 0
        figure_count = 0

        for parent in final_parents:
            children = self._build_children_for_parent(parent, parsed_doc)
            for child in children:
                child_chunks.append(child)
                if child.chunk_type == "table":
                    table_count += 1
                elif child.chunk_type == "figure":
                    figure_count += 1

        # ---- Step 6: 重新编号子块 ----
        for i, cc in enumerate(child_chunks):
            cc.chunk_id = f"{doc_id}_c{i + 1}"

        return ChunkingResult(
            parent_chunks=final_parents,
            child_chunks=child_chunks,
            stats={
                "parent_count": len(final_parents),
                "child_count": len(child_chunks),
                "table_count": table_count,
                "figure_count": figure_count,
            },
        )

    # ================================================================
    # 候选父块构建
    # ================================================================

    def _build_candidates(self, parsed_doc: "MinerUOutput") -> list[dict]:
        """遍历 sections，以 H2/H3 标题为边界构建候选父块。

        Returns:
            list of dicts with keys: sections, text, heading, page_range
        """
        candidates: list[dict] = []
        current_sections: list["MinerUSection"] = []
        current_text_parts: list[str] = []
        current_headings: list[str] = []
        current_page_start: Optional[int] = None
        current_page_end: Optional[int] = None

        for section in parsed_doc.sections:
            # H2 或 H3 边界 → 开启新候选块
            if section.level in (2, 3) and current_sections:
                candidates.append(
                    {
                        "sections": list(current_sections),
                        "text": "\n\n".join(current_text_parts),
                        "heading": " > ".join(current_headings) if current_headings else "",
                        "page_range": (
                            current_page_start or 1,
                            current_page_end or 1,
                        ),
                    }
                )
                current_sections = []
                current_text_parts = []
                current_headings = []
                current_page_start = None
                current_page_end = None

            # 更新页面范围
            if current_page_start is None:
                current_page_start = section.page_start
            current_page_end = max(current_page_end or 0, section.page_end)

            current_sections.append(section)

            # 收集标题面包屑
            if section.level <= 3 and section.title:
                current_headings.append(section.title)

            # 拼接 section 文本（含内嵌表格、图表）
            section_text = self._build_section_text(section)
            current_text_parts.append(section_text)

        # 最后一个候选块
        if current_sections:
            candidates.append(
                {
                    "sections": list(current_sections),
                    "text": "\n\n".join(current_text_parts),
                    "heading": " > ".join(current_headings) if current_headings else "",
                    "page_range": (
                        current_page_start or 1,
                        current_page_end or 1,
                    ),
                }
            )

        return candidates

    @staticmethod
    def _build_section_text(section: "MinerUSection") -> str:
        """将 section 的正文、表格、图表拼接为统一文本。"""
        parts: list[str] = []
        if section.text:
            parts.append(section.text)
        for table in section.tables:
            parts.append(table.markdown or table.html or "")
        for figure in section.figures:
            label = figure.caption or figure.figure_id
            if label:
                parts.append(f"[Figure: {label}]")
        return "\n\n".join(parts)

    # ================================================================
    # 短块合并
    # ================================================================

    def _merge_short_chunk(
        self, existing: list[ParentChunk], new_chunk: ParentChunk
    ) -> list[ParentChunk]:
        """如果 new_chunk 低于最小 Token 阈值且存在上一块，则合并到上一块。"""
        if (
            new_chunk.token_count < self._cfg.parent_min_tokens
            and existing
        ):
            prev = existing[-1]
            prev.text = prev.text + "\n\n" + new_chunk.text
            prev.token_count = self._estimate_tokens(prev.text)
            prev.page_range = (
                prev.page_range[0],
                max(prev.page_range[1], new_chunk.page_range[1]),
            )
            if new_chunk.headings_context:
                if prev.headings_context:
                    prev.headings_context += " > " + new_chunk.headings_context
                else:
                    prev.headings_context = new_chunk.headings_context
            return existing

        existing.append(new_chunk)
        return existing

    # ================================================================
    # 超长父块拆分
    # ================================================================

    def _split_oversized_parent(self, chunk: ParentChunk) -> list[ParentChunk]:
        """超大型父块（token_count > parent_target_tokens × 1.5）递归拆分。

        拆分策略：
        1. 按段落边界（\\n\\n）拆分子块
        2. 每个子块目标 ~parent_target_tokens
        3. 段落边界不可用时按句子边界（。；\\n）
        4. 最后手段硬截断
        """
        threshold = self._cfg.parent_target_tokens * 1.5
        if chunk.token_count <= threshold:
            return [chunk]

        # 按段落边界拆分
        paragraphs = self._split_text_by_paragraphs(chunk.text)
        if len(paragraphs) <= 1:
            # 无法按段落拆分，尝试按句子
            paragraphs = self._split_text_by_sentences(chunk.text)
        if len(paragraphs) <= 1:
            # 硬截断
            return self._hard_split(chunk)

        return self._distribute_paragraphs_to_chunks(chunk, paragraphs)

    def _split_text_by_paragraphs(self, text: str) -> list[str]:
        """按双换行符拆分段落，过滤空段落。"""
        parts = text.split("\n\n")
        return [p.strip() for p in parts if p.strip()]

    @staticmethod
    def _split_text_by_sentences(text: str) -> list[str]:
        """按句子边界拆分（中英文句号、分号、换行）。"""
        import re

        # 在句子终止符处分割，保留分隔符
        parts = re.split(r"(?<=[。；;.\n])(?=\S)", text)
        return [p.strip() for p in parts if p.strip()]

    def _hard_split(self, chunk: ParentChunk) -> list[ParentChunk]:
        """硬截断：按字符数均分，确保每块不超过阈值。"""
        target = self._cfg.parent_target_tokens
        # 字符近似
        char_target = target * 2
        text = chunk.text
        results: list[ParentChunk] = []
        start = 0

        while start < len(text):
            end = min(start + char_target, len(text))
            # 尝试在空格/换行处微调边界
            if end < len(text):
                # 向后查找最近的合适断点
                for seek in range(end, max(start, end - 100), -1):
                    if text[seek] in ("\n", "。", "；", ".", " "):
                        end = seek + 1
                        break

            sub_text = text[start:end].strip()
            if sub_text:
                results.append(
                    ParentChunk(
                        chunk_id="",
                        doc_id=chunk.doc_id,
                        text=sub_text,
                        headings_context=chunk.headings_context,
                        page_range=chunk.page_range,
                        token_count=self._estimate_tokens(sub_text),
                        metadata=dict(chunk.metadata),
                    )
                )
            start = end

        return results if results else [chunk]

    def _distribute_paragraphs_to_chunks(
        self, original: ParentChunk, paragraphs: list[str]
    ) -> list[ParentChunk]:
        """将段落列表分配到多个父块中，每个目标 ~parent_target_tokens。"""
        target = self._cfg.parent_target_tokens
        results: list[ParentChunk] = []
        current_paras: list[str] = []
        current_tokens = 0

        for para in paragraphs:
            para_tokens = self._estimate_tokens(para)

            if current_tokens + para_tokens > target * 1.3 and current_paras:
                # 当前组已足够大，先封存
                results.append(
                    self._make_split_parent(original, current_paras)
                )
                current_paras = []
                current_tokens = 0

            current_paras.append(para)
            current_tokens += para_tokens

        # 最后一批
        if current_paras:
            results.append(self._make_split_parent(original, current_paras))

        return results if results else [original]

    def _make_split_parent(
        self, original: ParentChunk, paragraphs: list[str]
    ) -> ParentChunk:
        """从段落列表创建一个新的父块。"""
        text = "\n\n".join(paragraphs)
        return ParentChunk(
            chunk_id="",
            doc_id=original.doc_id,
            text=text,
            headings_context=original.headings_context,
            page_range=original.page_range,
            token_count=self._estimate_tokens(text),
            metadata=dict(original.metadata),
        )

    # ================================================================
    # 子块构建（对外接口）
    # ================================================================

    def _build_child_chunks(
        self,
        parent: ParentChunk,
        paragraphs: list[str],
        page_num: int,
    ) -> list[ChildChunk]:
        """在单个父块内生成子块链表，滑动窗口重叠 child_overlap_tokens。

        Args:
            parent: 所属父块
            paragraphs: 段落文本列表
            page_num: 这些段落所在的页码

        Returns:
            子块列表，每个子块引用 parent.chunk_id
        """
        if not paragraphs:
            return []

        target = self._cfg.child_target_tokens
        overlap = self._cfg.child_overlap_tokens
        children: list[ChildChunk] = []

        # 分离表格段落与普通段落
        text_paras, table_paras = self._classify_paragraphs(paragraphs)

        # 表格段落：每个表格独立成一个子块
        for table_text in table_paras:
            children.append(
                ChildChunk(
                    chunk_id="",
                    doc_id=parent.doc_id,
                    parent_chunk_id=parent.chunk_id,
                    text=table_text,
                    page_num=page_num,
                    chunk_type="table",
                    token_count=self._estimate_tokens(table_text),
                )
            )

        # 文本段落：滑动窗口构建子块
        if text_paras:
            children.extend(
                self._build_text_child_chunks(
                    parent, text_paras, page_num, target, overlap
                )
            )

        return children

    def _classify_paragraphs(
        self, paragraphs: list[str]
    ) -> tuple[list[str], list[str]]:
        """分类段落：文本 vs 表格。

        Returns:
            (text_paragraphs, table_paragraphs)
        """
        text_paras: list[str] = []
        table_paras: list[str] = []

        for para in paragraphs:
            if self._is_table_content(para):
                table_paras.append(para)
            else:
                text_paras.append(para)

        return text_paras, table_paras

    @staticmethod
    def _is_table_content(text: str) -> bool:
        """检测段落是否为表格内容（Markdown 表格或 HTML 表格）。"""
        stripped = text.strip()
        # Markdown 表格：包含 |---|---| 或连续多行以 | 开头
        if "|---" in stripped or "| ---" in stripped:
            return True
        if stripped.startswith("|") and stripped.endswith("|"):
            return True
        # HTML 表格
        if stripped.startswith("<table") or stripped.startswith("<TABLE"):
            return True
        return False

    def _build_text_child_chunks(
        self,
        parent: ParentChunk,
        paragraphs: list[str],
        page_num: int,
        target: int,
        overlap: int,
    ) -> list[ChildChunk]:
        """从纯文本段落构建滑动窗口子块。"""
        children: list[ChildChunk] = []
        i = 0
        n = len(paragraphs)

        while i < n:
            current_text = ""
            current_tokens = 0
            j = i

            # 累加段落直到接近目标 token 数
            while j < n:
                para_tokens = self._estimate_tokens(paragraphs[j])
                # 如果当前已有内容且加入下一段会超出 1.5 倍目标，提前终止
                if (
                    current_tokens > 0
                    and current_tokens + para_tokens > target * 1.5
                ):
                    break
                sep = "\n\n" if current_text else ""
                current_text += sep + paragraphs[j]
                current_tokens += para_tokens
                j += 1

                if current_tokens >= target:
                    break

            if current_text.strip():
                children.append(
                    ChildChunk(
                        chunk_id="",
                        doc_id=parent.doc_id,
                        parent_chunk_id=parent.chunk_id,
                        text=current_text,
                        page_num=page_num,
                        chunk_type="text",
                        token_count=current_tokens,
                    )
                )

            # 计算滑动窗口重叠：回退到覆盖 overlap tokens 的位置
            if j < n:
                # 找到足够靠后的起始位置以提供重叠
                overlap_tokens = 0
                new_i = j
                while new_i > i and overlap_tokens < overlap:
                    new_i -= 1
                    overlap_tokens += self._estimate_tokens(paragraphs[new_i])
                i = max(i + 1, new_i)
            else:
                i = j

        return children

    # ================================================================
    # 为父块构建所有子块（内部编排）
    # ================================================================

    def _build_children_for_parent(
        self, parent: ParentChunk, parsed_doc: "MinerUOutput"
    ) -> list[ChildChunk]:
        """为单个父块构建全部子块，按 sections 收集段落并委托 _build_child_chunks。

        同时处理 sections 内的表格（保持完整性）以及全局 figures。
        """
        all_children: list[ChildChunk] = []

        # 尝试匹配 sections（通过文本查找对应的 sections）
        matched_sections = self._find_sections_for_parent(parent, parsed_doc)

        for section in matched_sections:
            # 提取该 section 的段落
            paragraphs = self._extract_section_paragraphs(section)
            if paragraphs:
                children = self._build_child_chunks(
                    parent, paragraphs, section.page_start
                )
                all_children.extend(children)

        # 如果没能匹配到 sections（合并/拆分后），直接用父块文本构建
        if not matched_sections and parent.text.strip():
            raw_paragraphs = self._split_text_by_paragraphs(parent.text)
            if raw_paragraphs:
                children = self._build_child_chunks(
                    parent, raw_paragraphs, parent.page_range[0]
                )
                all_children.extend(children)

        # 处理全局 figures（不在 sections 内的独立图表）
        for figure in parsed_doc.figures:
            # 检查 figure 是否在父块页面范围内
            if parent.page_range[0] <= figure.page_num <= parent.page_range[1]:
                figure_text = figure.caption or figure.ocr_text or f"Figure {figure.figure_id}"
                all_children.append(
                    ChildChunk(
                        chunk_id="",
                        doc_id=parent.doc_id,
                        parent_chunk_id=parent.chunk_id,
                        text=figure_text,
                        page_num=figure.page_num,
                        chunk_type="figure",
                        token_count=self._estimate_tokens(figure_text),
                    )
                )

        return all_children

    @staticmethod
    def _find_sections_for_parent(
        parent: ParentChunk, parsed_doc: "MinerUOutput"
    ) -> list["MinerUSection"]:
        """查找属于某个父块的 sections（通过页面范围匹配）。"""
        matched: list["MinerUSection"] = []
        for section in parsed_doc.sections:
            # section 页面与父块页面范围有交集
            if (
                section.page_start <= parent.page_range[1]
                and section.page_end >= parent.page_range[0]
            ):
                matched.append(section)
        return matched

    @staticmethod
    def _extract_section_paragraphs(section: "MinerUSection") -> list[str]:
        """从 section 中提取段落列表（文本段落 + 表格段落）。"""
        paragraphs: list[str] = []

        # 正文段落：按双换行拆分
        if section.text:
            parts = section.text.split("\n\n")
            for p in parts:
                p = p.strip()
                if p:
                    paragraphs.append(p)

        # 表格：保持完整
        for table in section.tables:
            table_text = table.markdown or table.html or ""
            if table_text.strip():
                # 附加 caption 和 header_context
                if table.caption:
                    table_text = f"{table.caption}\n{table_text}"
                if table.header_context:
                    table_text = f"{table_text}\n{table.header_context}"
                paragraphs.append(table_text)

        return paragraphs
