"""Read-only, source-backed answers for common spoken live-data requests."""

import re
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

import requests

WEATHER = re.compile(r"\b(?:weather|weather forecast|temperature)\b", re.I)
TEMPERATURE_OUTSIDE = re.compile(r"\b(?:what(?:'s| is) the temperature|how (?:hot|cold) is it)\b", re.I)
PRICE = re.compile(r"\b(?:bitcoin|btc)\b", re.I)
NBA = re.compile(r"\bNBA\b", re.I)
CITY_SUFFIX = re.compile(r"\s+(?:today|tomorrow|tonight|right now|currently|this (?:morning|evening))\b.*$", re.I)
BARE_CITY_WEATHER = re.compile(
    r"^([\w][\w ,.'’-]{1,70}?)\s+weather(?:\s+(?:today|tomorrow|tonight|right now))?[.!?]*$",
    re.I,
)
HOME = "weather location"


def kind(text):
    if (
        (WEATHER.search(text) or TEMPERATURE_OUTSIDE.search(text))
        and not re.search(r"\b(?:what causes|what is weather|why does|historical|next week|last year|humidity sensor|weather app)\b", text, re.I)
        and (BARE_CITY_WEATHER.fullmatch(text) or re.search(
            r"^(?:what|how|can|could|would|tell|check|show|give|weather|temperature)", text, re.I
        ))
    ):
        return "weather"
    if PRICE.search(text) and re.search(r"\b(?:price|worth|trading at|spot|how much)\b", text, re.I):
        if not re.search(r"\b(?:yesterday|historical|predict|target|tomorrow|in 20\d{2})\b", text, re.I):
            return "bitcoin"
    if NBA.search(text) and re.search(r"\b(?:scores?|scoreboard|games? on|games? (?:live|today)|results?)\b", text, re.I):
        if not re.search(r"\b(?:tomorrow|next week|last season|in 20\d{2})\b", text, re.I):
            return "nba"
    return ""


def _get(url, params=None):
    response = requests.get(url, params=params, timeout=(2, 4), allow_redirects=False)
    response.raise_for_status()
    return response.json()


def _weather(text, home):
    explicit = (
        re.search(r"\b(?:in|around)\s+(.+?)[.!?]*$", text, re.I)
        or re.search(r"\bfor\s+(.+?)[.!?]*$", text, re.I)
        or re.fullmatch(r"weather[, :]\s*(.+?)[.!?]*", text, re.I)
    )
    if explicit is None and (bare := BARE_CITY_WEATHER.fullmatch(text)):
        if not re.match(r"^(?:what|how|can|could|would|tell|check|show|give|please|the|current|today['’]s)\b", bare[1], re.I):
            explicit = bare
    location = CITY_SUFFIX.sub("", explicit[1]).strip(" ,.?!") if explicit else home
    if location and re.fullmatch(
        r"(?:today|tomorrow|tonight|now|me|here|right now|this morning|what(?:'s| is) the|the)",
        location, re.I,
    ):
        location = home
    if not location:
        return "Which city should I check the weather for?", ""
    city, _, region = location.partition(",")
    geocoding = "https://geocoding-api.open-meteo.com/v1/search"
    places = _get(geocoding, {"name": city.strip(), "count": 10, "language": "en"}).get("results", [])
    if region:
        area = region.strip().casefold()
        places = [
            place for place in places
            if area in {str(place.get(key, "")).casefold() for key in ("admin1", "country", "country_code")}
            or all(part.strip() in " ".join(str(place.get(key, "")).casefold() for key in ("admin1", "country")).split()
                   for part in area.split(","))
        ]
    if not places:
        return f"I couldn’t verify a weather location named {location}.", ""
    place = places[0]
    forecast = "https://api.open-meteo.com/v1/forecast"
    params = {
        "latitude": place["latitude"], "longitude": place["longitude"],
        "current": "temperature_2m,apparent_temperature",
        "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max",
        "forecast_days": 2, "timezone": place["timezone"],
    }
    data = _get(forecast, params)
    label = ", ".join(dict.fromkeys(part for part in (place["name"], place.get("admin1")) if part))
    from desktop.visuals import scope

    if turn := scope.get():
        daily = data.get("daily") or {}
        turn.weather = tuple(
            (day, round(low), round(high))
            for day, low, high in zip(
                daily.get("time", ()), daily.get("temperature_2m_min", ()), daily.get("temperature_2m_max", ())
            )
            if isinstance(day, str) and isinstance(low, (int, float)) and isinstance(high, (int, float))
        )[:7]
    tomorrow = bool(re.search(r"\btomorrow\b", text, re.I))
    if tomorrow or re.search(r"\bforecast\b", text, re.I):
        day = 1 if tomorrow else 0
        daily = data["daily"]
        low, high = round(daily["temperature_2m_min"][day]), round(daily["temperature_2m_max"][day])
        rain = daily["precipitation_probability_max"][day]
        when = "Tomorrow" if day else "Today"
        reply = f"{when} in {label}, Open-Meteo forecasts a low of {low} and a high of {high} degrees Celsius"
        if rain is not None:
            reply += f", with up to a {rain} percent chance of precipitation"
        reply += "."
    else:
        current = data["current"]
        temp, feels = round(current["temperature_2m"]), round(current["apparent_temperature"])
        reply = f"In {label}, Open-Meteo reports {temp} degrees Celsius. It feels like {feels}."
    return reply, "Open-Meteo — " + forecast + "?" + urlencode(params)


