import pytest
from unittest.mock import MagicMock, patch
from voice.response_guard import clean_response
from voice.pipeline import clean_for_speech, limit_response
from memory.conversation import add_user_message, add_assistant_message, load_session


def test_clean_response_preserves_conversational_phrases():
    # User's exact failing case 1:
    phrase1 = "Here's the plan: I can help you draft your cold outreach emails, optimize your LinkedIn profile, and build a portfolio website."
    cleaned1 = clean_response(phrase1)
    assert cleaned1 != ""
    assert "draft your cold outreach emails" in cleaned1

    # User's exact failing case 2:
    phrase2 = "Step 1: let's create a portfolio website. Next step: let's reach out to clients."
    cleaned2 = clean_response(phrase2)
    assert cleaned2 != ""
    assert "portfolio website" in cleaned2

    # Parentheses should not erase inner content:
    phrase3 = "(Sure, I can help you with that!) What is your specific skill set?"
    cleaned3 = clean_response(phrase3)
    assert "Sure, I can help you with that!" in cleaned3
    assert "What is your specific skill set?" in cleaned3

    phrase4 = "I create websites and automation tools for businesses (especially small businesses)."
    cleaned4 = clean_response(phrase4)
    assert "especially small businesses" in cleaned4


def test_clean_response_strips_system_tags_and_stage_directions():
    text = "[thinking: searching database] I found three local clients for you."
    cleaned = clean_response(text)
    assert "[thinking" not in cleaned
    assert cleaned == "I found three local clients for you."

    stage_direction = "(whispers) We should start right now."
    cleaned_sd = clean_response(stage_direction)
    assert "(whispers)" not in cleaned_sd
    assert "We should start right now." in cleaned_sd


def test_clean_response_fallback_never_returns_empty_when_text_has_words():
    # If edge case input happens, it should not return empty
    text = "Just a test message without punctuation"
    assert clean_response(text) == "Just a test message without punctuation"


def test_clean_for_speech_punctuation_and_quotes():
    text = "Well—actually, let’s do that “right now”…"
    cleaned = clean_for_speech(text)
    assert "Well - actually" in cleaned
    assert "let's do that" in cleaned
    assert '"right now"' in cleaned
    assert "..." in cleaned


def test_memory_guards_against_empty_messages(tmp_path):
    with patch("memory.conversation.SESSION_FILE", tmp_path / "test_session.json"):
        # Attempt to add empty strings
        add_user_message("")
        add_user_message("   ")
        add_assistant_message("")
        add_assistant_message("   ")

        history = load_session()
        assert len(history) == 0

        # Non-empty message should succeed
        add_user_message("Hello")
        add_assistant_message("Hi there!")
        history2 = load_session()
        assert len(history2) == 2
        assert history2[0]["content"] == "Hello"
        assert history2[1]["content"] == "Hi there!"


def test_ai_reply_stream_gateway_fallback_on_empty_stream():
    from Core.ai import ai_reply_stream

    # Simulate groq client yielding zero chunks
    mock_groq = MagicMock()
    mock_groq.chat.completions.create.return_value = []

    mock_gw = MagicMock()
    mock_resp = MagicMock()
    mock_resp.content = "I can help you build your website portfolio."
    mock_gw.complete.return_value = mock_resp

    with patch("Core.ai.groq_client", mock_groq), \
         patch("Core.providers.default_gateway", mock_gw), \
         patch("Core.thinking.think_before_reply", return_value={"time_context": "", "profile": "", "memories": "", "history": [], "user_text": "help me"}):

        stream = ai_reply_stream("help me")
        output = "".join(list(stream))

        assert output.strip() != ""
        assert "portfolio" in output


