"""
Neo4j 客户端适配器（HLD §4.2.4 + §7.1.2 heap 512m）。

职责：
- 连接管理（neo4j AsyncDriver，连接池 max=10）
- 实体/关系批量写入（unwind + merge，幂等）
- Cypher 查询模板（4 种 LightRAG 模式，§11 详述）
- 属性索引创建（Company.name, FinancialMetric.name, FiscalYear.value）
"""

from dataclasses import dataclass
from typing import Optional

from neo4j import AsyncGraphDatabase, AsyncDriver


@dataclass
class Neo4jConfig:
    uri: str = "bolt://localhost:7687"
    user: str = "neo4j"
    password: str = ""
    max_heap: str = "512m"
    max_connection_pool_size: int = 10
    connection_timeout_s: int = 10


class Neo4jClient:
    """Neo4j 异步客户端"""

    def __init__(self, config: Neo4jConfig) -> None:
        self._cfg = config
        self._driver: Optional[AsyncDriver] = None

    async def connect(self) -> None:
        """创建 AsyncDriver"""
        self._driver = AsyncGraphDatabase.driver(
            self._cfg.uri,
            auth=(self._cfg.user, self._cfg.password),
            max_connection_pool_size=self._cfg.max_connection_pool_size,
            connection_timeout=self._cfg.connection_timeout_s,
        )

    async def close(self) -> None:
        """关闭 driver"""
        if self._driver:
            await self._driver.close()

    # ── 索引初始化 ──

    async def create_indexes(self) -> None:
        """
        创建属性索引（HLD §4.2.4）。

        对 Company.name / FinancialMetric.name / FiscalYear.value / ReportSection.title
        建立 B-tree 索引，加速 MERGE 和 MATCH 查询。
        """
        indexes = [
            "CREATE INDEX IF NOT EXISTS FOR (c:Company) ON (c.name)",
            "CREATE INDEX IF NOT EXISTS FOR (m:FinancialMetric) ON (m.name)",
            "CREATE INDEX IF NOT EXISTS FOR (f:FiscalYear) ON (f.value)",
            "CREATE INDEX IF NOT EXISTS FOR (s:ReportSection) ON (s.title)",
            "CREATE INDEX IF NOT EXISTS FOR (n) ON (n.doc_id)",
            "CREATE INDEX IF NOT EXISTS FOR (n) ON (n.project_id)",
        ]
        async with self._driver.session() as session:
            for stmt in indexes:
                await session.run(stmt)

    # ── 实体批量写入（幂等，unwind + merge） ──

    async def upsert_entities(
        self, entities: list[dict], doc_id: str, project_id: str,
    ) -> int:
        """
        批量 upsert 实体节点（HLD §4.2.4 节点类型）。

        使用 unwind + merge 模式：
        - unwind $batch AS row：展开批次
        - MERGE on (name + type)：已存在则复用，不存在则创建
        - SET doc_id / project_id 元数据
        - 返回创建的节点数
        """
        async with self._driver.session() as session:
            result = await session.run(
                """
                UNWIND $batch AS row
                MERGE (n:Entity {name: row.name, type: row.type})
                ON CREATE SET
                    n.doc_id = $doc_id,
                    n.project_id = $project_id,
                    n.value = row.value,
                    n.context = row.context,
                    n.created_at = datetime()
                ON MATCH SET
                    n.value = row.value,
                    n.context = row.context
                RETURN count(n) AS cnt
                """,
                batch=entities,
                doc_id=doc_id,
                project_id=project_id,
            )
            record = await result.single()
            return record["cnt"] if record else 0

    # ── 关系批量写入 ──

    async def upsert_relationships(
        self, triplets: list[dict], doc_id: str,
    ) -> int:
        """
        批量 upsert 关系边。

        triplets 格式: [{head_name, head_type, rel_type, tail_name, tail_type}]

        使用 unwind + MERGE：
        - MATCH head 和 tail 节点
        - MERGE 关系（避免重复创建同类型边）
        """
        async with self._driver.session() as session:
            result = await session.run(
                """
                UNWIND $batch AS row
                MATCH (h:Entity {name: row.head_name, type: row.head_type})
                MATCH (t:Entity {name: row.tail_name, type: row.tail_type})
                MERGE (h)-[r:RELATES {type: row.rel_type}]->(t)
                ON CREATE SET r.doc_id = $doc_id, r.created_at = datetime()
                RETURN count(r) AS cnt
                """,
                batch=triplets,
                doc_id=doc_id,
            )
            record = await result.single()
            return record["cnt"] if record else 0

    # ── 社区摘要写入 ──

    async def upsert_community_summary(
        self, community_id: str, summary: str,
        key_entities: list[str], doc_id: str, project_id: str,
    ) -> None:
        """
        写入社区摘要（MERGE CommunitySummary 节点）。
        """
        async with self._driver.session() as session:
            await session.run(
                """
                MERGE (c:CommunitySummary {community_id: $community_id})
                ON CREATE SET
                    c.summary = $summary,
                    c.key_entities = $key_entities,
                    c.doc_id = $doc_id,
                    c.project_id = $project_id,
                    c.created_at = datetime()
                ON MATCH SET
                    c.summary = $summary,
                    c.key_entities = $key_entities
                """,
                community_id=community_id,
                summary=summary,
                key_entities=key_entities,
                doc_id=doc_id,
                project_id=project_id,
            )

    # ── 图谱查询（4 种模式的基础 Cypher 模板，§11 详述触发逻辑） ──

    async def query_local(
        self, entity_names: list[str], project_id: str, top_k: int = 10,
    ) -> list[dict]:
        """Local 模式：查询指定实体的邻居子图"""
        async with self._driver.session() as session:
            result = await session.run(
                """
                MATCH (n:Entity)-[r:RELATES]-(m:Entity)
                WHERE n.name IN $names AND n.project_id = $project_id
                RETURN n.name AS source, type(r) AS relation, m.name AS target,
                       n.value AS source_value, m.value AS target_value
                LIMIT $top_k
                """,
                names=entity_names, project_id=project_id, top_k=top_k,
            )
            return [record.data() async for record in result]

    async def query_global(
        self, community_ids: list[str], project_id: str,
    ) -> list[dict]:
        """Global 模式：查询社区摘要节点"""
        async with self._driver.session() as session:
            result = await session.run(
                """
                MATCH (c:CommunitySummary)
                WHERE c.community_id IN $ids AND c.project_id = $project_id
                RETURN c.summary AS summary, c.key_entities AS entities
                LIMIT 3
                """,
                ids=community_ids, project_id=project_id,
            )
            return [record.data() async for record in result]

    async def query_hybrid(
        self, entity_names: list[str], community_ids: list[str], project_id: str,
    ) -> list[dict]:
        """Hybrid 模式：Local + Global 合并"""
        local = await self.query_local(entity_names, project_id)
        global_ = await self.query_global(community_ids, project_id)
        return local + global_

    # ── 维护 ──

    async def delete_by_doc_id(self, doc_id: str) -> int:
        """删除指定文档的所有节点和关系（级联删除用）"""
        async with self._driver.session() as session:
            result = await session.run(
                "MATCH (n) WHERE n.doc_id = $doc_id DETACH DELETE n RETURN count(n) AS cnt",
                doc_id=doc_id,
            )
            record = await result.single()
            return record["cnt"] if record else 0
