"""
RAG 完整链路编排器（LLD §5 + §8）

完整链路：
  P2 查询改写 → RetrievalEngine.retrieve() [缓存→P1意图→双路召回→RRF融合→写缓存]
  → PromptContextBuilder.build_p6_context() [XML 检索上下文]
  → PromptManager.render_p6() [Jinja2 模板渲染]
  → DeepSeekClient.chat()/chat_stream() [LLM 生成]
  → 引用构建

所有组件懒加载，通过 ConfigLoader 从 config.yaml 读取配置。
"""

from __future__ import annotations

import dataclasses
import json
import logging
import os
import re
from typing import AsyncIterator, Optional

from src.schemas.api_schemas import Citation
from src.schemas.prompt_schema import PromptContext

logger = logging.getLogger(__name__)


def _load_dotenv(path: str = ".env") -> None:
    """加载项目根 .env 文件（简易实现，KEY=VALUE 每行）。"""
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip())
    except Exception:
        pass


# 启动时加载 .env（.env 里含 DEEPSEEK_API_KEY 等）
_load_dotenv()

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379")
CACHE_DB = 2  # config.yaml storage.redis.db_cache

# ── LLM 配置：优先环境变量，回退 .env 的 DEEPSEEK_*，最终默认 DeepSeek API ──
LLM_BASE_URL = os.getenv("LLM_BASE_URL",
                         os.getenv("DEEPSEEK_API_BASE",
                                   os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")))
LLM_MODEL = os.getenv("LLM_MODEL", os.getenv("DEEPSEEK_MODEL", "deepseek-chat"))
LLM_API_KEY = os.getenv("LLM_API_KEY", os.getenv("DEEPSEEK_API_KEY", ""))

MAX_XML_TOKENS = 8000  # 检索上下文 token 预算（DeepSeek 64K 上下文，足够容纳 top-8 候选）
# [修复] 原 3500 用 tiktoken 估算中文偏大，top-8 候选只能塞进 4 个，
# 导致股东块等靠后候选被截断、LLM 报"未找到"，且无法为对应事实标注正确引用。
FINAL_TOP_K = 8  # 与 _get_retrieval_engine() 的 final_top_k 保持一致（复合问题合并后截断）


def _decompose_query(query: str) -> list[str]:
    """按复合连接词将问题拆分为多个子问题。

    [方案B] 复合问题（如"X是多少以及Y情况如何"）若作为一个整体编码成单个 BGE-M3 向量，
    两个子语义互相稀释，导致营收块、股东块等关键块都召不回来。
    此处用连接词规则拆分（无 LLM 开销、确定性），每个子问题独立检索。

    规则：
    1. 强连接词（以及/并且/同时/另外）→ 必然是两个独立问句，直接拆分
    2. 弱连接词（和/与/及）→ 仅当后接问词（多少/如何/情况/怎么样/是多少/几）才视为独立子问题，
       避免把"营业成本和收入"这类短语误拆
    3. 无复合结构 → 返回原问题
    """
    if not query or len(query) > 200:
        return [query]

    # 强连接词：几乎总是连接两个独立问句
    strong_parts = re.split(r"(?:，|,|；|;|。)?\s*(?:以及|并且|同时|另外)", query)
    parts = [p.strip() for p in strong_parts if p.strip()]
    if len(parts) > 1:
        return parts

    # 弱连接词：和/与/及 + 后接问词才算独立子问题
    weak_parts = re.split(
        r"(?:和|与|及)(?=\s*[^，。]{0,15}?(?:多少|如何|情况|怎么样|是多少|几))",
        query,
    )
    parts = [p.strip() for p in weak_parts if p.strip()]
    return parts if len(parts) > 1 else [query]


class RAGPipeline:
    """RAG 完整链路编排器。"""

    def __init__(self) -> None:
        self._config: Optional[dict] = None
        self._retrieval_engine = None
        self._prompt_builder = None
        self._prompt_manager = None
        self._llm = None
        self._intent_router = None
        self._cache = None
        self._reranker = None

    # ═══════════════════════════════════════════════════════
    # 公共 API
    # ═══════════════════════════════════════════════════════

    async def rewrite_query(self, query: str, history: list[dict], session_id: str = "") -> str:
        """P2 查询改写：仅当问题含模糊指代（代词）且有多轮历史时才调用。

        [修复] 无指代时直接返回原问题——避免弱模型（llama3）改写引入偏差，
        把明确问题改写成历史相关内容（曾导致多轮后答非所问）。
        """
        import re
        has_pronoun = re.search(r"它|其|该公司|这家公司|上述|这些|分别|各报告|今年|上期", query)
        if not history or not has_pronoun:
            return query

        ctx = PromptContext(query=query, conversation_history=self._format_history(history))
        rendered = self._get_prompt_manager().render_p2(ctx, trace_id=session_id)
        try:
            resp = await self._get_llm().chat(rendered.user, temperature=0.0, max_tokens=200)
            data = json.loads(self._extract_json(resp.text))
            rewritten = data.get("rewritten_query") or data.get("query") or query
            return rewritten.strip() if rewritten.strip() else query
        except Exception as e:
            logger.warning("P2 查询改写失败，使用原问题: %s", e)
            return query

    async def retrieve(
        self, query: str, project_id: str, session_id: str = ""
    ) -> tuple[list, Optional[object], bool, float]:
        """① 检索：复合问题分解 → 逐子问题检索 → 合并去重截断。

        [方案B] 复合问题（含"以及/和/多少…如何"等多子问题）不再编码成单个向量检索，
        而是拆成子问题各自独立检索（独立 embedding + BM25 + 精排 + 融合），
        避免多语义互相稀释导致关键块（营收块/股东表块）漏召回。

        单子问题走原路径；多子问题合并候选后按 parent_chunk_id 去重、分数降序取 top_k。
        """
        sub_queries = _decompose_query(query)
        if len(sub_queries) <= 1:
            return await self._retrieve_single(query, project_id, session_id)

        merged: list = []
        intent_out = None
        cache_hit = False
        total_latency = 0.0
        for sq in sub_queries:
            candidates, intent, hit, latency = await self._retrieve_single(sq, project_id, session_id)
            merged.extend(candidates)
            if intent_out is None:
                intent_out = intent
            cache_hit = cache_hit or hit
            total_latency += latency

        final = self._merge_candidates(merged, FINAL_TOP_K)
        logger.info("RAG 复合问题检索: %d 子问题 → 合并 %d 候选 → top%d (%.0fms)",
                    len(sub_queries), len(merged), len(final), total_latency)
        return final, intent_out, cache_hit, total_latency

    async def _retrieve_single(
        self, query: str, project_id: str, session_id: str = ""
    ) -> tuple[list, Optional[object], bool, float]:
        """单子问题检索：RetrievalEngine（P1 意图 → 双路召回 → RRF 融合 → 缓存）。"""
        engine = self._get_retrieval_engine()
        result = await engine.retrieve(query, project_id, session_id)

        # 标准化 candidates（缓存命中时返回 dict，需还原为对象）
        candidates = self._standardize_candidates(result.candidates)

        logger.info("RAG 检索: cache_hit=%s, intent=%s, candidates=%d, %.0fms",
                    result.cache_hit,
                    result.intent.category if result.intent else "unknown",
                    len(candidates), result.latency_ms)

        return candidates, result.intent, result.cache_hit, result.latency_ms

    @staticmethod
    def _merge_candidates(all_candidates: list, top_k: int) -> list:
        """复合问题多子问题候选合并：按 parent_chunk_id 去重（保留高分），分数降序取 top_k。"""
        seen: dict[str, object] = {}
        for c in all_candidates:
            pid = c.metadata.get("parent_chunk_id") or c.metadata.get("chunk_id", "")
            if not pid:
                continue
            if pid not in seen or c.score > seen[pid].score:  # type: ignore[attr-defined]
                seen[pid] = c
        merged = sorted(seen.values(), key=lambda c: c.score, reverse=True)  # type: ignore[attr-defined]
        return merged[:top_k]

    def build_prompt(
        self, query: str, candidates: list, history: list[dict], session_id: str = ""
    ) -> tuple[str, str]:
        """③ 提示词构建：PromptContextBuilder.build_p6_context → PromptManager.render_p6。

        Returns:
            (system_prompt, user_prompt)
        """
        # 转换到 prompt_context_builder.FusionResult
        from src.domain.services.prompt_context_builder import (
            FusionResult,
            RetrievalCandidate as PC_RetrievalCandidate,
        )

        fusion = FusionResult(
            candidates=[
                PC_RetrievalCandidate(
                    content=c.content,
                    score=c.score,
                    metadata=c.metadata,
                    source_channel=c.source_channel,
                )
                for c in candidates
            ],
        )

        conv_memory = self._format_history(history)
        ctx = self._get_prompt_builder().build_p6_context(
            fusion, conv_memory, query, max_xml_tokens=MAX_XML_TOKENS
        )

        rendered = self._get_prompt_manager().render_p6(ctx, trace_id=session_id)

        user_prompt = rendered.user

        # [治本] 注入财务 KPI 结构化数据：数值/计算类问题直接查 financial_kpis 表，
        # 得到精确的多期间数值（跨文档/跨年份），LLM 基于此计算而非从打散文本猜。
        kpi_text = self._build_kpi_context(query)
        if kpi_text:
            user_prompt += "\n\n【财务指标结构化数据（精确，优先采用）】\n" + kpi_text

        # [优化] 注入文档报告期元数据：让 LLM 区分不同报告期的数据，
        # 避免跨期数据混用（如 2026Q1 vs 2025Q1 vs 2025 半年报）。
        doc_meta_text = self._build_doc_meta_text(candidates)
        if doc_meta_text:
            user_prompt += (
                "\n\n【文档报告期说明】以下检索内容来自不同报告期的文档，"
                "引用数据时须区分所属报告期，不得混淆：\n" + doc_meta_text
            )

        # [方案A] 引用纪律：每个 <document> 均带 page 属性，引用须与来源页码一一对应。
        # 直接禁止"多个不同来源事实全部标成同一个引用号"的塌缩行为（曾导致营收引用跳到股东页）。
        user_prompt += (
            "\n\n【引用标注要求】引用必须与内容来源一一对应：\n"
            "1. 每个 <document> 标签的 page 属性即为该内容的页码；\n"
            "2. 为某数值标注 [^N] 时，N 必须指向该数值实际来源的 <document> 索引号；\n"
            "3. 严禁把多个不同来源的事实全部标注为同一个引用号；\n"
            "4. 若某数值没有对应的 <document> 可引用，则不要为其标注引用号。"
        )

        # [已移除] 末尾强制中文 + "只答当前问题"——DeepSeek 模型能力增强，
        # 默认中文、不会重复历史问题，该加固不再需要。

        logger.info("P6 Prompt 渲染: layer=%s, version=%s", rendered.layer, rendered.version)
        return rendered.system, user_prompt

    def _build_kpi_context(self, query: str) -> str:
        """数值/计算类问题 → 查询 financial_kpis 结构化数据，组装精确数值表格。

        返回空串表示该问题非数值类或无可查 KPI。
        """
        try:
            from src.domain.services.kpi_extractor import detect_numeric_question
            from src.infrastructure import database as db

            metric_keys = detect_numeric_question(query)
            if not metric_keys:
                return ""

            kpis = []
            for key in metric_keys:
                kpis.extend(db.query_kpis(metric_key=key, limit=100))
            if not kpis:
                return ""

            # 按指标分组，每组一个表格
            groups: dict[str, list[dict]] = {}
            for k in kpis:
                groups.setdefault(k["metric_name"], []).append(k)

            lines: list[str] = []
            for metric_name, rows in groups.items():
                # 按 (年份, 季度, 值) 去重（多文档可能重复）
                seen: set[tuple] = set()
                dedup = []
                for k in rows:
                    key = (k["fiscal_year"], k.get("quarter"), round(k["value"], 2))
                    if key in seen:
                        continue
                    seen.add(key)
                    dedup.append(k)

                lines.append(f"指标：{metric_name}")
                lines.append("| 期间 | 数值（元） | 页码 | 来源文档 |")
                lines.append("|------|-----------|------|---------|")
                for k in sorted(dedup, key=lambda x: (x["fiscal_year"], x.get("quarter") or 0), reverse=True):
                    period = self._format_period(k)
                    # [方案A] KPI 表已带 page_num（extract_kpis 从 section.page_start 记录），
                    # 输出页码供 LLM 在检索上下文中按 <document page="N"> 对齐引用。
                    page = k.get("page_num") or k.get("page") or 0
                    lines.append(f"| {period} | {k['value']:,.2f} | 第{page}页 | {k['doc_id'][:12]} |")
                lines.append("")
            lines.append("")
            lines.append("说明：以上数值的原始出处为「来源文档」对应的「页码」。引用该数值时，"
                         "必须在检索上下文中找到 page 属性等于该页码的 <document>，标注其索引号；"
                         "若检索上下文中没有该页码的 document，则不要为该数值标注引用号。")
            return "\n".join(lines).strip()
        except Exception as e:
            logger.warning("KPI 查询失败: %s", e)
            return ""

    @staticmethod
    def _format_period(kpi: dict) -> str:
        """格式化期间：2026Q1 / 2025 / 2025H（半年度）。"""
        q = kpi.get("quarter")
        if q:
            return f"{kpi['fiscal_year']}Q{q}"
        return str(kpi["fiscal_year"])

    def build_citations(self, candidates: list) -> list[Citation]:
        """④ 引用构建：从检索候选块生成 Citation 列表。"""
        citations: list[Citation] = []
        for i, c in enumerate(candidates):
            text = c.content or ""
            if len(text) > 300:
                text = text[:297] + "..."
            doc_id = c.metadata.get("doc_id", "")
            citations.append(Citation(
                index=i + 1,
                doc_id=doc_id,
                doc_title=doc_id[:20],
                page_num=c.metadata.get("page_num", 0),
                snippet=text,
            ))
        return citations

    async def generate(self, prompt: str) -> tuple[str, float]:
        """⑤ LLM 推理（JSON）：DeepSeekClient.chat → Ollama。"""
        t0 = _now_ms()
        resp = await self._get_llm().chat(prompt, temperature=0.0, max_tokens=1500)
        return resp.text, resp.latency_ms if hasattr(resp, "latency_ms") else (_now_ms() - t0)

    async def generate_stream(self, prompt: str) -> AsyncIterator[str]:
        """⑤ LLM 推理（SSE）：DeepSeekClient.chat_stream → Ollama。"""
        async for token in self._get_llm().chat_stream(prompt, temperature=0.0, max_tokens=1500):
            yield token

    # ═══════════════════════════════════════════════════════
    # 组件组装（懒加载）
    # ═══════════════════════════════════════════════════════

    def _get_config(self) -> dict:
        if self._config is None:
            from src.infrastructure.config import ConfigLoader
            try:
                self._config = ConfigLoader("src/config/config.yaml").load()
            except Exception as e:
                logger.warning("config.yaml 加载失败: %s，使用默认配置", e)
                self._config = {}
        return self._config

    def _get_retrieval_engine(self):
        if self._retrieval_engine is None:
            from src.domain.services.hybrid_retriever import HybridTextRetriever
            from src.domain.services.retrieval_engine import RetrievalConfig, RetrievalEngine

            retrieval_cfg = self._get_config().get("retrieval", {})
            graph_cfg = retrieval_cfg.get("graph", {})
            visual_cfg = retrieval_cfg.get("visual", {})

            # 仅提取 RetrievalConfig 支持的字段
            valid_fields = {f.name for f in dataclasses.fields(RetrievalConfig)}
            kwargs = {k: v for k, v in retrieval_cfg.items() if k in valid_fields}
            kwargs.update({
                "graph_top_k": graph_cfg.get("top_k", 3),
                "max_graph_tokens": graph_cfg.get("max_tokens", 500),
                "visual_top_k": visual_cfg.get("top_k", 5),
                "visual_max_description_tokens": visual_cfg.get("max_description_tokens", 200),
                "reranker_candidate_limit": 20,  # [优化] 限精排候选，避免长文本打分过慢
                "final_top_k": 8,
            })
            cfg = RetrievalConfig(**kwargs)

            self._retrieval_engine = RetrievalEngine(
                text_retriever=HybridTextRetriever(),
                graph_retriever=None,      # 图谱检索（Neo4j 图谱构建为 TODO，暂不启用）
                visual_retriever=None,     # 视觉检索（ColPali 模型未部署，暂不启用）
                intent_router=self._get_intent_router(),
                reranker=self._get_reranker(),   # bge-reranker 精排（v2 优化）
                cache=self._get_cache(),
                config=cfg,
            )
        return self._retrieval_engine

    def _get_reranker(self):
        if self._reranker is None:
            from src.domain.services.bge_reranker import BGEReranker
            self._reranker = BGEReranker()
        return self._reranker

    def _get_prompt_builder(self):
        if self._prompt_builder is None:
            from src.domain.services.prompt_context_builder import PromptContextBuilder
            self._prompt_builder = PromptContextBuilder()
        return self._prompt_builder

    def _get_prompt_manager(self):
        if self._prompt_manager is None:
            from src.infrastructure.prompt.prompt_manager import PromptManager
            self._prompt_manager = PromptManager()
        return self._prompt_manager

    def _get_llm(self):
        if self._llm is None:
            from src.infrastructure.clients.deepseek_client import DeepSeekClient, LLMConfig
            # DeepSeekClient 指向 Ollama OpenAI 兼容端点
            self._llm = DeepSeekClient(LLMConfig(
                primary_base_url=LLM_BASE_URL,
                primary_api_key=LLM_API_KEY,
                primary_model=LLM_MODEL,
                timeout_seconds=120.0,
                max_output_tokens=1500,
                temperature=0.0,
            ))
        return self._llm

    def _get_intent_router(self):
        if self._intent_router is None:
            from src.domain.services.intent_router import IntentRouter
            self._intent_router = IntentRouter(self._get_llm(), self._get_prompt_manager())
        return self._intent_router

    def _get_cache(self):
        if self._cache is None:
            from src.infrastructure.cache.cache_manager import CacheManager
            cache_cfg = self._get_config().get("cache", {})
            self._cache = CacheManager(_get_redis_async(), cache_cfg)
        return self._cache

    # ═══════════════════════════════════════════════════════
    # 内部工具
    # ═══════════════════════════════════════════════════════

    @staticmethod
    def _format_history(history: list[dict]) -> str:
        """将对话历史格式化为文本（最近 5 轮）。

        DeepSeek 上下文能力强，支持多轮历史；每轮 2 条（user+assistant）。
        """
        if not history:
            return ""
        recent = history[-10:]  # 最近 5 轮（每轮 2 条）
        lines = []
        for h in recent:
            role = "用户" if h.get("role") == "user" else "助手"
            content = (h.get("content") or "")[:300]
            lines.append(f"{role}: {content}")
        return "\n".join(lines)

    @staticmethod
    def _build_doc_meta_text(candidates: list) -> str:
        """构建文档报告期说明文本（按 doc_id 去重）。

        从候选片段文本首行提取报告标题（如"中际旭创股份有限公司2026 年第一季度报告"），
        注入 P6 Prompt，让 LLM 区分不同报告期的数据。
        """
        doc_meta: dict[str, str] = {}
        for c in candidates:
            doc_id = c.metadata.get("doc_id", "")
            if doc_id and doc_id not in doc_meta:
                doc_meta[doc_id] = RAGPipeline._extract_doc_title(c.content)
        if not doc_meta:
            return ""
        lines = [f"- {did}: {title}" for did, title in doc_meta.items()]
        return "\n".join(lines)

    @staticmethod
    def _extract_doc_title(text: str) -> str:
        """从片段文本中提取报告标题/报告期。

        优先匹配包含"XXXX年...报告/全文"的行，如
        "中际旭创股份有限公司2026 年第一季度报告"。否则取首行前 60 字符。
        """
        if not text:
            return "未知报告"
        for line in text.split("\n"):
            line = line.strip()
            if not line:
                continue
            import re
            if re.search(r"\d{4}\s*年.*(?:报告|全文)", line):
                return line[:60]
        first = next((l.strip() for l in text.split("\n") if l.strip()), "")
        return first[:60] if first else "未知报告"

    @staticmethod
    def _standardize_candidates(candidates: list) -> list:
        """将 candidates 标准化为 RetrievalCandidate 对象（兼容缓存反序列化的 dict）。"""
        from src.domain.services.retrieval_engine import RetrievalCandidate

        out = []
        for c in candidates:
            if isinstance(c, dict):
                out.append(RetrievalCandidate(
                    source_type=c.get("source_type", "text"),
                    content=c.get("content", ""),
                    metadata=c.get("metadata", {}),
                    score=c.get("score", 0.0),
                    source_channel=c.get("source_channel", ""),
                ))
            else:
                out.append(c)
        return out

    @staticmethod
    def _extract_json(text: str) -> str:
        """从 LLM 响应中提取 JSON 块。"""
        match = re.search(r"\{[^}]+\}", text, re.DOTALL)
        return match.group(0) if match else "{}"


_redis_async_client = None


def _get_redis_async():
    """获取 Redis 异步客户端单例（db=2 应用缓存库，连接池复用）。

    [修复] Docker Desktop 端口转发每连接 ~3s，单例复用避免每次新建连接。
    """
    global _redis_async_client
    if _redis_async_client is None:
        try:
            import redis.asyncio as aioredis
            _redis_async_client = aioredis.from_url(
                REDIS_URL, db=CACHE_DB,
                socket_connect_timeout=3, socket_timeout=3,
            )
        except Exception as e:
            logger.warning("Redis 异步客户端创建失败: %s", e)
            return None
    return _redis_async_client


def _now_ms() -> float:
    import time
    return time.monotonic() * 1000
