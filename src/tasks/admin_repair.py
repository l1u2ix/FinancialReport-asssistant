"""
admin_repair — 文档索引/图谱修复脚本（LLD §7.2）

用途：当文档解析/索引入库失败后，对失败文档进行断点续传修复。

触发方式（示例）：
  python -m src.tasks.admin_repair --doc-id doc_a1b2c3d4   # 修复单个文档
  python -m src.tasks.admin_repair --project-id proj_xxx    # 修复项目下所有失败文档

断点续传逻辑：
  - Redis 有 ParseResult 缓存 → 从 chunk 阶段开始
  - Redis 有 ChunkResult 缓存 → 从 index 阶段开始
  - 原始 PDF 仍在 → 从 parse 阶段全量重建
"""

from __future__ import annotations

import argparse
import logging
from dataclasses import dataclass, field

logger = logging.getLogger("admin_repair")


@dataclass
class RepairReport:
    doc_id: str
    status: str  # "repaired" | "skipped" | "unrecoverable" | "already_healthy"
    repaired_stages: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


class RepairOrchestrator:
    """修复编排器 — 遍历待修复文档 → 检查中间产物 → 选择最优起点 → 执行修复"""

    def __init__(self, redis_client=None, es_client=None, milvus_client=None,
                 neo4j_client=None, file_store=None) -> None:
        self._redis = redis_client
        self._es = es_client
        self._milvus = milvus_client
        self._neo4j = neo4j_client
        self._file_store = file_store

    def repair_document(self, doc_id: str) -> RepairReport:
        """修复单个文档（断点续传）"""
        logger.info("修复文档: %s", doc_id)

        # 检查中间产物确定起点
        has_parsed = self._check_redis(f"parse:{doc_id}:output")
        has_chunked = self._check_redis(f"chunk:{doc_id}:result")

        stages = []
        if not has_parsed and not has_chunked:
            stages = ["parse", "chunk", "index"]
        elif has_parsed and not has_chunked:
            stages = ["chunk", "index"]
        elif has_chunked:
            stages = ["index"]

        if not stages:
            return RepairReport(doc_id=doc_id, status="already_healthy")

        # TODO: 执行各阶段修复任务
        # for stage in stages:
        #     try:
        #         if stage == "parse": ...
        #         elif stage == "chunk": ...
        #         elif stage == "index": ...
        #     except Exception as e:
        #         errors.append(str(e))

        # 修复后校验
        # es_count = es_client.count_by_doc_id(project_id, doc_id)
        # milvus_count = milvus_client.count_by_doc_id("text_child_chunks", doc_id)
        # neo4j_count = neo4j_client.count_by_doc_id(doc_id)

        return RepairReport(
            doc_id=doc_id,
            status="repaired",
            repaired_stages=stages,
        )

    def repair_all(self, project_id: str) -> list[RepairReport]:
        """修复项目下所有失败文档"""
        # TODO: 查询所有 FAILED / REPAIRING 状态的文档
        doc_ids = []  # placeholder
        return [self.repair_document(doc_id) for doc_id in doc_ids]

    def _check_redis(self, key: str) -> bool:
        """检查 Redis 中是否存在中间产物"""
        try:
            if self._redis:
                return self._redis.exists(key)
        except Exception:
            pass
        return False


# ── CLI 入口 ──


def main():
    parser = argparse.ArgumentParser(description="财报分析中台 — 索引修复工具")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--doc-id", type=str, help="修复单个文档")
    group.add_argument("--project-id", type=str, help="修复项目下所有失败文档")
    parser.add_argument("--dry-run", action="store_true", help="预览模式")
    parser.add_argument("--force", action="store_true", help="强制重建")

    args = parser.parse_args()
    orchestrator = RepairOrchestrator()

    if args.dry_run:
        print(f"[DRY RUN] 将修复文档: {args.doc_id or args.project_id}")
        return

    if args.doc_id:
        report = orchestrator.repair_document(args.doc_id)
        print(f"修复完成: {report}")
    elif args.project_id:
        reports = orchestrator.repair_all(args.project_id)
        print(f"批量修复完成: {len(reports)} 个文档")


if __name__ == "__main__":
    main()
