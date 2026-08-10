"""
GPUResourceManager 单元测试。

Mock 策略:
- pynvml: Mock nvmlInit, nvmlDeviceGetHandleByIndex, nvmlDeviceGetMemoryInfo
- torch / torch.cuda: Mock cuda.empty_cache
- sentence_transformers / FlagEmbedding / transformers / colpali_engine:
  注入假模块到 sys.modules，触发 ImportError 从而 fallback 到 _DummyModel
- 通过控制 nvmlDeviceGetMemoryInfo.return_value.used 模拟不同显存压力场景

覆盖范围:
- VRAMBudget 常量正确性
- initialize() 加载常驻模型 + 永久锁
- load_model() 上下文管理器生命周期
- 按需模型互斥排队
- 超时触发 VRAMTimeoutError
- check_overload() 紧急卸载
- 边界条件（重复加载、异常路径等）
"""

from __future__ import annotations

import asyncio
import sys
from collections import namedtuple
from unittest.mock import MagicMock, patch, PropertyMock
from typing import Any

import pytest
import pytest_asyncio


# ============================================================
# 提前注入假模块到 sys.modules（防止 GPUResourceManager 中
# 的 import 语句尝试加载真实的 ML 框架，导致网络请求或挂起）
# ============================================================


class _FakeModule:
    """空模块占位符。

    Python 在执行 'from xxx import YYY' 时会通过 getattr 查找 YYY。
    由于空对象没有任何属性，getattr 会抛出 AttributeError，
    Python 将其包装为 ImportError，从而触发 GPUResourceManager 中的
    except ImportError → fallback 到 _DummyModel。
    """
    pass


@pytest.fixture(scope="session", autouse=True)
def _patch_ml_modules():
    """Session 级别自动注入假 ML 模块到 sys.modules。

    GPUResourceManager._load_perpetual 和 _load_on_demand 中
    的 try/except ImportError 会捕获 ImportError 并 fallback 到 _DummyModel。
    """
    _fake_modules = {
        "sentence_transformers": _FakeModule(),
        "FlagEmbedding": _FakeModule(),
        "transformers": _FakeModule(),
        "colpali_engine": _FakeModule(),
        "colpali_engine.models": _FakeModule(),
    }
    for name, mod in _fake_modules.items():
        if name not in sys.modules:
            sys.modules[name] = mod
    yield
    # cleanup
    for name in _fake_modules:
        if sys.modules.get(name) is _fake_modules[name]:
            del sys.modules[name]


@pytest.fixture(scope="session")
def _patch_pynvml_module():
    """在 session 级别注入假 pynvml 模块到 sys.modules，
    避免 GPUResourceManager.__init__ 中 import pynvml 失败。
    """
    mock = MagicMock(name="pynvml")
    mock.nvmlInit.return_value = None
    mock.nvmlDeviceGetHandleByIndex.return_value = MagicMock(name="nvml_handle")
    # 默认 memory info: total=6144MB, used=0
    _MemInfo = namedtuple("_MemInfo", ["total", "free", "used"])
    mock.nvmlDeviceGetMemoryInfo.return_value = _MemInfo(
        total=6 * 1024 * 1024 * 1024,
        free=6 * 1024 * 1024 * 1024,
        used=0,
    )
    mock.NVMLError = Exception
    sys.modules["pynvml"] = mock
    yield mock


@pytest.fixture
def mock_pynvml(_patch_pynvml_module) -> MagicMock:
    """返回注入到 sys.modules 的 mock pynvml 对象。"""
    return _patch_pynvml_module


# ============================================================
# 辅助：设置显存使用量
# ============================================================

def _set_vram_used(pynvml_mock: MagicMock, used_mb: float) -> None:
    """控制 mock pynvml 报告的已用显存量（MB）。"""
    used_bytes = int(used_mb * 1024 * 1024)
    total_bytes = 6 * 1024 * 1024 * 1024
    _MemInfo = namedtuple("_MemInfo", ["total", "free", "used"])
    pynvml_mock.nvmlDeviceGetMemoryInfo.return_value = _MemInfo(
        total=total_bytes,
        free=total_bytes - used_bytes,
        used=used_bytes,
    )


def _get_vram_used(pynvml_mock: MagicMock) -> float:
    """获取 mock pynvml 当前报告的已用显存量（MB）。"""
    info = pynvml_mock.nvmlDeviceGetMemoryInfo.return_value
    return info.used / (1024 * 1024)


# ============================================================
# 测试用 config 字典（匹配 config.yaml §gpu 结构）
# ============================================================


