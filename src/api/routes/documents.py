"""Document management routes — SQLite persistence."""

from __future__ import annotations

import logging
import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse

from src.api.auth import CurrentUser, get_current_user
from src.infrastructure import database as db
from src.schemas.api_schemas import DocumentStatusResponse, DocumentUploadResponse

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/documents", tags=["documents"])

# ── 上传文件存储路径 ───────────────────────────────────────
UPLOAD_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "..", "data", "uploads")
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379")

# ── 专用文档处理线程池 ────────────────────────────────────
# 与 asyncio.to_thread（默认线程池）隔离。
# Celery apply_async 首次连接 broker 实测阻塞 60s+，若与上传响应的
# asyncio.to_thread 共用默认线程池，批量上传时线程池会被占满，
# 导致上传请求排队 → 前端 timeout。此处隔离彻底解决。
_pipeline_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="doc-pipeline")


def _generate_doc_id() -> str:
    return f"doc_{uuid.uuid4().hex[:16]}"


def _generate_task_chain_id() -> str:
    return f"chain_{uuid.uuid4().hex[:8]}"


# ── Redis 状态读取 ─────────────────────────────────────────
# [修复] Redis 客户端单例复用（连接池）。
# Docker Desktop 端口转发每连接 ~3s，若每次 from_url() 新建连接，
# list_documents 对每个文档一次 → N 文档 = N×3s → 前端轮询超时。
# 连接池复用后首次 3s、后续 <1ms。

_redis_client = None


def _get_redis():
    """获取全局 Redis 客户端单例（连接池复用）。"""
    global _redis_client
    if _redis_client is None:
        import redis
        _redis_client = redis.from_url(
            REDIS_URL, socket_connect_timeout=3, socket_timeout=3, decode_responses=True
        )
    return _redis_client


def _read_doc_status_from_redis(doc_id: str) -> dict | None:
    """从 Redis 读取单个文档处理状态（复用全局连接）。"""
    try:
        import json as _json
        raw = _get_redis().get(f"doc_status:{doc_id}")
        if raw:
            return _json.loads(raw)
    except Exception:
        pass
    return None


def _read_doc_statuses_from_redis(doc_ids: list[str]) -> dict[str, dict]:
    """一次 MGET 批量读取多个文档状态。

    [修复] Docker 端口转发每 round-trip ~0.12s，循环 N 次 = N×0.12s。
    MGET 单次 round-trip 取全部，list_documents 大幅提速。
    """
    if not doc_ids:
        return {}
    try:
        import json as _json
        keys = [f"doc_status:{d}" for d in doc_ids]
        vals = _get_redis().mget(keys)
        return {d: _json.loads(v) for d, v in zip(doc_ids, vals) if v}
    except Exception:
        return {}


# ── ES / Milvus 索引清理 ─────────────────────────────────

async def _cleanup_indexed_data(doc_id: str, project_id: str):
    """删除文档时同步清理 ES 索引块与 Milvus 向量，防止残留孤儿 doc。

    孤儿 doc（索引有但文件/DB 记录无）会导致对话检索命中后引用跳转 404。
    """
    # ES 索引块
    try:
        from src.infrastructure.clients.es_client import ESClient, ESConfig

        es_client = ESClient(ESConfig(url=os.getenv("ES_URL", "http://localhost:9200")))
        if project_id:
            deleted = await es_client.delete_by_doc_id(project_id, doc_id)
            logger.info("ES 索引清理: doc_id=%s, project=%s, deleted=%d", doc_id, project_id, deleted)
        else:
            # project_id 未知时，扫描所有 project_*_docs 索引
            deleted = await _cleanup_es_all_projects(es_client, doc_id)
            logger.info("ES 索引清理（全项目扫描）: doc_id=%s, deleted=%d", doc_id, deleted)
    except Exception as e:
        logger.warning("ES 索引清理失败（不影响删除）: %s", e)

    # Milvus 向量
    try:
        from pymilvus import MilvusClient

        milvus_host = os.getenv("MILVUS_HOST", "localhost")
        milvus_port = os.getenv("MILVUS_PORT", "19530")
        client = MilvusClient(uri=f"http://{milvus_host}:{milvus_port}")
        client.delete(collection_name="text_child_chunks", filter=f'doc_id == "{doc_id}"')
        logger.info("Milvus 向量清理: doc_id=%s", doc_id)
    except Exception as e:
        logger.warning("Milvus 向量清理失败（不影响删除）: %s", e)


