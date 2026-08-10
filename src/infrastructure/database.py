"""
SQLite 持久化存储（替代内存 dict）

提供 projects / documents 两张表的 CRUD 操作。
使用 Python 内置 sqlite3，无需额外依赖。
所有操作同步执行，由调用方通过 asyncio.to_thread 包装。
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from datetime import datetime

DB_PATH = os.path.join(os.path.dirname(__file__), "..", "..", "data", "store.db")

# 线程本地连接
_local = threading.local()

_initialized = False


def _get_conn() -> sqlite3.Connection:
    """获取线程本地 SQLite 连接（自动建表）。"""
    global _initialized
    conn = getattr(_local, "conn", None)
    if conn is None:
        os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
        conn = sqlite3.connect(DB_PATH, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        _local.conn = conn

    if not _initialized:
        _initialized = True
        _create_tables(conn)
        _seed_demo_data(conn)

    return conn


def _create_tables(conn: sqlite3.Connection):
    """创建表结构。"""
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS projects (
            project_id   TEXT PRIMARY KEY,
            name         TEXT NOT NULL,
            owner        TEXT NOT NULL DEFAULT '',
            status       TEXT NOT NULL DEFAULT 'active',
            member_count INTEGER NOT NULL DEFAULT 1,
            document_count INTEGER NOT NULL DEFAULT 0,
            created_at   TEXT NOT NULL,
            updated_at   TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS documents (
            doc_id        TEXT PRIMARY KEY,
            project_id    TEXT NOT NULL,
            filename      TEXT NOT NULL,
            file_size     INTEGER NOT NULL DEFAULT 0,
            status        TEXT NOT NULL DEFAULT 'processing',
            progress_pct  REAL NOT NULL DEFAULT 0.0,
            current_stage TEXT NOT NULL DEFAULT '等待处理',
            task_chain_id TEXT NOT NULL DEFAULT '',
            created_at    TEXT NOT NULL,
            updated_at    TEXT NOT NULL,
            FOREIGN KEY (project_id) REFERENCES projects(project_id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_docs_project ON documents(project_id);

        CREATE TABLE IF NOT EXISTS financial_kpis (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            metric_key  TEXT NOT NULL,
            metric_name TEXT NOT NULL,
            fiscal_year INTEGER NOT NULL,
            quarter     INTEGER,
            period      TEXT NOT NULL DEFAULT 'current',
            value       REAL NOT NULL,
            doc_id      TEXT NOT NULL,
            page_num    INTEGER NOT NULL DEFAULT 0
        );
        CREATE INDEX IF NOT EXISTS idx_kpi_metric ON financial_kpis(metric_key);
        CREATE INDEX IF NOT EXISTS idx_kpi_year ON financial_kpis(fiscal_year);
    """)
    conn.commit()


def _seed_demo_data(conn: sqlite3.Connection):
    """首次运行时自动创建演示项目。"""
    count = conn.execute("SELECT COUNT(*) FROM projects").fetchone()[0]
    if count > 0:
        return  # 已有数据，跳过

    now = datetime.utcnow().isoformat()
    demo_projects = [
        ("demo-1", "演示项目 - 科技财报", "admin-001", now, now),
        ("demo-2", "演示项目 - 券商研报", "admin-001", now, now),
    ]
    conn.executemany(
        "INSERT INTO projects (project_id, name, owner, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
        demo_projects,
    )
    conn.commit()


# ═══════════════════════════════════════════════════════════
# Projects CRUD
# ═══════════════════════════════════════════════════════════