@pytest.fixture
def gpu_config() -> dict:
    """最小 GPU 配置，结构匹配 config.yaml §gpu。"""
    return {
        "gpu": {
            "device_index": 0,
            "total_vram_mb": 6144,
            "safety_margin_mb": 512,
            "overload_threshold_mb": 5500,
            "eviction_threshold_mb": 5300,
            "recovery_check_interval_s": 60,
            "models": {
                "bge_m3": {
                    "name": "BAAI/bge-m3",
                    "precision": "int8",
                    "expected_vram_mb": 574,
                    "perpetual": True,
                },
                "reranker": {
                    "name": "BAAI/bge-reranker-v2-m3",
                    "precision": "fp16",
                    "expected_vram_mb": 1126,
                    "perpetual": True,
                },
                "mineru_vlm": {
                    "name": "Qwen/Qwen2-VL-2B-Instruct",
                    "precision": "int4",
                    "expected_vram_mb": 2048,
                    "perpetual": False,
                    "load_timeout_s": 300,
                },
                "colpali_vit": {
                    "name": "vidore/colpali-v1.3",
                    "precision": "int8",
                    "expected_vram_mb": 1536,
                    "perpetual": False,
                    "load_timeout_s": 120,
                },
            },
        }
    }


@pytest.fixture
def gpu_config_short_timeout(gpu_config: dict) -> dict:
    """超时较短的 config，用于快速验证超时行为。"""
    cfg = gpu_config.copy()
    cfg["gpu"] = cfg["gpu"].copy()
    cfg["gpu"]["models"] = {
        k: v.copy() if isinstance(v, dict) else v
        for k, v in cfg["gpu"]["models"].items()
    }
    cfg["gpu"]["models"]["mineru_vlm"]["load_timeout_s"] = 1
    cfg["gpu"]["models"]["colpali_vit"]["load_timeout_s"] = 1
    return cfg


# ============================================================
# Manager fixture
# ============================================================


@pytest_asyncio.fixture
async def gpu_manager(mock_pynvml: MagicMock, gpu_config: dict):
    """创建已初始化的 GPUResourceManager。

    常驻模型（BGE-M3 + Reranker）已加载为 _DummyModel。
    初始显存报告为常驻区总量（≈1700MB）。
    """
    from src.infrastructure.gpu.gpu_resource_manager import GPUResourceManager

    # 设置显存使用量 = 常驻区总量
    _set_vram_used(mock_pynvml, 574 + 1126)  # 1700MB

    mgr = GPUResourceManager(gpu_config)
    await mgr.initialize()
    yield mgr


# ============================================================
# VRAMBudget 常量测试
# ============================================================


class TestVRAMBudgetConstants:
    """VRAMBudget 常量值验证（来源 HLD §6.2 / LLD §2.1）。"""

    def test_total_capacity(self):
        from src.infrastructure.gpu.vram_budget import VRAMBudget
        assert VRAMBudget.TOTAL_CAPACITY_MB == 6144

    def test_safety_margin(self):
        from src.infrastructure.gpu.vram_budget import VRAMBudget
        assert VRAMBudget.SAFETY_MARGIN_MB == 512

    def test_bge_m3_size(self):
        from src.infrastructure.gpu.vram_budget import VRAMBudget
        assert VRAMBudget.BGE_M3_INT8_MB == 574

    def test_reranker_size(self):
        from src.infrastructure.gpu.vram_budget import VRAMBudget
        assert VRAMBudget.RERANKER_FP16_MB == 1126

    def test_perpetual_total(self):
        from src.infrastructure.gpu.vram_budget import VRAMBudget
        assert VRAMBudget.PERPETUAL_TOTAL_MB == 574 + 1126  # 1700

    def test_mineru_size(self):
        from src.infrastructure.gpu.vram_budget import VRAMBudget
        assert VRAMBudget.MINERU_VLM_INT4_MB == 2048

    def test_colpali_size(self):
        from src.infrastructure.gpu.vram_budget import VRAMBudget
        assert VRAMBudget.COLPALI_VIT_INT8_MB == 1536

    def test_on_demand_max(self):
        from src.infrastructure.gpu.vram_budget import VRAMBudget
        assert VRAMBudget.ON_DEMAND_MAX_MB == 2048  # max(2048, 1536)

    def test_available_pool_calculation(self):
        from src.infrastructure.gpu.vram_budget import VRAMBudget
        expected = 6144 - 512 - 1700  # 3932
        assert VRAMBudget.AVAILABLE_POOL_MB == expected

    def test_overload_threshold(self):
        from src.infrastructure.gpu.vram_budget import VRAMBudget
        assert VRAMBudget.OVERLOAD_THRESHOLD_MB == 5500

    def test_eviction_threshold(self):
        from src.infrastructure.gpu.vram_budget import VRAMBudget
        assert VRAMBudget.EVICTION_THRESHOLD_MB == 5300


# ============================================================
# GPUModel / ModelState 枚举测试
# ============================================================


