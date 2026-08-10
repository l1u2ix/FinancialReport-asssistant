"""
认证路由

POST /api/v1/auth/login — 登录获取 Token（JSON body）
POST /api/v1/auth/refresh — 刷新 Token
POST /api/v1/auth/logout — 登出
"""

from __future__ import annotations

from pydantic import BaseModel

from fastapi import APIRouter, HTTPException

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


class LoginRequest(BaseModel):
    username: str
    password: str


class RefreshRequest(BaseModel):
    refresh_token: str


@router.post("/login")
async def login(req: LoginRequest):
    """用户登录 → 返回 access_token + refresh_token"""
    if req.username == "admin" and req.password == "admin":
        from src.api.auth import _jwt_manager, CurrentUser
        if _jwt_manager is None:
            from src.api.auth import init_auth
            init_auth()
        user = CurrentUser(
            user_id="admin-001",
            username="admin",
            role="admin",
            project_ids=["demo-1", "demo-2"],
            permissions=["read", "write", "admin"],
        )
        access_token = _jwt_manager.create_access_token(user)
        refresh_token = _jwt_manager.create_refresh_token(user.user_id)
        return {
            "access_token": access_token,
            "refresh_token": refresh_token,
            "token_type": "bearer",
            "expires_in": 86400,
        }
    raise HTTPException(status_code=401, detail="用户名或密码错误")


@router.post("/refresh")
async def refresh_token(req: RefreshRequest):
    """刷新 Access Token"""
    from src.api.auth import _jwt_manager
    if _jwt_manager is None:
        from src.api.auth import init_auth
        init_auth()
    # Verify the refresh token and issue a new access token
    try:
        user = _jwt_manager.verify(req.refresh_token)
        return {
            "access_token": _jwt_manager.create_access_token(user),
            "token_type": "bearer",
            "expires_in": 86400,
        }
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid refresh token")


@router.post("/logout")
async def logout():
    """登出（客户端丢弃 Token）"""
    return {"message": "已登出"}