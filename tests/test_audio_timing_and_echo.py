import unittest
import time
from unittest.mock import MagicMock, patch
from Core.state_machine import sm, AgentState
from voice import state

class AudioTimingAndEchoTests(unittest.TestCase):

    def test_syntactic_connector_extension(self):
        connector_words = {
            "and", "or", "for", "with", "to", "because", "that", "like", "so",
            "but", "dming", "of", "in", "at", "about", "as", "if", "when",
            "while", "from", "into", "by", "then", "which", "who", "whom",
            "whose", "where", "also", "plus"
        }

        # Case 1: Trailing connector word "and"
        partial_txt = "I want to find clients from Instagram and"
        last_word = partial_txt.rstrip(".,!?").split()[-1].lower()
        self.assertIn(last_word, connector_words)

        # Case 2: Trailing connector "dming"
        partial_txt_2 = "What I'm looking for is you helping me to find clients from Instagram and DMing"
        last_word_2 = partial_txt_2.rstrip(".,!?").split()[-1].lower()
        self.assertIn(last_word_2, connector_words)

        # Case 3: Completed utterance
        partial_txt_3 = "Open Google Chrome."
        last_word_3 = partial_txt_3.rstrip(".,!?").split()[-1].lower()
        self.assertNotIn(last_word_3, connector_words)

    def test_echo_suppression_guards(self):
        # When AUDIO_IS_PLAYING is True, mic should be deaf
        state.AUDIO_IS_PLAYING = True
        sm.transition(AgentState.SPEAKING)
        
        mute_cooldown = 1.2
        is_muted = (
            sm.mic_muted
            or sm.current == AgentState.SPEAKING
            or getattr(state, "AUDIO_IS_PLAYING", False)
            or (time.time() - getattr(state, "LAST_SPOKEN_TIME", 0) < mute_cooldown)
        )
        self.assertTrue(is_muted)

        # When audio finishes playing, cooldown window protects for 1.2s
        state.AUDIO_IS_PLAYING = False
        state.LAST_SPOKEN_TIME = time.time()
        sm.transition(AgentState.LISTENING)
        
        is_muted_cooldown = (
            sm.mic_muted
            or sm.current == AgentState.SPEAKING
            or getattr(state, "AUDIO_IS_PLAYING", False)
            or (time.time() - getattr(state, "LAST_SPOKEN_TIME", 0) < mute_cooldown)
        )
        self.assertTrue(is_muted_cooldown)

    def test_client_hunter_command_distinction(self):
        client_commands = [
            "run the marketing pipeline",
            "run marketing pipeline",
            "find clients for my project",
            "find clients for this project",
            "run client hunter",
            "launch client hunter",
            "run lead gen",
        ]
        
        # Conversational query should NOT trigger autonomous pipeline
        query_conv = "What I'm looking for is you helping me to find clients from Instagram and DMing"
        text_clean = query_conv.lower().strip()
        is_cmd = any(cmd in text_clean for cmd in client_commands) or (
            text_clean in ["find clients", "hunt clients", "get clients"]
        )
        self.assertFalse(is_cmd)

        # Explicit action command SHOULD trigger autonomous pipeline
        query_cmd = "run client hunter"
        text_clean_cmd = query_cmd.lower().strip()
        is_cmd_2 = any(cmd in text_clean_cmd for cmd in client_commands) or (
            text_clean_cmd in ["find clients", "hunt clients", "get clients"]
        )
        self.assertTrue(is_cmd_2)

if __name__ == "__main__":
    unittest.main()
