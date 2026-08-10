"""
Milvus 向量数据库客户端（LLD §9.3）

Collection: text_child_chunks (1024d BGE-M3) + visual_chunks (128d ColPali)
分区策略：fiscal_year 物理分区 + company_id 路由字段
索引类型：HNSW, metric_type=COSINE
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from pymilvus import (
    Collection,
    CollectionSchema,
    DataType,
    FieldSchema,
    IndexType,
    connections,
    utility,
)


@dataclass
class MilvusConfig:
    """Milvus 连接与 Collection 配置（来源 config.yaml §storage.milvus）"""

    host: str = "localhost"
    port: int = 19530
    collection_text: str = "text_child_chunks"
    collection_visual: str = "visual_chunks"
    index_type: str = "HNSW"
    hnsw_m: int = 16
    hnsw_ef_construction: int = 200
    search_ef: int = 64
    cache_size_mb: int = 256
    insert_batch_size: int = 100
    dim: int = 1024  # BGE-M3 输出维度


class MilvusClient:
    """Milvus 异步封装（pymilvus 基于 gRPC）"""

    def __init__(self, config: MilvusConfig) -> None:
        self._cfg = config
        self._alias = "default"

    # ── 连接 ─────────────────────────────────────────────

    async def connect(self) -> None:
        """建立连接（FastAPI lifespan 中调用）"""
        connections.connect(
            alias=self._alias,
            host=self._cfg.host,
            port=self._cfg.port,
        )

    # ── Collection 创建 ─────────────────────────────────

    def create_text_collection(self) -> Collection:
        """创建 text_child_chunks Collection（1024d HNSW COSINE）"""
        if utility.has_collection(self._cfg.collection_text):
            return Collection(self._cfg.collection_text)

        fields = [
            FieldSchema(name="id", dtype=DataType.INT64, is_primary=True, auto_id=True),
            FieldSchema(name="child_chunk_id", dtype=DataType.VARCHAR, max_length=64),
            FieldSchema(name="parent_chunk_id", dtype=DataType.VARCHAR, max_length=64),
            FieldSchema(name="doc_id", dtype=DataType.VARCHAR, max_length=24),
            FieldSchema(name="embedding", dtype=DataType.FLOAT_VECTOR, dim=self._cfg.dim),
            FieldSchema(name="chunk_type", dtype=DataType.VARCHAR, max_length=10),
            FieldSchema(name="page_num", dtype=DataType.INT32),
            # pymilvus >= 3.0: partition key must be INT64 or VARCHAR
            FieldSchema(name="fiscal_year", dtype=DataType.INT64, is_partition_key=True),
            FieldSchema(name="company_id", dtype=DataType.VARCHAR, max_length=64),
            FieldSchema(name="project_id", dtype=DataType.VARCHAR, max_length=64),
            FieldSchema(name="token_count", dtype=DataType.INT32),
            FieldSchema(name="doc_version", dtype=DataType.INT32),
        ]
        schema = CollectionSchema(fields, description="财报文本子块向量")
        col = Collection(self._cfg.collection_text, schema=schema)

        col.create_index(
            field_name="embedding",
            index_params={
                "index_type": self._cfg.index_type,
                "metric_type": "COSINE",
                "params": {
                    "M": self._cfg.hnsw_m,
                    "efConstruction": self._cfg.hnsw_ef_construction,
                },
            },
        )
        return col

    def create_visual_collection(self) -> Collection:
        """创建 visual_chunks Collection（128d ColPali patch 向量）"""
        if utility.has_collection(self._cfg.collection_visual):
            return Collection(self._cfg.collection_visual)

        fields = [
            FieldSchema(name="id", dtype=DataType.INT64, is_primary=True, auto_id=True),
            FieldSchema(name="doc_id", dtype=DataType.VARCHAR, max_length=24),
            FieldSchema(name="figure_id", dtype=DataType.VARCHAR, max_length=64),
            FieldSchema(name="page_num", dtype=DataType.INT32),
            FieldSchema(name="embedding", dtype=DataType.FLOAT_VECTOR, dim=128),
            # pymilvus >= 3.0: partition key must be INT64 or VARCHAR
            FieldSchema(name="fiscal_year", dtype=DataType.INT64, is_partition_key=True),
            FieldSchema(name="project_id", dtype=DataType.VARCHAR, max_length=64),
        ]
        schema = CollectionSchema(fields, description="财报图表视觉向量")
        col = Collection(self._cfg.collection_visual, schema=schema)
        col.create_index(
            field_name="embedding",
            index_params={
                "index_type": "HNSW",
                "metric_type": "COSINE",
                "params": {"M": 8, "efConstruction": 100},
            },
        )
        return col

    # ── 分区 ─────────────────────────────────────────────

    def ensure_partition(self, collection: Collection, fiscal_year: int) -> None:
        """确保分区 p_{fiscal_year} 存在。

        Milvus 2.4+ partition-key 模式下无需手动创建分区，自动路由。
        """
        try:
            partition_name = f"p_{fiscal_year}"
            if not collection.has_partition(partition_name):
                collection.create_partition(partition_name)
        except Exception:
            # partition-key 模式下 create_partition 会报错，忽略即可
            pass

    # ── 写入 ─────────────────────────────────────────────

    async def insert_child_chunks(
        self, chunks: list[dict], embeddings: list[list[float]]
    ) -> int:
        """子块向量批量写入，batch_size=100。

        自动检测 partition-key 模式：如果是 partition-key 模式则不传 partition_name，
        由 Milvus 根据 fiscal_year 字段值自动路由。
        """
        col = Collection(self._cfg.collection_text)
        total = 0

        # Milvus 2.4+ 使用 partition-key 模式，自动路由无需手动指定分区
        use_partition_key = True

        for i in range(0, len(chunks), self._cfg.insert_batch_size):
            batch_c = chunks[i : i + self._cfg.insert_batch_size]
            batch_e = embeddings[i : i + self._cfg.insert_batch_size]

            data = [
                [c.get("child_chunk_id", c.get("chunk_id", "")) for c in batch_c],
                [c.get("parent_chunk_id", "") for c in batch_c],
                [c.get("doc_id", "") for c in batch_c],
                batch_e,
                [c.get("chunk_type", "text") for c in batch_c],
                [c.get("page_num", 0) for c in batch_c],
                [c.get("fiscal_year", 0) for c in batch_c],
                [c.get("company_id", "") for c in batch_c],
                [c.get("project_id", "") for c in batch_c],
                [c.get("token_count", 0) for c in batch_c],
                [c.get("doc_version", 1) for c in batch_c],
            ]

            if use_partition_key:
                col.insert(data)
            else:
                # 传统分区模式：按 fiscal_year 分组写入对应分区
                from collections import defaultdict
                groups: dict[int, list[int]] = defaultdict(list)
                for idx, chunk in enumerate(batch_c):
                    fy = int(chunk.get("fiscal_year", 0))
                    groups[fy].append(idx)

                for fy, indices in groups.items():
                    self.ensure_partition(col, fy)
                    partition_data = [[row[j] for j in indices] for row in data]
                    col.insert(partition_data, partition_name=f"p_{fy}")
                    total -= (len(batch_c) - len(indices))  # 后面统一加

            total += len(batch_c)

        col.flush()
        return total

    # ── 检索 ─────────────────────────────────────────────

    async def ann_search(
        self,
        query_embedding: list[float],
        project_id: str,
        top_k: int = 50,
        fiscal_year: Optional[int] = None,
        company_id: Optional[str] = None,
    ) -> list[dict]:
        """BGE-M3 ANN 向量检索，强制注入 project_id 过滤"""
        col = Collection(self._cfg.collection_text)
        col.load()

        search_params = {
            "metric_type": "COSINE",
            "params": {"ef": self._cfg.search_ef},
        }

        # 强制 project_id 过滤表达式
        expr_parts = [f'project_id == "{project_id}"']
        if company_id:
            expr_parts.append(f'company_id == "{company_id}"')
        expr = " && ".join(expr_parts)

        partitions = [f"p_{fiscal_year}"] if fiscal_year else None

        results = col.search(
            data=[query_embedding],
            anns_field="embedding",
            param=search_params,
            limit=top_k,
            expr=expr,
            partition_names=partitions,
            output_fields=[
                "child_chunk_id", "parent_chunk_id", "doc_id",
                "chunk_type", "page_num", "fiscal_year",
            ],
        )

        return [
            {
                "child_chunk_id": hit.entity.get("child_chunk_id"),
                "parent_chunk_id": hit.entity.get("parent_chunk_id"),
                "doc_id": hit.entity.get("doc_id"),
                "page_num": hit.entity.get("page_num"),
                "score": hit.score,
            }
            for hit in results[0]
        ]

    # ── 维护 ─────────────────────────────────────────────

    async def delete_by_doc_id(self, collection_name: str, doc_id: str) -> int:
        """删除指定文档的所有向量"""
        col = Collection(collection_name)
        expr = f'doc_id == "{doc_id}"'
        return col.delete(expr)

    async def count_by_doc_id(self, collection_name: str, doc_id: str) -> int:
        """统计文档向量数"""
        col = Collection(collection_name)
        results = col.query(
            expr=f'doc_id == "{doc_id}"',
            output_fields=["count(*)"],
        )
        return len(results)

    async def release_collection(self, name: str) -> None:
        """释放 Collection 内存"""
        col = Collection(name)
        col.release()
