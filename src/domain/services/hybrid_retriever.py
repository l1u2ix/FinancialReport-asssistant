"""
HybridTextRetriever — 实现 ITextRetriever 接口的双路文本检索器。

LLD §5.3: 并行 BM25 (ES) + BGE-M3 稠密检索 (Milvus) → 按 parent_chunk_id 去重合并。
ES 结果携带完整文本（父块），Milvus 结果仅提供相似度（文本在 ES 中）。

供 RetrievalEngine.retrieve() 的 _dual_recall() 调用。
"""

from __future__ import annotations

import asyncio
import logging
import os
import re

from src.domain.services.retrieval_engine import ITextRetriever, RetrievalCandidate

logger = logging.getLogger(__name__)

ES_URL = os.getenv("ES_URL", "http://localhost:9200")
MILVUS_HOST = os.getenv("MILVUS_HOST", "localhost")
MILVUS_PORT = int(os.getenv("MILVUS_PORT", "19530"))

_embed_model = None


def _get_embed_model():
    """延迟加载 BGE-M3（复用 GPU 常驻模型）。

    [修复] 强制离线加载：模型已在本机缓存，若联网检查 huggingface.co
    在无外网/DNS 失败时会重试 5 次×退避，阻塞 300s+ 导致请求超时。
    """
    global _embed_model
    if _embed_model is None:
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
        os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
        from sentence_transformers import SentenceTransformer
        logger.info("加载 BGE-M3（检索用，离线）...")
        _embed_model = SentenceTransformer("BAAI/bge-m3")
    return _embed_model


def _parse_project_id(filter_expr: str) -> str:
    """从 filter_expr 'project_id == "xxx"' 解析 project_id。"""
    m = re.search(r'project_id == "([^"]+)"', filter_expr)
    return m.group(1) if m else ""


class HybridTextRetriever(ITextRetriever):
    """双路文本检索器：ES BM25 + Milvus BGE-M3，按 parent_chunk_id 去重合并。"""

    async def search(
        self, query: str, top_k: int, filter_expr: str
    ) -> list[RetrievalCandidate]:
        """并行执行 ES BM25 + Milvus ANN，返回去重合并后的候选块。"""
        project_id = _parse_project_id(filter_expr)

        es_results, milvus_results = await asyncio.gather(
            self._es_search(query, project_id, top_k),
            self._milvus_search(query, project_id, top_k),
            return_exceptions=True,
        )

        if isinstance(es_results, Exception):
            logger.warning("ES 检索失败: %s", es_results)
            es_results = []
        if isinstance(milvus_results, Exception):
            logger.warning("Milvus 检索失败: %s", milvus_results)
            milvus_results = []

        # 合并去重（ES 文本优先，Milvus 补充 + 精确页码）
        # [方案C] 同一父块若在 Milvus 命中子块，用子块的精确 page_num 覆盖父块 page_start：
        # 跨页父块（如 page_range 3-7）被命中时，引用定位到事实所在页而非块首页。
        seen: dict[str, RetrievalCandidate] = {}
        for cand in es_results:
            pid = cand.metadata.get("parent_chunk_id") or cand.metadata.get("chunk_id", "")
            if pid:
                seen.setdefault(pid, cand)
        for cand in milvus_results:
            pid = cand.metadata.get("parent_chunk_id") or cand.metadata.get("chunk_id", "")
            if not pid:
                continue
            if pid in seen:
                existing = seen[pid]
                m_page = cand.metadata.get("page_num", 0)
                if m_page and existing.metadata.get("page_num") != m_page:
                    existing.metadata["page_num"] = m_page
            else:
                seen[pid] = cand

        merged = list(seen.values())
        # 按分数降序
        merged.sort(key=lambda c: c.score, reverse=True)
        logger.info("Hybrid 检索: ES=%d, Milvus=%d, merged=%d, project=%s",
                    len(es_results), len(milvus_results), len(merged), project_id)
        return merged[:top_k]

    # ── ES BM25 ─────────────────────────────────────────────

    async def _es_search(self, query: str, project_id: str, top_k: int) -> list[RetrievalCandidate]:
        """ES BM25 全文检索父块。"""
        from src.infrastructure.clients.es_client import ESClient, ESConfig

        es_client = ESClient(ESConfig(url=ES_URL))
        hits = await es_client.bm25_search(query, project_id, top_k=top_k)

        results = []
        for hit in hits:
            results.append(RetrievalCandidate(
                source_type="text",
                content=hit.get("text", ""),
                metadata={
                    "doc_id": hit.get("doc_id", ""),
                    "parent_chunk_id": hit.get("parent_chunk_id", ""),
                    "page_num": hit.get("page_num", 0),
                    "headings_context": hit.get("headings_context", ""),
                    "source": "es_bm25",
                },
                score=float(hit.get("score", 0)),
                source_channel="bm25",
            ))
        return results

    # ── Milvus BGE-M3 ANN ───────────────────────────────────

    async def _milvus_search(self, query: str, project_id: str, top_k: int) -> list[RetrievalCandidate]:
        """Milvus BGE-M3 向量检索子块（返回 parent_chunk_id + 相似度）。"""
        from src.infrastructure.clients.milvus_client import MilvusClient, MilvusConfig

        # 确保连接
        from pymilvus import connections
        if not connections.has_connection("default"):
            connections.connect(alias="default", host=MILVUS_HOST, port=MILVUS_PORT)

        # 查询向量化（同步模型调用放到线程池）
        model = await asyncio.to_thread(_get_embed_model)
        query_emb = await asyncio.to_thread(
            model.encode, [query], batch_size=1, normalize_embeddings=True
        )

        milvus_client = MilvusClient(MilvusConfig(host=MILVUS_HOST, port=MILVUS_PORT))
        hits = await milvus_client.ann_search(
            query_emb[0].tolist(), project_id, top_k=top_k
        )

        results = []
        for hit in hits:
            results.append(RetrievalCandidate(
                source_type="text",
                content="",  # Milvus 不存文本，文本在 ES 父块中
                metadata={
                    "doc_id": hit.get("doc_id", ""),
                    "parent_chunk_id": hit.get("parent_chunk_id", ""),
                    "page_num": hit.get("page_num", 0),
                    "source": "milvus_bge_m3",
                },
                score=float(hit.get("score", 0)),
                source_channel="bge_m3",
            ))
        return results
