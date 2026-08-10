"""
ConfigLoader 单元测试。

测试范围：
- 加载有效的 config.yaml
- 环境变量覆盖
- 默认值 fallback
- 点号路径访问 get()
- FileNotFoundError
- yaml.YAMLError

使用 unittest（内置模块），无需外部依赖。
运行方式：python -m unittest tests.test_config -v
"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

from src.infrastructure.config import ConfigLoader


# ============================================================
# 辅助函数
# ============================================================

def _write_yaml(path: str, content: str) -> None:
    """将 YAML 字符串写入文件（确保目录存在）。"""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(content, encoding="utf-8")


# ============================================================
# 测试：加载有效的 config.yaml
# ============================================================

class TestLoadValidConfig(unittest.TestCase):
    """加载合法 YAML 配置。"""

    def test_load_flat_config(self):
        """加载简单的 flat 配置。"""
        tmpdir = tempfile.mkdtemp()
        config_path = os.path.join(tmpdir, "config.yaml")
        _write_yaml(config_path, "name: test\nversion: 1\n")
        loader = ConfigLoader(config_path)
        self.assertEqual(loader.load(), {"name": "test", "version": 1})

    def test_load_nested_config(self):
        """加载嵌套配置并可直接通过字典层级访问。"""
        tmpdir = tempfile.mkdtemp()
        config_path = os.path.join(tmpdir, "config.yaml")
        _write_yaml(
            config_path,
            "app:\n  name: FinancialReport\n  debug: false\nserver:\n  port: 8000\n",
        )
        loader = ConfigLoader(config_path)
        cfg = loader.load()
        self.assertEqual(cfg["app"]["name"], "FinancialReport")
        self.assertIs(cfg["app"]["debug"], False)
        self.assertEqual(cfg["server"]["port"], 8000)

    def test_load_empty_yaml_returns_empty_dict(self):
        """空 YAML 返回空字典。"""
        tmpdir = tempfile.mkdtemp()
        config_path = os.path.join(tmpdir, "empty.yaml")
        _write_yaml(config_path, "")
        loader = ConfigLoader(config_path)
        self.assertEqual(loader.load(), {})

    def test_list_values_preserved(self):
        """列表类型值保持不变。"""
        tmpdir = tempfile.mkdtemp()
        config_path = os.path.join(tmpdir, "config.yaml")
        _write_yaml(config_path, 'allowed_mime_types: ["application/pdf", "text/plain"]\n')
        loader = ConfigLoader(config_path)
        self.assertEqual(loader.load()["allowed_mime_types"], ["application/pdf", "text/plain"])


# ============================================================
# 测试：环境变量覆盖
# ============================================================

class TestEnvVarOverride(unittest.TestCase):
    """验证 ${ENV_VAR:default} 环境变量覆盖。"""

    def test_env_var_overrides_default(self):
        """环境变量存在时优先使用环境变量。"""
        with patch.dict(os.environ, {"TEST_VAR": "override"}, clear=False):
            tmpdir = tempfile.mkdtemp()
            config_path = os.path.join(tmpdir, "config.yaml")
            _write_yaml(config_path, "key: ${TEST_VAR:default_value}\n")
            loader = ConfigLoader(config_path)
            self.assertEqual(loader.load()["key"], "override")

    def test_default_used_when_env_var_missing(self):
        """环境变量不存在时使用默认值。"""
        with patch.dict(os.environ, {}, clear=True):
            tmpdir = tempfile.mkdtemp()
            config_path = os.path.join(tmpdir, "config.yaml")
            _write_yaml(config_path, "key: ${NONEXISTENT_VAR_98765:my_default}\n")
            loader = ConfigLoader(config_path)
            self.assertEqual(loader.load()["key"], "my_default")

    def test_empty_default_when_env_missing(self):
        """环境变量不存在且默认值为空时返回空字符串。"""
        with patch.dict(os.environ, {}, clear=True):
            tmpdir = tempfile.mkdtemp()
            config_path = os.path.join(tmpdir, "config.yaml")
            _write_yaml(config_path, "secret: ${MISSING_SECRET:}\n")
            loader = ConfigLoader(config_path)
            self.assertEqual(loader.load()["secret"], "")

    def test_multiple_env_vars_in_one_file(self):
        """同一文件中多个环境变量各自独立解析。"""
        with patch.dict(
            os.environ,
            {"ES_URL": "http://elastic:9200", "LOG_LEVEL": "DEBUG"},
            clear=False,
        ):
            tmpdir = tempfile.mkdtemp()
            config_path = os.path.join(tmpdir, "config.yaml")
            _write_yaml(
                config_path,
                "storage:\n  url: ${ES_URL:http://localhost:9200}\nlogging:\n  level: ${LOG_LEVEL:INFO}\n",
            )
            loader = ConfigLoader(config_path)
            cfg = loader.load()
            self.assertEqual(cfg["storage"]["url"], "http://elastic:9200")
            self.assertEqual(cfg["logging"]["level"], "DEBUG")

    def test_env_var_in_list_item(self):
        """列表元素中的环境变量也会被解析。"""
        with patch.dict(os.environ, {"HOST": "0.0.0.0"}, clear=False):
            tmpdir = tempfile.mkdtemp()
            config_path = os.path.join(tmpdir, "config.yaml")
            _write_yaml(config_path, "hosts:\n  - ${HOST:127.0.0.1}\n  - 192.168.1.1\n")
            loader = ConfigLoader(config_path)
            self.assertEqual(loader.load()["hosts"], ["0.0.0.0", "192.168.1.1"])

    def test_partial_substitution_in_string(self):
        """占位符嵌入在更长字符串中的替换。"""
        with patch.dict(os.environ, {"BASE": "/data"}, clear=False):
            tmpdir = tempfile.mkdtemp()
            config_path = os.path.join(tmpdir, "config.yaml")
            _write_yaml(config_path, "path: ${BASE:./default}/logs/app.log\n")
            loader = ConfigLoader(config_path)
            self.assertEqual(loader.load()["path"], "/data/logs/app.log")


# ============================================================
# 测试：默认值 fallback
# ============================================================

class TestDefaultFallback(unittest.TestCase):
    """验证默认值行为。"""

    def test_init_caches_resolved_config(self):
        """__init__ 中的 _config 缓存不受后续环境变量变更影响。"""
        with patch.dict(os.environ, {}, clear=True):
            tmpdir = tempfile.mkdtemp()
            config_path = os.path.join(tmpdir, "config.yaml")
            _write_yaml(config_path, "debug: ${APP_DEBUG:false}\n")
            loader = ConfigLoader(config_path)
            # _config 是在 __init__ 时解析并缓存的
            self.assertEqual(loader._config["debug"], "false")

            # 后面设置环境变量不应影响已缓存的 _config
            with patch.dict(os.environ, {"APP_DEBUG": "true"}):
                self.assertEqual(loader._config["debug"], "false")

            # 显式调用 load() 会重新读取文件并解析环境变量
            with patch.dict(os.environ, {"APP_DEBUG": "true"}):
                reloaded = loader.load()
                self.assertEqual(reloaded["debug"], "true")

    def test_no_placeholder_string_passthrough(self):
        """不含占位符的字符串原样返回。"""
        tmpdir = tempfile.mkdtemp()
        config_path = os.path.join(tmpdir, "config.yaml")
        _write_yaml(config_path, 'name: "FinancialReport-Assistant"\n')
        loader = ConfigLoader(config_path)
        self.assertEqual(loader.load()["name"], "FinancialReport-Assistant")


# ============================================================
# 测试：点号路径访问 get()
# ============================================================

class TestDotPathAccess(unittest.TestCase):
    """验证 get() 点号路径访问。"""

    @classmethod
    def setUpClass(cls):
        """创建共享的 ConfigLoader 实例。"""
        tmpdir = tempfile.mkdtemp()
        config_path = os.path.join(tmpdir, "config.yaml")
        _write_yaml(
            config_path,
            """