class TestEnums:
    """模型枚举和状态枚举。"""

    def test_gpu_model_values(self):
        from src.infrastructure.gpu.gpu_resource_manager import GPUModel
        assert GPUModel.BGE_M3.value == "bge-m3"
        assert GPUModel.RERANKER.value == "bge-reranker-v2-m3"
        assert GPUModel.MINERU_VLM.value == "mineru-vlm"
        assert GPUModel.COLPALI_VIT.value == "colpali-vit"

    def test_model_state_values(self):
        from src.infrastructure.gpu.gpu_resource_manager import ModelState
        assert ModelState.UNLOADED.value == "unloaded"
        assert ModelState.LOADING.value == "loading"
        assert ModelState.RESIDENT.value == "resident"
        assert ModelState.IN_USE.value == "in_use"
        assert ModelState.UNLOADING.value == "unloading"


# ============================================================
# OverloadStatus 测试
# ============================================================


class TestOverloadStatus:
    """过载状态数据类。"""

    def test_overload_status_fields(self):
        from src.infrastructure.gpu.gpu_resource_manager import OverloadStatus
        status = OverloadStatus(
            vram_used_mb=5000.0,
            vram_total_mb=6144.0,
            is_overloaded=False,
            should_evict=False,
        )
        assert status.vram_used_mb == 5000.0
        assert status.vram_total_mb == 6144.0
        assert status.is_overloaded is False
        assert status.should_evict is False

    def test_overload_status_overloaded(self):
        from src.infrastructure.gpu.gpu_resource_manager import OverloadStatus
        status = OverloadStatus(5600.0, 6144.0, True, True)
        assert status.is_overloaded is True
        assert status.should_evict is True


# ============================================================
# initialize() 测试
# ============================================================


class TestInitialize:
    """常驻模型加载测试。"""

    @pytest.mark.asyncio
    async def test_initialize_loads_both_perpetual_models(
        self, mock_pynvml: MagicMock, gpu_config: dict
    ):
        """验证 initialize() 加载 BGE-M3 和 Reranker。"""
        from src.infrastructure.gpu.gpu_resource_manager import (
            GPUResourceManager,
            GPUModel,
            ModelState,
        )

        _set_vram_used(mock_pynvml, 0)
        mgr = GPUResourceManager(gpu_config)
        await mgr.initialize()

        # 两个常驻模型状态为 RESIDENT
        assert mgr.get_state(GPUModel.BGE_M3) == ModelState.RESIDENT
        assert mgr.get_state(GPUModel.RERANKER) == ModelState.RESIDENT
        # 按需模型保持 UNLOADED
        assert mgr.get_state(GPUModel.MINERU_VLM) == ModelState.UNLOADED
        assert mgr.get_state(GPUModel.COLPALI_VIT) == ModelState.UNLOADED

    @pytest.mark.asyncio
    async def test_initialize_acquires_perpetual_locks(
        self, mock_pynvml: MagicMock, gpu_config: dict
    ):
        """验证常驻模型被赋予永久锁。"""
        from src.infrastructure.gpu.gpu_resource_manager import (
            GPUResourceManager,
            GPUModel,
        )

        _set_vram_used(mock_pynvml, 0)
        mgr = GPUResourceManager(gpu_config)
        await mgr.initialize()

        assert mgr._locks[GPUModel.BGE_M3].lock_type == "perpetual"
        assert mgr._locks[GPUModel.BGE_M3].is_locked()
        assert mgr._locks[GPUModel.RERANKER].lock_type == "perpetual"
        assert mgr._locks[GPUModel.RERANKER].is_locked()

    @pytest.mark.asyncio
    async def test_initialize_models_are_not_none(
        self, mock_pynvml: MagicMock, gpu_config: dict
    ):
        """验证常驻模型加载后引用非空。"""
        from src.infrastructure.gpu.gpu_resource_manager import (
            GPUResourceManager,
            GPUModel,
        )

        _set_vram_used(mock_pynvml, 0)
        mgr = GPUResourceManager(gpu_config)
        await mgr.initialize()

        assert mgr.get_model(GPUModel.BGE_M3) is not None
        assert mgr.get_model(GPUModel.RERANKER) is not None

    @pytest.mark.asyncio
    async def test_is_perpetual_loaded(self, mock_pynvml: MagicMock, gpu_config: dict):
        """验证 is_perpetual_loaded() 在初始化后返回 True。"""
        from src.infrastructure.gpu.gpu_resource_manager import GPUResourceManager

        _set_vram_used(mock_pynvml, 0)
        mgr = GPUResourceManager(gpu_config)
        await mgr.initialize()

        assert mgr.is_perpetual_loaded() is True

    @pytest.mark.asyncio
    async def test_is_perpetual_loaded_before_init(
        self, mock_pynvml: MagicMock, gpu_config: dict
    ):
        """验证 initialize() 前 is_perpetual_loaded() 返回 False。"""
        from src.infrastructure.gpu.gpu_resource_manager import GPUResourceManager

        _set_vram_used(mock_pynvml, 0)
        mgr = GPUResourceManager(gpu_config)

        assert mgr.is_perpetual_loaded() is False


