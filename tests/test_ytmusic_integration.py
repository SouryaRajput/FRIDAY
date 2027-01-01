import unittest
from unittest.mock import MagicMock, patch
from Core.router.hybrid_router import router
from Core.browser_intents import handle_browser_command
from tools.ytmusic_player import ytmusic_player


class YTMusicIntegrationTests(unittest.TestCase):

    def test_router_music_classification(self):
        """Music queries must route to FAST path with ytmusic_play or music_control actions."""
        test_queries = [
            ("play bohemian rhapsody on youtube music", "web_navigation", "ytmusic_play"),
            ("play my liked songs on youtube music", "web_navigation", "ytmusic_play"),
            ("play music by queen", "web_navigation", "ytmusic_play"),
            ("pause music", "lightweight_tool", "music_control"),
            ("resume music", "lightweight_tool", "music_control"),
            ("stop music", "lightweight_tool", "music_control"),
            ("next song", "lightweight_tool", "music_control"),
            ("previous song", "lightweight_tool", "music_control"),
        ]
        for query, expected_cat, expected_action in test_queries:
            dec = router.route(query)
            self.assertEqual(dec.mode, "FAST", f"Failed for {query}")
            self.assertEqual(dec.category, expected_cat, f"Failed for {query}")
            self.assertEqual(dec.fast_path_action, expected_action, f"Failed for {query}")

    def test_browser_intents_pause_resume_stop(self):
        """Browser intents handle_browser_command must return clean responses for playback controls."""
        with patch.object(ytmusic_player, "_send_mpv_command", return_value=True) as send:
            res_pause = handle_browser_command("pause music")
            send.assert_called_with(["set_property", "pause", True])
            res_stop = handle_browser_command("stop music")
            send.assert_called_with(["stop"])
        self.assertIn("music", res_pause.lower())
        self.assertEqual(res_stop, "Music stopped.")

    def test_play_search_mock(self):
        """ytmusic_player.play searches track and dispatches MPV command."""
        mock_track = {
            "title": "Starboy",
            "artists": [{"name": "The Weeknd"}],
            "videoId": "d_test123"
        }
        with patch.object(ytmusic_player.ytm, "search", return_value=[mock_track]):
            with patch.object(ytmusic_player, "_send_mpv_command", return_value=True):
                res = ytmusic_player.play("Starboy")
                self.assertIn("Starboy", res)
                self.assertIn("The Weeknd", res)

    def test_unauthenticated_liked_songs_guidance(self):
        """Calling play_liked_songs without credentials returns clear setup instructions."""
        # Force unauthenticated state
        ytmusic_player.is_premium = False
        ytmusic_player.auth_file = None
        res = ytmusic_player.play_liked_songs()
        self.assertIn("python tools/ytmusic_auth.py", res)


if __name__ == "__main__":
    unittest.main()
