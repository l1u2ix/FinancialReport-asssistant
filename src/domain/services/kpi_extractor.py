"""
财务 KPI 结构化抽取器（轻量规则版）。

从解析后的财报文本中抽取 (指标, 期间, 数值) 结构化三元组。

财报"主要财务数据"表典型结构（PyMuPDF 提取后）：
    营业收入（元）
    19,496,398,083.95      ← 本期
    6,674,176,487.23       ← 上年同期
    192.12%                ← 变化率（跳过）

抽取逻辑：
1. 逐行扫描，识别指标关键词行（营业收入、净利润、总资产等）
2. 指标行后收集数值行（前 2 个大数值 = 本期/上年同期）
3. 从文档报告期推断具体年份：本期=fiscal_year，上年同期=fiscal_year-1
4. 输出 (metric_key, metric_name, fiscal_year, quarter, value, doc_id, page)

此结构化数据解决"隐藏数据"问题：
- 财报用"上年同期"而非绝对年份，打散文本检索不到 → 此处入库时已还原为具体年份
- 数值精确，LLM 查询时直接拿结构化数据计算，无需从文本猜测
"""

from __future__ import annotations

import logging
import re

logger = logging.getLogger(__name__)

# ── 指标词典（长名优先，行内包含匹配） ──────────────────
# (关键词, metric_key)
METRICS: list[tuple[str, str]] = [
    ("归属于上市公司股东的扣除非经常性损益的净利润", "deducted_net_profit"),
    ("归属于上市公司股东的所有者权益", "equity_attributable"),
    ("归属于上市公司股东的净利润", "net_profit"),
    ("经营活动产生的现金流量净额", "operating_cashflow"),
    ("投资活动产生的现金流量净额", "investing_cashflow"),
    ("筹资活动产生的现金流量净额", "financing_cashflow"),
    ("加权平均净资产收益率", "roe"),
    ("所有者权益合计", "total_equity"),
    ("扣除非经常性损益的净利润", "deducted_net_profit"),
    ("基本每股收益", "eps"),
    ("稀释每股收益", "diluted_eps"),
    ("营业外收入", "non_operating_income"),
    ("营业外支出", "non_operating_expense"),
    ("营业收入", "revenue"),
    ("营业成本", "operating_cost"),
    ("营业利润", "operating_profit"),
    ("销售费用", "selling_expense"),
    ("管理费用", "admin_expense"),
    ("研发费用", "rnd_expense"),
    ("财务费用", "finance_expense"),
    ("总资产", "total_assets"),
    ("总负债", "total_liabilities"),
    ("应收账款", "accounts_receivable"),
    ("净利润", "net_profit"),
    ("存货", "inventory"),
]

# 计算意图关键词（用于 RAG 数值问题检测）
CALC_INTENT = [
    "多少", "增长", "增长率", "增速", "比重", "占比", "比例", "平均", "平均数",
    "倍数", "倍", "同比", "环比", "相比", "对比", "比较", "合计", "变化", "增减",
    "计算", "除以", "百分比",
]

_QUARTER_MAP = {"一": 1, "二": 2, "三": 3, "四": 4}


def extract_report_period(text: str) -> tuple[int | None, int | None]:
    """从文档文本提取报告期 (fiscal_year, quarter)。

    匹配 "2026 年第一季度报告" / "2025 年半年度报告全文" 等标题。
    quarter: 1-4 或 None（半年度/年度）。
    """
    m = re.search(
        r"(\d{4})\s*年\s*[^。\n]{0,8}?(?:第)?([一二三四半]|全)?(?:季度|半年度|年度)?报告",
        text,
    )
    if not m:
        return None, None
    year = int(m.group(1))
    q_text = m.group(2)
    quarter = _QUARTER_MAP.get(q_text)  # "半"/"全" → None
    return year, quarter


def _parse_number(line: str) -> float | None:
    """解析纯数值行（含千分位逗号、负数）。百分比/非纯数字返回 None。"""
    s = line.strip()
    if "%" in s:
        return None
    if not re.fullmatch(r"-?[\d,]+\.?\d*", s):
        return None
    try:
        return float(s.replace(",", ""))
    except ValueError:
        return None