def list_projects(user_id: str, project_ids: list[str]) -> list[dict]:
    """列出用户可见的项目。"""
    conn = _get_conn()
    if project_ids:
        placeholders = ",".join("?" * len(project_ids))
        rows = conn.execute(
            f"SELECT * FROM projects WHERE owner = ? OR project_id IN ({placeholders}) ORDER BY created_at DESC",
            [user_id] + project_ids,
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM projects WHERE owner = ? ORDER BY created_at DESC",
            (user_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def get_project(project_id: str) -> dict | None:
    """获取单个项目。"""
    conn = _get_conn()
    row = conn.execute("SELECT * FROM projects WHERE project_id = ?", (project_id,)).fetchone()
    return dict(row) if row else None


def create_project(project_id: str, name: str, owner: str) -> dict:
    """创建新项目。"""
    conn = _get_conn()
    now = datetime.utcnow().isoformat()
    conn.execute(
        "INSERT INTO projects (project_id, name, owner, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
        (project_id, name, owner, now, now),
    )
    conn.commit()
    return get_project(project_id)


def delete_project(project_id: str) -> bool:
    """删除项目及其文档。"""
    conn = _get_conn()
    conn.execute("DELETE FROM documents WHERE project_id = ?", (project_id,))
    conn.execute("DELETE FROM projects WHERE project_id = ?", (project_id,))
    conn.commit()
    return True


def update_project_doc_count(project_id: str):
    """同步项目的文档计数。"""
    conn = _get_conn()
    count = conn.execute(
        "SELECT COUNT(*) FROM documents WHERE project_id = ?", (project_id,)
    ).fetchone()[0]
    conn.execute(
        "UPDATE projects SET document_count = ?, updated_at = ? WHERE project_id = ?",
        (count, datetime.utcnow().isoformat(), project_id),
    )
    conn.commit()


# ═══════════════════════════════════════════════════════════
# Documents CRUD
# ═══════════════════════════════════════════════════════════

def list_documents(project_id: str, page_size: int = 20) -> tuple[list[dict], int]:
    """列出项目下的文档，返回 (items, total_count)。"""
    conn = _get_conn()
    total = conn.execute(
        "SELECT COUNT(*) FROM documents WHERE project_id = ?", (project_id,)
    ).fetchone()[0]
    rows = conn.execute(
        "SELECT * FROM documents WHERE project_id = ? ORDER BY created_at DESC LIMIT ?",
        (project_id, page_size),
    ).fetchall()
    return [dict(r) for r in rows], total


def get_document(doc_id: str) -> dict | None:
    """获取单个文档。"""
    conn = _get_conn()
    row = conn.execute("SELECT * FROM documents WHERE doc_id = ?", (doc_id,)).fetchone()
    return dict(row) if row else None


def create_document(
    doc_id: str,
    project_id: str,
    filename: str,
    file_size: int,
    task_chain_id: str,
    status: str = "processing",
) -> dict:
    """创建新文档记录。"""
    conn = _get_conn()
    now = datetime.utcnow().isoformat()
    conn.execute(
        """INSERT INTO documents
           (doc_id, project_id, filename, file_size, status, task_chain_id, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (doc_id, project_id, filename, file_size, status, task_chain_id, now, now),
    )
    conn.commit()
    update_project_doc_count(project_id)
    return get_document(doc_id)


def delete_document(doc_id: str) -> bool:
    """删除文档记录。"""
    conn = _get_conn()
    row = conn.execute("SELECT project_id FROM documents WHERE doc_id = ?", (doc_id,)).fetchone()
    if row:
        project_id = row["project_id"]
        conn.execute("DELETE FROM documents WHERE doc_id = ?", (doc_id,))
        conn.commit()
        update_project_doc_count(project_id)
        return True
    return False


def update_document_status(doc_id: str, status: str, progress_pct: float, current_stage: str):
    """更新文档处理状态。"""
    conn = _get_conn()
    conn.execute(
        "UPDATE documents SET status = ?, progress_pct = ?, current_stage = ?, updated_at = ? WHERE doc_id = ?",
        (status, progress_pct, current_stage, datetime.utcnow().isoformat(), doc_id),
    )
    conn.commit()


# ═══════════════════════════════════════════════════════════
# 财务 KPI 结构化存储
# ═══════════════════════════════════════════════════════════

def save_kpis(kpi_list: list[dict]) -> int:
    """批量保存 KPI 三元组（先删同文档旧数据再插入，保证幂等）。"""
    if not kpi_list:
        return 0
    conn = _get_conn()
    doc_ids = {k.get("doc_id") for k in kpi_list if k.get("doc_id")}
    for did in doc_ids:
        conn.execute("DELETE FROM financial_kpis WHERE doc_id = ?", (did,))
    conn.executemany(
        """INSERT INTO financial_kpis
           (metric_key, metric_name, fiscal_year, quarter, period, value, doc_id, page_num)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        [
            (
                k.get("metric_key", ""),
                k.get("metric_name", ""),
                k.get("fiscal_year", 0),
                k.get("quarter"),
                k.get("period", "current"),
                k.get("value", 0.0),
                k.get("doc_id", ""),
                k.get("page", 0),
            )
            for k in kpi_list
        ],
    )
    conn.commit()
    return len(kpi_list)


def query_kpis(metric_key: str | None = None, limit: int = 100) -> list[dict]:
    """按指标查询全部 KPI（跨文档/跨年份）。"""
    conn = _get_conn()
    if metric_key:
        rows = conn.execute(
            "SELECT * FROM financial_kpis WHERE metric_key = ? ORDER BY fiscal_year DESC, quarter, id LIMIT ?",
            (metric_key, limit),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM financial_kpis ORDER BY metric_key, fiscal_year DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]
