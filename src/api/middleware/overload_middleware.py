"""
过载保护中间件（LLD §10.4）

插入顺序：CORS → Overload → Auth → Router
触发条件：系统内存>90% 阻断上传 | GPU显存>5500MB 紧急卸载
"""

from __future__ import annotations

import time
from typing import Any

import psutil
from fastapi import HTTPException, Request, Response
from starlette.middleware.base import BaseHTTPMiddleware


class OverloadMiddleware(BaseHTTPMiddleware):
    """请求级过载保护中间件"""

    def __init__(self, app, config: dict | None = None, gpu_manager=None, cache_manager=None) -> None:
        super().__init__(app)
        self._cfg = config or {}
        overload_cfg = self._cfg.get("overload", {})
        self._memory_pct = overload_cfg.get("system_memory_pct", 0.90)
        self._gpu_vram_mb = overload_cfg.get("gpu_vram_mb", 5500)
        self._gpu = gpu_manager
        self._cache = cache_manager
        self._sample_interval_s = self._cfg.get("monitoring", {}).get("sampling_interval_s", 30)
        self._last_sample_time: float = 0.0
        self._cached_status: dict[str, Any] = {}

    async def dispatch(self, request: Request, call_next) -> Response:
        # WebSocket 升级请求不检查
        if request.scope.get("type") == "websocket":
            return await call_next(request)

        status = await self._sample_resources()

        # ── 阻断级保护：系统内存 > 90% ──
        if status.get("memory_pct", 0) > self._memory_pct:
            if request.url.path.endswith("/documents/upload") and request.method == "POST":
                raise HTTPException(
                    status_code=503,
                    detail="系统内存不足，暂停新文档上传。请稍后重试。",
                )

        # ── GPU 过载 ──
        if status.get("gpu_vram_mb", 0) > self._gpu_vram_mb:
            if self._gpu:
                try:
                    await self._gpu.check_overload()
                except Exception:
                    pass
            response = await call_next(request)
            response.headers["X-GPU-Overloaded"] = "true"
            return response

        # ── 降级级保护 ──
        if status.get("memory_pct", 0) > self._memory_pct * 0.9:
            if self._cache:
                try:
                    await self._cache.invalidate_project_recall("")
                except Exception:
                    pass

        return await call_next(request)

    async def _sample_resources(self) -> dict[str, Any]:
        """采样系统资源（间隔缓存，避免每次请求都调用）"""
        now = time.monotonic()
        if now - self._last_sample_time < self._sample_interval_s:
            return self._cached_status

        self._last_sample_time = now
        try:
            mem = psutil.virtual_memory()
            self._cached_status = {
                "memory_pct": mem.percent / 100.0,
                "memory_used_gb": mem.used / (1024**3),
                "gpu_vram_mb": self._gpu.used_mb() if self._gpu else 0.0,
                "disk_free_gb": psutil.disk_usage("D:").free / (1024**3),
            }
        except Exception:
            self._cached_status = {
                "memory_pct": 0.0,
                "gpu_vram_mb": 0.0,
                "disk_free_gb": 99.0,
            }
        return self._cached_status