async def _cleanup_es_all_projects(es_client, doc_id: str) -> int:
    """扫描所有 project_*_docs 索引删除指定 doc 的块。"""
    from elasticsearch import Elasticsearch

    # 用同步客户端列出索引（es_client 内部是 AsyncElasticsearch，这里直接建同步客户端）
    es_sync = Elasticsearch([os.getenv("ES_URL", "http://localhost:9200")],
                            sniff_on_start=False, sniff_on_node_failure=False, request_timeout=10)
    try:
        indices = es_sync.cat.indices(format="json", request_timeout=10)
        total = 0
        for idx in indices:
            name = idx.get("index", "")
            if name.startswith("project_") and name.endswith("_docs"):
                resp = es_sync.delete_by_query(
                    index=name, body={"query": {"term": {"doc_id": doc_id}}},
                    conflicts="proceed", request_timeout=10,
                )
                total += resp.get("deleted", 0)
        return total
    finally:
        es_sync.close()


# ── 后台派发 Celery 任务链 ────────────────────────────────

async def _dispatch_pipeline(doc_id: str, pdf_path: str, project_id: str):
    """后台线程派发 Celery 任务链，避免 apply_async 阻塞上传响应。

    使用专用线程池 _pipeline_executor，与上传响应的 asyncio.to_thread 隔离，
    apply_async 阻塞（60s+）只占专用线程，不影响上传响应。
    """
    import asyncio
    loop = asyncio.get_running_loop()
    try:
        from src.tasks.chain_tasks import launch_document_pipeline
        chain_result_id = await loop.run_in_executor(
            _pipeline_executor, launch_document_pipeline, doc_id, pdf_path, project_id
        )
        await asyncio.to_thread(
            db.update_document_status, doc_id, "processing", 5.0, "Celery 任务已派发"
        )
        logger.info("Celery 任务链已派发: doc_id=%s, chain_id=%s", doc_id, chain_result_id)
    except Exception as exc:
        logger.warning("Celery 派发失败，使用同步处理: %s", exc)
        await _process_sync(doc_id, pdf_path, project_id)


# ── 同步处理（Celery 不可用时的 fallback）─────────────────

async def _process_sync(doc_id: str, pdf_path: str, project_id: str):
    """后台同步处理文档（parse → chunk → index），不阻塞上传响应。

    同样使用专用线程池 _pipeline_executor，避免 BGE-M3 加载（20s+）
    占用默认线程池、拖慢其他 API 请求。
    """
    import asyncio
    try:
        from src.tasks.chain_tasks import parse_pdf, chunk_document, index_document

        loop = asyncio.get_running_loop()

        logger.info("同步处理开始: doc_id=%s", doc_id)
        parse_result = await loop.run_in_executor(
            _pipeline_executor, parse_pdf, doc_id, pdf_path, project_id
        )
        logger.info("parse_pdf 完成: %d pages", parse_result.get("page_count", 0))

        chunk_result = await loop.run_in_executor(
            _pipeline_executor, chunk_document, parse_result, doc_id
        )
        logger.info("chunk_document 完成: %d parents", chunk_result.get("parent_count", 0))

        index_result = await loop.run_in_executor(
            _pipeline_executor, index_document, chunk_result, doc_id
        )
        logger.info("index_document 完成: ES=%d, Milvus=%d",
                    index_result.get("parent_chunks_indexed", 0),
                    index_result.get("child_chunks_indexed", 0))

        await asyncio.to_thread(
            db.update_document_status, doc_id, "completed", 100.0, "处理完成"
        )
        logger.info("同步处理完成: doc_id=%s", doc_id)
    except Exception as exc:
        logger.error("同步处理失败: doc_id=%s, error=%s", doc_id, exc)
        await asyncio.to_thread(
            db.update_document_status, doc_id, "failed", 0.0, f"处理失败: {str(exc)[:100]}"
        )


# ── 路由 ────────────────────────────────────────────────────


@router.get("")
async def list_documents(
    page_size: int = Query(default=20, ge=1, le=100),
    project_id: str = Query(default=""),
    user: CurrentUser = Depends(get_current_user),
):
    """List documents from SQLite, with real-time status from Redis."""
    import asyncio
    items, total = await asyncio.to_thread(db.list_documents, project_id, page_size)

    # 一次 MGET 批量读取所有文档状态（避免逐文档 round-trip）
    doc_ids = [doc.get("doc_id", "") for doc in items]
    status_map = await asyncio.to_thread(_read_doc_statuses_from_redis, doc_ids)

    enriched_items = []
    for doc in items:
        redis_status = status_map.get(doc.get("doc_id", ""))
        if redis_status:
            enriched = {**doc, **redis_status}
        else:
            enriched = doc
        enriched_items.append(enriched)

    return {
        "page": 1,
        "page_size": page_size,
        "total": total,
        "items": enriched_items,
    }


