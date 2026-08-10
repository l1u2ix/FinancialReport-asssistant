"""
对话问答路由 — 完整 RAG 链路（LLD §5 + §8）

链路：
  P2 查询改写 → RetrievalEngine [缓存→P1意图→ES+Milvus双路→RRF融合]
  → PromptContextBuilder P6 XML 上下文 → PromptManager 模板渲染
  → DeepSeekClient (Ollama) → SSE 流式输出 + 引用

POST /api/v1/chat/query — JSON 响应（默认）/ SSE 流式响应（Accept: text/event-stream）
"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from typing import AsyncIterator

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse

from src.api.auth import CurrentUser, get_current_user
from src.schemas.api_schemas import ChatQueryRequest, ChatQueryResponse

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/chat", tags=["chat"])

# ── Session 存储（dev，生产用 Redis）────────────────────
_sessions: dict[str, dict] = {}
_messages: dict[str, list[dict]] = {}

# ── RAG 管线单例 ─────────────────────────────────────────
_pipeline = None


def _get_pipeline():
    global _pipeline
    if _pipeline is None:
        from src.domain.services.rag_pipeline import RAGPipeline
        _pipeline = RAGPipeline()
    return _pipeline


# ═══════════════════════════════════════════════════════════
# Session 管理
# ═══════════════════════════════════════════════════════════

@router.get("/sessions")
async def list_sessions(user: CurrentUser = Depends(get_current_user)):
    """List chat sessions for current user."""
    user_sessions = [
        {"session_id": sid, **s}
        for sid, s in _sessions.items()
        if s.get("user_id") == user.user_id
    ]
    if not user_sessions:
        return {"sessions": [{"session_id": "demo", "title": "Default Chat", "created_at": "2026-07-30T00:00:00", "message_count": 0}]}
    return {"sessions": user_sessions}


@router.post("/sessions")
async def create_session(user: CurrentUser = Depends(get_current_user)):
    """Create a new chat session."""
    sid = f"sess_{uuid.uuid4().hex[:12]}"
    _sessions[sid] = {"user_id": user.user_id, "title": "New Chat", "created_at": "2026-07-30T00:00:00", "message_count": 0}
    _messages[sid] = []
    return {"session_id": sid, "title": "New Chat", "created_at": "2026-07-30T00:00:00", "message_count": 0}


@router.delete("/sessions/{session_id}")
async def delete_session(session_id: str, user: CurrentUser = Depends(get_current_user)):
    """Delete a chat session."""
    _sessions.pop(session_id, None)
    _messages.pop(session_id, None)
    return {"status": "deleted", "session_id": session_id}


@router.get("/sessions/{session_id}/messages")
async def get_messages(session_id: str, user: CurrentUser = Depends(get_current_user)):
    """Get messages for a session."""
    msgs = _messages.get(session_id, [])
    return {"messages": msgs, "session_id": session_id}


# ═══════════════════════════════════════════════════════════
# 问答入口
# ═══════════════════════════════════════════════════════════

@router.post("/sessions/{session_id}/stream")
async def stream_chat(session_id: str, request: Request, user: CurrentUser = Depends(get_current_user)):
    """SSE streaming chat endpoint."""
    body = await request.json()
    question = body.get("question", "")
    project_id = body.get("project_id", "")

    if not _messages.get(session_id):
        _messages[session_id] = []
    _messages[session_id].append({"role": "user", "content": question})

    return StreamingResponse(
        _sse_chat_stream(question, project_id, session_id),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
    )


@router.post("/query")
async def chat_query(
    req: ChatQueryRequest,
    request: Request,
    user: CurrentUser = Depends(get_current_user),
):
    """问答接口：默认 JSON 响应；Accept: text/event-stream → SSE 流式。"""
    if user.role != "admin" and req.project_id not in (user.project_ids or []):
        raise HTTPException(status_code=403, detail=f"Cannot access project {req.project_id}")

    accept_header = request.headers.get("accept", "")

    if "text/event-stream" in accept_header:
        if not _messages.get(req.session_id):
            _messages[req.session_id] = []
        _messages[req.session_id].append({"role": "user", "content": req.question})

        return StreamingResponse(
            _sse_chat_stream(req.question, req.project_id, req.session_id),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    # 默认 JSON 响应
    return await _chat_json(req.question, req.project_id, req.session_id)


# ═══════════════════════════════════════════════════════════
# 完整链路
# ═══════════════════════════════════════════════════════════

async def _run_pipeline(question: str, project_id: str, session_id: str):
    """执行完整 RAG 链路，返回 (candidates, system_prompt, user_prompt, citations)。"""
    pipeline = _get_pipeline()
    history = _messages.get(session_id, [])[:-1]  # 排除刚添加的用户消息

    # ① P2 查询改写（有历史才调用）
    query = await pipeline.rewrite_query(question, history, session_id)

    # ② 检索（P1 意图 → ES+Milvus 双路 → RRF 融合 → 缓存）
    candidates, intent, cache_hit, retrieval_latency = await pipeline.retrieve(
        query, project_id, session_id
    )

    if not candidates:
        return [], "", "", [], retrieval_latency

    # ③ 提示词构建（P6）
    system_prompt, user_prompt = pipeline.build_prompt(query, candidates, history, session_id)

    # ④ 引用构建
    citations = pipeline.build_citations(candidates)

    return candidates, system_prompt, user_prompt, citations, retrieval_latency


# ═══════════════════════════════════════════════════════════
# JSON 响应
# ═══════════════════════════════════════════════════════════

async def _chat_json(question: str, project_id: str, session_id: str) -> ChatQueryResponse:
    """JSON 格式问答。"""
    import time
    t0 = time.monotonic()

    candidates, system_prompt, user_prompt, citations, retrieval_latency = await _run_pipeline(
        question, project_id, session_id
    )

    if not candidates:
        no_result = "未找到相关文档内容。请先上传财报 PDF 文件，系统将自动解析并建立索引。"
        _messages.setdefault(session_id, []).append({"role": "assistant", "content": no_result})
        return ChatQueryResponse(
            answer=no_result, citations=[], intent="factual",
            retrieval_latency_ms=retrieval_latency, llm_latency_ms=0,
            total_latency_ms=(time.monotonic() - t0) * 1000, cache_hit=False,
        )

    # ⑤ LLM 推理
    full_prompt = _merge_prompt(system_prompt, user_prompt)
    try:
        answer, llm_latency = await _get_pipeline().generate(full_prompt)
    except Exception as e:
        logger.error("LLM 调用失败: %s", e)
        answer = _fallback_answer(question, candidates)
        llm_latency = 0.0

    # 保存消息
    # [修复] 将引用一并存入消息历史（pydantic v2 model_dump）。
    # 此前只存 content，切换会话后 getMessages 拉回的消息无 citations，
    # 前端 findCitationByIndex 查不到 → 上标引用点不开。
    _messages.setdefault(session_id, []).append({
        "role": "assistant",
        "content": answer,
        "citations": [c.model_dump() for c in citations],
    })

    return ChatQueryResponse(
        answer=answer, citations=citations, intent="factual",
        retrieval_latency_ms=retrieval_latency, llm_latency_ms=llm_latency,
        total_latency_ms=(time.monotonic() - t0) * 1000, cache_hit=False,
    )


# ═══════════════════════════════════════════════════════════
# SSE 流式响应
# ═══════════════════════════════════════════════════════════

async def _sse_chat_stream(question: str, project_id: str, session_id: str) -> AsyncIterator[str]:
    """SSE 流式问答。"""
    pipeline = _get_pipeline()

    candidates, system_prompt, user_prompt, citations, retrieval_latency = await _run_pipeline(
        question, project_id, session_id
    )

    if not candidates:
        no_result = "未找到相关文档内容。请先上传财报 PDF 文件。"
        for char in no_result:
            yield f"data: {json.dumps({'type': 'token', 'content': char}, ensure_ascii=False)}\n\n"
            await asyncio.sleep(0.01)
        yield f"data: {json.dumps({'type': 'done', 'message_id': f'msg_{uuid.uuid4().hex[:12]}'})}\n\n"
        return

    # 先发送引用（LLM 回答中的 [^N] 需要对应引用列表）
    for cit in citations:
        yield f"data: {json.dumps({'type': 'citation', 'index': cit.index, 'doc_id': cit.doc_id, 'doc_name': cit.doc_title, 'page': cit.page_num, 'snippet': cit.snippet}, ensure_ascii=False)}\n\n"

    # ⑤ LLM 流式推理（累积真实回答，供下一轮对话历史使用）
    full_prompt = _merge_prompt(system_prompt, user_prompt)
    answer_parts: list[str] = []
    try:
        async for token in pipeline.generate_stream(full_prompt):
            if token:
                answer_parts.append(token)
                yield f"data: {json.dumps({'type': 'token', 'content': token}, ensure_ascii=False)}\n\n"
    except Exception as e:
        logger.error("LLM 流式调用失败: %s", e)
        fallback = _fallback_answer(question, candidates)
        answer_parts = [fallback]
        for char in fallback:
            yield f"data: {json.dumps({'type': 'token', 'content': char}, ensure_ascii=False)}\n\n"
            await asyncio.sleep(0.01)

    msg_id = f"msg_{uuid.uuid4().hex[:12]}"
    yield f"data: {json.dumps({'type': 'done', 'message_id': msg_id})}\n\n"

    # [修复] 保存真实回答而非 "[streamed]" 占位符，避免污染下一轮对话历史
    answer = "".join(answer_parts)
    # [修复] 将引用一并存入消息历史（pydantic v2 model_dump）。
    # 此前只存 content，切换会话后 getMessages 拉回的消息无 citations，
    # 前端 findCitationByIndex 查不到 → 上标引用点不开。
    _messages.setdefault(session_id, []).append({
        "role": "assistant",
        "content": answer,
        "citations": [c.model_dump() for c in citations],
    })


# ═══════════════════════════════════════════════════════════
# 工具函数
# ═══════════════════════════════════════════════════════════

def _merge_prompt(system: str, user: str) -> str:
    """合并 system + user prompt（DeepSeekClient 仅接受单条 user content）。"""
    if system:
        return f"{system}\n\n{user}"
    return user


def _fallback_answer(question: str, candidates: list) -> str:
    """LLM 不可用时，从检索结果直接拼接回答。"""
    parts = [f"根据检索到的财报内容，关于「{question}」：\n"]
    for i, c in enumerate(candidates[:5]):
        text = (c.content or "")[:400]
        page = c.metadata.get("page_num", "?")
        parts.append(f"\n[^ {i+1}] (第{page}页) {text}...")
    parts.append(f"\n\n共找到 {len(candidates)} 个相关片段，建议补充上传更多财报文件以获得完整分析。")
    return "\n".join(parts)
