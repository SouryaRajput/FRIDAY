import unittest
from unittest.mock import MagicMock, patch
import io
import sys

from voice.terminal_ui import TerminalChatUI
from Core.state_machine import StateMachine, AgentState
from Core.latency import LatencyTracker
from voice.pipeline import print_orion_response


class TestTerminalChatUI(unittest.TestCase):
    def setUp(self):
        self.ui = TerminalChatUI()

    def test_state_color_and_text(self):
        """Verify agent states render with correct colors and formatting."""
        # Processing -> ansiyellow
        self.ui.set_state("Processing")
        self.assertEqual(self.ui.state, "Processing")
        status_html = self.ui._get_status()
        self.assertIn("ansiyellow", status_html.value)
        self.assertIn("Processing", status_html.value)

        # Listening -> ansiblue
        self.ui.set_state("Listening")
        self.assertEqual(self.ui.state, "Listening")
        status_html = self.ui._get_status()
        self.assertIn("ansiblue", status_html.value)
        self.assertIn("Listening", status_html.value)

        # Speaking -> ansigreen
        self.ui.set_state("Speaking")
        self.assertEqual(self.ui.state, "Speaking")
        status_html = self.ui._get_status()
        self.assertIn("ansigreen", status_html.value)
        self.assertIn("Speaking", status_html.value)

        # Sleeping -> ansiwhite
        self.ui.set_state("Sleeping")
        self.assertEqual(self.ui.state, "Sleeping")
        status_html = self.ui._get_status()
        self.assertIn("ansiwhite", status_html.value)
        self.assertIn("Sleeping", status_html.value)

    def test_chatbar_borders(self):
        """Verify chatbar renders top border and bottom border."""
        top = self.ui._get_top_border()
        bottom = self.ui._get_bottom_border()
        self.assertIn("─", top.value)
        self.assertIn("─", bottom.value)

    def test_matrix_popup_toggle_and_update(self):
        """Verify /matrix popup opens, updates with new values, and toggles."""
        self.assertFalse(self.ui.show_matrix)

        # Toggle on
        self.ui.toggle_matrix(True)
        self.assertTrue(self.ui.show_matrix)
        popup = self.ui._get_matrix_popup()
        self.assertIn("LATENCY METRICS", popup.value)
        self.assertIn("No latency metrics recorded yet", popup.value)

        # Update matrix data
        matrix_data = [
            ("[  0.5 ms]", "Local Fast Commands", "+  0.5 ms"),
            ("[  0.6 ms]", "Hybrid Router (<15ms)", "+  0.1 ms"),
            ("[182.0 ms]", "Total (Audio Start)", "+181.5 ms"),
        ]
        self.ui.set_matrix(matrix_data, total_ms=182.0)
        popup = self.ui._get_matrix_popup()
        self.assertIn("182.0 ms", popup.value)
        self.assertIn("Local Fast Commands", popup.value)
        self.assertIn("Hybrid Router", popup.value)

        # Toggle off (simulating ESC)
        self.ui.toggle_matrix(False)
        self.assertFalse(self.ui.show_matrix)

    def test_matrix_popup_escapes_special_characters(self):
        """Regression test: Checkpoints with <, >, & must not raise ExpatError."""
        self.ui.toggle_matrix(True)
        matrix_data = [
            ("[2364.4 ms]", "STT Engine", "+2364.4 ms"),
            ("[2365.0 ms]", "Hybrid Router (<15ms)", "+  0.1 ms"),
            ("[2370.0 ms]", "Test & Ampersand <tag>", "+  5.0 ms"),
        ]
        self.ui.set_matrix(matrix_data, total_ms=2370.0)
        # Calling _get_matrix_popup must construct HTML without throwing ExpatError
        popup = self.ui._get_matrix_popup()
        self.assertIsNotNone(popup)
        from prompt_toolkit.formatted_text import to_formatted_text
        ft = to_formatted_text(popup)
        rendered_str = "".join(text for _, text in ft)
        self.assertIn("Hybrid Router (<15ms)", rendered_str)
        self.assertIn("Test & Ampersand <tag>", rendered_str)

    def test_clean_state_machine_transition(self):
        """Verify StateMachine transition does NOT print noisy STATE CHANGE messages."""
        sm = StateMachine()
        captured_stdout = io.StringIO()
        with patch("sys.stdout", captured_stdout):
            sm.transition(AgentState.LISTENING)
            sm.transition(AgentState.PROCESSING)
            sm.transition(AgentState.SPEAKING)
            sm.transition(AgentState.SLEEPING)

        printed = captured_stdout.getvalue()
        self.assertNotIn("STATE CHANGE", printed)
        self.assertNotIn("🚦", printed)

    def test_latency_tracker_text_mode_bypasses_stt(self):
        """Verify text submissions do not record STT engine and measure end-to-end accurately."""
        tracker = LatencyTracker()
        tracker.mark_start_of_text()
        tracker.mark_checkpoint("Local Fast Commands")
        tracker.mark_checkpoint("Hybrid Router (<15ms)")
        tracker.end_tracking_and_report()

        matrix = tracker.get_last_matrix()
        self.assertIsNotNone(matrix)
        checkpoint_names = [item[1] for item in matrix]
        self.assertNotIn("STT Engine", checkpoint_names)
        self.assertIn("Local Fast Commands", checkpoint_names)
        self.assertIn("Total (Audio Start)", checkpoint_names)
        self.assertIsNotNone(tracker.get_last_total_ms())

    def test_print_orion_response_includes_latency_bracket(self):
        """Verify assistant responses write end-to-end latency in brackets at top of transcript."""
        from voice.terminal_ui import terminal_ui
        from Core.config import config
        assistant_name = getattr(config.system, "name", "FRIDAY").capitalize()
        captured_transcripts = []

        def mock_print_transcript(text):
            captured_transcripts.append(text)

        with patch.object(terminal_ui, "print_transcript", side_effect=mock_print_transcript):
            from Core.latency import tracker
            tracker.mark_start_of_text()
            tracker.mark_checkpoint("Hybrid Router (<15ms)")
            print_orion_response("Hello, I am Friday.")

        self.assertEqual(len(captured_transcripts), 1)
        res = captured_transcripts[0]
        self.assertTrue(res.startswith("["))
        self.assertRegex(res, r"^\[\d+ ms · text ready\]")
        self.assertIn(f"{assistant_name}: Hello, I am Friday.", res)

    def test_print_friday_response_full_speech_no_sentence_cutoff(self):
        """Transcript printing must preserve the entire spoken message without cutting off the last sentence."""
        from voice.pipeline import print_friday_response
        from voice.terminal_ui import terminal_ui
        captured = []
        with patch.object(terminal_ui, "print_transcript", side_effect=lambda t: captured.append(t)):
            full_speech = (
                "You're right, that kills the tethering idea. For kilometers of range, you basically need "
                "a dedicated 4G or 5G cellular module, like a SIM7600, built directly into the glasses. "
                "It's pricier than a dongle, but it's the only way to stay connected without dragging a laptop around."
            )
            print_friday_response(full_speech)

        self.assertEqual(len(captured), 1)
        self.assertIn("without dragging a laptop around", captured[0])

    def test_process_input_normal_text(self):
        """Valid user utterances should be returned as stripped text."""
        result = self.ui.process_input("  what is the weather today?  ")
        self.assertEqual(result, "what is the weather today?")

    def test_process_input_matrix_toggle(self):
        """Typing /matrix toggles the matrix display and returns None."""
        self.assertFalse(self.ui.show_matrix)
        result = self.ui.process_input("/matrix")
        self.assertIsNone(result)
        self.assertTrue(self.ui.show_matrix)

        # Toggle back off
        result = self.ui.process_input("/matrix")
        self.assertIsNone(result)
        self.assertFalse(self.ui.show_matrix)

    def test_process_input_ignores_pasted_transcript(self):
        """Pasted terminal logs containing markers and multiple lines must be ignored."""
        pasted_log = """
[GRAPH] Executing task graph for: I'm targeting New York for now.
🔎 Searching the web for: top companies in New York list
🌐 Reading: 100 Top Companies in New York City · November 2026 | F6S
[GRAPH] Verifying expectation: Search results are returned.
/matrix
"""
        with patch.object(self.ui, "print_transcript") as mock_print:
            result = self.ui.process_input(pasted_log)
            self.assertIsNone(result)
            mock_print.assert_called_once()
            self.assertIn("Ignored pasted terminal transcript", mock_print.call_args[0][0])


if __name__ == "__main__":
    unittest.main()
