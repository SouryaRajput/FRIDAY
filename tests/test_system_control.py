import os
import sys
import unittest
from unittest.mock import patch, MagicMock
from Core.system_control import (
    find_local_app,
    parse_open_targets,
    resolve_web_url,
    open_target,
    open_app,
    open_multiple_dynamic
)


class TestSystemControl(unittest.TestCase):

    def test_parse_open_targets_single(self):
        targets = parse_open_targets("Open Chrome")
        self.assertEqual(targets, ["Chrome"])

    def test_parse_open_targets_multi_and(self):
        targets = parse_open_targets("Open Netflix and Chrome")
        self.assertEqual(targets, ["Netflix", "Chrome"])

    def test_parse_open_targets_with_target_arg(self):
        targets = parse_open_targets("Open Netflix and Chrome", target="Netflix, Chrome")
        self.assertEqual(targets, ["Netflix", "Chrome"])

    def test_parse_open_targets_conversational_prefixes(self):
        self.assertEqual(parse_open_targets("First open Chrome."), ["Chrome"])
        self.assertEqual(parse_open_targets("I missed open Chrome."), ["Chrome"])
        self.assertEqual(parse_open_targets("Can you open Spotify and Safari?"), ["Spotify", "Safari"])
        self.assertEqual(parse_open_targets("Please launch VS Code, Terminal and Finder"), ["VS Code", "Terminal", "Finder"])

    def test_find_local_app_dynamic(self):
        # On macOS, Chrome or Safari or Terminal should be discoverable
        terminal = find_local_app("terminal")
        self.assertIsNotNone(terminal)
        if sys.platform == "darwin":
            self.assertTrue(terminal.endswith(".app"))
        else:
            self.assertTrue(os.path.exists(terminal) or len(terminal) > 0)

    def test_resolve_web_url_direct_domain(self):
        url = resolve_web_url("netflix.com")
        self.assertEqual(url, "https://netflix.com")

    def test_resolve_web_url_dns_resolution(self):
        # netflix should resolve to a valid https URL dynamically
        url = resolve_web_url("netflix")
        self.assertTrue(url.startswith("https://"))
        self.assertIn("netflix", url)

    @patch("subprocess.Popen")
    def test_open_target_local_app(self, mock_popen):
        success, kind, detail = open_target("terminal")
        self.assertTrue(success)
        self.assertEqual(kind, "app")
        mock_popen.assert_called_once()

    @patch("webbrowser.open")
    def test_open_target_web_fallback(self, mock_web_open):
        success, kind, detail = open_target("netflix")
        self.assertTrue(success)
        self.assertEqual(kind, "web")
        mock_web_open.assert_called_once()

    @patch("subprocess.Popen")
    @patch("webbrowser.open")
    def test_open_multiple_dynamic_mixed(self, mock_web_open, mock_popen):
        results = open_multiple_dynamic(["Netflix", "Terminal"])
        self.assertEqual(len(results), 2)
        # Terminal should be app, Netflix should be web
        kinds = {r["target"].lower(): r["kind"] for r in results}
        self.assertEqual(kinds["terminal"], "app")
        self.assertEqual(kinds["netflix"], "web")


if __name__ == "__main__":
    unittest.main()