gpu:
  models:
    bge_m3:
      name: "BAAI/bge-m3"
      precision: "int8"
      expected_vram_mb: 574
      perpetual: true
    reranker:
      name: "BAAI/bge-reranker-v2-m3"
      precision: "fp16"
      expected_vram_mb: 1126
server:
  host: "0.0.0.0"
  port: 8000
""",
        )
        cls.loader = ConfigLoader(config_path)

    def test_simple_key(self):
        self.assertEqual(self.loader.get("server.port"), 8000)

    def test_nested_path(self):
        self.assertEqual(self.loader.get("gpu.models.bge_m3.name"), "BAAI/bge-m3")

    def test_deep_nested_path(self):
        self.assertEqual(self.loader.get("gpu.models.bge_m3.expected_vram_mb"), 574)

    def test_boolean_value(self):
        self.assertIs(self.loader.get("gpu.models.bge_m3.perpetual"), True)

    def test_missing_top_level_key_raises_keyerror(self):
        with self.assertRaises(KeyError):
            self.loader.get("nonexistent.key")

    def test_missing_nested_key_raises_keyerror(self):
        with self.assertRaises(KeyError):
            self.loader.get("gpu.models.bge_m3.nonexistent")

    def test_empty_path_raises(self):
        with self.assertRaises(KeyError):
            self.loader.get("")


# ============================================================
# 测试：文件不存在
# ============================================================

class TestFileNotFound(unittest.TestCase):
    """验证文件不存在时抛出 FileNotFoundError。"""

    def test_missing_file_raises(self):
        with self.assertRaises(FileNotFoundError):
            ConfigLoader("/nonexistent/path/config.yaml")


# ============================================================
# 测试：YAML 语法错误
# ============================================================

class TestYamlSyntaxError(unittest.TestCase):
    """验证 YAML 语法错误时抛出异常。"""

    def test_invalid_yaml_raises(self):
        tmpdir = tempfile.mkdtemp()
        config_path = os.path.join(tmpdir, "broken.yaml")
        _write_yaml(config_path, "key: [unclosed list\n")
        with self.assertRaises(yaml.YAMLError):
            ConfigLoader(config_path)


# ============================================================
# 测试：加载真实 config.yaml（只读，不依赖真实环境变量）
# ============================================================

class TestRealConfigFile(unittest.TestCase):
    """使用项目真实的 config.yaml 进行集成级验证。"""

    @classmethod
    def setUpClass(cls):
        project_root = Path(__file__).parent.parent
        config_path = project_root / "src" / "config" / "config.yaml"
        if not config_path.is_file():
            raise unittest.SkipTest("config.yaml 不存在，跳过集成测试")
        cls.real_loader = ConfigLoader(str(config_path))

    def test_load_top_level_sections(self):
        cfg = self.real_loader.load()
        expected_sections = [
            "app", "server", "storage", "celery", "gpu",
            "retrieval", "llm", "cache", "chunking",
            "prompts", "session", "overload", "logging", "monitoring",
        ]
        for section in expected_sections:
            self.assertIn(section, cfg, f"缺少配置节: {section}")

    def test_get_nested_value(self):
        self.assertEqual(self.real_loader.get("app.name"), "FinancialReport-Assistant")
        self.assertEqual(self.real_loader.get("gpu.total_vram_mb"), 6144)
        self.assertEqual(self.real_loader.get("storage.allowed_mime_types"), ["application/pdf"])

    def test_env_var_resolved_to_default_when_not_set(self):
        # 本地开发环境一般不会设置 ES_URL
        url = self.real_loader.get("storage.elasticsearch.url")
        self.assertIsInstance(url, str)
        # 如果有默认值就是 http://localhost:9200，如果环境变量设置了就是别的值
        self.assertTrue(url.startswith("http"))

    def test_deep_nested_get(self):
        self.assertIsInstance(self.real_loader.get("gpu.models.bge_m3.perpetual"), bool)
        self.assertEqual(self.real_loader.get("retrieval.intent_weights.numeric.bm25"), 0.8)
        self.assertEqual(self.real_loader.get("storage.redis.eviction_policy"), "allkeys-lru")
