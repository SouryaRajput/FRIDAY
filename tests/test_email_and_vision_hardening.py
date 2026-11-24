import pytest
from unittest.mock import MagicMock, patch
from tools.email_tool import draft_email, send_email, check_emails
from Core.vision import analyze_screen_with_llm


def test_draft_email_preview():
    preview = draft_email(
        to_email="realtor@example.com",
        subject="Quick question about lead followups",
        body="Do you lose leads because of delayed responses?"
    )
    assert "realtor@example.com" in preview
    assert "Quick question about lead followups" in preview
    assert "Awaiting your approval" in preview


def test_send_email_human_approval_gate_aborts_on_denial():
    # If human denies approval, email must NOT be sent
    with patch("agents.background.BackgroundManager.request_input", return_value="no, do not send"), \
         patch.dict("os.environ", {"EMAIL_ADDRESS": "test@gmail.com", "EMAIL_PASSWORD": "app_password_123"}):
        result = send_email(
            to_email="client@example.com",
            subject="Test subject",
            body="Test body",
            approved=False
        )
        assert "cancelled" in result.lower()
        assert "NOT sent" in result


def test_send_email_dispatches_when_approved():
    mock_smtp = MagicMock()
    with patch("smtplib.SMTP", return_value=mock_smtp), \
         patch.dict("os.environ", {"EMAIL_ADDRESS": "test@gmail.com", "EMAIL_PASSWORD": "app_password_123"}):

        result = send_email(
            to_email="client@example.com",
            subject="Proposal",
            body="Here is the proposal.",
            approved=True
        )
        assert "successfully sent" in result.lower()
        mock_smtp.send_message.assert_called_once()


def test_check_emails_with_mock_imap():
    mock_mail = MagicMock()
    mock_mail.search.return_value = ("OK", [b"1"])
    mock_raw = (
        b"From: agent@nycrealty.com\r\n"
        b"Subject: New York Property Inquiries\r\n"
        b"Date: Mon, 23 Nov 2026 10:00:00 +0000\r\n"
        b"\r\n"
        b"Hi, I have three new buyer leads for you."
    )
    mock_mail.fetch.return_value = ("OK", [(None, mock_raw)])

    with patch("imaplib.IMAP4_SSL", return_value=mock_mail), \
         patch.dict("os.environ", {"EMAIL_ADDRESS": "test@gmail.com", "EMAIL_PASSWORD": "app_password_123"}):

        res = check_emails(count=1, unread_only=True)
        assert "New York Property Inquiries" in res
        assert "agent@nycrealty.com" in res


def test_vision_llm_uses_gemini_without_openrouter_paid_models(tmp_path):
    # Create a dummy image
    img_path = tmp_path / "test.png"
    img_path.write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15c4\x00\x00\x00\nIDATx\x9cc\x00\x01\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82")

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "candidates": [{
            "content": {"parts": [{"text": "Realtor listing directory page"}]}
        }]
    }

    with patch.dict("os.environ", {"GEMINI_API_KEY": "test_gemini_key"}), \
         patch("requests.post", return_value=mock_resp) as mock_post:

        result = analyze_screen_with_llm(str(img_path), "Describe screen")
        assert result == "Realtor listing directory page"

        # Verify it called Gemini, NOT openrouter with paid gpt-4o-mini
        called_url = mock_post.call_args[0][0]
        assert "generativelanguage.googleapis.com" in called_url