@router.post("/upload", response_model=DocumentUploadResponse)
async def upload_document(
    project_id: str = Query(..., description="Target project ID"),
    file: UploadFile = File(...),
    user: CurrentUser = Depends(get_current_user),
):
    """Upload PDF document — persist to SQLite + disk, dispatch processing."""
    if file.content_type != "application/pdf":
        raise HTTPException(status_code=400, detail="PDF files only")
    content = await file.read()
    if len(content) > 100 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="File too large (>100MB)")

    doc_id = _generate_doc_id()
    task_chain_id = _generate_task_chain_id()
    import asyncio

    # 保存 PDF 文件到磁盘
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    pdf_path = os.path.join(UPLOAD_DIR, f"{doc_id}.pdf")
    with open(pdf_path, "wb") as f:
        f.write(content)
    logger.info("PDF 已保存: %s (%d bytes)", pdf_path, len(content))

    # 持久化到 SQLite
    await asyncio.to_thread(
        db.create_document,
        doc_id, project_id,
        file.filename or "untitled.pdf",
        len(content), task_chain_id, "processing",
    )

    # 后台派发 Celery 任务链（不阻塞上传响应）
    asyncio.create_task(_dispatch_pipeline(doc_id, pdf_path, project_id))

    return DocumentUploadResponse(
        doc_id=doc_id,
        task_chain_id=task_chain_id,
        fingerprint=f"sha256:{uuid.uuid4().hex[:16]}",
        status="processing",
    )


@router.get("/{doc_id}/file")
async def download_document_file(
    doc_id: str,
    user: CurrentUser = Depends(get_current_user),
):
    """Download the original PDF file for viewing."""
    pdf_path = os.path.join(UPLOAD_DIR, f"{doc_id}.pdf")

    if not os.path.exists(pdf_path):
        raise HTTPException(status_code=404, detail=f"PDF file not found: {doc_id}")

    # 从 DB 获取文件名
    doc = db.get_document(doc_id)
    filename = doc["filename"] if doc else "untitled.pdf"

    # RFC 5987 编码中文文件名
    from urllib.parse import quote
    safe_filename = quote(filename, safe="")
    return FileResponse(
        path=pdf_path,
        media_type="application/pdf",
        filename=filename,
        headers={
            "Content-Disposition": f"inline; filename*=UTF-8''{safe_filename}",
        },
    )


@router.get("/{doc_id}/status", response_model=DocumentStatusResponse)
async def get_document_status(
    doc_id: str,
    user: CurrentUser = Depends(get_current_user),
):
    """Get document processing status — Redis real-time, DB fallback."""
    import asyncio

    # 优先 Redis（Celery worker 实时写入）
    try:
        redis_status = await asyncio.to_thread(_read_doc_status_from_redis, doc_id)
        if redis_status:
            return DocumentStatusResponse(
                doc_id=doc_id,
                status=redis_status.get("status", "unknown"),
                progress_pct=redis_status.get("progress_pct", 0.0),
                current_stage=redis_status.get("current_stage", ""),
            )
    except Exception:
        pass

    # DB fallback
    doc = db.get_document(doc_id)
    if doc:
        return DocumentStatusResponse(
            doc_id=doc_id,
            status=doc.get("status", "unknown"),
            progress_pct=doc.get("progress_pct", 0.0),
            current_stage=doc.get("current_stage", "等待处理"),
        )

    return DocumentStatusResponse(
        doc_id=doc_id,
        status="unknown",
        progress_pct=0.0,
        current_stage="文档不存在",
    )


@router.delete("/{doc_id}")
async def delete_document(
    doc_id: str,
    user: CurrentUser = Depends(get_current_user),
):
    """Delete a document — remove from DB, disk, Redis, and ES/Milvus indexes."""
    import asyncio

    # 删除前先取 project_id（用于定位 ES 索引）
    doc_meta = db.get_document(doc_id)
    project_id = doc_meta.get("project_id", "") if doc_meta else ""

    removed = await asyncio.to_thread(db.delete_document, doc_id)

    # 删除磁盘文件
    pdf_path = os.path.join(UPLOAD_DIR, f"{doc_id}.pdf")
    if os.path.exists(pdf_path):
        os.remove(pdf_path)
        logger.info("PDF 文件已删除: %s", pdf_path)

    # 清理 Redis 状态（复用全局连接）
    try:
        _get_redis().delete(f"doc_status:{doc_id}")
    except Exception:
        pass

    # [修复] 同步清理 ES 索引块 + Milvus 向量。
    # 此前删除只清 DB/磁盘/Redis，导致已删除文档的索引残留，
    # 对话检索命中残留孤儿 doc → 引用跳转 404（对比功能不受影响）。
    await _cleanup_indexed_data(doc_id, project_id)

    return {"status": "soft_deleted" if removed else "not_found", "doc_id": doc_id}
