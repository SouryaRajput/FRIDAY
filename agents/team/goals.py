"""Discover and snapshot team objectives from the FRIDAY checkout."""

import re
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_LIMITS = {"seconds": 1800, "model_calls": 45, "tasks": 24, "drafts": 12}
SLUG = re.compile(r"[\w-]+", re.UNICODE)
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def public_queries(queries):
    if not isinstance(queries, list) or len(queries) > 3 or any(
        not isinstance(query, str) or not query.strip() or len(query) > 180 or "@" in query for query in queries
    ):
        raise ValueError("Provide up to three short, public search queries per assignment")
    return list(dict.fromkeys(query.strip() for query in queries))


def workstreams(header):
    configured = header.get("workstreams", [])
    if not isinstance(configured, list) or len(configured) > 12:
        raise ValueError("Provide up to 12 workstreams")
    seen = set()
    for stream in configured:
        if not isinstance(stream, dict) or set(stream) - {"id", "capability", "title", "instructions", "every_hours", "every_minutes", "queries", "after"}:
            raise ValueError("Invalid workstream fields")
        for field, maximum in (("id", 50), ("capability", 50), ("title", 180), ("instructions", 2500)):
            value = stream.get(field)
            if not isinstance(value, str) or not value.strip() or len(value) > maximum:
                raise ValueError(f"Invalid workstream {field}")
        key = stream["id"]
        if not SLUG.fullmatch(key) or key in seen:
            raise ValueError("Workstream IDs must be unique slugs")
        after = stream.get("after", [])
        if not isinstance(after, list) or any(not isinstance(item, str) or item not in seen for item in after):
            raise ValueError("Workstream after must list earlier workstream IDs")
        seen.add(key)
        hours = stream.get("every_hours", 1)
        if type(hours) is not int or not 1 <= hours <= 720:
            raise ValueError("Workstream every_hours must be between 1 and 720")
        if "every_minutes" in stream:
            minutes = stream["every_minutes"]
            if "every_hours" in stream or type(minutes) is not int or not 1 <= minutes <= 43200:
                raise ValueError("Use workstream every_minutes alone with an integer from 1 to 43200")
        stream["queries"] = public_queries(stream.get("queries", []))
    return configured


