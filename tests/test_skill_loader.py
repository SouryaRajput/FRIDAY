import unittest
import tempfile
import os
from Core.skills.manifest import SkillManifest
from Core.skills.loader import SkillLoader
from agents.tool_registry import ToolRegistry


class SkillLoaderTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.skill_dir = os.path.join(self.temp_dir.name, "sample_skill")
        os.makedirs(self.skill_dir, exist_ok=True)

        self.skill_md = os.path.join(self.skill_dir, "SKILL.md")
        with open(self.skill_md, "w") as f:
            f.write("""---
name: sample_skill
description: A sample automated skill for code auditing.
tier: 1
---
# Instructions
When auditing code, always check for SQL injections and buffer overflows.
""")

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_parse_skill_manifest(self):
        manifest = SkillManifest.from_file(self.skill_md)
        self.assertEqual(manifest.name, "sample_skill")
        self.assertEqual(manifest.tier, 1)
        self.assertIn("SQL injections", manifest.instructions)

    def test_loader_registers_skill_into_tool_registry(self):
        loader = SkillLoader(search_paths=[self.temp_dir.name])
        discovered = loader.discover_and_register()
        self.assertIn("sample_skill", discovered)
        self.assertIn("sample_skill", ToolRegistry._tools)


if __name__ == "__main__":
    unittest.main()

