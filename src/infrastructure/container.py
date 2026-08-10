"""
依赖注入容器（LLD §1.2.5）— AppContainer IoC

FastAPI 通过 Depends() 从容器获取领域服务实例。
使用延迟初始化避免启动时全量连接。
"""

from __future__ import annotations

from typing import Optional, Any


class AppContainer:
    """应用级 IoC 容器 — 延迟初始化所有基础设施组件"""

    def __init__(self, config: Optional[dict] = None) -> None:
        self._config = config or {}
        self._gpu_manager: Any = None
        self._cache_manager: Any = None
        self._es_client: Any = None
        self._milvus_client: Any = None
        self._neo4j_client: Any = None
        self._deepseek_client: Any = None
        self._prompt_manager: Any = None
        self._document_service: Any = None
        self._retrieval_engine: Any = None

    # ── 基础设施工厂 ──

    @property
    def config(self) -> dict:
        return self._config

    @property
    def gpu_manager(self):
        if self._gpu_manager is None:
            from src.infrastructure.gpu.gpu_resource_manager import GPUResourceManager

            self._gpu_manager = GPUResourceManager(self._config.get("gpu", {}))
        return self._gpu_manager

    @property
    def cache_manager(self):
        if self._cache_manager is None:
            from src.infrastructure.cache.cache_manager import CacheManager

            redis_url = self._config.get("storage", {}).get("redis", {}).get("url", "")
            cache_cfg = self._config.get("cache", {})
            self._cache_manager = CacheManager(None, cache_cfg)  # redis_client 延迟注入
        return self._cache_manager

    @property
    def es_client(self):
        if self._es_client is None:
            from src.infrastructure.clients.es_client import ESClient, ESConfig

            es_cfg = self._config.get("storage", {}).get("elasticsearch", {})
            self._es_client = ESClient(ESConfig(url=es_cfg.get("url", "http://localhost:9200")))
        return self._es_client

    @property
    def milvus_client(self):
        if self._milvus_client is None:
            from src.infrastructure.clients.milvus_client import MilvusClient, MilvusConfig

            milvus_cfg = self._config.get("storage", {}).get("milvus", {})
            self._milvus_client = MilvusClient(
                MilvusConfig(host=milvus_cfg.get("host", "localhost"), port=milvus_cfg.get("port", 19530))
            )
        return self._milvus_client

    @property
    def neo4j_client(self):
        if self._neo4j_client is None:
            from src.infrastructure.clients.neo4j_client import Neo4jClient, Neo4jConfig

            neo4j_cfg = self._config.get("storage", {}).get("neo4j", {})
            self._neo4j_client = Neo4jClient(
                Neo4jConfig(
                    uri=neo4j_cfg.get("uri", "bolt://localhost:7687"),
                    user=neo4j_cfg.get("user", "neo4j"),
                    password=neo4j_cfg.get("password", ""),
                )
            )
        return self._neo4j_client

    @property
    def deepseek_client(self):
        if self._deepseek_client is None:
            from src.infrastructure.clients.deepseek_client import DeepSeekClient, LLMConfig

            llm_cfg = self._config.get("llm", {})
            primary = llm_cfg.get("primary", {})
            fallback = llm_cfg.get("fallback", {})
            self._deepseek_client = DeepSeekClient(
                LLMConfig(
                    primary_base_url=primary.get("base_url", ""),
                    primary_api_key=primary.get("api_key", ""),
                    primary_model=primary.get("model", "deepseek-chat"),
                    fallback_base_url=fallback.get("base_url", ""),
                    fallback_api_key=fallback.get("api_key", ""),
                    fallback_model=fallback.get("model", "deepseek-chat"),
                )
            )
        return self._deepseek_client

    @property
    def prompt_manager(self):
        if self._prompt_manager is None:
            from src.infrastructure.prompt.prompt_manager import PromptManager

            self._prompt_manager = PromptManager()
        return self._prompt_manager

    # ── 领域服务工厂 ──

    @property
    def document_service(self):
        if self._document_service is None:
            from src.domain.services.document_service import DocumentService

            self._document_service = DocumentService(
                doc_repo=None,  # 由路由层注入具体实现
                file_store=None,
            )
        return self._document_service

    @property
    def retrieval_engine(self):
        if self._retrieval_engine is None:
            from src.domain.services.retrieval_engine import RetrievalEngine, RetrievalConfig
            from src.domain.services.intent_router import IntentRouter

            self._retrieval_engine = RetrievalEngine(
                text_retriever=None,  # 由路由层注入
                intent_router=IntentRouter(self.deepseek_client, self.prompt_manager),
                config=RetrievalConfig(**self._config.get("retrieval", {})),
            )
        return self._retrieval_engine


# 全局单例
container = AppContainer()
