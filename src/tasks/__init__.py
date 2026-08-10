# 显式导入任务模块，确保 autodiscover_tasks 能发现所有 shared_task
from . import chain_tasks      # noqa: F401
from . import cleanup_tasks    # noqa: F401
from . import admin_repair     # noqa: F401
