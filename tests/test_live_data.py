from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from Core import live_data


def test_weather_default_and_named_city(monkeypatch):
    selected = []

    def get(url, params):
        if "geocoding" in url:
            selected.append(params["name"])
            places = {
                "Muzaffarpur": ("Bihar", 26.1),
                "Kolkata": ("West Bengal", 22.5),
            }
            region, latitude = places[params["name"]]
            return {"results": [{"name": params["name"], "admin1": region, "country": "India",
                                 "latitude": latitude, "longitude": 85, "timezone": "Asia/Kolkata"}]}
        assert params["timezone"] == "Asia/Kolkata"
        return {"current": {"temperature_2m": 18.2, "apparent_temperature": 19.0}}

    monkeypatch.setattr(live_data, "_get", get)
    home = "Muzaffarpur, Bihar"
    for request, city in (("What's the weather right now?", "Muzaffarpur"),
                          ("Tell me the weather", "Muzaffarpur"),
                          ("What's the weather in Kolkata right now?", "Kolkata"),
                          ("Kolkata weather", "Kolkata"),
                          ("Weather Kolkata", "Kolkata")):
        spoken, source = live_data.lookup(request, home)
        assert city in spoken and "18 degrees Celsius" in spoken
        assert "api.open-meteo.com" in source
    assert selected == ["Muzaffarpur", "Muzaffarpur", "Kolkata", "Kolkata", "Kolkata"]


def test_bitcoin_uses_currency_and_spot_quote(monkeypatch):
    def get(url):
        assert url.endswith("/BTC-USD/spot")
        return {"data": {"base": "BTC", "currency": "USD", "amount": "49001.12"}}

    monkeypatch.setattr(live_data, "_get", get)
    spoken, source = live_data.lookup("What's the current price of Bitcoin in US dollars?")
    assert "49,001.12 US dollars" in spoken and "Coinbase" in source


@pytest.mark.parametrize(("state", "complete", "expected"), [
    ("pre", False, "no NBA games in progress"),
    ("in", False, "Knicks 90, Spurs 87"),
    ("post", True, "Final scores: Knicks 90, Spurs 87"),
])
def test_nba_separates_scheduled_live_and_final(monkeypatch, state, complete, expected):
    event = {
        "date": datetime.now(ZoneInfo("America/New_York")).isoformat(),
        "name": "Spurs at Knicks",
        "status": {"type": {"state": state, "completed": complete}, "period": 4, "displayClock": "5:00"},
        "competitions": [{"competitors": [
            {"team": {"shortDisplayName": "Knicks"}, "score": "90"},
            {"team": {"shortDisplayName": "Spurs"}, "score": "87"},
        ]}],
    }
    monkeypatch.setattr(live_data, "_get", lambda *a: {"events": [event]})
    spoken, link = live_data.lookup("What are the live NBA scores?")
    assert expected in spoken and "espn.com" in link
    if state == "pre":
        assert "90" not in spoken
