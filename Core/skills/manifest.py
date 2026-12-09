import os
import re
from typing import Any, Dict, List, Optional


class SkillManifest:
    """
    Representation of an Antigravity/ORION V3 Skill defined via SKILL.md.
    Parses YAML frontmatter and Markdown instructions.
    """

    def __init__(
        self,
        name: str,
        description: str,
        instructions: str,
        tier: int = 1,
        tools: Optional[List[str]] = None,
        inputs: Optional[Dict[str, str]] = None,
    ):
        self.name = name
        self.description = description
        self.instructions = instructions
        self.tier = tier
        self.tools = tools or []
        self.inputs = inputs or {"task": "Task description or input context"}

    @classmethod
    def from_markdown(cls, content: str) -> "SkillManifest":
        """Parse frontmatter and markdown body."""
        frontmatter_match = re.match(r"^---\s*\n(.*?)\n---\s*\n(.*)$", content, re.DOTALL)
        
        name = "unnamed_skill"
        description = "No description provided."
        tier = 1
        tools: List[str] = []
        inputs: Dict[str, str] = {"task": "Task description"}
        body = content

        if frontmatter_match:
            fm_text, body = frontmatter_match.groups()
            for line in fm_text.splitlines():
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                if ":" in line:
                    k, v = line.split(":", 1)
                    k = k.strip().lower()
                    v = v.strip()
                    if k == "name":
                        name = v
                    elif k == "description":
                        description = v.strip("\"'")
                    elif k == "tier":
                        try:
                            tier = int(v)
                        except ValueError:
                            tier = 1
                    elif k == "tools":
                        tools = [t.strip() for t in v.strip("[]").split(",") if t.strip()]

        return cls(
            name=name,
            description=description,
            instructions=body.strip(),
            tier=tier,
            tools=tools,
            inputs=inputs
        )

    @classmethod
    def from_file(cls, filepath: str) -> "SkillManifest":
        with open(filepath, "r", encoding="utf-8") as f:
            return cls.from_markdown(f.read())