def _bitcoin(text):
    currency = "INR" if re.search(r"\b(?:INR|rupees)\b", text, re.I) else (
        "EUR" if re.search(r"\b(?:EUR|euros)\b", text, re.I) else "USD"
    )
    url = f"https://api.coinbase.com/v2/prices/BTC-{currency}/spot"
    quote = _get(url)["data"]
    amount = Decimal(quote["amount"])
    if quote.get("base") != "BTC" or quote.get("currency") != currency or not amount.is_finite() or amount <= 0:
        raise ValueError("Invalid market quote")
    units = {"USD": "US dollars", "INR": "Indian rupees", "EUR": "euros"}
    return f"Coinbase quotes Bitcoin at {amount:,.2f} {units[currency]} per bitcoin.", f"Coinbase — {url}"


def _nba(text):
    eastern = ZoneInfo("America/New_York")
    india = ZoneInfo("Asia/Kolkata")
    past = bool(re.search(r"\b(?:yesterday|last night)\b", text, re.I))
    date = datetime.now(eastern).date() - timedelta(days=int(past))
    named = re.search(
        r"\b(January|February|March|April|May|June|July|August|September|October|November|December)\s+"
        r"(\d{1,2})(?:st|nd|rd|th)?\b", text, re.I,
    )
    if named:
        date = datetime.strptime(f"{named[1]} {named[2]} {date.year}", "%B %d %Y").date()
    url = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard"
    events = _get(url, {"dates": date.strftime("%Y%m%d")})["events"]
    if not events:
        return "ESPN lists no NBA games on that schedule.", "ESPN — https://www.espn.com/nba/scoreboard"
    live = [event for event in events if event["status"]["type"]["state"] == "in"]
    finals = [event for event in events if event["status"]["type"]["completed"]]
    picked = (live or finals)[:3]
    bits = []
    for event in picked:
        first, second = event["competitions"][0]["competitors"]
        a, b = first["team"]["shortDisplayName"], second["team"]["shortDisplayName"]
        state = event["status"]["type"]
        if state["state"] == "in":
            period = event["status"].get("period")
            clock = event["status"].get("displayClock")
            detail = f" Quarter {period}, {clock} remaining." if period and clock else ""
        else:
            detail = " Final."
        bits.append(f"{a} {first['score']}, {b} {second['score']}.{detail}")
    if live:
        reply = "Live NBA scores from ESPN. " + " ".join(bits)
    elif finals:
        reply = "ESPN shows no NBA games in progress on that schedule. Final scores: " + " ".join(bits)
    else:
        upcoming = min(events, key=lambda event: event["date"])
        tipoff = datetime.fromisoformat(upcoming["date"].replace("Z", "+00:00")).astimezone(india)
        reply = (
            "ESPN shows no NBA games in progress. "
            f"The next listed game is {upcoming['name']} at {tipoff.strftime('%-I:%M %p')} India time."
        )
    return reply, "ESPN — https://www.espn.com/nba/scoreboard"


def lookup(text, home=""):
    category = kind(text)
    try:
        if category == "weather":
            return _weather(text, home)
        if category == "bitcoin":
            return _bitcoin(text)
        if category == "nba":
            return _nba(text)
    except (requests.RequestException, ValueError, TypeError, KeyError, IndexError, InvalidOperation, OSError):
        return f"I couldn't verify the {category} result from its live source just now.", ""
    return None