def test_pipeline_section_d_never_outputs_empty_response():
    from voice.pipeline import handle_speech_recognized
    from Core.state_machine import sm, AgentState

    # Mock router to choose FAST mode conversational
    from Core.router.hybrid_router import RouteDecision
    mock_decision = RouteDecision(mode="FAST", category="conversation")

    captured_bot_responses = []

    def mock_send_ui(role, text):
        if role == "bot":
            captured_bot_responses.append(text)

    # Simulate ai_reply_stream returning empty generator
    def mock_empty_stream(*args, **kwargs):
        return iter([])

    mock_gw = MagicMock()
    mock_resp = MagicMock()
    mock_resp.content = "I'm right here to help you get freelance clients."
    mock_gw.complete.return_value = mock_resp

    with patch("Core.router.hybrid_router.router.route", return_value=mock_decision), \
         patch("Core.ai.ai_reply_stream", mock_empty_stream), \
         patch("Core.providers.default_gateway", mock_gw), \
         patch("voice.pipeline._send_to_ui", side_effect=mock_send_ui), \
         patch("voice.pipeline.speak_audio"):

        import voice.state as v_state
        v_state.LAST_TEXT_TIME = 0
        sm.transition(AgentState.LISTENING)
        handle_speech_recognized("I need clients for freelance web development")

        assert len(captured_bot_responses) >= 1
        assert captured_bot_responses[-1].strip() != ""
        assert sm.current == AgentState.LISTENING


def test_clean_response_strips_tool_call_and_think_tags():
    """Verify that model thinking and tool call tokens are cleanly stripped."""
    leaked_output = "<tool_call> </think> That's the million-dollar question, right?"
    cleaned = clean_response(leaked_output)
    assert "<tool_call>" not in cleaned
    assert "</think>" not in cleaned
    assert cleaned == "That's the million-dollar question, right?"

    another_leak = "<think>reasoning about SoC architecture</think> Stick to the laptop tether for now."
    cleaned2 = clean_response(another_leak)
    assert "<think>" not in cleaned2
    assert "reasoning about" not in cleaned2
    assert cleaned2 == "Stick to the laptop tether for now."


def test_clean_for_speech_strips_xml_tags():
    """clean_for_speech must never feed XML/HTML tags into TTS audio engines."""
    speech_input = "<tool_call> </think> Honestly, you can't really use an ESP32 for this."
    result = clean_for_speech(speech_input)
    assert "<tool_call>" not in result
    assert "</think>" not in result
    assert "Honestly, you can't really use an ESP32 for this." in result


def test_web_search_bridge_emitted_immediately():
    """Web search fast path must immediately emit acoustic bridge before streaming results."""
    from voice.pipeline import handle_speech_recognized, speech_queue
    from Core.state_machine import sm, AgentState
    from Core.router.hybrid_router import RouteDecision

    mock_decision = RouteDecision(
        mode="FAST",
        category="web_search",
        task_spec={"query": "Qualcomm SoC price"}
    )

    queued_phrases = []

    def mock_put(phrase):
        queued_phrases.append(phrase)

    def mock_stream(query):
        yield "Qualcomm SoCs range from 20 to 180 dollars."

    with patch("Core.router.hybrid_router.router.route", return_value=mock_decision), \
         patch("Core.web_searcher.web_search_stream", side_effect=mock_stream), \
         patch.object(speech_queue, "put", side_effect=mock_put), \
         patch("voice.pipeline.speak_stream", return_value="Qualcomm SoCs range from 20 to 180 dollars."), \
         patch("voice.pipeline.speak_audio"):

        import voice.state as v_state
        v_state.LAST_TEXT_TIME = 0
        sm.transition(AgentState.LISTENING)
        handle_speech_recognized("How much is the Qualcomm SOC cost?")

        assert len(queued_phrases) >= 1
        # First item queued must be the immediate bridge
        assert "pricing" in queued_phrases[0].lower() or "check" in queued_phrases[0].lower()


def test_memory_context_expires_old_historical_tasks():
    """Historical context entries older than 5 days must expire and not pollute prompt."""
    import time
    from memory.context import build_memory_context

    mock_store = {
        "user_profile": {
            "name": {"value": "Sourya", "timestamp": time.time() - 86400 * 30, "importance": 1.5}
        },
        "historical_context": {
            "The user asked the assistant to extract a PDF from a website.": {
                "value": "Context tags: PDF extraction, devtools",
                "timestamp": time.time() - 86400 * 100,  # 100 days old!
                "importance": 1.0
            },
            "User is building DIY smart glasses with ESP32": {
                "value": "Context tags: smart glasses, ESP32",
                "timestamp": time.time() - 3600,  # 1 hour ago
                "importance": 1.0
            }
        }
    }

    with patch("memory.context.load_memory", return_value=mock_store):
        # Empty query (waking up / greeting)
        context = build_memory_context(None)
        assert "extract a PDF" not in context
        assert "Sourya" in context or "smart glasses" in context

