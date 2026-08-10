"""
显存预算常量表（来源：HLD §6.2 6GB 显存分配时序）。

单位：MB (1024 * 1024 bytes)

GPU: NVIDIA RTX 4050 Laptop (6GB VRAM)
分配模型:
  ┌────────────────────────────────────────────┐
  │ SAFETY_MARGIN (512MB) — CUDA context + 临时 │
  ├────────────────────────────────────────────┤
  │ PERPETUAL REGION (~1700MB)                 │
  │   BGE-M3 INT8    =  574MB (Embedding)      │
  │   Reranker FP16   = 1126MB (精排)           │
  ├────────────────────────────────────────────┤
  │ ON-DEMAND POOL (~3922MB available)          │
  │   MinerU VLM INT4  = 2048MB (PDF 解析)     │
  │   ColPali ViT INT8 = 1536MB (视觉检索)      │
  │   (串行互斥加载)                              │
  └────────────────────────────────────────────┘
"""


class VRAMBudget:
    """显存预算常量 — 所有数值以 MB 为单位。

    使用方式:
        from src.infrastructure.gpu.vram_budget import VRAMBudget
        free = VRAMBudget.TOTAL_CAPACITY_MB - manager.used_mb()
    """

    # ---- 物理上限 ----
    TOTAL_CAPACITY_MB: int = 6 * 1024      # 6144 MB — RTX 4050 物理上限
    SAFETY_MARGIN_MB: int = 512            # CUDA context + 临时张量缓冲

    # ---- 常驻区（Perpetual Region）—— 检索链路随时可用 ----
    BGE_M3_INT8_MB: int = 574              # 560MB nominal + runtime overhead
    RERANKER_FP16_MB: int = 1126           # 1.1GB nominal + runtime overhead
    PERPETUAL_TOTAL_MB: int = BGE_M3_INT8_MB + RERANKER_FP16_MB  # ≈1700MB

    # ---- 按需区（On-Demand Pool）—— 串行加载，互斥 ----
    MINERU_VLM_INT4_MB: int = 2048         # Qwen2-VL-2B INT4 ≈2GB
    COLPALI_VIT_INT8_MB: int = 1536        # 1.5GB
    ON_DEMAND_MAX_MB: int = max(MINERU_VLM_INT4_MB, COLPALI_VIT_INT8_MB)  # 2048MB

    # ---- 可用池 ----
    AVAILABLE_POOL_MB: int = (
        TOTAL_CAPACITY_MB - SAFETY_MARGIN_MB - PERPETUAL_TOTAL_MB
    )  # ≈3922MB

    # ---- 过载阈值 ----
    OVERLOAD_THRESHOLD_MB: int = 5500      # HLD §6.5: 触发紧急卸载
    EVICTION_THRESHOLD_MB: int = 5300      # 预警阈值
