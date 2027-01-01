from datetime import datetime, timezone
from threading import Event

from Core import news
from memory.live_context import LiveChat
from voice.live_service import _dispatch_request, _is_robust_local


def test_live_world_news_hands_off_summary_and_keeps_source_out_of_speech(monkeypatch):
    class Terminal:
        def __init__(self):
            self.rows = []

        def print_transcript(self, text):
            self.rows.append(text)

    terminal = Terminal()
    monkeypatch.setattr("voice.terminal_ui.terminal_ui", terminal)
    monkeypatch.setattr("voice.pipeline.print_friday_response", terminal.print_transcript)
    monkeypatch.setattr("voice.pipeline._send_to_ui", lambda *args: None)
    story = news.Story("The talks resumed", "https://www.bbc.com/news/test", "BBC News",
                       datetime(2026, 12, 26, tzinfo=timezone.utc),
                       "Negotiators met again after agreeing to a pause in fighting.")
    monkeypatch.setattr(news, "_feed", lambda config, now: [story] if config[0] == "BBC News" else [])
    chat = LiveChat()
    question = "What's up with the world today?"
    assert _is_robust_local(question, chat)
    reply = _dispatch_request("fake", question, False, Event(), chat, lambda: None)
    assert reply["dispatched"] and reply["direct_reply"]
    assert "The talks resumed" in reply["reply"] and story.summary in reply["reply"]
    assert "https://" not in reply["reply"]
    assert any("https://www.bbc.com/news/test" in line for line in terminal.rows)


def test_world_headlines_reports_feed_failure(monkeypatch):
    monkeypatch.setattr(news, "_feed", lambda config, now: [])
    spoken, links = news.headline_brief(datetime(2026, 12, 25, tzinfo=timezone.utc))
    assert "couldn't verify any fresh" in spoken
    assert links == []


def test_topic_brief_keeps_the_selected_storys_summary_and_image(monkeypatch):
    from desktop.visuals import news_cards

    now = datetime(2026, 12, 26, 5, tzinfo=timezone.utc)
    feed = b"""
    <rss xmlns:media="http://search.yahoo.com/mrss/"><channel>
      <item><title>Russia strikes Kyiv</title><description>Officials reported damage to water lines.</description>
      <link>https://www.bbc.com/news/kyiv</link><pubDate>Sat, 26 Dec 2026 04:45:00 GMT</pubDate>
      <media:thumbnail url="https://ichef.bbci.co.uk/kyiv.jpg"/></item>
      <item><title>Flooding in Ecuador</title><description>Heavy rains caused flooding.</description>
      <link>https://www.bbc.com/news/ecuador</link><pubDate>Sat, 26 Dec 2026 04:55:00 GMT</pubDate>
      <media:thumbnail url="https://ichef.bbci.co.uk/ecuador.jpg"/></item>
    </channel></rss>
    """
    monkeypatch.setattr(news, "_get", lambda url, *args: feed if "bbc" in url else b"")
    topic = news.news_topic("Latest news about Russian airstrikes")
    assert topic == "Russian airstrikes"
    spoken, stories = news.headline_brief(now, topic=topic)
    assert "Russia strikes Kyiv" in spoken and "Ecuador" not in spoken
    assert "Officials reported damage to water lines." in spoken
    [card] = news_cards(stories)
    assert card.body == "Officials reported damage to water lines."
    assert card.preview == "https://ichef.bbci.co.uk/kyiv.jpg"
    assert card.published.startswith("2026-12-26")


def test_world_brief_fits_the_live_voice_budget_with_details_from_each_story():
    now = datetime(2026, 12, 26, tzinfo=timezone.utc)
    stories = [
        news.Story(f"Report {number} gives an update to residents after days of delays", "", "BBC News", now,
                   f"Crews repaired {number} damaged lines. " * 10)
        for number in (10, 20, 30)
    ]
    spoken = news._narrate(stories, topic=None)
    assert all(f"repaired {number} damaged lines" in spoken for number in (10, 20, 30))
    assert len(spoken) <= 600


def test_photo_falls_back_to_the_same_article_metadata(monkeypatch):
    from io import BytesIO
    from PIL import Image

    article = "https://www.aljazeera.com/news/testing"
    photo = "https://www.aljazeera.com/wp-content/story.jpg"
    jpeg = BytesIO()
    Image.new("RGB", (32, 16), "brown").save(jpeg, format="JPEG")
    requests = []

    def read(url, *args):
        requests.append(url)
        return {article: b'<meta property="og:image" content="/wp-content/story.jpg">', photo: jpeg.getvalue()}[url]

    monkeypatch.setattr(news, "_get", read)
    assert news.story_photo(article, "").startswith(b"\xff\xd8")
    assert requests == [article, photo]
    assert not news.story_photo("https://example.org/news", photo)
    assert requests == [article, photo]


def test_followup_uses_new_reporting_from_the_original_article(monkeypatch):
    article = "https://www.bbc.com/news/example"
    monkeypatch.setattr(news, "_get", lambda *args: b"""
        <aside><p>Subscribe for updates on your phone and get the latest news each morning.</p></aside>
        <article>
          <p>Crews reported a major break in water supply across the city.</p>
          <p>Repair crews brought mobile pumps to the eastern districts on Saturday morning.</p>
          <p>The mayor said hospitals were running on backup water supplies.</p>
        </article>
    """)
    details = news.story_details(article, "Crews reported a major break in water supply across the city.")
    assert "mobile pumps" in details and "hospitals" in details
    assert "Subscribe" not in details and "major break" not in details


def test_followup_reads_al_jazeera_story_inside_main(monkeypatch):
    monkeypatch.setattr(news, "_get", lambda *args: b"""
        <main>
          <p>This generic page intro is unrelated to the reporting in the article.</p>
          <div class="wysiwyg"><p>Repair crews brought mobile pumps to the eastern districts on Saturday morning.</p></div>
        </main>
    """)
    details = news.story_details("https://www.aljazeera.com/news/example", "Water lines were damaged.")
    assert "mobile pumps" in details
    assert "generic page intro" not in details