# ============================================================
# load_model() 上下文管理器生命周期测试
# ============================================================


class TestLoadModelLifecycle:
    """按需模型上下文管理器生命周期测试。"""

    @pytest.mark.asyncio
    async def test_load_model_enters_in_use_and_exits_unloaded(
        self, mock_pynvml: MagicMock, gpu_config: dict
    ):
        """验证 load_model() 生命周期: UNLOADED → LOADING → IN_USE → UNLOADING → UNLOADED。"""
        from src.infrastructure.gpu.gpu_resource_manager import (
            GPUResourceManager,
            GPUModel,
            ModelState,
        )

        # 设置充足显存（常驻区 + MinerU 所需空间以内）
        _set_vram_used(mock_pynvml, 574 + 1126)  # 1700MB (just perpetual)
        mgr = GPUResourceManager(gpu_config)
        await mgr.initialize()

        # 初始状态
        assert mgr.get_state(GPUModel.MINERU_VLM) == ModelState.UNLOADED

        async with mgr.load_model(GPUModel.MINERU_VLM) as vlm_model:
            # 上下文中应处于 IN_USE
            assert mgr.get_state(GPUModel.MINERU_VLM) == ModelState.IN_USE
            assert vlm_model is not None

        # 退出上下文后应回到 UNLOADED
        assert mgr.get_state(GPUModel.MINERU_VLM) == ModelState.UNLOADED
        assert mgr.get_model(GPUModel.MINERU_VLM) is None

    @pytest.mark.asyncio
    async def test_load_model_colpali_lifecycle(
        self, mock_pynvml: MagicMock, gpu_config: dict
    ):
        """验证 ColPali ViT 也能正常加载/卸载循环。"""
        from src.infrastructure.gpu.gpu_resource_manager import (
            GPUResourceManager,
            GPUModel,
            ModelState,
        )

        _set_vram_used(mock_pynvml, 574 + 1126)  # 1700MB
        mgr = GPUResourceManager(gpu_config)
        await mgr.initialize()

        async with mgr.load_model(GPUModel.COLPALI_VIT) as colpali_model:
            assert mgr.get_state(GPUModel.COLPALI_VIT) == ModelState.IN_USE
            assert colpali_model is not None

        assert mgr.get_state(GPUModel.COLPALI_VIT) == ModelState.UNLOADED

    @pytest.mark.asyncio
    async def test_load_perpetual_model_raises_value_error(
        self, mock_pynvml: MagicMock, gpu_config: dict
    ):
        """验证尝试通过 load_model() 加载常驻模型会抛出 ValueError。"""
        from src.infrastructure.gpu.gpu_resource_manager import (
            GPUResourceManager,
            GPUModel,
        )

        _set_vram_used(mock_pynvml, 0)
        mgr = GPUResourceManager(gpu_config)
        await mgr.initialize()

        with pytest.raises(ValueError, match="常驻模型"):
            async with mgr.load_model(GPUModel.BGE_M3):
                pass

    @pytest.mark.asyncio
    async def test_load_model_exception_during_use_cleans_up(
        self, mock_pynvml: MagicMock, gpu_config: dict
    ):
        """验证 load_model 块中抛出异常时，finally 仍然执行清理。"""
        from src.infrastructure.gpu.gpu_resource_manager import (
            GPUResourceManager,
            GPUModel,
            ModelState,
        )

        _set_vram_used(mock_pynvml, 574 + 1126)
        mgr = GPUResourceManager(gpu_config)
        await mgr.initialize()

        with pytest.raises(RuntimeError, match="simulated error"):
            async with mgr.load_model(GPUModel.MINERU_VLM):
                raise RuntimeError("simulated error")

        # 状态应正确回滚
        assert mgr.get_state(GPUModel.MINERU_VLM) == ModelState.UNLOADED
        assert mgr.get_model(GPUModel.MINERU_VLM) is None

    @pytest.mark.asyncio
    async def test_load_model_twice_sequentially(
        self, mock_pynvml: MagicMock, gpu_config: dict
    ):
        """验证同一模型可以多次串行加载/卸载。"""
        from src.infrastructure.gpu.gpu_resource_manager import (
            GPUResourceManager,
            GPUModel,
            ModelState,
        )

        _set_vram_used(mock_pynvml, 574 + 1126)
        mgr = GPUResourceManager(gpu_config)
        await mgr.initialize()

        for _ in range(3):
            async with mgr.load_model(GPUModel.MINERU_VLM) as m:
                assert mgr.get_state(GPUModel.MINERU_VLM) == ModelState.IN_USE
                assert m is not None
            assert mgr.get_state(GPUModel.MINERU_VLM) == ModelState.UNLOADED


