"""
Celery 异步任务链 — 真实实现（LLD §3.1-§3.3）

任务链：parse_pdf → chunk_document → index_document
每个任务独立幂等，通过 Redis 缓存中间产物实现断点续传。

parse_pdf:    magic_pdf (MinerU) → PyMuPDF fallback
chunk_document: ChunkingEngine 父子块切片
index_document: BGE-M3 向量化 → ES BM25 父块 + Milvus ANN 子块
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
import traceback
from datetime import datetime

from celery import chain, shared_task

logger = logging.getLogger(__name__)

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379")

# ── 模型缓存（模块级别，Worker 进程内单例）───────────────

_embedding_model = None
_reranker_model = None


def _get_embedding_model():
    """延迟加载 BGE-M3（GPU 常驻，单例）。

    [修复] 强制离线加载，避免无外网时联网检查 huggingface.co 阻塞 300s+。
    """
    global _embedding_model
    if _embedding_model is None:
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
        os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
        from sentence_transformers import SentenceTransformer
        logger.info("加载 BGE-M3 到 GPU（离线）...")
        _embedding_model = SentenceTransformer("BAAI/bge-m3")
        logger.info("BGE-M3 加载完成 (dim=%d)", _embedding_model.get_sentence_embedding_dimension())
    return _embedding_model


# ── Redis 客户端单例（连接池复用） ─────────────────────────
# [修复] Docker Desktop 端口转发每连接 ~3s，任务处理中多次写状态/读缓存，
# 每次 from_url() 新建连接会累积延迟。连接池复用后 <1ms。

_redis_client = None


def _get_redis():
    """获取全局 Redis 客户端单例（连接池复用）。"""
    global _redis_client
    if _redis_client is None:
        import redis as sync_redis
        _redis_client = sync_redis.from_url(
            REDIS_URL, socket_connect_timeout=3, socket_timeout=3, decode_responses=True
        )
    return _redis_client


# ── Redis 状态回写 ─────────────────────────────────────────

def _update_doc_status(doc_id: str, status: str, progress_pct: float, current_stage: str):
    """将文档处理状态写入 Redis（Celery worker → API 通信桥梁）。"""
    try:
        payload = json.dumps({
            "doc_id": doc_id,
            "status": status,
            "progress_pct": progress_pct,
            "current_stage": current_stage,
        })
        _get_redis().setex(f"doc_status:{doc_id}", 86400, payload)
    except Exception as exc:
        logger.warning("Redis 状态回写失败: %s", exc)


def _cache_result(key: str, data: dict, ttl: int = 604800):
    """缓存中间产物到 Redis（断点续传）。"""
    try:
        _get_redis().setex(key, ttl, json.dumps(data, default=str))
    except Exception:
        pass


def _get_cached(key: str) -> dict | None:
    """从 Redis 读取缓存的中间产物。"""
    try:
        raw = _get_redis().get(key)
        if raw:
            return json.loads(raw)
    except Exception:
        pass
    return None


# ═══════════════════════════════════════════════════════════
# parse_pdf — MinerU PDF 解析
# ═══════════════════════════════════════════════════════════

@shared_task(
    name="parse_pdf",
    bind=True,
    max_retries=3,
    soft_time_limit=1800,
    time_limit=2100,
    queue="celery",
)
def parse_pdf(self, doc_id: str, pdf_path: str, project_id: str = "") -> dict:
    """
    PDF 解析任务：magic_pdf (MinerU) 优先，PyMuPDF 兜底。

    输出格式：与 MinerUOutput schema 对齐的 dict
    """
    logger.info("parse_pdf 开始: doc_id=%s, path=%s", doc_id, pdf_path)
    _update_doc_status(doc_id, "parsing", 5.0, "MinerU PDF 解析")

    # 幂等：检查 Redis 缓存
    cached = _get_cached(f"parse:{doc_id}:output")
    if cached:
        logger.info("parse_pdf 命中缓存，跳过: doc_id=%s", doc_id)
        _update_doc_status(doc_id, "parsing", 33.0, "MinerU 解析完成（缓存）")
        return cached

    result = None

    # ── 策略 1: magic_pdf (MinerU) ──
    try:
        result = _parse_with_magic_pdf(doc_id, pdf_path)
        if result and result.get("page_count", 0) > 0:
            logger.info("magic_pdf 解析成功: doc_id=%s, pages=%d", doc_id, result["page_count"])
    except Exception as exc:
        logger.warning("magic_pdf 解析失败，回退到 PyMuPDF: %s", exc)

    # ── 策略 2: PyMuPDF (fitz) 兜底 ──
    if result is None or result.get("page_count", 0) == 0:
        try:
            result = _parse_with_pymupdf(doc_id, pdf_path)
            logger.info("PyMuPDF 解析成功: doc_id=%s, pages=%d", doc_id, result.get("page_count", 0))
        except Exception as exc:
            logger.error("PyMuPDF 兜底解析也失败: %s", exc)
            raise

    if result is None:
        raise RuntimeError(f"无法解析 PDF: {doc_id}")

    result["project_id"] = project_id
    _cache_result(f"parse:{doc_id}:output", result)
    _update_doc_status(doc_id, "parsing", 33.0, "MinerU 解析完成")
    return result


def _parse_with_magic_pdf(doc_id: str, pdf_path: str) -> dict | None:
    """使用 magic_pdf (MinerU) 解析 PDF，返回 MinerUOutput dict。

    需要环境变量 MAGIC_PDF_ENABLED=true 才会启用（模型需提前下载配置）。
    否则直接 fallback 到 PyMuPDF。
    """
    if os.getenv("MAGIC_PDF_ENABLED", "").lower() != "true":
        logger.info("magic_pdf 未启用（MAGIC_PDF_ENABLED!=true），跳过")
        return None

    # 先检查 magic_pdf 是否能正常导入
    try:
        from magic_pdf.integrations.rag.utils import inference
    except ImportError as e:
        logger.info("magic_pdf 不可用，跳过: %s", e)
        return None

    output_dir = os.path.join(tempfile.gettempdir(), "mineru_output", doc_id)
    os.makedirs(output_dir, exist_ok=True)

    logger.info("magic_pdf inference: %s → %s (method=txt)", pdf_path, output_dir)

    # 带超时的 magic_pdf 调用（避免 GPU 模型加载阻塞整个 Worker）
    import concurrent.futures
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(inference, pdf_path, output_dir, "txt")
        try:
            layout_elements = future.result(timeout=120)  # 2 分钟超时
        except concurrent.futures.TimeoutError:
            logger.warning("magic_pdf 超时（>120s），回退到 PyMuPDF")
            return None
        except Exception as e:
            logger.warning("magic_pdf 失败: %s，回退到 PyMuPDF", e)
            return None

    if layout_elements is None:
        return None

    return _convert_layout_elements_to_mineru_output(doc_id, layout_elements)


def _parse_with_pymupdf(doc_id: str, pdf_path: str) -> dict:
    """使用 PyMuPDF (fitz) 提取文本作为兜底方案。"""
    import fitz  # PyMuPDF

    doc = fitz.open(pdf_path)
    sections = []
    tables = []
    figures = []
    page_count = len(doc)

    for page_num in range(page_count):
        page = doc[page_num]
        text = page.get_text("text")

        if text.strip():
            sections.append({
                "title": f"Page {page_num + 1}",
                "level": 2,
                "text": text.strip(),
                "page_start": page_num + 1,
                "page_end": page_num + 1,
                "tables": [],
                "figures": [],
            })

        # 检查是否有图片
        images = page.get_images(full=True)
        for img_idx, img_info in enumerate(images):
            figures.append({
                "figure_id": f"fig_{doc_id}_{page_num}_{img_idx}",
                "page_num": page_num + 1,
                "caption": "",
                "ocr_text": "",
                "bbox": (0, 0, 0, 0),
            })

    doc.close()

    return {
        "doc_id": doc_id,
        "title": "",
        "sections": sections,
        "tables": tables,
        "figures": figures,
        "headings": [{"title": s["title"], "level": s["level"], "page_num": s["page_start"]}
                     for s in sections],
        "page_count": page_count,
        "metadata": {"parser": "pymupdf", "parsed_at": datetime.utcnow().isoformat()},
    }


def _convert_layout_elements_to_mineru_output(
    doc_id: str, layout_elements: list
) -> dict:
    """将 magic_pdf LayoutElements 列表转换为 MinerUOutput dict。"""
    sections = []
    tables = []
    figures = []
    headings = []

    for page_elem in layout_elements:
        page_no = page_elem.page_info.page_no
        page_num = page_no + 1  # 0-indexed → 1-indexed

        page_titles = []
        page_texts = []
        page_tables = []
        page_figures = []

        for obj in page_elem.layout_dets:
            cat = obj.category_type.value if hasattr(obj.category_type, 'value') else str(obj.category_type)

            if cat in ("title",):
                page_titles.append(obj.text or "")
                headings.append({"title": obj.text, "level": 2, "page_num": page_num})

            elif cat in ("text", "interline_equation"):
                page_texts.append(obj.text or "")

            elif cat in ("table_body", "table_caption", "table_footnote"):
                tbl = {
                    "table_id": f"tbl_{doc_id}_{page_num}_{len(page_tables)}",
                    "page_num": page_num,
                    "html": obj.html or "",
                    "markdown": obj.latex or obj.text or "",
                    "caption": obj.text if cat == "table_caption" else "",
                    "header_context": "",
                }
                page_tables.append(tbl)
                tables.append(tbl)

            elif cat in ("image_body", "image_caption", "image"):
                fig = {
                    "figure_id": f"fig_{doc_id}_{page_num}_{len(page_figures)}",
                    "page_num": page_num,
                    "caption": obj.text if cat == "image_caption" else "",
                    "ocr_text": obj.text if cat == "image_body" else "",
                    "bbox": (0, 0, 0, 0),
                }
                page_figures.append(fig)
                figures.append(fig)

        # 合并 title + text 为 section
        combined_text = "\n\n".join(page_titles + page_texts)
        if combined_text.strip():
            sections.append({
                "title": page_titles[0] if page_titles else f"Page {page_num}",
                "level": 2 if page_titles else 1,
                "text": combined_text,
                "page_start": page_num,
                "page_end": page_num,
                "tables": page_tables,
                "figures": page_figures,
            })

    return {
        "doc_id": doc_id,
        "title": headings[0]["title"] if headings else "",
        "sections": sections,
        "tables": tables,
        "figures": figures,
        "headings": headings,
        "page_count": len(layout_elements),
        "metadata": {"parser": "magic_pdf", "parsed_at": datetime.utcnow().isoformat()},
    }


# ═══════════════════════════════════════════════════════════
# chunk_document — 父子块切片
# ═══════════════════════════════════════════════════════════

@shared_task(
    name="chunk_document",
    bind=True,
    max_retries=2,
    soft_time_limit=600,
    time_limit=900,
    queue="celery",
)
def chunk_document(self, parse_result: dict, doc_id: str) -> dict:
    """
    文档切片任务：调用 ChunkingEngine 进行父子块切片。
    """
    logger.info("chunk_document 开始: doc_id=%s", doc_id)
    _update_doc_status(doc_id, "chunking", 35.0, "文档切片")

    # 幂等检查
    cached = _get_cached(f"chunk:{doc_id}:result")
    if cached:
        logger.info("chunk_document 命中缓存，跳过: doc_id=%s", doc_id)
        _update_doc_status(doc_id, "chunking", 66.0, "切片完成（缓存）")
        return cached

    from src.schemas.mineru_schema import MinerUOutput
    from src.domain.services.chunking_engine import ChunkingEngine, ChunkingConfig

    mineru_output = MinerUOutput(**parse_result)
    engine = ChunkingEngine(ChunkingConfig())
    chunk_result = engine.chunk(mineru_output)

    # 序列化父块
    parent_chunks = []
    for pc in chunk_result.parent_chunks:
        parent_chunks.append({
            "chunk_id": pc.chunk_id,
            "doc_id": pc.doc_id,
            "text": pc.text,
            "headings_context": pc.headings_context,
            "page_start": pc.page_range[0],
            "page_end": pc.page_range[1],
            "token_count": pc.token_count,
            "chunk_type": pc.chunk_type,
            "metadata": pc.metadata,
        })

    # 序列化子块
    child_chunks = []
    for cc in chunk_result.child_chunks:
        child_chunks.append({
            "chunk_id": cc.chunk_id,
            "doc_id": cc.doc_id,
            "parent_chunk_id": cc.parent_chunk_id,
            "text": cc.text,
            "page_num": cc.page_num,
            "chunk_type": cc.chunk_type,
            "token_count": cc.token_count,
        })

    result = {
        "doc_id": doc_id,
        "project_id": parse_result.get("project_id", ""),
        "parent_chunks": parent_chunks,
        "child_chunks": child_chunks,
        "parent_count": len(parent_chunks),
        "child_count": len(child_chunks),
        "stats": chunk_result.stats,
    }

    _cache_result(f"chunk:{doc_id}:result", result)
    _update_doc_status(doc_id, "chunking", 66.0, "切片完成")
    logger.info("chunk_document 完成: doc_id=%s, parents=%d, children=%d",
                doc_id, result["parent_count"], result["child_count"])

    return result


# ═══════════════════════════════════════════════════════════
# index_document — 向量化 + ES BM25 + Milvus ANN
# ═══════════════════════════════════════════════════════════

@shared_task(
    name="index_document",
    bind=True,
    max_retries=2,
    soft_time_limit=1200,
    time_limit=1500,
    queue="celery",
)
def index_document(self, chunk_result: dict, doc_id: str) -> dict:
    """
    索引任务：
    1. BGE-M3 向量化子块
    2. ES 批量写入父块（BM25 全文检索）
    3. Milvus 批量写入子块向量（ANN 语义检索）
    """
    logger.info("index_document 开始: doc_id=%s", doc_id)
    _update_doc_status(doc_id, "indexing", 70.0, "向量化中")

    project_id = chunk_result.get("project_id", "")
    parent_chunks = chunk_result.get("parent_chunks", [])
    child_chunks = chunk_result.get("child_chunks", [])
    parse_metadata = {}  # 由上游 parse 任务注入

    # ── Step 1: BGE-M3 向量化子块 ──
    embeddings = []
    if child_chunks:
        _update_doc_status(doc_id, "indexing", 75.0, "BGE-M3 向量化")
        model = _get_embedding_model()
        texts = [c["text"] for c in child_chunks]
        # 批量编码（batch_size 控制 GPU 峰值）
        embeddings_raw = model.encode(
            texts,
            batch_size=32,
            show_progress_bar=False,
            normalize_embeddings=True,
        )
        embeddings = embeddings_raw.tolist()
        logger.info("BGE-M3 编码完成: %d 条向量", len(embeddings))

    # ── Step 2: ES 批量写入父块 ──
    indexed_parents = 0
    if parent_chunks and project_id:
        _update_doc_status(doc_id, "indexing", 80.0, "ES BM25 索引")
        try:
            indexed_parents = _index_to_elasticsearch(project_id, parent_chunks)
            logger.info("ES 写入完成: %d 父块", indexed_parents)
        except Exception as exc:
            logger.error("ES 写入失败: %s", exc)
            # ES 失败不阻塞 Milvus 写入

    # ── Step 3: Milvus 批量写入子块向量 ──
    indexed_children = 0
    if child_chunks and embeddings and project_id:
        _update_doc_status(doc_id, "indexing", 85.0, "Milvus ANN 索引")
        try:
            indexed_children = _index_to_milvus(project_id, child_chunks, embeddings)
            logger.info("Milvus 写入完成: %d 子块", indexed_children)
        except Exception as exc:
            logger.error("Milvus 写入失败: %s", exc)

    # ── Step 4: 财务 KPI 结构化抽取（解决跨期计算"隐藏数据"问题） ──
    kpi_count = 0
    try:
        parse_result = _get_cached(f"parse:{doc_id}:output")
        if parse_result and parse_result.get("sections"):
            from src.domain.services.kpi_extractor import extract_kpis
            kpis = extract_kpis(parse_result["sections"], doc_id)
            if kpis:
                from src.infrastructure import database as db
                kpi_count = db.save_kpis(kpis)
                logger.info("KPI 抽取完成: doc_id=%s, %d 条", doc_id, kpi_count)
    except Exception as exc:
        logger.warning("KPI 抽取失败（不影响索引）: %s", exc)

    # ── Step 5: 标记完成 ──
    _update_doc_status(doc_id, "completed", 100.0, "处理完成")

    logger.info("index_document 完成: doc_id=%s, es=%d, milvus=%d, kpi=%d",
                doc_id, indexed_parents, indexed_children, kpi_count)

    return {
        "doc_id": doc_id,
        "status": "completed",
        "parent_chunks_indexed": indexed_parents,
        "child_chunks_indexed": indexed_children,
    }


def _index_to_elasticsearch(project_id: str, parent_chunks: list[dict]) -> int:
    """将父块批量写入 ES（BM25 全文检索）。"""
    from src.infrastructure.clients.es_client import ESClient, ESConfig

    es_config = ESConfig(url=os.getenv("ES_URL", "http://localhost:9200"))
    es_client = ESClient(es_config)

    # 准备 bulk 数据（格式与 ESClient.bulk_index_parents 对齐）
    es_chunks = []
    for ch in parent_chunks:
        es_chunks.append({
            "doc_id": ch.get("doc_id"),
            "parent_chunk_id": ch.get("chunk_id"),
            "text": ch.get("text", ""),
            "headings_context": ch.get("headings_context", ""),
            "page_range": {
                "gte": ch.get("page_start", 0),
                "lte": ch.get("page_end", 0),
            },
            "token_count": ch.get("token_count", 0),
            "chunk_type": ch.get("chunk_type", "text"),
            "project_id": project_id,
            "company": ch.get("metadata", {}).get("company", ""),
            "fiscal_year": ch.get("metadata", {}).get("fiscal_year", 0),
            "page_num": ch.get("page_start", 0),
            "doc_version": 1,
        })

    import asyncio
    return asyncio.run(_async_es_index(es_client, project_id, es_chunks))


async def _async_es_index(es_client, project_id: str, chunks: list[dict]) -> int:
    """异步 ES 索引（通过 asyncio.run 从同步 Celery 任务调用）。"""
    # 确保索引存在
    await es_client.create_index(project_id)
    # 批量写入
    return await es_client.bulk_index_parents(chunks)


def _index_to_milvus(
    project_id: str, child_chunks: list[dict], embeddings: list[list[float]]
) -> int:
    """将子块向量批量写入 Milvus（ANN 语义检索）。"""
    from pymilvus import connections, utility

    milvus_host = os.getenv("MILVUS_HOST", "localhost")
    milvus_port = int(os.getenv("MILVUS_PORT", "19530"))

    # 确保连接（使用 default alias 与 MilvusClient 保持一致）
    alias = "default"
    try:
        if not connections.has_connection(alias):
            connections.connect(alias=alias, host=milvus_host, port=milvus_port)
    except Exception:
        connections.connect(alias=alias, host=milvus_host, port=milvus_port)

    # 确保 Collection 存在
    from src.infrastructure.clients.milvus_client import MilvusClient, MilvusConfig
    milvus_cfg = MilvusConfig(host=milvus_host, port=milvus_port)
    milvus = MilvusClient(milvus_cfg)

    if not utility.has_collection(milvus_cfg.collection_text):
        milvus.create_text_collection()
        logger.info("Milvus Collection 已创建: %s", milvus_cfg.collection_text)

    # 准备插入数据
    insert_chunks = []
    for ch in child_chunks:
        insert_chunks.append({
            "child_chunk_id": ch.get("chunk_id", ""),
            "parent_chunk_id": ch.get("parent_chunk_id", ""),
            "doc_id": ch.get("doc_id", ""),
            "chunk_type": ch.get("chunk_type", "text"),
            "page_num": ch.get("page_num", 0),
            "fiscal_year": 0,
            "company_id": "",
            "project_id": project_id,
            "token_count": ch.get("token_count", 0),
            "doc_version": 1,
        })

    import asyncio
    return asyncio.run(milvus.insert_child_chunks(insert_chunks, embeddings))


# ═══════════════════════════════════════════════════════════
# doc_failed — 失败回调
# ═══════════════════════════════════════════════════════════

@shared_task(
    name="doc_failed",
    bind=True,
    max_retries=1,
    queue="celery",
)
def doc_failed(self, request, exc, traceback_str, doc_id: str):
    """任务链失败回调 — 标记文档为 failed 状态。"""
    error_msg = str(exc)[:200] if exc else "未知错误"
    logger.error("任务链失败: doc_id=%s, error=%s", doc_id, error_msg)
    _update_doc_status(doc_id, "failed", 0.0, f"处理失败: {error_msg}")


# ═══════════════════════════════════════════════════════════
# 管线启动器
# ═══════════════════════════════════════════════════════════

def launch_document_pipeline(doc_id: str, pdf_path: str, project_id: str = "") -> str:
    """
    启动文档处理管线，返回链的 root task_id。

    任务链：parse_pdf → chunk_document → index_document
    失败回调：doc_failed — 将文档状态标记为 failed
    """
    from src.app import celery_app

    task_chain = chain(
        parse_pdf.s(doc_id, pdf_path, project_id),
        chunk_document.s(doc_id),
        index_document.s(doc_id),
    ).on_error(doc_failed.s(doc_id=doc_id))

    result = task_chain.apply_async(
        time_limit=2100,
        soft_time_limit=1800,
        expires=3600,  # 1 小时后过期
    )
    logger.info("任务链已派发: doc_id=%s, chain_id=%s, project=%s",
                doc_id, result.id, project_id)
    return result.id
