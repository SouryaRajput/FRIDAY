"""Source-backed news briefs and publisher previews for FRIDAY."""

import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from io import BytesIO
from textwrap import shorten
from urllib.parse import urljoin, urlsplit
from xml.etree import ElementTree

import requests
from bs4 import BeautifulSoup

FEEDS = (
    ("BBC News", "https://feeds.bbci.co.uk/news/world/rss.xml", "bbc."),
    ("Al Jazeera", "https://www.aljazeera.com/xml/rss/all.xml", "aljazeera.com"),
)
ARTICLE_HOSTS = {"bbc.co.uk", "bbc.com", "aljazeera.com", "www.bbc.co.uk", "www.bbc.com", "www.aljazeera.com"}
IMAGE_HOSTS = ARTICLE_HOSTS | {"ichef.bbci.co.uk", "media.bbc.co.uk", "interactive.aljazeera.com"}
MEDIA_NS = "{http://search.yahoo.com/mrss/}"
NEWS = re.compile(
    r"^(?:please |(?:can|could|would) you )*(?:(?:tell me |show me |give me )?"
    r"(?:the )?(?:(?:latest|today['’]s|world|global|top|current|breaking) )*(?:headlines|news)"
    r"(?: (?:today|right now|around the world|from around the world))?|"
    r"what(?:['’]s| is) (?:up with|happening in|going on in) the world(?: today| right now)?)"
    r"[.!? ]*$",
    re.I,
)
TOPIC = re.compile(
    r"^(?:please |(?:can|could|would) you )*"
    r"(?:(?:(?:tell|show|give) me )?(?:the |any )?(?:latest |current |recent )?"
    r"(?:news|headlines|updates?) (?:about|on|regarding)|"
    r"what(?:['’]s| is) the latest (?:news )?(?:on|about)) "
    r"(?:the )?(?P<topic>[^?!]{2,160}?)[.!? ]*$",
    re.I,
)
STOP_WORDS = {"the", "with", "from", "about", "there", "today", "latest", "last", "this", "what", "happened"}


@dataclass(frozen=True)
class Story:
    title: str
    link: str
    source: str
    published: datetime
    summary: str
    image: str = ""


def news_topic(text):
    from Core.live_lookup import public_query

    match = TOPIC.fullmatch(text.strip())
    if match and public_query("Look up " + match["topic"]):
        return match["topic"].strip()


def world_news_request(text):
    return bool(NEWS.fullmatch(text.strip()) or news_topic(text))


def _trusted_url(url, hosts):
    try:
        parsed = urlsplit(url)
        return (parsed.scheme == "https" and parsed.hostname in hosts and parsed.port in (None, 443)
                and parsed.username is None and not any(ord(c) <= 32 for c in url))
    except (ValueError, TypeError):
        return False


def _get(url, limit, content_types):
    with requests.get(url, timeout=(2, 3), stream=True, allow_redirects=False) as response:
        kind = response.headers.get("Content-Type", "").split(";")[0].lower()
        if response.status_code != 200 or not any(kind.startswith(prefix) for prefix in content_types):
            return b""
        body = bytearray()
        for chunk in response.iter_content(16384):
            body.extend(chunk)
            if len(body) > limit:
                return b""
        return bytes(body)


def _feed(config, now, max_age=24):
    source, url, domain = config
    try:
        body = _get(url, 512_000, ("application/rss+xml", "application/xml", "text/xml"))
        entries = ElementTree.fromstring(body).findall("./channel/item") if body else []
    except (requests.RequestException, OSError, ElementTree.ParseError):
        return []

    stories = []
    for item in entries[:30]:
        title = " ".join((item.findtext("title") or "").split())
        link = (item.findtext("link") or "").strip()
        try:
            published = parsedate_to_datetime(item.findtext("pubDate") or "")
            if not published.tzinfo or not now - timedelta(hours=max_age) <= published <= now + timedelta(minutes=15):
                continue
            if not _trusted_url(link, ARTICLE_HOSTS) or domain not in (urlsplit(link).hostname or "") or not title:
                continue
        except (ValueError, TypeError, OverflowError):
            continue
        summary = BeautifulSoup(item.findtext("description") or "", "html.parser").get_text(" ", strip=True)
        summary = " ".join(summary.split())[:750]
        thumbnails = item.findall(f".//{MEDIA_NS}thumbnail")
        thumbnails += [img for img in item.findall(f".//{MEDIA_NS}content")
                       if img.get("medium") == "image" or img.get("type", "").startswith("image/")]
        image = next((img.get("url") for img in thumbnails if _trusted_url(img.get("url", ""), IMAGE_HOSTS)), "")
        stories.append(Story(title[:250], link, source, published, summary, image))
    return sorted(stories, key=lambda story: story.published, reverse=True)


def _terms(text):
    # Match inflections and demonyms without tying the preview to any named event.
    text = re.sub(r"\bair[ -]?strikes?\b", "strike", text.casefold())
    terms = set(re.findall(r"[a-z]{3,}", text)) - STOP_WORDS
    return {word.rstrip("s") for word in terms}