# ============================================================
# 按需模型互斥排队测试
# ============================================================


class TestOnDemandMutualExclusion:
    """按需模型互斥: MinerU 和 ColPali 不能同时加载。"""

    @pytest.mark.asyncio
    async def test_second_model_waits_for_first(
        self, mock_pynvml: MagicMock, gpu_config: dict
    ):
        """验证第二个按需请求在第一个完成之前排队等待。

        _ensure_available 只在 free < required 时才检查 occupant，
        因此需要将 mock 显存设高以触发排队逻辑。
        """
        from src.infrastructure.gpu.gpu_resource_manager import (
            GPUResourceManager,
            GPUModel,
            ModelState,
        )

        # 初始显存 3800MB → free=2344MB ≥ MinerU(2048MB) 可加载
        # MinerU 进入后手动推高到 5848MB → free=296MB < ColPali(1536MB)
        # 触发 occupant 检测 → MinerU 被找到 → ColPali 排队
        _set_vram_used(mock_pynvml, 3800)
        mgr = GPUResourceManager(gpu_config)
        await mgr.initialize()

        execution_order: list[str] = []
        mineru_entered = asyncio.Event()

        async def use_mineru():
            async with mgr.load_model(GPUModel.MINERU_VLM):
                execution_order.append("mineru_entered")
                # 模拟 MinerU 加载后显存升高, 剩余不足以容纳 ColPali
                _set_vram_used(mock_pynvml, 5848)
                mineru_entered.set()
                await asyncio.sleep(0.1)
                execution_order.append("mineru_exiting")
            # 退出后恢复原始显存
            _set_vram_used(mock_pynvml, 3800)

        async def use_colpali():
            await mineru_entered.wait()
            async with mgr.load_model(GPUModel.COLPALI_VIT):
                execution_order.append("colpali_entered")

        await asyncio.gather(use_mineru(), use_colpali())

        # MinerU 必须先进入，然后退出，然后 ColPali 才能进入
        assert execution_order[0] == "mineru_entered"
        assert execution_order[1] == "mineru_exiting"
        assert execution_order[2] == "colpali_entered"

    @pytest.mark.asyncio
    async def test_wake_waiters_on_unload(
        self, mock_pynvml: MagicMock, gpu_config: dict
    ):
        """验证模型卸载后唤醒等待队列。"""
        from src.infrastructure.gpu.gpu_resource_manager import (
            GPUResourceManager,
            GPUModel,
        )

        _set_vram_used(mock_pynvml, 574 + 1126)
        mgr = GPUResourceManager(gpu_config)
        await mgr.initialize()

        # 确认初始等待队列为空
        assert mgr._wait_queue.empty()

        # 先加载 MinerU
        async with mgr.load_model(GPUModel.MINERU_VLM):
            pass
        # 退出后队列应仍为空（无等待者）
        assert mgr._wait_queue.empty()


# ============================================================
# 超时测试
# ============================================================


class TestTimeout:
    """显存等待超时。"""

    @pytest.mark.asyncio
    async def test_timeout_raises_vram_timeout_error(
        self, mock_pynvml: MagicMock, gpu_config_short_timeout: dict
    ):
        """验证等待超时时抛出 VRAMTimeoutError。

        MinerU 加载后显存推到 5000MB，free=1144 < ColPali(1536)，
        触发 occupant 检测 → MinerU 被占用 → ColPali 排队超时。
        """
        from src.infrastructure.gpu.gpu_resource_manager import (
            GPUResourceManager,
            GPUModel,
            VRAMTimeoutError,
        )

        # 初始显存充足让 MinerU 加载: free=3144 >= 2048
        _set_vram_used(mock_pynvml, 3000)
        mgr = GPUResourceManager(gpu_config_short_timeout)
        await mgr.initialize()

        # 占住按需区
        blocker_entered = asyncio.Event()
        blocker_exit = asyncio.Event()

        async def blocker():
            async with mgr.load_model(GPUModel.MINERU_VLM):
                # MinerU 加载后推高显存: free=1144 < ColPali(1536)
                _set_vram_used(mock_pynvml, 5000)
                blocker_entered.set()
                # 一直占用，直到测试结束
                await blocker_exit.wait()

        # 启动占用者
        blocker_task = asyncio.create_task(blocker())
        await blocker_entered.wait()

        # 尝试加载 ColPali，应该因等待超时而失败（timeout=1s）
        try:
            with pytest.raises(VRAMTimeoutError, match="超时"):
                async with mgr.load_model(GPUModel.COLPALI_VIT):
                    pass  # 不应到达这里
        finally:
            blocker_exit.set()
            await blocker_task