@dataclass(frozen=True)
class Goal:
    key: str
    path: Path

    def snapshot(self):
        if self.path.stat().st_size > 65_536:
            raise ValueError("goal.md must be at most 64 KiB")
        raw = self.path.read_text(encoding="utf-8")
        header = {}
        body = raw
        if raw.startswith("---\n"):
            parts = raw.split("\n---\n", 1)
            if len(parts) != 2:
                raise ValueError("Close the YAML front matter with ---")
            try:
                header = yaml.safe_load(parts[0][4:]) or {}
            except yaml.YAMLError as exc:
                raise ValueError("Invalid goal YAML front matter") from exc
            body = parts[1]
        if not isinstance(header, dict):
            raise ValueError("Goal front matter must be a mapping")
        if not re.search(r"^#+\s+Objective\s*$", body, re.M | re.I) or not re.search(
            r"^#+\s+Success criteria\s*$", body, re.M | re.I
        ):
            raise ValueError("goal.md requires Objective and Success criteria headings")
        for section in ("Objective", "Success criteria"):
            content = re.split(r"^#+\s+" + section + r"\s*$", body, flags=re.M | re.I)[1]
            if not re.split(r"^#+\s+", content, maxsplit=1, flags=re.M)[0].strip():
                raise ValueError(f"The {section} section is empty")
        limits = DEFAULT_LIMITS.copy()
        overrides = header.get("limits", {})
        if not isinstance(overrides, dict) or set(overrides) - limits.keys():
            raise ValueError("Unknown goal limit")
        for name, value in overrides.items():
            if type(value) is not int or not 1 <= value <= 10_000:
                raise ValueError(f"Limit {name} must be an integer from 1 to 10,000")
            limits[name] = value
        schedule = header.get("schedule")
        if schedule is not None:
            if not isinstance(schedule, dict):
                raise ValueError("Schedule must be a mapping")
            if "every_minutes" in schedule:
                minutes = schedule["every_minutes"]
                if set(schedule) - {"every_minutes", "wake_on_activity", "continuous"} or type(minutes) is not int or not 1 <= minutes <= 1440:
                    raise ValueError("Use every_minutes with an integer from 1 to 1440")
                if type(schedule.get("wake_on_activity", False)) is not bool:
                    raise ValueError("wake_on_activity must be true or false")
                if type(schedule.get("continuous", False)) is not bool:
                    raise ValueError("continuous must be true or false")
            else:
                if {"wake_on_activity", "continuous"} & schedule.keys():
                    raise ValueError("Use wake_on_activity and continuous with every_minutes")
                try:
                    clock = time.fromisoformat(str(schedule["time"]))
                    ZoneInfo(schedule["timezone"])
                except (KeyError, TypeError, ValueError, ZoneInfoNotFoundError) as exc:
                    raise ValueError("Use an HH:MM time and an IANA timezone") from exc
                days = schedule.get("days", list(DAYS))
                if clock.tzinfo or clock.second or clock.microsecond or not isinstance(days, list) or not days:
                    raise ValueError("Use local HH:MM and a nonempty days list")
                if any(day not in DAYS for day in days):
                    raise ValueError("Schedule days must be mon through sun")
        links = header.get("reel_links", [])
        if not isinstance(links, list) or any(
            not isinstance(link, str) or not link.startswith("https://www.instagram.com/reel/")
            for link in links
        ):
            raise ValueError("reel_links must contain public Instagram Reel URLs")
        reel_interval = header.get("reel_interval_hours")
        if reel_interval is not None and (type(reel_interval) is not int or not 1 <= reel_interval <= 720):
            raise ValueError("reel_interval_hours must be between 1 and 720")
        personalized_email = header.get("personalized_email", False)
        if type(personalized_email) is not bool:
            raise ValueError("personalized_email must be true or false")
        engine = header.get("engine", "friday")
        if engine not in ("friday", "teamx"):
            raise ValueError("Engine must be friday or teamx")
        acquisition = header.get("acquisition")
        if acquisition is not None:
            if engine != "teamx" or not isinstance(acquisition, dict):
                raise ValueError("Acquisition requires Team-X and a mapping")
            if set(acquisition) != {"timezone", "demo_mailbox", "offer", "watch_queries"}:
                raise ValueError("Set acquisition timezone, demo_mailbox, offer and watch_queries")
            try:
                ZoneInfo(acquisition["timezone"])
            except (TypeError, ValueError, ZoneInfoNotFoundError) as exc:
                raise ValueError("Acquisition timezone must be an IANA timezone") from exc
            if not isinstance(acquisition["offer"], str) or not acquisition["offer"].strip():
                raise ValueError("Acquisition offer must be text")
            if not isinstance(acquisition["demo_mailbox"], str) or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", acquisition["demo_mailbox"]):
                raise ValueError("Acquisition demo_mailbox must be an email address")
            if not public_queries(acquisition["watch_queries"]):
                raise ValueError("Acquisition requires public watch queries")
        return {"body": body.strip(), "schedule": schedule, "limits": limits, "personalized_email": personalized_email,
                "engine": engine, "acquisition": acquisition,
                "workstreams": workstreams(header), "reel_interval_hours": reel_interval,
                "reel_links": links, "project_path": str(self.project_path)}

    @property
    def project_path(self):
        return self.path.parent if self.key.endswith("/default") else self.path.parents[2]


def next_due(schedule, after):
    if not schedule:
        return None
    if "every_minutes" in schedule:
        return after + 60 * schedule["every_minutes"]
    zone = ZoneInfo(schedule["timezone"])
    current = datetime.fromtimestamp(after, zone)
    clock = time.fromisoformat(str(schedule["time"]))
    days = schedule.get("days", DAYS)
    for offset in range(8):
        day = current.date() + timedelta(days=offset)
        if DAYS[day.weekday()] not in days:
            continue
        slot = datetime.combine(day, clock, zone).timestamp()
        if slot > after:
            return slot
    raise ValueError("No scheduled day found")


def normalized(name):
    return " ".join(re.sub(r"[-_]+", " ", name.casefold()).split())


def discover(root):
    root = root.resolve()
    goals = {}
    for path in sorted([*root.glob("*/goal.md"), *root.glob("*/goals/*/goal.md")]):
        parts = path.relative_to(root).parts
        if path.resolve() != path or not path.is_file() or not SLUG.fullmatch(parts[0]):
            continue
        name = parts[2] if len(parts) == 4 else "default"
        if not SLUG.fullmatch(name) or (len(parts) == 4 and name.casefold() == "default"):
            continue
        key = f"{parts[0]}/{name}"
        goals[key] = Goal(key, path)
    return goals


def resolve(root, name, project=None):
    choices = discover(root)
    if "/" in name and not project:
        project, name = name.split("/", 1)
    matches = []
    for key, goal in choices.items():
        p, g = key.split("/", 1)
        if project is not None and normalized(p) != normalized(project):
            continue
        aliases = {normalized(g)}
        if g == "default":
            aliases.add(normalized(p))
        if normalized(name) in aliases:
            matches.append(goal)
    if len(matches) == 1:
        return matches[0]
    if matches:
        raise ValueError("Which goal? Choose " + ", ".join(goal.key for goal in matches))
    raise ValueError("Goal not found. Use the goals command to list available goals.")