def _topic_matches(story, terms):
    words = _terms(f"{story.title} {story.summary}")
    return all(any(
        word == term or (min(len(word), len(term)) >= 5 and (word.startswith(term) or term.startswith(word)))
        for word in words
    ) for term in terms)


def _spoken_excerpt(text, limit):
    if len(text) <= limit:
        return text
    # Keep a complete sentence when there is room for one.
    sentences = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9])", text)
    first = sentences[0]
    if len(sentences) > 1 and len(first.split()) >= 5 and len(first) <= limit:
        return first
    return shorten(text, width=limit, placeholder="…")


def narrate_story(title, summary, source, *, limit=285):
    attribution = f"{source} reports: "
    budget = limit - len(attribution) - 3
    summary = summary.strip()
    # Some feeds repeat the headline as the description.
    if not summary or not (_terms(summary) - _terms(title)):
        report = _spoken_excerpt(title, budget)
    elif summary.casefold().startswith(title.rstrip(".!?").casefold()):
        report = _spoken_excerpt(summary, budget)
    else:
        event = _spoken_excerpt(title, min(120, budget // 2))
        detail = _spoken_excerpt(summary, budget - len(event))
        report = f"{event} {detail}" if event.endswith("…") else f"{event.rstrip('.!?')}. {detail}"
    return attribution + (report if report.endswith((".", "!", "?", "…")) else report + ".")


def _narrate(stories, *, topic):
    lead = "Here's what happened." if topic else "Here's a brief world news update."
    limit = min(285, (600 - len(lead) - len(stories)) // len(stories))
    narrated = [narrate_story(story.title, story.summary, story.source, limit=limit) for story in stories]
    return " ".join([lead, *narrated])


def headline_brief(now=None, *, topic=None):
    now = now or datetime.now(timezone.utc)
    with ThreadPoolExecutor(max_workers=len(FEEDS)) as pool:
        feeds = list(pool.map(lambda config: _feed(config, now, 168) if topic else _feed(config, now), FEEDS))
    if topic:
        terms = _terms(topic)
        feeds = [[story for story in feed if terms and _topic_matches(story, terms)] for feed in feeds]
    selected = []
    used = []
    for index in range(max(map(len, feeds), default=0)):
        for feed in feeds:
            if index >= len(feed):
                continue
            story = feed[index]
            words = set(re.findall(r"[a-z]{4,}", story.title.casefold()))
            if words and any(len(words & known) / len(words | known) >= 0.45 for known in used):
                continue
            selected.append(story)
            used.append(words)
            if len(selected) == 3:
                break
        if len(selected) == 3:
            break

    if not selected:
        message = (f"I couldn't verify fresh coverage of {topic} in the news feeds."
                   if topic else "I couldn't verify any fresh world headlines from the news feeds right now.")
        return message, []
    return _narrate(selected, topic=topic), selected


def story_details(article, existing):
    """Extract a short, additional passage from this article's reporting."""
    if not _trusted_url(article, ARTICLE_HOSTS):
        return ""
    try:
        html = _get(article, 1_500_000, ("text/html",))
    except (requests.RequestException, OSError):
        return ""
    soup = BeautifulSoup(html, "html.parser")
    paragraphs = (soup.select("article [data-component=text-block] p, main .wysiwyg p")
                  or soup.select("article p"))
    known = _terms(existing)
    details = []
    for p in paragraphs[:12]:
        if p.find_parent(["aside", "footer", "nav", "figure"]):
            continue
        paragraph = " ".join(p.get_text(" ", strip=True).split())
        if paragraph.lower().startswith(("in a separate development", "read more", "sign up")):
            continue
        for sentence in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9])", paragraph):
            words = _terms(sentence)
            if 45 <= len(sentence) <= 300 and len(words - known) >= max(4, len(words) // 3):
                if len(" ".join([*details, sentence])) > 390:
                    return " ".join(details)
                details.append(sentence)
                known |= words
                if len(details) == 2:
                    return " ".join(details)
    return " ".join(details)


def story_photo(article, thumbnail):
    """Fetch the feed image or the same article's social preview, without redirects."""
    from PIL import Image, ImageOps

    if not _trusted_url(article, ARTICLE_HOSTS):
        return b""
    try:
        if not _trusted_url(thumbnail, IMAGE_HOSTS):
            html = _get(article, 1_500_000, ("text/html",))
            metadata = BeautifulSoup(html, "html.parser").find("meta", attrs={"property": "og:image"})
            thumbnail = urljoin(article, metadata.get("content", "")) if metadata else ""
        if not _trusted_url(thumbnail, IMAGE_HOSTS):
            return b""
        data = _get(thumbnail, 4_000_000, ("image/jpeg", "image/png", "image/webp"))
        if not data:
            return b""
        with Image.open(BytesIO(data)) as original:
            if original.width * original.height > 16_000_000:
                return b""
            image = ImageOps.exif_transpose(original)
            image.thumbnail((900, 500))
            output = BytesIO()
            image.convert("RGB").save(output, format="JPEG", quality=88)
            return output.getvalue()
    except (requests.RequestException, OSError, ValueError, Image.DecompressionBombError):
        return b""
