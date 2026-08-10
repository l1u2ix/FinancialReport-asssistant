"""
Celery 配置模块（LLD §3.1-§3.3）
──────────────────────────────────
覆盖默认 Celery 配置，匹配 HLD §7.1.2 硬件约束。
"""
from kombu import Queue, Exchange

# ── Broker & Result Backend ──────────────────────────────
# 由环境变量注入，默认值与 docker-compose 保持一致
import os

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379")

broker_url = f"{REDIS_URL}/0"
result_backend = f"{REDIS_URL}/1"

# ── Broker 连接超时（防止 apply_async 首次连接无限阻塞） ──
# 实测 apply_async 首次建立 broker 连接阻塞 60s+，
# 通过连接超时 + socket 超时限制，Redis 不可达时快速失败走降级。
broker_connection_timeout = 5
broker_connection_max_retries = 2
broker_transport_options = {
    "socket_connect_timeout": 5,
    "socket_timeout": 5,
}

# ── Serialization ────────────────────────────────────────
task_serializer = "json"
result_serializer = "json"
accept_content = ["json"]
timezone = "Asia/Shanghai"
enable_utc = True

# ── Worker 配置（HLD §7.1.2） ──────────────────────────
worker_concurrency = 1                # 严格单线程
worker_prefetch_multiplier = 1        # 禁止预取
worker_max_tasks_per_child = 20       # 防内存泄漏，20 个任务后重启子进程
worker_max_memory_per_child = 8 * 1024 * 1024  # 8GB 硬限制 (KB)

# ── 任务执行策略 ─────────────────────────────────────────
task_acks_late = True                 # 任务完成后确认（防丢失）
task_reject_on_worker_lost = True     # Worker 丢失时拒绝任务（触发重试）
task_track_started = True             # 追踪 STARTED 状态（WebSocket 进度推送）

# ── 重试策略 ─────────────────────────────────────────────
task_default_retry_delay = 60         # 默认重试间隔 60s
task_max_retries = 3                  # 默认最大重试 3 次

# ── 超时保护 ─────────────────────────────────────────────
# 由各任务独立配置 soft_time_limit / time_limit
# 默认全局：30min 硬超时
task_soft_time_limit = 1800
task_time_limit = 2100

# ── 结果过期 ─────────────────────────────────────────────
result_expires = 3600                 # 1 小时后清理结果
result_extended = True                # 扩展结果格式

# ── 队列定义 ─────────────────────────────────────────────
default_exchange = Exchange("default", type="direct")
task_queues = (
    Queue("celery", default_exchange, routing_key="celery"),
)

task_routes = {
    "parse_pdf":        {"queue": "celery"},
    "chunk_document":   {"queue": "celery"},
    "index_document":   {"queue": "celery"},
    "cleanup_deleted":  {"queue": "celery"},
    "admin_repair":     {"queue": "celery"},
}

# ── Beat 定时任务（Phase 8） ─────────────────────────────
beat_schedule = {}