def _match_metric(line: str) -> tuple[str, str] | None:
    """行内匹配指标关键词，返回 (metric_key, metric_name)。长名优先。"""
    for name, key in METRICS:
        if name in line:
            return key, name
    return None


def _extract_page(text: str, year: int, page: int) -> list[dict]:
    """抽取单页文本中的 KPI（本期/上年同期两列）。

    处理跨行指标名（PyMuPDF 提取时长指标名被拆行，如"归属于上市公司股东的净利
    润（元）"）：累积非数值行，遇到"（元"结尾行时拼接出完整指标名再匹配。
    """
    lines = text.split("\n")
    current_key: str | None = None
    current_name: str = ""
    current_values: list[float] = []
    prev_text = ""
    results: list[dict] = []

    def flush():
        nonlocal current_key, current_name, current_values
        if current_key and len(current_values) >= 1:
            vals = current_values[:2]  # 最多本期 + 上年同期
            results.append({
                "metric_key": current_key,
                "metric_name": current_name,
                "fiscal_year": year,
                "quarter": None,   # 由调用方填充
                "period": "current",
                "value": vals[0],
                "page": page,
            })
            if len(vals) >= 2:
                results.append({
                    "metric_key": current_key,
                    "metric_name": current_name,
                    "fiscal_year": year - 1,  # 上年同期
                    "quarter": None,
                    "period": "prior",
                    "value": vals[1],
                    "page": page,
                })
        current_key = None
        current_name = ""
        current_values = []

    for raw_line in lines:
        s = raw_line.strip()
        if not s:
            continue

        # ── 数值行 / 百分比行 ──
        if _parse_number(s) is not None or "%" in s:
            if current_key:
                v = _parse_number(s)
                if v is not None and abs(v) >= 0.5:  # 保留小值（如每股收益 5.18）
                    current_values.append(v)
            prev_text = ""
            continue

        # ── 指标行：以"（元"结尾 → 拼接跨行碎片得到完整指标名 ──
        if "（元" in s or "（元/股" in s:
            full = prev_text + s
            name = full.split("（")[0].strip()
            matched = _match_metric(name)
            if matched:
                flush()
                current_key, current_name = matched
            prev_text = ""
            continue

        # ── 指标行：无"（元"后缀（如"加权平均净资产收益率"），仅当无跨行碎片时匹配 ──
        if not prev_text:
            matched = _match_metric(s)
            if matched:
                flush()
                current_key, current_name = matched
                prev_text = ""
                continue

        # ── 其他文字 → 累积为跨行指标碎片 ──
        prev_text += s

    flush()
    return results


def extract_kpis(sections: list[dict], doc_id: str) -> list[dict]:
    """从解析章节中抽取全部 KPI 三元组。"""
    all_text = "\n".join(s.get("text", "") for s in sections)
    year, quarter = extract_report_period(all_text)
    if year is None:
        logger.warning("无法提取报告期，跳过 KPI 抽取: doc_id=%s", doc_id)
        return []

    out: list[dict] = []
    for sec in sections:
        page = sec.get("page_start", 0)
        for kpi in _extract_page(sec.get("text", ""), year, page):
            kpi["quarter"] = quarter
            kpi["doc_id"] = doc_id
            out.append(kpi)

    # 去重：同指标同年同页可能重复抽取
    seen = set()
    dedup = []
    for k in out:
        key = (k["metric_key"], k["fiscal_year"], k["page"], round(k["value"], 2))
        if key not in seen:
            seen.add(key)
            dedup.append(k)
    return dedup


def detect_numeric_question(question: str) -> list[str]:
    """检测问题是否数值/计算类，返回命中的所有指标 metric_key 列表（可为空）。

    支持多指标（如"营业成本占营业收入比重"命中 operating_cost + revenue）。
    """
    has_intent = any(w in question for w in CALC_INTENT)
    if not has_intent:
        return []
    matched: list[str] = []
    for name, key in METRICS:
        if name in question and key not in matched:
            matched.append(key)
    return matched
