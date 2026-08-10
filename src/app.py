"""
Celery + FastAPI 统一入口模块。

用法：
  celery -A src.app:celery_app worker --concurrency=1 -Q celery --loglevel=INFO
  uvicorn src.app:fastapi_app --host 127.0.0.1 --port 8000
"""

from __future__ import annotations

import os
from pathlib import Path

from celery import Celery
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

# ── 启动前加载 .env ──────────────────────────────────────────
# 必须在 import 路由/task 之前执行：auth.py(读取 SECRET_KEY)、celery_config.py、
# documents/hybrid_retriever/chain_tasks(读取 ES_URL/REDIS_URL 等) 都在模块
# import 时通过 os.getenv() 读取环境变量，若此处不先加载 .env，
# 这些变量将全部落到代码默认值（此前 JWT_SECRET_KEY 与 SECRET_KEY 命名不一致，
# 导致 SECRET_KEY 一直使用硬编码默认值）。
# 语义与 rag_pipeline._load_dotenv 一致：已存在的环境变量优先，不覆盖。
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
try:
    from dotenv import load_dotenv
    load_dotenv(_PROJECT_ROOT / ".env")
except ImportError:
    # 极简回退：KEY=VALUE 逐行解析（与 rag_pipeline._load_dotenv 保持一致）
    try:
        with open(_PROJECT_ROOT / ".env", encoding="utf-8") as _f:
            for _line in _f:
                _line = _line.strip()
                if _line and not _line.startswith("#") and "=" in _line:
                    _k, _v = _line.split("=", 1)
                    os.environ.setdefault(_k.strip(), _v.strip())
    except Exception:
        pass

# ═══════════════════════════════════════════════════════════
# Celery App
# ═══════════════════════════════════════════════════════════

celery_app = Celery("financial_report")
celery_app.config_from_object("src.config.celery_config")

# 自动发现任务 — 显式导入确保 shared_task 绑定到 celery_app
import src.tasks.chain_tasks      # noqa: F401  parse_pdf / chunk_document / index_document
import src.tasks.cleanup_tasks    # noqa: F401  cleanup_deleted
import src.tasks.admin_repair     # noqa: F401  admin_repair

celery_app.autodiscover_tasks(["src.tasks"])

# ═══════════════════════════════════════════════════════════
# FastAPI App
# ═══════════════════════════════════════════════════════════

from src.api.lifespan import lifespan

fastapi_app = FastAPI(
    title="FinancialReport-Assistant",
    version="0.1.0",
    description="企业级财报/研报深度分析中台",
    redirect_slashes=False,  # prevent 307 redirects that bypass Vite proxy
    lifespan=lifespan,
)

# CORS — allow all origins in dev (Vite proxy handles routing)
fastapi_app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"https?://(localhost|127\.0\.0\.1)(:\d+)?",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 注册路由
from src.api.routes import documents, chat, projects, auth_routes, admin
from src.api.ws import document_progress

fastapi_app.include_router(documents.router)
fastapi_app.include_router(chat.router)
fastapi_app.include_router(projects.router)
fastapi_app.include_router(auth_routes.router)
fastapi_app.include_router(admin.router)
fastapi_app.include_router(document_progress.router)


@fastapi_app.get("/")
async def root():
    return {"service": "FinancialReport-Assistant", "version": "0.1.0", "status": "running"}
