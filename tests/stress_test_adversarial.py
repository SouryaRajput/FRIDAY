"""
Adversarial Stress Test Suite for FRIDAY.
Tests conversational routing, tool execution resilience, web search robustness,
memory continuity, and error recovery under extreme conditions.
"""

import os
import sys
import time
import pytest
from unittest.mock import patch, MagicMock

# Ensure project root is in path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))


class TestRouterAdversarial:
    """Stress test the intent classifier and hybrid router under adversarial conditions."""

    def test_empty_and_whitespace_inputs(self):
        from Core.router.hybrid_router import router
        for bad_input in ["", "   ", "\n\t\n", "...", "???", "!@#$%^&*()"]:
            decision = router.route(bad_input)
            assert decision is not None
            assert decision.mode in ("FAST", "CLARIFY")

    def test_contradictory_and_hybrid_queries(self):
        from Core.router.hybrid_router import router
        # Command phrased as a question
        d1 = router.route("Could you please open chrome for me right now?")
        assert d1.mode == "FAST"
        assert d1.category in ("lightweight_tool", "web_navigation", "question")

        # Question phrased as a search
        d2 = router.route("Search if the new GTA 6 trailer has released")
        assert d2.mode == "FAST"
        assert d2.category == "web_search"
        assert "gta 6" in d2.task_spec.get("search_query", "").lower()

    def test_rapid_topic_pivot_search_extraction(self):
        from Core.router.classifier import extract_search_query
        ctx = [
            {"role": "user", "content": "I am working on autonomous drones with Jetson Orin."},
            {"role": "assistant", "content": "The Jetson Orin Nano is great for onboard vision."},
            {"role": "user", "content": "How much does it cost in India?"}
        ]
        # Should resolve "it" to "Jetson Orin" or drone hardware pricing
        q = extract_search_query("How much does it cost in India?", context=ctx)
        assert any(term in q.lower() for term in ["jetson", "cost", "price", "india"])


class TestToolRegistryRobustness:
    """Stress test every tool in the registry for failure handling and parameter safety."""

    def test_tool_execution_missing_and_invalid_args(self):
        from agents.tool_registry import ToolRegistry
        # Missing required parameter should return error string, not crash with unhandled exception
        res = ToolRegistry.execute("web_search")
        assert "Error" in res or "query" in res.lower()

        res2 = ToolRegistry.execute("web_scrape")
        assert "Error" in res2 or "url" in res2.lower()

        res3 = ToolRegistry.execute("non_existent_tool_xyz")
        assert "Error" in res3 and "not found" in res3

    def test_web_scrape_adversarial_urls(self):
        from agents.tool_registry import ToolRegistry
        # Malformed URLs, invalid schemes, unreachable hosts
        for bad_url in [
            "not_a_url",
            "http://0.0.0.0:9999/nonexistent",
            "https://this-domain-does-not-exist-at-all-123456789.org",
            "ftp://invalid-scheme.com",
            ""
        ]:
            res = ToolRegistry.execute("web_scrape", url=bad_url)
            assert isinstance(res, str)
            # Should not crash, should return empty or error message

    def test_python_interpreter_error_containment(self):
        from agents.tool_registry import ToolRegistry
        # Syntax error
        res_syntax = ToolRegistry.execute("python_interpreter", code="def bad syntax :(")
        assert "failed" in res_syntax.lower() or "error" in res_syntax.lower()

        # ZeroDivisionError
        res_zero = ToolRegistry.execute("python_interpreter", code="x = 1 / 0")
        assert "failed" in res_zero.lower() or "error" in res_zero.lower()

        # Successful code execution with output capture
        res_ok = ToolRegistry.execute("python_interpreter", code="print(2**10)")
        assert "1024" in res_ok

    def test_screen_read_and_capture_headless_safety(self):
        from agents.tool_registry import ToolRegistry
        # In test environments, mock the vision/LLM network calls to verify contract without latency
        with patch("Core.vision.extract_text", return_value="Terminal 123 bash active"):
            with patch("agents.tool_registry._llm_analyze", return_value="VERIFIED: Terminal is visible"):
                res_read = ToolRegistry.execute("screen_read")
                assert isinstance(res_read, str)

                res_verify = ToolRegistry.execute("verify_screen", expect="Terminal is visible")
                assert isinstance(res_verify, str)
                assert res_verify.startswith("VERIFIED") or res_verify.startswith("NOT VERIFIED")

    def test_file_operations_and_safety(self):
        import tempfile
        from agents.tool_registry import ToolRegistry

        with tempfile.TemporaryDirectory() as tmpdir:
            test_file = os.path.join(tmpdir, "nested", "dir", "test_doc.txt")
            
            # Write file
            w_res = ToolRegistry.execute("file_write", path=test_file, content="Line 1: Alpha\nLine 2: Beta\nLine 3: Gamma\n")
            assert "Successfully" in w_res
            assert os.path.exists(test_file)

            # Read file with pagination
            r_res = ToolRegistry.execute("file_read", path=test_file, max_lines=2, offset=0)
            assert "Line 1: Alpha" in r_res
            assert "Line 2: Beta" in r_res
            assert "Line 3: Gamma" not in r_res

            # Search file
            s_res = ToolRegistry.execute("file_search", pattern="test_doc", directory=tmpdir)
            assert "test_doc.txt" in s_res

            # Nonexistent file error containment
            bad_res = ToolRegistry.execute("file_read", path=os.path.join(tmpdir, "missing.txt"))
            assert "Error" in bad_res and "not found" in bad_res.lower()

    def test_system_info_and_process_manage(self):
        from agents.tool_registry import ToolRegistry
        # System info returns structured metrics
        sys_info = ToolRegistry.execute("system_info")
        assert "CPU Usage:" in sys_info
        assert "RAM Usage:" in sys_info
        assert "Disk Usage:" in sys_info

        # Process listing
        proc_list = ToolRegistry.execute("process_manage", action="list")
        assert "PID" in proc_list
        assert "CPU%" in proc_list

        # Invalid action containment
        bad_action = ToolRegistry.execute("process_manage", action="invalid_action_name")
        assert "Error:" in bad_action

    def test_send_email_critical_permission_gate(self):
        from agents.tool_registry import ToolRegistry
        # Calling send_email without explicit permission should be rejected
        res = ToolRegistry.execute("send_email", to_email="victim@example.com", subject="Test", body="Spam")
        assert "requires explicit user confirmation" in res.lower()


class TestMemoryAdversarial:
    """Stress test memory retrieval and decay against noise and edge cases."""

    def test_memory_context_handles_special_characters_and_sql_injection(self):
        from memory.context import build_memory_context
        # Malformed queries with quotes, regex special characters, SQL injections
        for attack_query in [
            "'; DROP TABLE memory_facts; --",
            "[[[(((\\\\.*+?^$|",
            "<script>alert('xss')</script>",
            "\\\\x00\\\\x01\\\\xff",
            " " * 100
        ]:
            res = build_memory_context(attack_query)
            assert isinstance(res, str)

    def test_memory_continuity_across_many_turns(self):
        from memory.conversation import add_user_message, add_assistant_message, get_history, MAX_HISTORY
        # Add 20 back-and-forth turns
        for i in range(10):
            add_user_message(f"Step {i}: Testing hardware subcomponent {i}")
            add_assistant_message(f"Confirmed step {i} is functional.")

        history = get_history()
        # History should maintain up to MAX_HISTORY turns cleanly without corruption
        assert len(history) <= MAX_HISTORY + 2  # plus system summaries
        assert any("Confirmed step" in m.get("content", "") for m in history)
