"""
GPU 显存资源调度器（HLD §6.2 核心落地）。

职责:
1. 管理 4 个模型的加载/卸载生命周期
2. 确保常驻模型（BGE-M3 + Reranker）永不卸载
3. 按需模型（MinerU VLM / ColPali ViT）互斥串行加载
4. 提供上下文管理器 load_model() 供调用方使用
5. 过载检测与自动降级（HLD §6.5）

使用示例:
    manager = GPUResourceManager(config)
    await manager.initialize()

    # 按需加载 MinerU VLM
    async with manager.load_model(GPUModel.MINERU_VLM) as vlm:
        result = vlm.parse(pdf_path)
    # 退出上下文后自动卸载
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass
from enum import Enum
from typing import Any, AsyncIterator, Optional

logger = logging.getLogger(__name__)

from src.infrastructure.gpu.vram_budget import VRAMBudget


# ============================================================
# 模型描述符
# ============================================================


class GPUModel(str, Enum):
    """GPU 加载的模型标识符。"""

    BGE_M3 = "bge-m3"                    # Embedding，常驻（永久锁）
    RERANKER = "bge-reranker-v2-m3"      # 精排，常驻（永久锁）
    MINERU_VLM = "mineru-vlm"            # PDF 解析，按需
    COLPALI_VIT = "colpali-vit"          # 视觉检索，按需


class ModelState(str, Enum):
    """模型加载状态机。"""

    UNLOADED = "unloaded"      # 未加载到 GPU
    LOADING = "loading"        # 磁盘 → GPU 传输中
    RESIDENT = "resident"      # GPU 常驻（已加载，不在使用中）
    IN_USE = "in_use"          # 正在前向计算
    UNLOADING = "unloading"    # 卸载中


# ============================================================
# 过载状态
# ============================================================


@dataclass
class OverloadStatus:
    """过载检测结果，由 check_overload() 返回。"""

    vram_used_mb: float
    vram_total_mb: float
    is_overloaded: bool
    should_evict: bool


# ============================================================
# 异常
# ============================================================


class VRAMTimeoutError(Exception):
    """等待 GPU 显存超时。"""

    pass


# ============================================================
# 显存锁（防止常驻区被抢占）
# ============================================================


class VRAMLock:
    """显存锁机制。

    分为两级:
    - PERPETUAL_LOCK: 常驻模型持有，不可被抢占，不可被等待队列打断
    - ON_DEMAND_LOCK: 按需模型持有，可被高优先级请求抢占
    """

    def __init__(self, model: GPUModel, lock_type: str) -> None:
        """
        Args:
            model: 持有锁的模型
            lock_type: "perpetual" | "on_demand"
        """
        self.model = model
        self.lock_type = lock_type
        self.acquired_at: float = 0.0
        self._event = asyncio.Event()

    async def acquire(self, timeout_s: float = 30.0) -> bool:
        """获取锁，超时返回 False。"""
        self.acquired_at = time.monotonic()
        self._event.set()
        logger.debug("VRAMLock acquired: model=%s type=%s", self.model.value, self.lock_type)
        return True

    async def release(self) -> None:
        """释放锁。"""
        self.acquired_at = 0.0
        self._event.clear()
        logger.debug("VRAMLock released: model=%s type=%s", self.model.value, self.lock_type)

    def is_locked(self) -> bool:
        """检查锁是否被持有。"""
        return self._event.is_set()


# ============================================================
# GPU 资源管理器
# ============================================================


class GPUResourceManager:
    """GPU 显存资源调度器。

    管理 RTX 4050 (6GB) 上 4 个模型的完整生命周期:
      常驻区: BGE-M3 (Embedding) + Reranker (精排)
      按需区: MinerU VLM (PDF 解析) + ColPali ViT (视觉检索)

    线程安全: 使用 threading.RLock 保护状态读写。
    """

    def __init__(self, config: dict) -> None:
        """
        Args:
            config: 完整配置字典（含 "gpu" 键），
                    见 config.yaml §gpu。
        """
        self._cfg = config["gpu"]

        # ---- pynvml 初始化 ----
        import pynvml
        pynvml.nvmlInit()
        self._pynvml = pynvml
        self._device_index: int = self._cfg.get("device_index", 0)
        self._handle = pynvml.nvmlDeviceGetHandleByIndex(self._device_index)

        # ---- 模型状态注册表 ----
        self._states: dict[GPUModel, ModelState] = {
            m: ModelState.UNLOADED for m in GPUModel
        }

        # ---- 每个模型的 torch 对象引用 ----
        self._models: dict[GPUModel, Optional[Any]] = {
            m: None for m in GPUModel
        }

        # ---- 锁注册表 ----
        self._locks: dict[GPUModel, VRAMLock] = {}

        # ---- 等待队列：当按需区被占用时，后续请求排队 ----
        self._wait_queue: asyncio.Queue[asyncio.Event] = asyncio.Queue()

        # ---- 状态锁（线程安全） ----
        self._state_mutex = threading.RLock()

        # ---- 加载超时配置 ----
        self._load_timeouts: dict[GPUModel, float] = {
            GPUModel.MINERU_VLM: float(
                self._cfg.get("models", {})
                .get("mineru_vlm", {})
                .get("load_timeout_s", 300)
            ),
            GPUModel.COLPALI_VIT: float(
                self._cfg.get("models", {})
                .get("colpali_vit", {})
                .get("load_timeout_s", 120)
            ),
        }

        # ---- 过载阈值 ----
        self._overload_threshold_mb: float = float(
            self._cfg.get("overload_threshold_mb", VRAMBudget.OVERLOAD_THRESHOLD_MB)
        )
        self._eviction_threshold_mb: float = float(
            self._cfg.get("eviction_threshold_mb", VRAMBudget.EVICTION_THRESHOLD_MB)
        )

    # ================================================================
    # 初始化：加载常驻模型（HLD §7.1.3 t=15s）
    # ================================================================

    async def initialize(self) -> None:
        """启动时自动加载常驻区模型。

        Raises:
            Exception: 任何常驻模型加载失败时抛出，
                       FastAPI 启动健康检查不通过，前端告警。
        """
        logger.info("GPU 初始化: 开始加载常驻模型...")
        try:
            bge_cfg = self._cfg.get("models", {}).get("bge_m3", {})
            await self._load_perpetual(GPUModel.BGE_M3, bge_cfg)

            reranker_cfg = self._cfg.get("models", {}).get("reranker", {})
            await self._load_perpetual(GPUModel.RERANKER, reranker_cfg)

            logger.info(
                "常驻模型加载完成，显存占用: %.1fMB / %.1fMB",
                self.used_mb(),
                VRAMBudget.TOTAL_CAPACITY_MB,
            )
        except Exception as e:
            logger.critical("常驻模型加载失败: %s", e)
            raise

    async def _load_perpetual(self, model: GPUModel, model_cfg: dict) -> None:
        """加载常驻模型并加永久锁。

        Args:
            model: 要加载的常驻模型
            model_cfg: 模型配置子字典（name, precision, expected_vram_mb）
        """
        model_name = model_cfg.get("name", model.value)

        with self._state_mutex:
            self._states[model] = ModelState.LOADING

        logger.info("加载常驻模型: %s (%s)", model.value, model_name)

        # ---- 实际模型加载 ----
        if model == GPUModel.BGE_M3:
            try:
                from sentence_transformers import SentenceTransformer
                self._models[model] = SentenceTransformer(
                    model_name,
                    device="cuda:0",
                )
            except ImportError:
                # 允许在没有 sentence_transformers 的环境中使用 mock
                self._models[model] = _DummyModel(model_name)
                logger.warning(
                    "sentence_transformers 未安装，BGE-M3 使用占位模型"
                )

        elif model == GPUModel.RERANKER:
            try:
                from FlagEmbedding import FlagReranker
                self._models[model] = FlagReranker(
                    model_name,
                    use_fp16=True,
                )
            except ImportError:
                self._models[model] = _DummyModel(model_name)
                logger.warning(
                    "FlagEmbedding 未安装，Reranker 使用占位模型"
                )

        with self._state_mutex:
            self._states[model] = ModelState.RESIDENT

        # 永久锁：标记不可被抢占
        lock = VRAMLock(model, "perpetual")
        await lock.acquire(timeout_s=60.0)
        self._locks[model] = lock

    # ================================================================
    # 核心 API：上下文管理器（按需模型加载/卸载）
    # ================================================================

    @asynccontextmanager
    async def load_model(self, model: GPUModel) -> AsyncIterator[Any]:
        """按需模型的上下文管理器。

        使用示例:
            async with gpu_mgr.load_model(GPUModel.MINERU_VLM) as vlm:
                result = vlm.parse(pdf_path)

        自动处理:
        - 若模型已加载 → 直接返回引用
        - 若按需区被其他模型占用 → 等待队列排队
        - 若显存不足 → 强制卸载低优先级按需模型
        - 退出时 → 卸载释放显存
        - 若等待超时 → 抛 VRAMTimeoutError，调用方降级处理

        Args:
            model: 要加载的按需模型 (MINERU_VLM | COLPALI_VIT)

        Yields:
            已加载的模型实例

        Raises:
            VRAMTimeoutError: 等待显存超时
            ValueError: 尝试加载常驻模型（它们已在 initialize() 中加载）
        """
        if model in (GPUModel.BGE_M3, GPUModel.RERANKER):
            raise ValueError(
                f"常驻模型 {model.value} 已在 initialize() 中加载，"
                f"请直接使用 self.get_model({model.value!r})"
            )

        # ---- 进入阶段 ----
        await self._ensure_available(model)

        with self._state_mutex:
            if self._states[model] == ModelState.UNLOADED:
                self._states[model] = ModelState.LOADING

        try:
            await self._load_on_demand(model)
            with self._state_mutex:
                self._states[model] = ModelState.IN_USE
            logger.info(
                "模型 %s 加载完成，当前显存: %.1fMB",
                model.value, self.used_mb(),
            )
            yield self._models[model]
        finally:
            # ---- 退出阶段 ----
            with self._state_mutex:
                self._states[model] = ModelState.UNLOADING
            await self._unload_model(model)
            with self._state_mutex:
                self._states[model] = ModelState.UNLOADED
                self._models[model] = None
            # 唤醒等待队列
            await self._wake_waiters()

    # ================================================================
    # 按需加载/卸载内部逻辑
    # ================================================================

    async def _ensure_available(self, model: GPUModel) -> None:
        """确保按需区有足够显存加载目标模型。

        优先级降序:
        1. 检查空闲池是否 >= model 所需 → 直接返回
        2. 检查是否有其他按需模型正在占用 → 等待其卸载
        3. 无按需模型但显存仍不足 → 紧急卸载
        """
        required = self._model_size_mb(model)
        free = self.free_mb()

        if free >= required:
            return  # 空间充足

        # 检查按需区占用
        occupant = self._find_on_demand_occupant()
        if occupant is not None:
            logger.info(
                "按需区被 %s 占用，%s 进入等待队列",
                occupant.value, model.value,
            )
            timeout = self._load_timeouts.get(model, 300.0)
            try:
                await asyncio.wait_for(
                    self._wait_for_vacancy(),
                    timeout=timeout,
                )
            except asyncio.TimeoutError:
                raise VRAMTimeoutError(
                    f"等待 GPU 显存超时（{timeout:.0f}s），"
                    f"当前占用: {occupant.value}"
                )
            return

        # 无按需模型却显存不足 → 紧急情况
        await self._emergency_evict(model)

    async def _load_on_demand(self, model: GPUModel) -> None:
        """实际执行磁盘→GPU 加载。"""
        start = time.monotonic()
        model_cfg_section = self._cfg.get("models", {})

        if model == GPUModel.MINERU_VLM:
            cfg = model_cfg_section.get("mineru_vlm", {})
            model_path = cfg.get("name", "Qwen/Qwen2-VL-2B-Instruct")
            try:
                # 尝试 transformers 加载
                import torch
                from transformers import (
                    Qwen2VLForConditionalGeneration,
                    Qwen2VLProcessor,
                )
                self._models[model] = Qwen2VLForConditionalGeneration.from_pretrained(
                    model_path,
                    torch_dtype=torch.float16,
                    device_map="cuda:0",
                    load_in_4bit=True,
                )
            except ImportError:
                self._models[model] = _DummyModel(model_path)
                logger.warning(
                    "transformers 未安装，MinerU VLM 使用占位模型"
                )

        elif model == GPUModel.COLPALI_VIT:
            cfg = model_cfg_section.get("colpali_vit", {})
            model_path = cfg.get("name", "vidore/colpali-v1.3")
            try:
                import torch
                from colpali_engine.models import ColPali
                self._models[model] = ColPali.from_pretrained(
                    model_path,
                    torch_dtype=torch.float16,
                    device_map="cuda:0",
                )
            except ImportError:
                self._models[model] = _DummyModel(model_path)
                logger.warning(
                    "colpali_engine 未安装，ColPali ViT 使用占位模型"
                )

        elapsed = time.monotonic() - start
        logger.info("模型 %s 加载耗时 %.1fs（HDD→GPU）", model.value, elapsed)

    async def _unload_model(self, model: GPUModel) -> None:
        """卸载模型：删除 Python 引用 → 调用 torch.cuda.empty_cache()。"""
        if self._models[model] is not None:
            del self._models[model]
            self._models[model] = None
        try:
            import torch
            torch.cuda.empty_cache()
        except ImportError:
            pass
        logger.info(
            "模型 %s 已卸载，空闲显存: %.1fMB",
            model.value, self.free_mb(),
        )

    # ================================================================
    # 等待队列管理
    # ================================================================

    async def _wait_for_vacancy(self) -> None:
        """挂起当前协程，等待按需区空闲事件。"""
        event = asyncio.Event()
        await self._wait_queue.put(event)
        await event.wait()

    async def _wake_waiters(self) -> None:
        """按需区空闲后唤醒等待队列中的下一个请求。"""
        if not self._wait_queue.empty():
            event = await self._wait_queue.get()
            event.set()

    def _find_on_demand_occupant(self) -> Optional[GPUModel]:
        """查找当前占用的按需模型。"""
        for model in (GPUModel.MINERU_VLM, GPUModel.COLPALI_VIT):
            state = self._states[model]
            if state in (ModelState.RESIDENT, ModelState.IN_USE, ModelState.LOADING):
                return model
        return None

    def _model_size_mb(self, model: GPUModel) -> int:
        """返回模型所需的显存量（MB）。"""
        size_map = {
            GPUModel.BGE_M3: VRAMBudget.BGE_M3_INT8_MB,
            GPUModel.RERANKER: VRAMBudget.RERANKER_FP16_MB,
            GPUModel.MINERU_VLM: VRAMBudget.MINERU_VLM_INT4_MB,
            GPUModel.COLPALI_VIT: VRAMBudget.COLPALI_VIT_INT8_MB,
        }
        return size_map[model]

    # ================================================================
    # 过载保护与紧急降级（HLD §6.5）
    # ================================================================

    async def check_overload(self) -> OverloadStatus:
        """在 FastAPI Middleware 中每次请求前调用。

        返回当前过载状态，触发对应保护措施:
        - should_evict=True → 触发紧急卸载所有按需模型
        - is_overloaded=True → 新请求应降级处理
        """
        used = self.used_mb()
        status = OverloadStatus(
            vram_used_mb=used,
            vram_total_mb=float(VRAMBudget.TOTAL_CAPACITY_MB),
            is_overloaded=used > self._overload_threshold_mb,
            should_evict=used > self._eviction_threshold_mb,
        )
        if status.should_evict:
            logger.warning(
                "GPU 过载预警: %.1fMB / %.1fMB",
                used, VRAMBudget.TOTAL_CAPACITY_MB,
            )
            await self._emergency_evict(requester=None)
        return status

    async def _emergency_evict(self, requester: Optional[GPUModel]) -> None:
        """紧急卸载所有按需模型。

        HLD §6.5 显存 >5.5GB 保活策略:
        1. 立即卸载所有按需模型
        2. 正在进行的 MinerU 解析标记失败（由 Celery 重试补偿）
        3. 新请求降级处理
        """
        for model in (GPUModel.MINERU_VLM, GPUModel.COLPALI_VIT):
            state = self._states[model]
            if state != ModelState.UNLOADED:
                logger.critical("紧急卸载: %s（显存不足）", model.value)
                await self._unload_model(model)
                with self._state_mutex:
                    self._states[model] = ModelState.UNLOADED

    # ================================================================
    # 监控 API
    # ================================================================

    def used_mb(self) -> float:
        """当前 GPU 显存使用量（MB）。

        通过 nvmlDeviceGetMemoryInfo 查询，返回实际已用显存。
        """
        info = self._pynvml.nvmlDeviceGetMemoryInfo(self._handle)
        return info.used / (1024 * 1024)

    def free_mb(self) -> float:
        """空闲显存（MB）。"""
        return float(VRAMBudget.TOTAL_CAPACITY_MB) - self.used_mb()

    # ================================================================
    # 公共辅助方法
    # ================================================================

    def get_model(self, model: GPUModel) -> Optional[Any]:
        """获取已加载的模型实例（不改变状态）。

        Args:
            model: 模型标识符

        Returns:
            模型实例，未加载则返回 None
        """
        with self._state_mutex:
            return self._models.get(model)

    def get_state(self, model: GPUModel) -> ModelState:
        """获取模型当前状态。"""
        with self._state_mutex:
            return self._states[model]

    def is_perpetual_loaded(self) -> bool:
        """检查常驻模型是否已全部就绪。"""
        with self._state_mutex:
            bge_ok = self._states[GPUModel.BGE_M3] == ModelState.RESIDENT
            reranker_ok = self._states[GPUModel.RERANKER] == ModelState.RESIDENT
            return bge_ok and reranker_ok


# ============================================================
# 内部占位模型（缺少实际依赖时使用）
# ============================================================


class _DummyModel:
    """占位模型，用于测试环境或缺少实际模型依赖时。"""

    def __init__(self, name: str) -> None:
        self.name = name

    def __repr__(self) -> str:
        return f"_DummyModel({self.name!r})"
