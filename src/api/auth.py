"""
JWT 认证 + RBAC 授权（LLD §10.1）

认证流程：Bearer Token → JWT 验证 → CurrentUser 注入
项目隔离：verify_project_access 校验 project_id ∈ user.project_ids
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Optional

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer


# ── 配置 ──


@dataclass
class AuthConfig:
    secret_key: str  # ${SECRET_KEY}
    access_token_ttl_s: int = 86400  # 24h
    refresh_token_ttl_s: int = 604800  # 7d
    algorithm: str = "HS256"


# ── 用户模型 ──


class UserRole:
    ADMIN = "admin"
    PM = "project_manager"
    ANALYST = "analyst"
    VIEWER = "viewer"


@dataclass
class CurrentUser:
    user_id: str
    username: str = ""
    role: str = UserRole.VIEWER
    project_ids: list[str] = field(default_factory=list)
    permissions: list[str] = field(default_factory=list)


# ── JWT 管理器 ──


class JWTManager:
    """JWT Token 签发与验证"""

    def __init__(self, config: AuthConfig) -> None:
        self._cfg = config

    def create_access_token(self, user: CurrentUser) -> str:
        payload = {
            "sub": user.user_id,
            "username": user.username,
            "role": user.role,
            "project_ids": user.project_ids,
            "permissions": user.permissions,
            "iat": int(time.time()),
            "exp": int(time.time()) + self._cfg.access_token_ttl_s,
            "type": "access",
        }
        return jwt.encode(payload, self._cfg.secret_key, algorithm=self._cfg.algorithm)

    def create_refresh_token(self, user_id: str) -> str:
        payload = {
            "sub": user_id,
            "iat": int(time.time()),
            "exp": int(time.time()) + self._cfg.refresh_token_ttl_s,
            "type": "refresh",
        }
        return jwt.encode(payload, self._cfg.secret_key, algorithm=self._cfg.algorithm)

    def verify(self, token: str) -> CurrentUser:
        """验证 Token 并返回用户上下文"""
        try:
            payload = jwt.decode(
                token,
                self._cfg.secret_key,
                algorithms=[self._cfg.algorithm],
                options={"require": ["exp", "sub", "type"]},
            )
            if payload.get("type") != "access":
                raise HTTPException(status_code=401, detail="Token 类型错误，请使用 Access Token")
            return CurrentUser(
                user_id=payload["sub"],
                username=payload.get("username", ""),
                role=payload.get("role", UserRole.VIEWER),
                project_ids=payload.get("project_ids", []),
                permissions=payload.get("permissions", []),
            )
        except jwt.ExpiredSignatureError:
            raise HTTPException(status_code=401, detail="Token 已过期")
        except jwt.InvalidTokenError as e:
            raise HTTPException(status_code=401, detail=f"Token 无效: {e}")


# ── FastAPI 依赖注入 ──

_bearer_scheme = HTTPBearer(auto_error=False)
_jwt_manager: Optional[JWTManager] = None


def init_auth(config: AuthConfig | None = None) -> None:
    global _jwt_manager
    if config is None:
        import os
        config = AuthConfig(
            secret_key=os.getenv("SECRET_KEY", "dev-secret-key-change-in-production-32chars"),
        )
    _jwt_manager = JWTManager(config)


# Auto-initialize on module import (dev fallback)
if _jwt_manager is None:
    init_auth()


async def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_bearer_scheme),
) -> CurrentUser:
    """从 Authorization Header 提取当前用户。缺少 Header → 401"""
    if credentials is None:
        raise HTTPException(status_code=401, detail="缺少 Authorization Header")
    if _jwt_manager is None:
        raise HTTPException(status_code=500, detail="Auth 未初始化")
    return _jwt_manager.verify(credentials.credentials)


async def verify_project_access(
    project_id: str,
    user: CurrentUser = Depends(get_current_user),
) -> str:
    """校验用户对指定项目的访问权限（ADMIN 跳过检查）→ 403"""
    if user.role == UserRole.ADMIN:
        return project_id
    if project_id not in user.project_ids:
        raise HTTPException(
            status_code=403,
            detail=f"无权访问项目 {project_id}",
        )
    return project_id
