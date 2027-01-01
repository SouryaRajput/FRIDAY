import asyncio
from unittest.mock import AsyncMock, Mock

import pytest

from Core import tv_media
from Core.tv_media import Catalog, Media, Title
from Core.webos_tv import WebOSTV, launch_params


DARK = Title(70523, "tv", "Dark", "2017", "A disappearance troubles a small town.")
INCEPTION = Title(27205, "movie", "Inception", "2010", "A team explores dreams.")


@pytest.fixture
def media(monkeypatch):
    service = Media()
    service.catalog = Mock(spec=Catalog)
    service.catalog.providers.return_value = ("Netflix", "Prime Video", "JioHotstar")
    service.catalog.source_links.return_value = {}
    tv = Mock()
    tv.run.return_value = "TV request sent."
    monkeypatch.setattr(tv_media, "tv", tv)
    monkeypatch.delenv("WATCHMODE_API_KEY", raising=False)
    yield service, tv
    service.pool.shutdown()


def test_recommend_then_play_requires_explicit_destination(media, monkeypatch):
    service, tv = media
    summaries = {
        "picks": [
            {"index": 0, "premise": "A disappearance shakes a small town.", "why": "An eerie mystery."},
            {"index": 1, "premise": "A team enters people's dreams.", "why": "A twisty concept."},
        ]
    }
    model = Mock(side_effect=[{}, summaries])
    monkeypatch.setattr(tv_media, "model_json", model)
    service.catalog.discover.side_effect = lambda kind, *_: [INCEPTION if kind == "movie" else DARK]

    result = service.handle("Find me something strange to watch")
    assert "A team enters people's dreams." in result
    assert "1. Inception" in result
    assert "2. Dark" in result
    assert "Where" in service.handle("Play the second one")
    assert service.handle("Yes") is None
    tv.run.assert_not_called()

    assert service.handle("Yes, play the second one on TV.") == "TV request sent."
    tv.run.assert_called_once_with("launch", "Netflix", "Dark", None)


def test_tv_episode_uses_episode_link_and_explicit_provider(media):
    service, tv = media
    service.catalog.search.return_value = ([DARK], [DARK])
    service.catalog.source_links.return_value = {"Netflix": "https://www.netflix.com/watch/456"}
    service.handle("Friday, play Dark season 1, episode 2 on Netflix on the LG TV please.")
    service.catalog.search.assert_called_once_with("Dark", True)
    service.catalog.source_links.assert_called_once_with(DARK, (1, 2))
    tv.run.assert_called_once_with("launch", "Netflix", "Dark, season 1, episode 2", "https://www.netflix.com/watch/456")


def test_ambiguous_title_requires_another_explicit_request(media):
    service, tv = media
    other = Title(33, "movie", "Dark", "2015", "")
    service.catalog.search.return_value = ([DARK, other], [DARK, other])
    assert "Which one" in service.handle("Play Dark on TV")
    assert "Where" in service.handle("Play the first one")
    tv.run.assert_not_called()


def test_existing_music_request_is_not_intercepted(media):
    service, tv = media
    assert service.handle("Play jazz on YouTube Music") is None
    assert service.handle("Pause music") is None
    assert service.handle("Don't play Inception on TV") is None
    tv.run.assert_not_called()


def test_availability_filters_paid_rentals_and_preserves_region(monkeypatch):
    monkeypatch.setenv("FRIDAY_MEDIA_REGION", "IN")
    catalog = Catalog()
    catalog.get = Mock(return_value={"results": {
        "IN": {"rent": [{"provider_name": "Netflix"}], "flatrate": [
            {"provider_name": "Jio Hotstar"}, {"provider_name": "Amazon Prime Video"},
        ]},
        "US": {"flatrate": [{"provider_name": "Netflix"}]},
    }})
    assert catalog.providers(INCEPTION) == ("Prime Video", "JioHotstar")


@pytest.mark.parametrize(("provider", "url", "expected"), [
    ("Netflix", "https://www.netflix.com/in/title/123?ref=x",
     {"contentId": "m=http%3A%2F%2Fapi.netflix.com%2Fcatalog%2Ftitles%2Fmovies%2F123&source_type=4"}),
    ("Prime Video", "https://www.primevideo.com/detail/amzn1.dv.gti.aaaa-1234",
     {"contentTarget": "amzn1.dv.gti.aaaa-1234"}),
    ("JioHotstar", "https://www.hotstar.com/in/movies/example/1234567890",
     {"contentTarget": "https://livingroom.hotstar.com/1234567890"}),
    ("Netflix", "https://netflix.com.example.org/title/123", None),
])
def test_launch_payload_is_provider_specific(provider, url, expected):
    assert launch_params(provider, url) == expected


def test_missing_target_falls_back_to_installed_app():
    tv = WebOSTV()
    tv.client = AsyncMock()
    tv.client.get_apps.return_value = [{"id": "unknown-id", "title": "JioHotstar"}]
    reply = asyncio.run(tv._launch("JioHotstar", "Example", None))
    assert "Select Example in the app" in reply
    tv.client.launch_app.assert_awaited_once_with("unknown-id")
    tv.client.launch_app_with_params.assert_not_awaited()
