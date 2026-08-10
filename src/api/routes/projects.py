"""Project management routes — CRUD /api/v1/projects"""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel

from fastapi import APIRouter, Depends

from src.api.auth import CurrentUser, get_current_user
from src.infrastructure import database as db

router = APIRouter(prefix="/api/v1/projects", tags=["projects"])


class CreateProjectRequest(BaseModel):
    name: str


def _generate_id() -> str:
    return f"proj_{uuid.uuid4().hex[:8]}"


@router.get("")
async def list_projects(user: CurrentUser = Depends(get_current_user)):
    """List projects for current user (from SQLite)."""
    import asyncio
    items = await asyncio.to_thread(
        db.list_projects, user.user_id, user.project_ids or []
    )
    return {"projects": items, "total": len(items)}


@router.post("")
async def create_project(
    req: CreateProjectRequest,
    user: CurrentUser = Depends(get_current_user),
):
    """Create a new project (persisted to SQLite)."""
    import asyncio
    pid = _generate_id()
    project = await asyncio.to_thread(db.create_project, pid, req.name, user.user_id)
    return project


@router.get("/{project_id}")
async def get_project(
    project_id: str,
    user: CurrentUser = Depends(get_current_user),
):
    """Get project details by ID."""
    import asyncio
    p = await asyncio.to_thread(db.get_project, project_id)
    if p is None:
        return {"project_id": project_id, "name": project_id, "member_count": 0}
    return p


@router.delete("/{project_id}")
async def delete_project(
    project_id: str,
    user: CurrentUser = Depends(get_current_user),
):
    """Delete a project and its documents."""
    import asyncio
    await asyncio.to_thread(db.delete_project, project_id)
    return {"status": "deleted", "project_id": project_id}