# ============================================================
# check_overload() 测试
# ============================================================


class TestCheckOverload:
    """过载检测。"""

    @pytest.mark.asyncio
    async def test_check_overload_normal(self, mock_pynvml: MagicMock, gpu_config: dict):
        """正常显存下 check_overload 返回正常状态。"""
        from src.infrastructure.gpu.gpu_resource_manager import GPUResourceManager

        _set_vram_used(mock_pynvml, 1700)  # 常驻区
        mgr = GPUResourceManager(gpu_config)

        status = await mgr.check_overload()
        assert status.is_overloaded is False
        assert status.should_evict is False
        assert status.vram_total_mb == 6144.0
        assert status.vram_used_mb == 1700.0

    @pytest.mark.asyncio
    async def test_check_overload_triggers_eviction(
        self, mock_pynvml: MagicMock, gpu_config: dict
    ):
        """显存 >5500MB 时触发紧急卸载。"""
        from src.infrastructure.gpu.gpu_resource_manager import (
            GPUResourceManager,
            GPUModel,
            ModelState,
        )

        _set_vram_used(mock_pynvml, 1700)
        mgr = GPUResourceManager(gpu_config)
        await mgr.initialize()

        # 先加载一个按需模型
        async with mgr.load_model(GPUModel.MINERU_VLM):
            pass  # 正常加载和卸载

        # 重新加载 MinerU，使其处于 IN_USE
        # 使用直接操作来设置状态
        mgr._states[GPUModel.MINERU_VLM] = ModelState.IN_USE
        mgr._models[GPUModel.MINERU_VLM] = "mock_model_ref"

        # 设置显存超过 5500MB
        _set_vram_used(mock_pynvml, 5600)

        status = await mgr.check_overload()
        assert status.is_overloaded is True
        assert status.should_evict is True

        # MinerU 应被紧急卸载
        assert mgr.get_state(GPUModel.MINERU_VLM) == ModelState.UNLOADED

    @pytest.mark.asyncio
    async def test_check_overload_below_threshold(
        self, mock_pynvml: MagicMock, gpu_config: dict
    ):
        """显存低于阈值时不触发任何保护。"""
        from src.infrastructure.gpu.gpu_resource_manager import (
            GPUResourceManager,
            GPUModel,
            ModelState,
        )

        _set_vram_used(mock_pynvml, 1700)
        mgr = GPUResourceManager(gpu_config)
        await mgr.initialize()

        # 设置一个按需模型为 IN_USE
        mgr._states[GPUModel.COLPALI_VIT] = ModelState.IN_USE
        mgr._models[GPUModel.COLPALI_VIT] = "mock_model_ref"

        # 显存在阈值以下
        _set_vram_used(mock_pynvml, 5000)

        status = await mgr.check_overload()
        assert status.is_overloaded is False
        assert status.should_evict is False

        # ColPali 应仍在 IN_USE（未被卸载）
        assert mgr.get_state(GPUModel.COLPALI_VIT) == ModelState.IN_USE

    @pytest.mark.asyncio
    async def test_emergency_evict_preserves_perpetual(
        self, mock_pynvml: MagicMock, gpu_config: dict
    ):
        """紧急卸载只影响按需模型，常驻模型不受影响。"""
        from src.infrastructure.gpu.gpu_resource_manager import (
            GPUResourceManager,
            GPUModel,
            ModelState,
        )

        _set_vram_used(mock_pynvml, 1700)
        mgr = GPUResourceManager(gpu_config)
        await mgr.initialize()

        # 设置两个按需模型都已加载
        mgr._states[GPUModel.MINERU_VLM] = ModelState.IN_USE
        mgr._models[GPUModel.MINERU_VLM] = "mock_mineru"
        mgr._states[GPUModel.COLPALI_VIT] = ModelState.IN_USE
        mgr._models[GPUModel.COLPALI_VIT] = "mock_colpali"

        # 触发紧急卸载
        _set_vram_used(mock_pynvml, 5600)
        await mgr._emergency_evict(requester=None)

        # 按需模型已被卸载
        assert mgr.get_state(GPUModel.MINERU_VLM) == ModelState.UNLOADED
        assert mgr.get_state(GPUModel.COLPALI_VIT) == ModelState.UNLOADED

        # 常驻模型保持不变
        assert mgr.get_state(GPUModel.BGE_M3) == ModelState.RESIDENT
        assert mgr.get_state(GPUModel.RERANKER) == ModelState.RESIDENT


# ============================================================
# 监控 API 测试
# ============================================================


