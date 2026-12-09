import pytest
from unittest.mock import MagicMock, patch

from Core.router.hybrid_router import router as hybrid_router, RouteDecision
from Core.router.classifier import extract_search_query, detect_search_promise
from voice.pipeline import handle_speech_recognized


class TestV3EvidenceGroundedSearch:
    """Tests for evidence-backed search routing, follow-up resolution, and watchdog execution."""

    @pytest.fixture(autouse=True)
    def reset_pipeline_state(self):
        import voice.state as state
        state.LAST_TEXT_TIME = 0
        from Core.state_machine import sm, AgentState
        sm.interrupt_flag = False
        sm.transition(AgentState.LISTENING)

    # 1. Direct Review & Rating Queries Routing
    def test_review_queries_route_to_web_search(self):
        queries = [
            "Can I check the reviews of GTA 6?",
            "What are the reviews of GTA 6?",
            "Check reviews of Elden Ring",
            "What is the reception of Cyberpunk Phantom Liberty?",
            "What are the critics saying about GTA 6?",
        ]
        for q in queries:
            decision = hybrid_router.route(q)
            assert decision.mode == "FAST", f"Failed for query: {q}"
            assert decision.category == "web_search", f"Failed category for: {q}"
            assert "query" in decision.task_spec
            assert len(decision.task_spec["query"]) > 0

    # 2. Release & Availability Status Routing
    def test_release_and_availability_queries_route_to_web_search(self):
        queries = [
            "Has GTA 6 released yet?",
            "Is GTA 6 out yet?",
            "When does GTA 6 release?",
            "What is the release date of GTA 6?",
            "Did the new iPhone launch yet?",
        ]
        for q in queries:
            decision = hybrid_router.route(q)
            assert decision.mode == "FAST", f"Failed for query: {q}"
            assert decision.category == "web_search", f"Failed category for: {q}"
            assert "query" in decision.task_spec

    # 3. Non-search Standard Questions remain questions
    def test_standard_informational_questions_route_to_question(self):
        queries = [
            "What is the capital of France?",
            "How does photosynthesis work?",
            "Can you explain recursion in Python?",
        ]
        for q in queries:
            decision = hybrid_router.route(q)
            assert decision.mode == "FAST", f"Failed for query: {q}"
            assert decision.category == "question", f"Failed category for: {q}"

    # 4. Contextual Affirmative Follow-up Resolution
    def test_affirmative_followup_resolves_to_search_from_assistant_offer(self):
        context = [
            {"role": "user", "content": "Can I check the reviews of GTA 6?"},
            {"role": "assistant", "content": "You're right, I stand corrected! Since it launched on November 19th, I can definitely pull up the latest reviews for you right now."}
        ]
        affirmations = ["Do it.", "Yes", "Go ahead", "Please do", "Pull them up", "Sure"]
        for aff in affirmations:
            decision = hybrid_router.route(aff, context=context)
            assert decision.mode == "FAST", f"Failed mode for {aff}"
            assert decision.category == "web_search", f"Failed category for {aff}"
            query = decision.task_spec.get("query", "").lower()
            assert "review" in query, f"Expected 'review' in query: {query}"
            assert "gta 6" in query, f"Expected 'gta 6' in query: {query}"

    def test_affirmative_followup_resolves_to_complex_task(self):
        context = [
            {"role": "user", "content": "The repo has styling defects."},
            {"role": "assistant", "content": "I can help you inspect the repository, run tests, and fix the defects."}
        ]
        decision = hybrid_router.route("Do it.", context=context)
        assert decision.mode == "COMPLEX"
        assert decision.category == "task"
        assert "goal" in decision.task_spec

    # 5. Search Promise Detection
    def test_detect_search_promise(self):
        # Case A: Explicit topic in statement
        res1 = detect_search_promise("I'm searching for the latest GTA 6 reviews now.")
        assert "latest GTA 6 reviews" in res1

        # Case B: Pronoun with user query
        res2 = detect_search_promise("Let me look that up for you right now.", user_query="Can I check the reviews of GTA 6?")
        assert "reviews of GTA 6" in res2

        # Case C: Context resolution
        context = [{"role": "user", "content": "Can I check the reviews of GTA 6?"}]
        res3 = detect_search_promise("Let me look that up for you.", user_query="Do it.", context=context)
        assert "reviews of GTA 6" in res3

        # Case D: Non-promise statement
        res4 = detect_search_promise("Sure thing! What else would you like to know?")
        assert res4 == ""

    # 6. Pipeline End-to-End: Web Search Stream is invoked on Review query
    @patch("voice.pipeline.speak_stream")
    @patch("Core.web_searcher.web_search_stream")
    @patch("memory.conversation.load_session")
    def test_pipeline_executes_web_search_on_review_query(self, mock_load, mock_search_stream, mock_speak):
        mock_load.return_value = []
        mock_search_stream.return_value = iter(["GTA 6 reviews: overwhelmingly positive."])
        mock_speak.return_value = "GTA 6 reviews are overwhelmingly positive."

        handle_speech_recognized("Can I check the reviews of GTA 6?")

        mock_search_stream.assert_called_once()
        called_query = mock_search_stream.call_args[0][0]
        assert "reviews of GTA 6" in called_query
        mock_speak.assert_called_once()

    # 7. Pipeline End-to-End: Watchdog triggers when conversational LLM makes a search promise
    @patch("voice.pipeline.speak_stream")
    @patch("Core.ai.ai_reply_stream")
    @patch("Core.web_searcher.web_search_stream")
    @patch("Core.router.hybrid_router.HybridRouter.route")
    @patch("memory.conversation.load_session")
    def test_pipeline_watchdog_fulfills_conversational_search_promise(
        self, mock_load, mock_route, mock_search_stream, mock_ai_stream, mock_speak
    ):
        mock_load.return_value = []
        # Simulate a case where route classifies as conversation
        mock_route.return_value = RouteDecision(
            mode="FAST",
            category="conversation",
            task_spec={},
            confidence=0.85
        )
        # Conversational LLM promises a search
        mock_ai_stream.return_value = iter(["I'm searching for the latest GTA 6 reviews now."])
        mock_search_stream.return_value = iter(["Critics give it a 10 out of 10."])
        
        # speak_stream is called twice: once for the promise, once for the evidence
        mock_speak.side_effect = [
            "I'm searching for the latest GTA 6 reviews now.",
            "Critics give it a 10 out of 10."
        ]

        handle_speech_recognized("Can you tell me about the reviews?")

        # Assert web_search_stream was invoked by the watchdog!
        mock_search_stream.assert_called_once()
        called_query = mock_search_stream.call_args[0][0]
        assert "latest GTA 6 reviews" in called_query
        assert mock_speak.call_count == 2
