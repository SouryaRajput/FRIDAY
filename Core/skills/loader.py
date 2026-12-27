import os
import re
from pathlib import Path
from typing import Callable, List, Optional
from Core.skills.manifest import SkillManifest
from agents.tool_registry import Tool, ToolRegistry


class SkillLoader:
    """
    Discovers, validates, and registers dynamic skills into the ORION ToolRegistry.
    """

    def __init__(self, search_paths: Optional[List[str]] = None):
        if search_paths is None:
            root = Path(__file__).resolve().parent.parent.parent
            search_paths = [
                str(root / "skills"),
                str(root / ".orion" / "skills"),
            ]
        self.search_paths = search_paths

    def discover(self) -> List[SkillManifest]:
        manifests = []
        for path in self.search_paths:
            if not os.path.exists(path):
                continue
            for root_dir, _, files in os.walk(path):
                for file in files:
                    if file.lower() == "skill.md":
                        full_path = os.path.join(root_dir, file)
                        try:
                            manifest = SkillManifest.from_file(full_path)
                            manifests.append(manifest)
                        except Exception as e:
                            print(f"[SKILL LOADER] Failed to parse {full_path}: {e}")
        return manifests

    def _create_skill_runner(self, manifest: SkillManifest) -> Callable:
        def runner(**kwargs) -> str:
            input_text = kwargs.get("task") or kwargs.get("prompt") or str(kwargs)
            try:
                from Core.providers import default_gateway
                system_prompt = (
                    f"You are executing skill '{manifest.name}': {manifest.description}\n\n"
                    f"INSTRUCTIONS:\n{manifest.instructions}"
                )
                response = default_gateway.complete(
                    tier="complex",
                    messages=[
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": input_text}
                    ],
                    temperature=0.2
                )
                return response.content.strip()
            except Exception as e:
                return f"Error executing skill '{manifest.name}': {e}"

        return runner

    def discover_and_register(self) -> List[str]:
        registered = []
        manifests = self.discover()
        for manifest in manifests:
            # Discovery accepts declarative prompts only. Never import generated code
            # or allow a skill to replace a privileged built-in.
            if (not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]{0,63}",manifest.name)
                or manifest.name=="unnamed_skill" or not manifest.instructions.strip()
                or manifest.tier not in (1,2) or ToolRegistry.get(manifest.name)
                or any(not ToolRegistry.get(t) for t in manifest.tools)):
                continue
            runner = self._create_skill_runner(manifest)
            tool = Tool(
                name=manifest.name,
                description=f"[Skill] {manifest.description}",
                parameters=manifest.inputs,
                function=runner,
                is_safe=(manifest.tier < 2),
                category="skill",
                tier=2,
                risk_tier="safe" if manifest.tier < 2 else "notify"
            )
            ToolRegistry.register(tool)
            registered.append(manifest.name)
        return registered


# Global loader instance
default_skill_loader = SkillLoader()
