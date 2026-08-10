"""MinerU 解析输出 Schema。

§4.5 — MinerU 完整解析结果的数据模型。
"""

from __future__ import annotations

from pydantic import BaseModel, Field, field_validator


# ============================================================
# MinerU 输出结构
# ============================================================

class MinerUSection(BaseModel):
    """MinerU 输出的章节结构。"""

    title: str
    level: int = Field(ge=1, le=6, description="标题层级 H1-H6")
    text: str
    page_start: int
    page_end: int
    tables: list[MinerUTable] = []
    figures: list[MinerUFigure] = []

    @field_validator("level")
    @classmethod
    def validate_level(cls, v: int) -> int:
        if not (1 <= v <= 6):
            raise ValueError(f"章节层级必须在 1-6 之间，收到: {v}")
        return v


class MinerUTable(BaseModel):
    """复杂表格结构。"""

    table_id: str
    page_num: int
    # 表格以 HTML/Markdown 矩阵保留结构
    html: str  # <table>...</table>
    markdown: str  # | 列1 | 列2 |
    caption: str = ""
    # 表头上下文（HLD §2.3.2：表格附带完整表头上下文）
    header_context: str = ""


class MinerUFigure(BaseModel):
    """图表引用（解析时不提取像素，只定位位置和文字描述）。"""

    figure_id: str
    page_num: int
    caption: str = ""
    # MinerU 提取的图表内文字（如有 OCR）
    ocr_text: str = ""
    bbox: tuple[float, float, float, float] = (0, 0, 0, 0)


class MinerUOutput(BaseModel):
    """MinerU 完整解析结果（HLD §3.1.1 parsed_document 接口）。"""

    doc_id: str
    title: str = ""
    sections: list[MinerUSection] = []
    tables: list[MinerUTable] = []
    figures: list[MinerUFigure] = []
    headings: list[dict] = []  # [{title, level, page_num}]
    page_count: int = 0
    metadata: dict = {}  # {company, fiscal_year, ...}
