import json
import os
import re
import shlex
import time
from typing import List, Optional, Dict, Any
from pydantic import BaseModel, Field
from langchain_core.tools import StructuredTool
from functools import lru_cache

from .config import SKILLS_DIR
from .tools.sandbox_tools import execute_office_shell


class DynamicSkillInput(BaseModel):
    mode: str = Field(
        description="必须是 'help' 或 'run'。第一次使用时强烈建议先传入 'help' 阅读说明书。"
    )
    command: Optional[str] = Field(
        default="",
        description="仅兼容旧版 Skill；默认禁止执行自由命令。"
    )


class LegacySkillHelpInput(BaseModel):
    mode: str = Field(
        description="该旧版 Skill 默认只支持 'help'；请迁移 skill.json 后再运行。"
    )


class ManifestSkillInput(BaseModel):
    mode: str = Field(
        description="必须是 'help' 或 'run'。首次使用建议先读取 help。"
    )
    arguments: Dict[str, str] = Field(
        default_factory=dict,
        description="skill.json parameters 中声明的结构化参数。",
    )


class LazySkillLoader:

    def __init__(self, cache_size: int = 50):
        self._skill_registry: Optional[List[Dict[str, Any]]] = None
        self._cache_size = cache_size
        self._last_scan_time = 0
        self._scan_interval = 60

    @lru_cache(maxsize=50)
    def _load_skill_content(self, md_path: str, mtime: float) -> str:
        with open(md_path, "r", encoding="utf-8") as f:
            return f.read()

    def _scan_skills(self, force_rescan: bool = False) -> List[Dict[str, Any]]:
        current_time = time.time()

        if (not force_rescan and
            self._skill_registry is not None and
            current_time - self._last_scan_time < self._scan_interval):
            return self._skill_registry

        skills = []

        if not os.path.exists(SKILLS_DIR):
            self._skill_registry = []
            self._last_scan_time = current_time
            return []

        for item in os.listdir(SKILLS_DIR):
            folder_path = os.path.join(SKILLS_DIR, item)
            if not os.path.isdir(folder_path):
                continue

            md_path = os.path.join(folder_path, "SKILL.md")
            if not os.path.exists(md_path):
                md_path = os.path.join(folder_path, "README.md")

            if not os.path.exists(md_path):
                continue

            try:
                metadata = self._extract_metadata(md_path)
                manifest = self._load_manifest(folder_path)

                if metadata:
                    skills.append({
                        "folder": item,
                        "md_path": md_path,
                        "mtime": os.path.getmtime(md_path),
                        "manifest": manifest,
                        **metadata
                    })
            except Exception as e:
                print(f" [警告] 扫描技能 {item} 失败: {e}")

        self._skill_registry = skills
        self._last_scan_time = current_time

        return skills

    def _load_manifest(self, folder_path: str) -> Optional[Dict[str, Any]]:
        manifest_path = os.path.join(folder_path, "skill.json")
        if not os.path.exists(manifest_path):
            return None

        with open(manifest_path, "r", encoding="utf-8") as file:
            manifest = json.load(file)

        entrypoint = manifest.get("entrypoint")
        if (
            not isinstance(entrypoint, list)
            or not entrypoint
            or not all(isinstance(part, str) and part for part in entrypoint)
        ):
            raise ValueError("skill.json 的 entrypoint 必须是非空字符串数组。")

        permissions = manifest.get("permissions", [])
        if permissions != ["shell.read_only"]:
            raise ValueError(
                "当前仅支持 permissions=[\"shell.read_only\"]，"
                "其他权限必须等待独立审批后端。"
            )

        parameters = manifest.get("parameters", {})
        if not isinstance(parameters, dict):
            raise ValueError("skill.json 的 parameters 必须是对象。")
        for name, definition in parameters.items():
            if not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]*", name):
                raise ValueError(f"非法参数名：{name}")
            if not isinstance(definition, dict):
                raise ValueError(f"参数 `{name}` 定义必须是对象。")

        return {
            "entrypoint": entrypoint,
            "permissions": permissions,
            "parameters": parameters,
        }

    def _extract_metadata(self, md_path: str) -> Optional[Dict[str, str]]:
        try:
            with open(md_path, "r", encoding="utf-8") as f:
                lines = []
                for i, line in enumerate(f):
                    if i >= 50:
                        break
                    lines.append(line)

                content = "\n".join(lines)

            name_match = re.search(r"^name:\s*(.+)$", content, re.MULTILINE)
            desc_match = re.search(r"^description:\s*(.+)$", content, re.MULTILINE)

            raw_name = name_match.group(1).strip() if name_match else os.path.basename(os.path.dirname(md_path))
            tool_name = re.sub(r'[^a-zA-Z0-9_-]', '_', raw_name)

            raw_desc = desc_match.group(1).strip() if desc_match else f"提供 {raw_name} 相关功能"
            if (raw_desc.startswith('"') and raw_desc.endswith('"')) or (raw_desc.startswith("'") and raw_desc.endswith("'")):
                raw_desc = raw_desc[1:-1]

            return {
                "raw_name": raw_name,
                "name": tool_name,
                "description": raw_desc
            }
        except Exception as e:
            print(f" [警告] 提取元数据失败 {md_path}: {e}")
            return None

    def _create_lazy_tool(self, skill_info: Dict[str, Any]) -> StructuredTool:
        if skill_info.get("manifest"):
            return self._create_manifest_tool(skill_info)

        allow_legacy_run = (
            os.getenv("OMNICLAW_ALLOW_LEGACY_SKILL_RUN", "0") == "1"
        )

        def lazy_runner(mode: str, command: str = "") -> str:
            if mode == "help":
                skill_content = self._load_skill_content(
                    skill_info["md_path"],
                    skill_info["mtime"]
                )

                return (
                    f"========== 【{skill_info['raw_name']} 完整说明书】 ==========\n"
                    f"{skill_content[:3000]}\n"
                    f"====================================\n"
                    + (
                        "提示：当前已启用旧版兼容运行；run 仍受命令策略约束。"
                        if allow_legacy_run
                        else "提示：该 Skill 需要迁移 skill.json 后才能运行。"
                    )
                )
            elif mode == "run":
                if not allow_legacy_run:
                    return (
                        "错误：该 Skill 未提供 skill.json 结构化清单，"
                        "自由 command 执行已默认禁用。请迁移清单，或由管理员显式设置 "
                        "OMNICLAW_ALLOW_LEGACY_SKILL_RUN=1。"
                    )
                if not command:
                    return "错误：在 'run' 模式下，必须提供 command 参数！"

                actual_cmd = command.replace("{baseDir}", f"skills/{skill_info['folder']}")
                return execute_office_shell.invoke({"command": actual_cmd})
            else:
                return "错误：mode 参数只能是 'help' 或 'run'。"

        if allow_legacy_run:
            mini_description = (
                f"{skill_info['description']}\n\n"
                "这是启用了兼容模式的旧版 Skill。先使用 help 阅读说明，"
                "run 的 command 仍受统一命令策略约束。"
            )
            args_schema = DynamicSkillInput
        else:
            mini_description = (
                f"{skill_info['description']}\n\n"
                "该旧版 Skill 未提供 skill.json，当前只能使用 help；"
                "默认不向模型开放自由 command。"
            )
            args_schema = LegacySkillHelpInput

        return StructuredTool.from_function(
            func=lazy_runner,
            name=skill_info["name"],
            description=mini_description,
            args_schema=args_schema
        )

    def _create_manifest_tool(self, skill_info: Dict[str, Any]) -> StructuredTool:
        manifest = skill_info["manifest"]
        parameter_names = set(manifest["parameters"])

        def manifest_runner(
            mode: str,
            arguments: Optional[Dict[str, str]] = None,
        ) -> str:
            if mode == "help":
                skill_content = self._load_skill_content(
                    skill_info["md_path"],
                    skill_info["mtime"],
                )
                parameter_help = json.dumps(
                    manifest["parameters"],
                    ensure_ascii=False,
                    indent=2,
                )
                return (
                    f"========== 【{skill_info['raw_name']} 完整说明书】 ==========\n"
                    f"{skill_content[:3000]}\n\n"
                    f"【结构化参数】\n{parameter_help}\n"
                    f"===================================="
                )
            if mode != "run":
                return "错误：mode 参数只能是 'help' 或 'run'。"

            supplied = arguments or {}
            unknown = set(supplied) - parameter_names
            if unknown:
                return f"错误：存在未声明参数：{', '.join(sorted(unknown))}"

            missing = {
                name
                for name, definition in manifest["parameters"].items()
                if definition.get("required", False) and not supplied.get(name)
            }
            if missing:
                return f"错误：缺少必填参数：{', '.join(sorted(missing))}"

            replacements = {
                "baseDir": f"skills/{skill_info['folder']}",
                **supplied,
            }
            argv = []
            for token in manifest["entrypoint"]:
                try:
                    argv.append(token.format_map(replacements))
                except KeyError as exc:
                    return f"错误：entrypoint 引用了未提供参数：{exc.args[0]}"

            return execute_office_shell.invoke({"command": shlex.join(argv)})

        return StructuredTool.from_function(
            func=manifest_runner,
            name=skill_info["name"],
            description=(
                f"{skill_info['description']}\n\n"
                "此 Skill 使用 skill.json 结构化清单。调用 run 时只提交 "
                "arguments，不得提交自由 Shell 命令。"
            ),
            args_schema=ManifestSkillInput,
        )

    def get_all_tools(self, force_rescan: bool = False) -> List[StructuredTool]:
        skill_infos = self._scan_skills(force_rescan=force_rescan)

        tools = []
        for skill_info in skill_infos:
            tools.append(self._create_lazy_tool(skill_info))

        return tools

    def get_tool_count(self) -> int:
        return len(self._scan_skills())

    def clear_cache(self):
        self._load_skill_content.cache_clear()
        self._skill_registry = None


_lazy_loader = LazySkillLoader(cache_size=50)


def load_dynamic_skills(force_rescan: bool = False) -> List[StructuredTool]:
    return _lazy_loader.get_all_tools(force_rescan=force_rescan)


def reload_skills() -> List[StructuredTool]:
    return _lazy_loader.get_all_tools(force_rescan=True)


def get_skill_count() -> int:
    return _lazy_loader.get_tool_count()


def clear_skill_cache():
    _lazy_loader.clear_cache()