class TestMonitoring:
    """used_mb() / free_mb() 测试。"""

    def test_used_mb_reports_from_pynvml(
        self, mock_pynvml: MagicMock, gpu_config: dict
    ):
        """验证 used_mb() 从 pynvml 读取值。"""
        from src.infrastructure.gpu.gpu_resource_manager import GPUResourceManager

        _set_vram_used(mock_pynvml, 2048)
        mgr = GPUResourceManager(gpu_config)

        assert mgr.used_mb() == 2048.0

    def test_used_mb_zero(self, mock_pynvml: MagicMock, gpu_config: dict):
        """验证 used_mb() 为 0 时正确。"""
        from src.infrastructure.gpu.gpu_resource_manager import GPUResourceManager

        _set_vram_used(mock_pynvml, 0)
        mgr = GPUResourceManager(gpu_config)

        assert mgr.used_mb() == 0.0

    def test_free_mb_calculation(self, mock_pynvml: MagicMock, gpu_config: dict):
        """验证 free_mb() = TOTAL_CAPACITY - used。"""
        from src.infrastructure.gpu.gpu_resource_manager import GPUResourceManager
        from src.infrastructure.gpu.vram_budget import VRAMBudget

        _set_vram_used(mock_pynvml, 3000)
        mgr = GPUResourceManager(gpu_config)

        expected_free = VRAMBudget.TOTAL_CAPACITY_MB - 3000.0
        assert mgr.free_mb() == expected_free

    def test_free_mb_at_capacity(self, mock_pynvml: MagicMock, gpu_config: dict):
        """验证 free_mb() 在满显存时为 0。"""
        from src.infrastructure.gpu.gpu_resource_manager import GPUResourceManager

        _set_vram_used(mock_pynvml, 6144)
        mgr = GPUResourceManager(gpu_config)

        assert mgr.free_mb() == 0.0


# ============================================================
# VRAMLock 测试
# ============================================================


class TestVRAMLock:
    """显存锁机制测试。"""

    @pytest.mark.asyncio
    async def test_acquire_perpetual_lock(self):
        from src.infrastructure.gpu.gpu_resource_manager import (
            VRAMLock,
            GPUModel,
        )
        lock = VRAMLock(GPUModel.BGE_M3, "perpetual")
        assert lock.is_locked() is False

        result = await lock.acquire(timeout_s=60.0)
        assert result is True
        assert lock.is_locked() is True
        assert lock.lock_type == "perpetual"
        assert lock.acquired_at > 0.0

    @pytest.mark.asyncio
    async def test_release_lock(self):
        from src.infrastructure.gpu.gpu_resource_manager import (
            VRAMLock,
            GPUModel,
        )
        lock = VRAMLock(GPUModel.MINERU_VLM, "on_demand")
        await lock.acquire()
        assert lock.is_locked() is True

        await lock.release()
        assert lock.is_locked() is False
        assert lock.acquired_at == 0.0

    @pytest.mark.asyncio
    async def test_on_demand_lock_type(self):
        from src.infrastructure.gpu.gpu_resource_manager import (
            VRAMLock,
            GPUModel,
        )
        lock = VRAMLock(GPUModel.COLPALI_VIT, "on_demand")
        assert lock.lock_type == "on_demand"


# ============================================================
# 内部辅助方法测试
# ============================================================


class TestInternalHelpers:
    """_model_size_mb / _find_on_demand_occupant 等内部方法。"""

    def test_model_size_mb_all_models(self, mock_pynvml: MagicMock, gpu_config: dict):
        from src.infrastructure.gpu.gpu_resource_manager import (
            GPUResourceManager,
            GPUModel,
        )
        from src.infrastructure.gpu.vram_budget import VRAMBudget

        _set_vram_used(mock_pynvml, 0)
        mgr = GPUResourceManager(gpu_config)

        assert mgr._model_size_mb(GPUModel.BGE_M3) == VRAMBudget.BGE_M3_INT8_MB
        assert mgr._model_size_mb(GPUModel.RERANKER) == VRAMBudget.RERANKER_FP16_MB
        assert mgr._model_size_mb(GPUModel.MINERU_VLM) == VRAMBudget.MINERU_VLM_INT4_MB
        assert mgr._model_size_mb(GPUModel.COLPALI_VIT) == VRAMBudget.COLPALI_VIT_INT8_MB

    def test_find_on_demand_occupant_none(self, mock_pynvml: MagicMock, gpu_config: dict):
        from src.infrastructure.gpu.gpu_resource_manager import GPUResourceManager

        _set_vram_used(mock_pynvml, 0)
        mgr = GPUResourceManager(gpu_config)
        assert mgr._find_on_demand_occupant() is None

    def test_find_on_demand_occupant_mineru(self, mock_pynvml: MagicMock, gpu_config: dict):
        from src.infrastructure.gpu.gpu_resource_manager import (
            GPUResourceManager,
            GPUModel,
            ModelState,
        )

        _set_vram_used(mock_pynvml, 0)
        mgr = GPUResourceManager(gpu_config)
        mgr._states[GPUModel.MINERU_VLM] = ModelState.IN_USE

        occupant = mgr._find_on_demand_occupant()
        assert occupant == GPUModel.MINERU_VLM

    def test_find_on_demand_occupant_colpali(self, mock_pynvml: MagicMock, gpu_config: dict):
        from src.infrastructure.gpu.gpu_resource_manager import (
            GPUResourceManager,
            GPUModel,
            ModelState,
        )

        _set_vram_used(mock_pynvml, 0)
        mgr = GPUResourceManager(gpu_config)
        mgr._states[GPUModel.COLPALI_VIT] = ModelState.IN_USE

        occupant = mgr._find_on_demand_occupant()
        assert occupant == GPUModel.COLPALI_VIT

    def test_get_state_initial(self, mock_pynvml: MagicMock, gpu_config: dict):
        from src.infrastructure.gpu.gpu_resource_manager import (
            GPUResourceManager,
            GPUModel,
            ModelState,
        )

        _set_vram_used(mock_pynvml, 0)
        mgr = GPUResourceManager(gpu_config)

        for model in GPUModel:
            assert mgr.get_state(model) == ModelState.UNLOADED


