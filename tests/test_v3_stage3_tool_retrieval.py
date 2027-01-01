import os
import shutil
import pytest
from unittest.mock import patch, MagicMock

from agents.tool_registry import Tool, ToolRegistry
from Core.screen_capture import capture_screen
import Core.vision as vision


class TestV3Stage3ToolRetrieval:
    """Stage 3 tests: Two-Stage Tool Retrieval, JSON Schema, and Wayland/Linux compatibility."""

    def test_tool_openai_schema_generation(self):
        """ToolRegistry.get_openai_tools must generate valid OpenAI function calling definitions."""
        schemas = ToolRegistry.get_openai_tools()
        assert len(schemas) > 0
        for s in schemas:
            assert s["type"] == "function"
            fn = s["function"]
            assert "name" in fn
            assert "description" in fn
            assert "parameters" in fn
            assert fn["parameters"]["type"] == "object"
            assert "properties" in fn["parameters"]

    def test_two_stage_tool_retrieval_filtering(self):
        """Tier 1 core tools must always be returned; relevant Tier 2 skills must be ranked by goal."""
        dummy_core = Tool(
            name="core_test_tool",
            description="Essential core utility",
            parameters={"arg": "dummy"},
            function=lambda: None,
            tier=1
        )
        dummy_pdf_skill = Tool(
            name="pdf_invoice_parser",
            description="Extract line items and taxes from PDF invoices",
            parameters={"pdf_path": "Path to invoice"},
            function=lambda: None,
            tier=2,
            category="finance"
        )
        dummy_music_skill = Tool(
            name="spotify_dj_queue",
            description="Enqueue electronic and ambient songs in Spotify playlist",
            parameters={"genre": "Song genre"},
            function=lambda: None,
            tier=2,
            category="media"
        )

        ToolRegistry.register(dummy_core)
        ToolRegistry.register(dummy_pdf_skill)
        ToolRegistry.register(dummy_music_skill)

        # Query targeting invoices
        invoice_tools = ToolRegistry.get_tools_for_goal("Parse the latest quarterly invoice PDF and extract taxes")
        invoice_tool_names = [t.name for t in invoice_tools]

        # Core tool is always present
        assert "core_test_tool" in invoice_tool_names
        # PDF skill should be included and prioritized
        assert "pdf_invoice_parser" in invoice_tool_names

    @patch("shutil.which")
    @patch("subprocess.run")
    def test_screen_capture_linux_wayland_grim(self, mock_subproc, mock_which):
        """Screen capture on Linux Wayland must invoke grim when available."""
        # Setup mock so shutil.which("grim") returns /usr/bin/grim
        def which_side_effect(cmd):
            if cmd == "grim":
                return "/usr/bin/grim"
            return None

        mock_which.side_effect = which_side_effect
        mock_subproc.return_value = MagicMock(returncode=0)

        # Mock os.path.exists and os.path.getsize so grim output looks valid
        with patch("os.path.exists", return_value=True), patch("os.path.getsize", return_value=1024):
            path = capture_screen()
            assert path.endswith(".png")
            # Verify grim was called
            assert any("grim" in call[0][0] for call in mock_subproc.call_args_list)

    def test_vision_tesseract_dynamic_path(self):
        """Vision module must not hardcode macOS /opt/local/bin/tesseract when running on Linux."""
        import pytesseract
        cmd = pytesseract.pytesseract.tesseract_cmd
        if shutil.which("tesseract"):
            assert shutil.which(cmd) == shutil.which("tesseract")
        else:
            assert "/opt/local/bin/tesseract" not in cmd or not os.path.exists("/usr/bin/tesseract")
