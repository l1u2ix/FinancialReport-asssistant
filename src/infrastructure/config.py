"""
ConfigLoader — 从 config.yaml 加载配置，支持 ${ENV_VAR:default} 环境变量覆盖。

对应 LLD §7.1 完整 config.yaml 的解析与访问。
"""

from __future__ import annotations

import os
import re
from typing import Any

import yaml


# 匹配 ${ENV_VAR:default_value} 模式
# 冒号后面的部分为默认值，可以为空字符串
_ENV_PATTERN = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*):([^}]*)\}")


class ConfigLoader:
    """从 config.yaml 加载配置，支持 ${ENV_VAR:default} 环境变量覆盖。"""

    def __init__(self, config_path: str) -> None:
        """
        Args:
            config_path: config.yaml 文件的绝对路径

        Raises:
            FileNotFoundError: 配置文件不存在
            yaml.YAMLError: YAML 语法错误
        """
        self._config_path = config_path
        self._config: dict = self.load()

    # ------------------------------------------------------------------
    # 公共 API
    # ------------------------------------------------------------------

    def load(self) -> dict:
        """加载 YAML 文件，递归解析所有 ${ENV_VAR:default} 占位符。

        解析规则：
        1. 扫描每个 YAML 叶子字符串值
        2. 匹配模式 ${VAR_NAME:default_value}
        3. 检查 os.environ.get('VAR_NAME')，有则使用环境变量值
        4. 无则使用 default_value
        5. 不支持嵌套引用（如 ${A:${B:fallback}}）

        Returns:
            解析后的完整配置字典

        Raises:
            FileNotFoundError: 配置文件不存在
            yaml.YAMLError: YAML 语法错误
        """
        if not os.path.isfile(self._config_path):
            raise FileNotFoundError(f"配置文件不存在: {self._config_path}")

        with open(self._config_path, "r", encoding="utf-8") as fh:
            raw = yaml.safe_load(fh)

        if raw is None:
            return {}

        return self._resolve_env_vars(raw)

    def get(self, path: str) -> Any:
        """通过点号路径访问配置值。

        Args:
            path: 点号分隔的路径，如 "gpu.models.bge_m3.name"

        Returns:
            对应路径的值

        Raises:
            KeyError: 路径不存在
        """
        keys = path.split(".")
        node: Any = self._config
        for i, key in enumerate(keys):
            if isinstance(node, dict) and key in node:
                node = node[key]
            else:
                traversed = ".".join(keys[:i])
                raise KeyError(
                    f"配置路径 '{path}' 不存在: "
                    f"'{traversed}' 下没有键 '{key}'"
                )
        return node

    # ------------------------------------------------------------------
    # 内部实现
    # ------------------------------------------------------------------

    def _resolve_env_vars(self, data: Any) -> Any:
        """递归遍历配置树，对叶子字符串值进行环境变量替换。"""
        if isinstance(data, dict):
            return {key: self._resolve_env_vars(value) for key, value in data.items()}
        if isinstance(data, list):
            return [self._resolve_env_vars(item) for item in data]
        if isinstance(data, str):
            return self._resolve_string(data)
        return data

    @staticmethod
    def _resolve_string(value: str) -> Any:
        """解析单个字符串中的 ${ENV_VAR:default} 占位符。

        若整个字符串就是一个占位符且没有其他内容，则保留环境变量的原始类型
        （例如布尔值 "true"/"false" 保持为字符串，因为 YAML 层面已处理类型）。
        若占位符嵌入在更长字符串中，则进行文本替换。
        """
        # 快速路径：不含 ${ 则直接返回
        if "${" not in value:
            return value

        # 情况 1：整个值就是单个占位符，如 "${APP_DEBUG:false}"
        if _ENV_PATTERN.fullmatch(value):
            match = _ENV_PATTERN.fullmatch(value)
            assert match is not None
            var_name, default = match.groups()
            return os.environ.get(var_name, default)

        # 情况 2：占位符嵌入在更长字符串中，进行替换
        def _replacer(m: re.Match[str]) -> str:
            var_name, default = m.groups()
            return os.environ.get(var_name, default)

        return _ENV_PATTERN.sub(_replacer, value)