# ============================================================
# 边缘行为测试
# ============================================================


class TestEdgeCases:
    """边缘与异常路径。"""

    @pytest.mark.asyncio
    async def test_ensure_available_sufficient_free(
        self, mock_pynvml: MagicMock, gpu_config: dict
    ):
        """空闲显存充足时直接返回，不触发等待或卸载。"""
        from src.infrastructure.gpu.gpu_resource_manager import (
            GPUResourceManager,
            GPUModel,
        )

        # 常驻区后还有 ~3922MB 可用
        _set_vram_used(mock_pynvml, 1700)
        mgr = GPUResourceManager(gpu_config)
        await mgr.initialize()

        # MinerU 需要 2048MB，空闲 3922MB → 充足
        # 调用 _ensure_available 不应抛出异常
        await mgr._ensure_available(GPUModel.MINERU_VLM)
        # 不应有等待者排队
        assert mgr._wait_queue.empty()

    @pytest.mark.asyncio
    async def test_ensure_available_insufficient_with_occupant(
        self, mock_pynvml: MagicMock, gpu_config: dict
    ):
        """按需区被占用且显存不足时，调用方进入等待队列。"""
        from src.infrastructure.gpu.gpu_resource_manager import (
            GPUResourceManager,
            GPUModel,
            ModelState,
        )

        # 显存高到不足以同时容纳 MinerU + ColPali
        _set_vram_used(mock_pynvml, 3500)
        mgr = GPUResourceManager(gpu_config)
        await mgr.initialize()

        # 模拟 MinerU 正在使用中 + 显存不足
        mgr._states[GPUModel.MINERU_VLM] = ModelState.IN_USE
        mgr._models[GPUModel.MINERU_VLM] = "mock_mineru"

        # free=6144-3500=2644 < ColPali(1536)? No, 2644 >= 1536 still fits!
        # Actually need to push higher: set used to 5000 → free=1144 < 1536
        _set_vram_used(mock_pynvml, 5000)

        # 启动 _ensure_available 但立即取消（避免真正等待）
        task = asyncio.ensure_future(
            mgr._ensure_available(GPUModel.COLPALI_VIT)
        )
        # 给一点时间让 event 进入队列
        await asyncio.sleep(0.05)
        # 应有一个等待者
        assert not mgr._wait_queue.empty()
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


# ============================================================
# Config 加载测试
# ============================================================


class TestConfigIntegration:
    """验证从 config dict 正确提取配置。"""

    def test_overload_threshold_from_config(self, mock_pynvml: MagicMock, gpu_config: dict):
        from src.infrastructure.gpu.gpu_resource_manager import GPUResourceManager

        _set_vram_used(mock_pynvml, 0)
        mgr = GPUResourceManager(gpu_config)

        assert mgr._overload_threshold_mb == 5500.0
        assert mgr._eviction_threshold_mb == 5300.0

    def test_load_timeouts_from_config(self, mock_pynvml: MagicMock, gpu_config: dict):
        from src.infrastructure.gpu.gpu_resource_manager import (
            GPUResourceManager,
            GPUModel,
        )

        _set_vram_used(mock_pynvml, 0)
        mgr = GPUResourceManager(gpu_config)

        assert mgr._load_timeouts[GPUModel.MINERU_VLM] == 300.0
        assert mgr._load_timeouts[GPUModel.COLPALI_VIT] == 120.0
