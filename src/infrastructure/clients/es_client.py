"""
Elasticsearch 客户端适配器（HLD §4.2.2 + §7.1.2）。

职责：
- 索引管理（创建/删除/关闭，按 project_{id}_docs 命名）
- 父块 bulk index（批量大小 100，超时 30s）
- BM25 检索（IK 分词器 + Boolean filter）
- 文档级元数据 CRUD
"""

from dataclasses import dataclass
from typing import Optional

from elasticsearch import AsyncElasticsearch


@dataclass
class ESConfig:
    url: str = "http://localhost:9200"
    heap_size: str = "1g"  # HLD §7.1.2
    index_prefix: str = "project"  # -> project_{project_id}_docs
    bulk_chunk_size: int = 100  # 每批 bulk 条数
    bulk_timeout_s: int = 30
    # BM25 检索默认值
    default_top_k: int = 50
    # 分词器：ik_smart（需安装 IK 插件）或 standard（内置）
    analyzer: str = "standard"


class ESClient:
    """Elasticsearch 异步客户端"""

    def __init__(self, config: ESConfig) -> None:
        self._cfg = config
        self._conn: Optional[AsyncElasticsearch] = None

    async def _ensure_conn(self) -> AsyncElasticsearch:
        """延迟初始化连接（不启用 sniffing，单机部署无节点发现需求）"""
        if self._conn is None:
            # elasticsearch-py 8.17+ 使用 sniff_on_node_failure 替代 sniff_on_connection_fail
            self._conn = AsyncElasticsearch(
                [self._cfg.url],
                sniff_on_start=False,
                sniff_on_node_failure=False,
            )
        return self._conn

    # ── 索引生命周期 ──

    def index_name(self, project_id: str) -> str:
        """索引命名：project_{project_id}_docs"""
        return f"{self._cfg.index_prefix}_{project_id}_docs"

    async def create_index(self, project_id: str) -> None:
        """
        创建项目索引（含 IK 分词器 Mapping，HLD §4.2.2）。

        Settings: number_of_shards=1, number_of_replicas=0, refresh_interval=5s
        Mappings:
          - text + headings_context: analyzer=ik_smart, index_options=positions
          - doc_id/company/chunk_type: keyword
          - fiscal_year/page_num/doc_version: integer
          - page_range: integer_range
          - created_at: date
        """
        es = await self._ensure_conn()
        index = self.index_name(project_id)
        if await es.indices.exists(index=index):
            return
        await es.indices.create(
            index=index,
            body={
                "settings": {
                    "number_of_shards": 1,
                    "number_of_replicas": 0,
                    "refresh_interval": "5s",
                },
                "mappings": {
                    "properties": {
                        "doc_id": {"type": "keyword"},
                        "parent_chunk_id": {"type": "keyword"},
                        "text": {
                            "type": "text",
                            "analyzer": "standard",
                            "search_analyzer": "standard",
                            "index_options": "positions",
                        },
                        "headings_context": {
                            "type": "text",
                            "analyzer": "standard",
                        },
                        "page_range": {"type": "integer_range"},
                        "token_count": {"type": "integer"},
                        "chunk_type": {"type": "keyword"},
                        "project_id": {"type": "keyword"},
                        "company": {"type": "keyword"},
                        "fiscal_year": {"type": "integer"},
                        "doc_title": {"type": "text", "analyzer": "standard"},
                        "doc_version": {"type": "integer"},
                        "page_num": {"type": "integer"},
                        "created_at": {"type": "date"},
                    }
                },
            },
        )

    async def close_index(self, project_id: str) -> None:
        """归档：关闭索引释放内存（HLD §4.3）"""
        es = await self._ensure_conn()
        await es.indices.close(index=self.index_name(project_id))

    # ── 写入 ──

    async def bulk_index_parents(self, chunks: list[dict]) -> int:
        """
        父块 bulk 写入，batch_size=100，_id=parent_chunk_id 保证幂等。

        每个 chunk dict 必须包含:
          doc_id, parent_chunk_id, text, headings_context,
          page_range(gte/lte), token_count, chunk_type,
          project_id, company, fiscal_year, page_num, doc_version

        返回成功写入的文档数。
        """
        es = await self._ensure_conn()
        indexed = 0
        for i in range(0, len(chunks), self._cfg.bulk_chunk_size):
            batch = chunks[i : i + self._cfg.bulk_chunk_size]
            body = []
            for ch in batch:
                body.append(
                    {
                        "index": {
                            "_index": self.index_name(ch["project_id"]),
                            "_id": ch.get("parent_chunk_id", ""),
                        }
                    }
                )
                body.append(
                    {
                        "doc_id": ch["doc_id"],
                        "parent_chunk_id": ch["parent_chunk_id"],
                        "text": ch["text"],
                        "headings_context": ch.get("headings_context", ""),
                        "page_range": {
                            "gte": ch["page_range"]["gte"],
                            "lte": ch["page_range"]["lte"],
                        },
                        "token_count": ch.get("token_count", 0),
                        "chunk_type": ch["chunk_type"],
                        "project_id": ch["project_id"],
                        "company": ch.get("company", ""),
                        "fiscal_year": ch.get("fiscal_year", 0),
                        "page_num": ch.get("page_num", 0),
                        "doc_version": ch.get("doc_version", 1),
                    }
                )
            resp = await es.bulk(
                body=body, timeout=f"{self._cfg.bulk_timeout_s}s"
            )
            if not resp.get("errors"):
                indexed += len(batch)
        return indexed

    # ── 检索 ──

    async def bm25_search(
        self,
        query: str,
        project_id: str,
        top_k: int = 50,
        filter_fiscal_year: Optional[int] = None,
        filter_company: Optional[str] = None,
    ) -> list[dict]:
        """
        BM25 检索：multi_match(text^2, headings_context) + bool filter(project_id)。

        查询 DSL：
        - multi_match: text 权重 ×2, headings_context 权重 ×1
        - bool filter: project_id 强制注入（HLD §5.2 数据隔离）
        - 可选 filter: fiscal_year / company
        """
        es = await self._ensure_conn()
        must_clauses = [
            {
                "multi_match": {
                    "query": query,
                    "fields": ["text^2", "headings_context"],
                    "type": "best_fields",
                }
            }
        ]
        filter_clauses = [{"term": {"project_id": project_id}}]
        if filter_fiscal_year is not None:
            filter_clauses.append({"term": {"fiscal_year": filter_fiscal_year}})
        if filter_company is not None:
            filter_clauses.append({"term": {"company": filter_company}})

        resp = await es.search(
            index=self.index_name(project_id),
            body={
                "query": {
                    "bool": {"must": must_clauses, "filter": filter_clauses}
                },
                "size": top_k,
                "_source": [
                    "doc_id",
                    "parent_chunk_id",
                    "text",
                    "page_num",
                    "headings_context",
                ],
            },
        )
        return [
            {**hit["_source"], "score": hit["_score"]}
            for hit in resp["hits"]["hits"]
        ]

    # ── 维护 ──

    async def delete_by_doc_id(self, project_id: str, doc_id: str) -> int:
        """删除指定文档的所有父块（级联删除用）"""
        es = await self._ensure_conn()
        resp = await es.delete_by_query(
            index=self.index_name(project_id),
            body={"query": {"term": {"doc_id": doc_id}}},
            conflicts="proceed",
        )
        return resp.get("deleted", 0)

    async def count_by_doc_id(self, project_id: str, doc_id: str) -> int:
        """统计文档父块数（admin_repair 验证用）"""
        es = await self._ensure_conn()
        resp = await es.count(
            index=self.index_name(project_id),
            body={"query": {"term": {"doc_id": doc_id}}},
        )
        return resp.get("count", 0)
