"""
Prompt 模板管理器（LLD §8.2-§8.6）。

职责：
1. 多版本模板发现与 Jinja2 编译缓存
2. 按 PromptContext 注入动态插槽 → 渲染
3. A/B 测试路由（trace_id 哈希分流）
4. 三层兜底执行（Layer1 → Layer2_retry → Layer3_hard_fallback）
5. 模板结构校验（三段式 block 检查）
"""

from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Optional

import yaml
from jinja2 import ChoiceLoader, Environment, FileSystemLoader, Template

if TYPE_CHECKING:
    from src.schemas.prompt_schema import PromptContext

logger = logging.getLogger(__name__)


# ============================================================
# RenderedPrompt（LLD §8.2 渲染结果数据类）
# ============================================================

@dataclass
class RenderedPrompt:
    """渲染结果——system/user 分离，供下游 LLM 调用方组装 API 请求。"""
    system: str       # system prompt 部分
    user: str         # user prompt 部分
    layer: str        # "layer1" | "layer2_retry" | "layer3_hard_fallback"
    version: str      # "v1" | "v2" | "fallback"


# ============================================================
# PromptManager
# ============================================================

class PromptManager:
    """
    Prompt 全生命周期管理器。

    管道阶段：
      Discovery → Validation → Compilation → Caching → Slot Injection → Rendering
    """

    # ── prompt_key → 模板文件名映射 ──
    _KEY_TO_FILE: dict[str, str] = {
        "p1_intent_classifier": "intent_classifier.jinja2",
        "p2_query_rewrite":     "query_rewrite.jinja2",
        "p3_entity_extraction": "entity_extraction.jinja2",
        "p5_community_summary": "community_summary.jinja2",
        "p6_rag_answer":        "rag_answer_generation.jinja2",
        "p7_fallback":          "fallback_rejection.jinja2",
    }

    # ── 需要 JSON 校验的 prompt key 集合 ──
    _JSON_PROMPTS: set[str] = {
        "p1_intent_classifier", "p2_query_rewrite", "p3_entity_extraction",
    }

    def __init__(
        self,
        template_dir: str = "src/prompts",
        prompts_config_path: str = "src/config/prompts.yaml",
    ) -> None:
        """
        初始化 Jinja2 Environment，加载器路径：
        1. {template_dir}/{active_version}  (如 src/prompts/v1)
        2. {template_dir}/_partials

        Args:
            template_dir: 模板根目录路径（相对于工作目录或绝对路径）。
            prompts_config_path: prompts.yaml 配置文件路径。
        """
        self._template_dir = Path(template_dir)
        self._config_path = Path(prompts_config_path)
        self._config = self._load_config()

        # 当前活跃版本
        self._active_version: str = self._config.get("active_version", "v1")

        # ── 缓存 ──
        # Environment 缓存: version → Environment
        self._env_cache: dict[str, Environment] = {}
        # 模板缓存: prompt_key → Template (默认使用 active_version)
        self._template_cache: dict[str, Template] = {}

        self._init_environments()

    # ================================================================
    # 内部：配置与初始化
    # ================================================================

    def _load_config(self) -> dict:
        """加载 prompts.yaml 配置。"""
        with open(self._config_path, "r", encoding="utf-8") as f:
            return yaml.safe_load(f)

    def _init_environments(self) -> None:
        """
        扫描版本目录和 _partials，预构建 Jinja2 Environment。

        ChoiceLoader 三层查找：
        1. {template_dir}/{version}/   — 主模板文件（如 intent_classifier.jinja2）
        2. {template_dir}/             — 支持 {% include '_partials/xxx.jinja2' %}
        3. {template_dir}/_partials/   — 支持 {% include '_role_financial_analyst.jinja2' %}
        """
        versions: set[str] = set()
        for prompt_cfg in self._config.get("prompts", {}).values():
            versions.add(prompt_cfg.get("current_version", "v1"))

        for ver in versions:
            ver_dir = self._template_dir / ver
            partials_dir = self._template_dir / "_partials"

            if not ver_dir.exists():
                logger.warning("Prompt 版本目录不存在: %s", ver_dir)
                continue

            loader = ChoiceLoader([
                FileSystemLoader(str(ver_dir)),
                FileSystemLoader(str(self._template_dir)),
                FileSystemLoader(str(partials_dir)),
            ])
            self._env_cache[ver] = Environment(
                loader=loader,
                trim_blocks=True,
                lstrip_blocks=True,
            )

    def _resolve_template_name(self, prompt_key: str) -> str:
        """prompt_key → 模板文件名映射。"""
        return self._KEY_TO_FILE.get(prompt_key, f"{prompt_key}.jinja2")

    def _get_template(self, prompt_key: str, version: str | None = None) -> Template:
        """
        获取编译后的模板（带缓存）。

        Args:
            prompt_key: 如 "p1_intent_classifier"
            version: 版本号，默认使用 active_version
        """
        if version is None:
            version = self._active_version

        cache_key = f"{prompt_key}:{version}"

        if cache_key not in self._template_cache:
            env = self._env_cache.get(version)
            if env is None:
                raise ValueError(
                    f"版本 '{version}' 的 Jinja2 Environment 未初始化，"
                    f"可用版本: {list(self._env_cache.keys())}"
                )
            template_name = self._resolve_template_name(prompt_key)
            self._template_cache[cache_key] = env.get_template(template_name)

        return self._template_cache[cache_key]

    # ================================================================
    # 公共渲染方法
    # ================================================================

    def render_p1(self, ctx: "PromptContext", trace_id: str = "") -> RenderedPrompt:
        """渲染 P1 意图分类 Prompt。"""
        return self.render("p1_intent_classifier", ctx, trace_id)

    def render_p2(self, ctx: "PromptContext", trace_id: str = "") -> RenderedPrompt:
        """渲染 P2 查询改写 Prompt。"""
        return self.render("p2_query_rewrite", ctx, trace_id)

    def render_p3(self, ctx: "PromptContext", trace_id: str = "") -> RenderedPrompt:
        """渲染 P3 实体抽取 Prompt。"""
        return self.render("p3_entity_extraction", ctx, trace_id)

    def render_p5(self, ctx: "PromptContext", trace_id: str = "") -> RenderedPrompt:
        """渲染 P5 社区摘要 Prompt。"""
        return self.render("p5_community_summary", ctx, trace_id)

    def render_p6(self, ctx: "PromptContext", trace_id: str = "") -> RenderedPrompt:
        """渲染 P6 RAG 答案生成 Prompt。"""
        return self.render("p6_rag_answer", ctx, trace_id)

    def render_p7(self, ctx: "PromptContext", trace_id: str = "") -> RenderedPrompt:
        """渲染 P7 兜底/拒绝 Prompt。"""
        return self.render("p7_fallback", ctx, trace_id)

    def render(
        self, prompt_key: str, ctx: "PromptContext", trace_id: str = ""
    ) -> RenderedPrompt:
        """
        通用渲染入口，按 prompt_key 路由到对应模板。

        流程：
        1. A/B 路由决定版本
        2. 三层兜底渲染
        """
        version = self._route_version(prompt_key, trace_id)
        return self._render_with_fallback(prompt_key, ctx, version)

    # ================================================================
    # 内部：渲染与兜底
    # ================================================================

    def _render(self, prompt_key: str, ctx: "PromptContext", version: str | None = None) -> str:
        """
        基础渲染：加载模板 + 注入上下文（ctx.model_dump()）。

        返回完整渲染文本（包含 system / dynamic / output_hint 三块的合并输出）。
        """
        tmpl = self._get_template(prompt_key, version)
        ctx_dict = ctx.model_dump()
        # _retry_mode 是 PrivateAttr，需手动注入到渲染上下文
        ctx_dict["_retry_mode"] = getattr(ctx, "_retry_mode", False)
        return tmpl.render(**ctx_dict)

    def _render_blocks(
        self, prompt_key: str, ctx: "PromptContext", version: str | None = None
    ) -> tuple[str, str]:
        """
        渲染模板的 system 和 user 块，分别返回。

        使用 template.blocks + new_context 分别渲染每个 block，
        避免 make_module() 因嵌套 block（partial includes）导致 block 丢失。

        Returns:
            (system_text, user_text) — user_text = dynamic + output_hint
        """
        tmpl = self._get_template(prompt_key, version)
        ctx_dict = ctx.model_dump()
        ctx_dict["_retry_mode"] = getattr(ctx, "_retry_mode", False)

        jinja2_ctx = tmpl.new_context(ctx_dict)

        # 渲染 system block
        system_text = ""
        if "system" in tmpl.blocks:
            system_text = "".join(tmpl.blocks["system"](jinja2_ctx)).strip()

        # 渲染 user 部分 (dynamic + output_hint)
        user_parts = []
        if "dynamic" in tmpl.blocks:
            user_parts.append("".join(tmpl.blocks["dynamic"](jinja2_ctx)).strip())
        if "output_hint" in tmpl.blocks:
            user_parts.append("".join(tmpl.blocks["output_hint"](jinja2_ctx)).strip())

        user_text = "\n\n".join(user_parts).strip()

        return system_text, user_text

    def _render_with_fallback(
        self, prompt_key: str, ctx: "PromptContext", version: str = "v1"
    ) -> RenderedPrompt:
        """
        三层兜底渲染：

        Layer1: 正常渲染 → 校验通过返回 (layer="layer1")
        Layer2: 校验失败 → ctx._retry_mode=True 重新渲染 (layer="layer2_retry")
        Layer3: 两次都失败 → 返回硬编码兜底字符串 (layer="layer3_hard_fallback")
        """
        # ── Layer1: 正常渲染 ──
        system_text, user_text = self._render_blocks(prompt_key, ctx, version)
        combined = system_text + "\n" + user_text if user_text else system_text
        validation_err = self._validate_output(prompt_key, combined)

        if validation_err is None:
            return RenderedPrompt(
                system=system_text,
                user=user_text,
                layer="layer1",
                version=version,
            )

        # ── Layer2: 重试模式 ──
        logger.warning(
            "Prompt '%s' Layer1 校验失败: %s，进入 Layer2 重试", prompt_key, validation_err
        )
        ctx._retry_mode = True
        system_text2, user_text2 = self._render_blocks(prompt_key, ctx, version)
        combined2 = system_text2 + "\n" + user_text2 if user_text2 else system_text2
        validation_err2 = self._validate_output(prompt_key, combined2)

        if validation_err2 is None:
            return RenderedPrompt(
                system=system_text2,
                user=user_text2,
                layer="layer2_retry",
                version=version,
            )

        # ── Layer3: 硬编码兜底 ──
        logger.error(
            "Prompt '%s' Layer2 校验仍失败: %s，触发 Layer3 硬兜底", prompt_key, validation_err2
        )
        fallback_text = self._layer3_fallback(prompt_key, ctx)
        return RenderedPrompt(
            system="",
            user=fallback_text,
            layer="layer3_hard_fallback",
            version="fallback",
        )

    # ================================================================
    # 输出校验（Layer2 触发条件）
    # ================================================================

    def _validate_output(self, prompt_key: str, text: str) -> Optional[str]:
        """
        校验渲染输出是否符合预期格式。

        各 Prompt 校验规则：
        - P6: 必须包含至少 1 个 [^N] 引用标记（N 为数字）
        - 其他 prompt: 非空即可（JSON 校验由下游 LLM 调用方负责）

        Returns:
            None 表示校验通过，str 表示错误描述。
        """
        if not text or not text.strip():
            return "输出为空"

        # ── P6 引用标记校验（LLD §8.3.3: 强制 [^N] 引用） ──
        if prompt_key == "p6_rag_answer":
            if not re.search(r"\[\^\d+\]", text):
                return "缺少引用标记 [^N]"

        return None  # 校验通过

    # ================================================================
    # Layer3: 硬编码兜底
    # ================================================================

    def _layer3_fallback(self, prompt_key: str, ctx: "PromptContext") -> str:
        """
        硬编码兜底字符串（LLD §8.5 速查表 Layer3 列）。

        不依赖 LLM / Jinja2 渲染，纯代码逻辑返回。
        """
        fallbacks: dict[str, str] = {
            "p1_intent_classifier": (
                '{"category":"unknown","confidence":0.0,'
                '"reasoning":"Layer3硬兜底——系统暂时无法完成意图分类，'
                '请稍后重试或简化查询。"}'
            ),
            "p2_query_rewrite": (
                f'{{"rewritten_query":"{ctx.query[:200]}",'
                f'"sub_queries":["{ctx.query[:200]}"],'
                f'"entities":[],'
                f'"fiscal_year":null}}'
            ),
            "p3_entity_extraction": (
                '{"entities":[],"triplets":[]}'
            ),
            "p5_community_summary": (
                "（系统提示：该社区摘要生成失败，已降级为基础实体列表。）\n"
                f"关键实体：{', '.join(ctx.entity_list) if ctx.entity_list else '无'}"
            ),
            "p6_rag_answer": (
                "抱歉，AI 服务暂时不可用，无法生成分析回答。"
                "请稍后重试，或缩小问题范围后再次提问。"
            ),
            "p7_fallback": (
                "抱歉，系统当前无法处理您的请求。"
                "请检查您的问题是否与财报/研报分析相关，或联系管理员获取帮助。"
            ),
        }
        return fallbacks.get(prompt_key, "系统内部错误，请稍后重试。")

    # ================================================================
    # A/B 测试路由
    # ================================================================

    def _route_version(self, prompt_key: str, trace_id: str) -> str:
        """
        A/B 路由：md5(trace_id + prompt_key) 哈希 → 确定性流量分流。

        若该 Prompt 未启用 AB 测试，直接返回当前版本。
        若启用：
        - MD5(trace_id:prompt_key) → 取前 8 位 hex → 转 [0, 1) float
        - float < ab_ratio → 使用 variant 版本
        - 否则 → 使用默认版本

        确定性：相同 trace_id + prompt_key → 始终分流到相同版本。
        """
        # 查找该 prompt 的配置
        prompt_cfg = self._config.get("prompts", {}).get(prompt_key)
        if prompt_cfg is None:
            return self._active_version

        ab_ratio = prompt_cfg.get("ab_ratio", 1.0)
        default_ver = prompt_cfg.get("current_version", self._active_version)

        # ab_ratio == 1.0 表示全部流量走当前版本，无 AB
        if ab_ratio >= 1.0:
            return default_ver

        # ab_ratio == 0.0 表示全走 variant（通过 ab_variant 字段指定）
        if ab_ratio <= 0.0:
            return prompt_cfg.get("ab_variant", default_ver)

        # 哈希分流
        seed = f"{trace_id}:{prompt_key}"
        hash_val = int(hashlib.md5(seed.encode()).hexdigest()[:8], 16)
        ratio = hash_val / 0xFFFFFFFF  # 归一化到 [0, 1)

        if ratio < ab_ratio:
            return prompt_cfg.get("ab_variant", default_ver)
        return default_ver

    # ================================================================
    # 模板校验（启动时调用）
    # ================================================================

    def validate_all(self) -> list[str]:
        """
        加载所有模板并验证三段式结构（system / dynamic / output_hint block）。

        Returns:
            错误描述列表，空列表表示全部通过。
        """
        errors: list[str] = []

        for prompt_key, prompt_cfg in self._config.get("prompts", {}).items():
            version = prompt_cfg.get("current_version", "v1")
            template_name = self._resolve_template_name(prompt_key)

            try:
                tmpl = self._get_template(prompt_key, version)

                # ── 必需 block 检查 ──
                for required_block in ("system", "dynamic", "output_hint"):
                    if required_block not in tmpl.blocks:
                        errors.append(
                            f"{prompt_key} ({version}/{template_name}): "
                            f"缺少必需 block '{{% block {required_block} %}}'"
                        )

                # ── 变量占位符检查 ──
                unresolved = self._check_unresolved_slots(tmpl)
                if unresolved:
                    errors.append(
                        f"{prompt_key} ({version}/{template_name}): "
                        f"存在未在 PromptContext 中定义的变量引用: {sorted(unresolved)}"
                    )

            except Exception as e:
                errors.append(
                    f"{prompt_key} ({version}/{template_name}): "
                    f"模板加载失败: {e}"
                )

        return errors

    def _check_unresolved_slots(self, tmpl: Template) -> set[str]:
        """
        检查模板中引用的变量是否在 PromptContext 中有对应字段。

        排除：
        - Jinja2 内置标识符
        - 循环变量
        - 已知的局部作用域变量
        """
        from jinja2 import meta

        from src.schemas.prompt_schema import PromptContext

        # 通过 loader 获取模板源码
        try:
            source, _, _ = tmpl.environment.loader.get_source(
                tmpl.environment, getattr(tmpl, 'name', '')
            )
        except Exception:
            return set()  # 无法获取源码时跳过变量检查

        ast = tmpl.environment.parse(source)
        referenced = meta.find_undeclared_variables(ast)

        # PromptContext 的所有字段名
        known_fields = set(PromptContext.model_fields.keys())
        # _retry_mode 是运行时注入的，排除
        known_fields.add("_retry_mode")

        # Jinja2 内置和常见排除项
        excluded = {"self", "range", "lipsum", "dict", "cycler", "joiner", "namespace"}

        return referenced - known_fields - excluded
