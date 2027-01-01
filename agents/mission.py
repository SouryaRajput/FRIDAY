"""Durable conversational goals. Only user turns may grant permissions."""

import datetime
import json
import os
import queue
import re
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from agents import runtime
from Core import workstation
from Core.controls import filtered


def kind(text):
    from agents.shopping import requested

    if requested(text):
        return "shopping"
    category = workstation.category(text)
    if category:
        return category
    command = re.sub(
        r"^(?:(?:hey |okay )?friday[, ]+|please |(?:can|could|would) you )+",
        "",
        text.strip().lower(),
    )
    if re.match(
        r"(?:make|organize|arrange|plan|create|prepare|build|help me plan)\b.*\b(?:trip|itinerary|vacation|holiday|travel)\b",
        command,
    ):
        return "travel"
    if (
        re.match(r"(?:push|deploy|publish|ship)\b", command)
        and re.search(r"\bdeploy\b|\bvercel\b", command)
        and "vercel" in command
    ):
        return "deploy"
    if re.match(
        r"(?:scroll (?:up|down)|(?:type|select|upload|fill) .*(?:tab|field|form|page|browser))\b",
        command,
    ):
        return "general"
    if re.match(
        r"(?:research|compare|investigate|find|open|check|collect|organize|summarize|go to|fill|look up|read)\b.*\b(?:and then|then|and (?:compare|summarize|find|open|check|write|make|create|report|send|fill|tell|sort|save|click))\b",
        command,
    ):
        return "general"


def _user_requested_url(goal, url):
    from urllib.parse import urlsplit

    try:
        target = urlsplit(url)
    except (TypeError, ValueError):
        return False
    if (target.scheme != "https" or not target.hostname or target.netloc != target.hostname
            or target.query or target.fragment):
        return False
    if target.path not in {"", "/"}:
        return bool(re.search(re.escape(url) + r"(?=$|[\s,;!?])", goal, re.IGNORECASE))
    return bool(re.search(
        r"\b(?:go to|open|visit|navigate to|take me to)\s+(?:https://)?"
        + re.escape(target.hostname) + r"(?![\w-]|\.[\w-])", goal, re.IGNORECASE,
    ))


def store(key, value=None, delete=False):
    root = Path(os.getenv("FRIDAY_STATE_DIR", Path.home() / ".local/state/friday"))
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    with sqlite3.connect(root / "goals.sqlite3") as db:
        db.execute("CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, data TEXT)")
        if delete:
            db.execute("DELETE FROM state WHERE key=?", (key,))
        elif value is not None:
            db.execute(
                "INSERT OR REPLACE INTO state VALUES (?,?)", (key, json.dumps(value))
            )
        else:
            row = db.execute("SELECT data FROM state WHERE key=?", (key,)).fetchone()
            return json.loads(row[0]) if row else None


def memory_command(text, context):
    cmd = text.lower().strip(" .!?")
    if cmd == "forget that":
        notes = store("notes") or []
        if not notes:
            return "There are no saved preferences to remove."
        notes.pop()
        store("notes", notes)
        return "I removed the last saved preference."
    if cmd in ("show my preferences", "what have you remembered"):
        return (
            "\n".join(n["text"] for n in store("notes") or [])
            or "No saved preferences."
        )
    if cmd.startswith("remember "):
        fact = text[9:].strip()
        if cmd in ("remember that", "remember this for next time", "remember this"):
            fact = next(
                (
                    m.get("content", "")
                    for m in reversed(context)
                    if isinstance(m, dict)
                    and m.get("role") == "user"
                    and m.get("content") != text
                ),
                "",
            )
        if not fact or filtered(fact) != fact:
            return "Tell me a non-sensitive preference to remember."
        notes = store("notes") or []
        store("notes", (notes + [dict(text=fact[:500], source="confirmed")])[-80:])
        return "I'll remember that."


def decide(prompt, data):
    from agents.decisions import plan

    return plan(prompt, data)


class Blocked(Exception):
    pass


class Mission:
    def __init__(
        self,
        goal,
        ask,
        notify=None,
        task_id="manual",
        resume=None,
        *,
        profile=None,
        workspace=None,
        allowed_tools=None,
        chat_context=None,
    ):
        self.goal, self.ask_fn, self.notify, self.id = goal, ask, notify, task_id
        self.chat_context = chat_context or {}
        self.visual_cards = []
        self.workspace = Path(workspace).resolve() if workspace else None
        self.allowed_tools = (
            frozenset(allowed_tools) if allowed_tools is not None else None
        )
        self.guard = None
        self.cancelled = self.paused = False
        self.updates = queue.SimpleQueue()
        self.state = resume or dict(
            kind=profile or kind(goal) or "general",
            turns=[filtered(goal)],
            evidence=[],
            step="Starting",
        )
        self.state["id"] = self.id
        self.memory = runtime.RunMemory(self.state)
        if resume:
            self.state["consecutive_failures"] = 0
            self.state.pop("failed_calls", None)
            self.memory.log("resumed", step=self.state.get("step", ""))

    @property
    def cancelled(self):
        return self._cancelled

    @cancelled.setter
    def cancelled(self, value):
        self._cancelled = value
        if self.guard:
            self.guard.cancelled = value

    def checkpoint(self, step):
        while self.paused and not self.cancelled:
            time.sleep(0.1)
        if self.cancelled:
            raise Blocked("Stopped.")
        self.state["step"] = filtered(step)
        store("job:" + self.id, self.state)
        store("latest", self.id)
        if self.state["kind"] == "screen_repair":
            store("latest_repair", self.id)

    def add_user_update(self, text):
        self.updates.put(filtered(text))

    def collect(self):
        while self.paused and not self.cancelled:
            time.sleep(0.1)
        if self.cancelled:
            raise Blocked("Stopped.")
        changed = False
        while not self.updates.empty():
            correction = self.updates.get()
            self.state["turns"].append(correction)
            self.memory.log("correction", text=correction)
            self.state.pop("plan", None)
            self.state.pop("failed_calls", None)
            self.state.pop("consecutive_failures", None)
            changed = True
        return changed

    def ask(self, question):
        self.checkpoint(filtered(question))
        answer = self.ask_fn(question)
        if not answer or self.cancelled:
            raise Blocked("Paused. " + question)
        return answer.strip()

    def approve(self, question):
        if not re.fullmatch(
            r"(?:yes(?: please)?|confirm|go ahead|do it)[.! ]*",
            self.ask(question),
            re.IGNORECASE,
        ):
            raise Blocked("I stopped before that action.")

    def run(self):
        try:
            self.checkpoint("Reviewing your request")
            local = (
                workstation.direct(self.goal)
                if self.state["kind"] in {"download", "install", "terminal"}
                else None
            )
            from Core.packages import followup_request, handle, handle_publisher_file, package_request, publisher_request

            package = (
                (followup_request(self.goal, self.chat_context) or package_request(self.goal))
                if self.state["kind"] in {"download", "install", "lookup"}
                else None
            )
            publication = publisher_request(self.goal) if self.state["kind"] == "download" else None
            if self.state["kind"] == "screen_repair":
                result = self.general()
            elif publication:
                result = handle_publisher_file(self, *publication)
            elif package:
                if self.state.get("inflight"):
                    raise Blocked(
                        "A previous install may have run. Check it before trying again."
                    )
                result = handle(self, *package)
                if result is None:
                    self.state["turns"].append(
                        "No exact package found. Find the official publisher or ask for a direct HTTPS link."
                    )
                    result = self.general()
            elif workstation.ram_question(self.goal):
                result = workstation.ram_report()
            elif local:
                if self.state.get("inflight"):
                    raise Blocked(
                        "An earlier action may have already run. Check its result before starting again."
                    )
                result = workstation.execute(self, *local)
                self.state["evidence"].append(
                    {"action": local[0], "result": filtered(result)[:3000]}
                )
            elif self.state["kind"] == "shopping":
                from agents.shopping import prepare_cart

                result = prepare_cart(self)
            elif self.state["kind"] == "travel":
                result = self.travel()
            elif self.state["kind"] == "deploy":
                from agents.release import deploy

                result = deploy(self)
            else:
                result = self.general()
            if self.collect():
                raise Blocked(
                    "Your goal changed during verification. Resume to check the updated request."
                )
            if not self.visual_cards:
                from desktop.visuals import plan_cards

                self.visual_cards = plan_cards(self.goal, result)
            self.memory.log("verified", result=result)
            self.state["result"] = filtered(result)
            self.checkpoint("Verified")
            store(
                "workflow:" + self.state["kind"],
                dict(source="inferred", plan=self.state.get("plan", [])),
            )
            return result
        except Blocked as exc:
            if not self.cancelled:
                self.memory.log("blocked", reason=str(exc))
                self.checkpoint("Paused: " + str(exc))
            return self.partial_result(str(exc))
        except Exception as exc:  # noqa: BLE001 - provider failures must not publish a success
            reason = (
                "I couldn't verify completion at "
                + self.state["step"]
                + " ("
                + type(exc).__name__
                + ")."
            )
            if not self.cancelled:
                self.checkpoint("Paused: " + reason)
            return self.partial_result(reason)

    def partial_result(self, reason):
        if items := self.state.get("cart_verified"):
            names = "\n".join("- " + label for label in items.values())
            return "I verified these cart items before the task stopped. " + reason + "\n" + names
        saved = self.state.get("created_files", [])
        if not saved:
            return reason
        names = ", ".join(filtered(Path(name).name) for name in saved[-5:])
        return f"I saved {names}, but couldn't verify the whole task. {reason}"

    def context(self):
        topics = set(re.findall(r"\w{4,}", self.goal.lower()))
        if self.state["kind"] == "travel":
            topics.update(
                (
                    "travel",
                    "departure",
                    "depart",
                    "from",
                    "live",
                    "budget",
                    "hotel",
                    "vegetarian",
                    "flight",
                )
            )
        notes = [
            n
            for n in store("notes") or []
            if topics.intersection(re.findall(r"\w{4,}", n["text"].lower()))
        ]
        return dict(
            today=str(datetime.date.today()),
            turns=self.state["turns"][:1] + self.state["turns"][1:][-10:],
            preferences=notes[-8:],
            prior=store("workflow:" + self.state["kind"]),
        )

    def travel(self):
        from agents.tool_registry import ToolRegistry

        self.state["plan"] = [
            "constraints",
            "compare routes and lodging",
            "check safety and permits",
            "validate costs",
        ]
        for _ in range(7):
            self.collect()
            info = decide(
                "Extract from user turns and confirmed preferences. Return destination, origin, dates, people, budget (positive total integer INR), duration (integer days). Null for unknowns. Apply corrections, never invent. Resolve relative dates.",
                self.context(),
            )
            missing = [
                key
                for key in (
                    "destination",
                    "budget",
                    "dates",
                    "people",
                    "origin",
                    "duration",
                )
                if not info.get(key)
            ]
            if missing:
                labels = dict(
                    origin="departure city",
                    people="number of travellers",
                    duration="trip length",
                )
                answer = self.ask(
                    "What's your "
                    + ", ".join(labels.get(k, k) for k in missing[:3])
                    + "?"
                )
                self.state["turns"].append(filtered(answer))
                continue
            budget = int(info["budget"])
            if budget <= 0:
                raise Blocked("I need a positive budget.")
            self.checkpoint("Comparing transport, stays and local guidance")
            if self.notify:
                self.notify("I'm comparing routes and places to stay.")
            base = filtered(f"{info['destination']} {info['dates']}")[:120]
            queries = [
                base
                + " from "
                + filtered(info["origin"])[:70]
                + " transport fare options",
                base + " accommodation rates booking",
                base + " official tourism permits acclimatization road conditions",
            ]
            with ThreadPoolExecutor(max_workers=2) as pool:
                research = list(
                    pool.map(
                        lambda q: filtered(ToolRegistry.execute("web_search", query=q))[
                            :5000
                        ],
                        queries,
                    )
                )
            if self.collect():
                continue
            links = [re.findall(r"(?m)^URL: (https?://\S+)", r) for r in research]
            if not all(links):
                raise Blocked(
                    "I couldn't verify sources for transport, accommodation and local conditions. No bookings made."
                )
            self.checkpoint("Checking the itinerary and cost breakdown")
            draft = decide(
                "Produce a realistic itinerary. Return days (array of daily descriptions), costs (object of positive integer INR totals for transport, lodging, food, local, contingency and any extras), advice (compare routes, dates, permits, acclimatization, seasonal risks and lower-cost alternatives). Label estimates. No URLs or claims of bookings.",
                dict(info=info, research=research, context=self.context()),
            )
            if self.collect():
                continue
            costs = draft["costs"]
            if (
                isinstance(info["duration"], int)
                and len(draft["days"]) != info["duration"]
            ):
                raise Blocked(
                    "The proposed itinerary does not match your requested trip length."
                )
            if (
                not {"transport", "lodging", "food", "local", "contingency"}
                <= costs.keys()
                or not all(type(v) is int and v > 0 for v in costs.values())
                or not draft["days"]
                or not isinstance(draft["days"], list)
            ):
                raise Blocked("The itinerary or cost breakdown is incomplete.")
            total = sum(costs.values())
            self.state["evidence"] = links
            status = (
                f"₹{budget - total:,} left"
                if total <= budget
                else f"₹{total - budget:,} over budget"
            )
            from desktop.visuals import Card

            self.visual_cards = [
                Card(
                    f"Trip to {info['destination']}", "Keep the itinerary and its estimated costs handy",
                    "\n".join([f"Estimated ₹{total:,} · {status}",
                               ", ".join(f"{key.title()} ₹{value:,}" for key, value in costs.items()),
                               *(f"Day {i}: {day}" for i, day in enumerate(draft["days"], 1))]),
                ),
                Card("Travel notes", "Review practical constraints before making bookings", draft["advice"]),
                *(Card(f"Research source {index}", "Review the evidence used for the travel plan",
                       url=group[0], source="Travel research")
                  for index, group in enumerate(links, 1)),
            ]
            return "\n".join(
                [
                    f"Estimated ₹{total:,} for {info['destination']}, {status}. Nothing booked.",
                    *(f"Day {i}: {day}" for i, day in enumerate(draft["days"], 1)),
                    ", ".join(f"{k} ₹{v:,}" for k, v in costs.items()),
                    draft["advice"],
                    *(group[0] for group in links),
                ]
            )
        raise Blocked("I still need clearer travel details.")

    def general(self):
        from contextlib import ExitStack

        with ExitStack() as stack:
            return self._plan(stack)

    def _plan(self, stack):
        from Core.desktop_turn import BUSY, desktop_turn

        owns_desktop = False
        desktop_allowed = False
        from agents.autonomous import AgentLoop
        from agents.tool_registry import ToolRegistry

        repair = self.state["kind"] == "screen_repair"
        allowed = runtime.SCREEN if repair else runtime.GENERAL
        if self.state["kind"] in {"download", "install", "lookup"}:
            allowed = {"web_search", "web_scrape"}
        tools = ToolRegistry.get_tools_for_goal(self.goal)
        catalog = {
            t.name: [t.parameters, t.outcome, t.permission, t.verification]
            for t in tools
            if t.name in allowed
            or (
                not repair and t.category == "skill" and t.name not in workstation.TOOLS
            )
        }
        from agents import project_edit, tables

        if not repair:
            catalog["table_query"] = tables.SPEC

        if not repair and re.search(
            r"\b(code|project|repo|repository|source|bug|function|refactor|script|implementation|module|class|test|tests)\b|\.(py|ts|js)\b",
            self.goal,
            re.I,
        ):
            catalog["project_edit"] = project_edit.SPEC
        # These capabilities are scoped to the user request. Page content cannot grant them.
        for name, parameters in ({} if repair else workstation.TOOLS).items():
            if (
                (
                    name == "shell_execute"
                    and re.search(
                        r"\b(terminal|command|shell|run|execute|system|disk|cpu|memory|ram|files?|folders?|directory|processes|computer|laptop|storage|linux|git|list|create|move|copy|rename)\b",
                        self.goal,
                        re.I,
                    )
                )
                or (
                    name == "download_file"
                    and re.search(r"\bdownload\b", self.goal, re.I)
                )
                or (
                    name == "install_app" and re.search(r"\binstall\b", self.goal, re.I)
                )
            ):
                catalog[name] = [
                    parameters,
                    "Local Linux workstation operation",
                    "approval except diagnostics",
                    "exit status and verified result",
                ]
        if self.state["kind"] == "evaluation":
            catalog = {name: catalog[name] for name in ("file_search", "file_read")}
        if self.allowed_tools is not None:
            catalog = {k: v for k, v in catalog.items() if k in self.allowed_tools}
        evidence = self.state["evidence"]
        guard = AgentLoop(self.goal, screen_only=True, ask_fn=self.ask)
        self.guard = guard
        if self.state.get("inflight"):
            self.approve(
                "The previous "
                + self.state["inflight"]
                + " may have run. Have you checked its result and want me to continue?"
            )
            self.state.pop("inflight")
        if repair:
            owns_desktop = stack.enter_context(desktop_turn())
            if not owns_desktop:
                raise Blocked(BUSY)
            initial = ToolRegistry.execute("screen_read")
            if runtime.failed(initial):
                raise Blocked(
                    "I couldn't read the active screen. " + filtered(initial)[:200]
                )
            self.state.setdefault("original_screen", filtered(initial)[:3000])
            self.memory.observe("screen_read", {}, initial)
            self.checkpoint("Inspected the visible error")
        searched = {e.get("query") for e in evidence if e.get("query")}
        for i in range(16):
            self.collect()
            self.checkpoint("Planning step " + str(i + 1))
            if self.state.get("consecutive_failures", 0) >= 4:
                raise Blocked(
                    "I stopped after four unsuccessful attempts. "
                    + self.state["recovery"]["reason"]
                )
            data = dict(self.context(), tools=catalog, chat_context=self.chat_context, **self.memory.context())
            d = decide(
                runtime.INSTRUCTIONS + (" " + runtime.REPAIR if repair else ""), data
            )
            if self.collect():
                continue
            if not isinstance(d, dict):
                raise Blocked("The planner did not return a usable decision.")
            if d.get("blocker"):
                raise Blocked(str(d["blocker"]))
            if d.get("question"):
                answer = filtered(self.ask(d["question"]))
                self.memory.log("clarification", question=d["question"], answer=answer)
                self.state["turns"].append(answer)
                self.state.pop("failed_calls", None)
                if repair:
                    self.memory.observe(
                        "screen_read", {}, ToolRegistry.execute("screen_read")
                    )
                continue
            from Core.desktop_turn import normalize_answer

            d = normalize_answer(d)
            if d.get("action") == "final_answer":
                raise Blocked("I couldn't verify an answer from the available results.")
            if d.get("final_answer"):
                if (
                    not evidence
                    and not self.state.get("retried_empty")
                    and runtime.tier_for(data) == "fast"
                ):
                    self.state["retried_empty"] = True
                    self.memory.recover(
                        "verification",
                        "Missing tool evidence. Inspect the requested target first.",
                    )
                    continue
                required = {"download": "download_file", "install": "install_app"}.get(
                    self.state["kind"]
                )
                if required and not any(
                    e["action"] == required and not e["result"].startswith("Error")
                    for e in evidence
                ):
                    if required == "download_file":
                        link = self.ask(
                            "I haven't downloaded a file yet. What direct HTTPS link should I use?"
                        )
                        result = workstation.execute(self, required, {"url": link})
                        evidence.append({"action": required, "result": result})
                        return result
                    raise Blocked(
                        "I couldn't verify an installation. Please specify the exact app ID."
                    )
                if repair:
                    fresh = ToolRegistry.execute("screen_read")
                    if (
                        runtime.failed(fresh)
                        or filtered(fresh)[:3000] == self.state["original_screen"]
                    ):
                        raise Blocked(
                            "I couldn't verify recovery on the original screen."
                        )
                    self.memory.observe("screen_read", {}, fresh)
                    data.update(
                        self.memory.context(),
                        original_screen=self.state["original_screen"],
                        current_screen=filtered(fresh)[:3000],
                    )
                check = (
                    decide(
                        "Verify that evidence proves the requested outcome, including any changes. Return verified boolean and reason. An attempted action is insufficient. For a missing observation suggest next_check (string)."
                        + (
                            " The current screen must explicitly prove recovery of the original symptom. Navigation or a different screen alone is insufficient."
                            if repair
                            else ""
                        ),
                        dict(data, tools=None, answer=d["final_answer"]),
                    )
                    if evidence
                    else {}
                )
                if self.collect():
                    continue
                if (
                    check.get("verified") is True
                    and evidence
                    and not runtime.failed(evidence[-1]["result"])
                    and not self.state.get("recovery")
                ):
                    return d["final_answer"]
                if (
                    check.get("next_check")
                    and self.state.get("verification_retries", 0) < 2
                ):
                    self.state["verification_retries"] = (
                        self.state.get("verification_retries", 0) + 1
                    )
                    self.memory.recover(
                        "verification",
                        str(check.get("reason", "Missing evidence"))
                        + " Suggested check: "
                        + str(check["next_check"]),
                    )
                    continue
                raise Blocked(
                    "I couldn't verify the result. "
                    + str(check.get("reason", "No supporting evidence."))
                )
            action, args = d.get("action"), d.get("action_input", {})
            if (
                action not in catalog
                or not isinstance(args, dict)
                or not set(args) <= set(catalog[action][0])
            ):
                raise Blocked(
                    "I need a reviewed capability for this step: " + str(action)
                )
            signature = runtime.fingerprint(action, args)
            if signature in self.state.get("failed_calls", []):
                self.memory.recover(
                    action,
                    "This exact request already failed. Select a different tool or arguments.",
                )
                continue
            if d.get("expect") and isinstance(d["expect"], str):
                self.state["step_goal"] = filtered(d["expect"])[:240]
            if d.get("plan") and isinstance(d["plan"], list):
                self.state["plan"] = [filtered(step)[:200] for step in d["plan"][:12]]
            self.memory.log(
                "decision",
                action=action,
                expected=d.get("expect") or "",
                target=next(
                    (
                        args[k]
                        for k in ("target", "path", "query", "pattern", "op")
                        if k in args
                    ),
                    "",
                ),
            )
            self.checkpoint("Using " + action)
            if action == "web_search":
                query = " ".join(str(args.get("query", "")).casefold().split())
                package_search = self.state["kind"] in {"download", "install"}
                if query in searched and not package_search:
                    self.memory.recover(
                        action,
                        "Use the results already collected, or search for a different missing detail.",
                    )
                    continue
                if package_search and (query in searched or len(searched) >= 2):
                    if self.state["kind"] == "download":
                        link = self.ask(
                            "I couldn't confirm an official package. What direct link should I use?"
                        )
                        result = workstation.execute(
                            self, "download_file", {"url": link}
                        )
                        evidence.append({"action": "download_file", "result": result})
                        return result
                    raise Blocked("I couldn't confirm the package. Tell me its publisher or package ID.")
                searched.add(query)
            if action == "table_query":
                import csv

                for key in ("path", "output"):
                    if key in args:
                        target = Path(args[key]).expanduser().resolve()
                        if (
                            self.workspace and not target.is_relative_to(self.workspace)
                        ) or any(p.startswith(".") for p in target.parts):
                            raise Blocked("Choose a visible file inside the workspace.")
                        args[key] = str(target)
                if args.get("output") in self.state.get("created_files", []):
                    self.memory.recover(
                        action,
                        "That output was already saved. Verify it without repeating the write.",
                    )
                    continue
                details = json.dumps(args)
                if len(details) > 900 or filtered(details) != details:
                    raise Blocked("Choose a shorter non-sensitive table request.")
                self.approve("Allow table_query with " + details + "?")
                if self.collect():
                    continue

                def review_table(preview):
                    check = decide(
                        "Review only this single output file before saving it. Other deliverables are handled in separate steps. Verify true if this query produces ONE requested file correctly even if the overall task is incomplete. Reject a missing or incorrect filter for its requested subset. Check grouping, aggregation, filename and units. Return verified boolean and brief reason.",
                        dict(turns=self.state["turns"], query=args, answer=preview),
                    )
                    if check.get("verified") is not True:
                        return str(
                            check.get("reason") or "Revise your aggregation parameters."
                        )

                try:
                    result = tables.query(
                        **args,
                        review=review_table,
                        stopped=lambda: self.cancelled or not self.updates.empty(),
                    )
                except (ValueError, OSError, csv.Error) as exc:
                    result = "Error: " + str(exc)
                self.memory.observe(action, args, result, d.get("expect"))
                if not runtime.failed(result) and args.get("output"):
                    self.state.setdefault("created_files", []).append(args["output"])
                self.checkpoint("Checked table result")
                continue
            if action == "project_edit":
                if signature in self.state.get("dispatched", []):
                    raise Blocked(
                        "I already attempted this edit. Check the file before repeating it."
                    )
                result = project_edit.apply(self, **args)
                self.memory.observe(action, args, result, d.get("expect"))
                self.checkpoint("Checked project edit")
                continue
            if action in workstation.TOOLS:
                try:
                    result = workstation.execute(self, action, args)
                except Blocked as exc:
                    # Only a failed read-only diagnostic can be retried automatically.
                    if (
                        action != "shell_execute"
                        or args.get("command") not in workstation.AUTO
                        or self.state.get("inflight")
                        or not isinstance(exc.__cause__, (OSError, ValueError))
                    ):
                        raise
                    result = "Error: " + str(exc)
                self.memory.observe(action, args, result, d.get("expect"))
                self.checkpoint("Observed " + action)
                continue
            if action in {"file_read", "file_write", "file_search"}:
                path = (
                    Path(args.get("path", args.get("directory", ".")))
                    .expanduser()
                    .resolve()
                )
                if self.workspace and not path.is_relative_to(self.workspace):
                    raise Blocked("That path is outside the selected workspace.")
                if (
                    any(p.startswith(".") for p in path.parts)
                    or path.suffix in {".key", ".pem", ".db"}
                    or path.name in {"credentials.json", "id_rsa"}
                ):
                    raise Blocked(
                        "I won't access credential files or private settings."
                    )
                if (
                    action == "file_write"
                    and path.suffix.lower() == ".csv"
                    and "table_query" in catalog
                    and any(
                        e.get("action") == "file_read"
                        and e.get("path", "").lower().endswith(".csv")
                        and "[preview truncated" in e.get("result", "")
                        for e in evidence
                    )
                ):
                    self.memory.recover(
                        action,
                        "The source was truncated. Use table_query on the full CSV or ask for a supported transformation.",
                    )
                    continue
                if action == "file_write" and str(path) in self.state.get(
                    "created_files", []
                ):
                    self.memory.recover(
                        action,
                        "This document was already saved. Read it to verify. Do not write it again.",
                    )
                    continue
                if action == "file_write" and (
                    path.exists()
                    or path.suffix.lower() not in {".txt", ".md", ".csv", ".json"}
                ):
                    self.memory.recover(
                        action,
                        "Cannot overwrite files or create scripts. Use a reviewed capability such as table_query with filter_column and filter_value to process a subset, or report the blocker.",
                    )
                    continue
            if repair and action == "tab_action" and args.get("op") != "scroll":
                self.memory.recover(action, "Screen repair can scroll and use observed controls. This browser operation is unavailable in repair mode.")
                continue
            if action == "tab_action" and args.get("op") not in {
                "scroll",
                "type",
                "select",
                "upload",
                "navigate",
            }:
                raise Blocked("Unsupported browser action.")
            desktop_action = action in runtime.DESKTOP
            if desktop_action and not owns_desktop:
                owns_desktop = stack.enter_context(desktop_turn())
                if not owns_desktop:
                    raise Blocked(BUSY)
            requested_url = (
                action == "open_url" and not repair
                and _user_requested_url(self.goal, args.get("url", ""))
            )
            if (
                desktop_action
                and not repair
                and not desktop_allowed
                and not requested_url
                and not re.search(
                    r"\b(screen|tab|page|browser|website|dashboard|open|click|visit|navigate|scroll|form|upload|type|select|window|app|desktop|display)\b",
                    self.goal,
                    re.IGNORECASE,
                )
            ):
                self.approve("May I use the active browser or desktop for this task?")
                desktop_allowed = True
            if action in {"click_target", "tab_action"}:
                from Core.desktop_turn import current_view

                if current_view.get().source in {"", "unavailable"}:
                    # Observe before any approval, including a first-step action.
                    snapshot = ToolRegistry.execute("screen_read")
                    if str(snapshot).startswith("Error:"):
                        raise Blocked(str(snapshot))
                    self.memory.observe("screen_read", {}, snapshot)
                    self.checkpoint("Checked the current target")
                    continue
            if action in {"click_target", "tab_action"}:
                view = current_view.get()
                ref = args.get("target")
                if ref and ref in view.controls:
                    signature = runtime.fingerprint(
                        action, {**args, "target": view.controls[ref], "page": view.page}
                    )
            reversible_scroll = action == "tab_action" and args.get("op") == "scroll"
            changing = action not in runtime.READ and not reversible_scroll
            if changing and signature in self.state.get("dispatched", []):
                self.memory.recover(action, "A prior step already dispatched this action. Verify its result or choose a different operation.")
                continue
            if action not in guard._SCREEN_TOOLS:
                if action not in {"system_info", "ram_report"}:
                    details = dict(args)
                    if action == "tab_action" and args.get("target") in current_view.get().controls:
                        details["label"] = current_view.get().controls[args["target"]]
                    if action == "tab_action":
                        prompt = f"May I change {filtered(str(details.get('label') or details.get('target') or 'this browser field'))[:150]}?"
                    elif action == "file_write":
                        prompt = f"May I create {Path(details.get('path', 'the requested file')).name}?"
                    else:
                        prompt = f"May I proceed with this {action.replace('_', ' ')} step?"
                    if self.notify:
                        from voice.terminal_ui import terminal_ui

                        terminal_ui.print_transcript("Action under review: " + filtered(json.dumps(details))[:500])
                    self.approve(prompt)
                if self.collect():
                    continue
            if changing:
                self.state["inflight"] = action
                self.state.setdefault("dispatched", []).append(signature)
                self.checkpoint("Preparing " + action)
            if requested_url:
                result = ToolRegistry.execute("open_url", allow_unsafe=True, url=args["url"])
            elif action in guard._SCREEN_TOOLS:
                result = guard._screen_action(action, args, d.get("expect"))
            else:
                if action == "file_read":
                    before = (
                        project_edit.snapshot(path)
                        if "project_edit" in catalog
                        else None
                    )
                if action == "file_write":
                    if Path(args["path"]).expanduser().resolve() != path:
                        raise Blocked("The intended destination changed during review.")
                    result = ToolRegistry.execute(
                        action,
                        allow_unsafe=True,
                        path=str(path),
                        content=args["content"],
                        exclusive=True,
                    )
                else:
                    result = ToolRegistry.execute(action, allow_unsafe=True, **args)
                if (
                    action == "file_read"
                    and not runtime.failed(result)
                    and before
                    and before == project_edit.snapshot(path)
                ):
                    self.state.setdefault("inspected", {})[str(path)] = before
            if desktop_action and str(result).startswith("Error:") and re.search(
                r"manual control|grant or resume|grant access|active target changed|tab or origin changed",
                str(result), re.I,
            ):
                self.state.pop("inflight", None)
                raise Blocked(str(result).removeprefix("Error: "))
            if str(result).startswith("Error:") and "approv" in str(result):
                self.state.pop("inflight", None)
                raise Blocked(str(result))
            if action in {"click_target", "open_url", "tab_action", "open_app"}:
                outcome = str(result)
                if not runtime.failed(result):
                    fresh = str(ToolRegistry.execute("screen_read"))
                    if runtime.failed(fresh):
                        self.memory.observe(action, args, outcome, d.get("expect"))
                        self.state.pop("inflight", None)
                        self.checkpoint("Action dispatched, follow-up unavailable")
                        raise Blocked("I dispatched the action but couldn't read the result. " + filtered(fresh)[:220])
                    result = outcome + "\n" + fresh[:2850]
                elif re.search(r"page changed|control changed|read the current|control obscured", outcome, re.I):
                    # The bridge rejected the action before dispatch. A new observation is needed.
                    if signature in self.state.get("dispatched", []):
                        self.state["dispatched"].remove(signature)
                    snapshot = ToolRegistry.execute("screen_read")
                    self.memory.observe("screen_read", {}, snapshot)
                    self.memory.recover(action, outcome)
                    self.state.pop("inflight", None)
                    self.checkpoint("Rechecked the changed screen")
                    continue
            if action == "file_write" and runtime.failed(result):
                raise Blocked(
                    "I could not safely create the new document. "
                    + filtered(result)[:200]
                )
            if action == "file_write" and not runtime.failed(result):
                if not path.is_file() or path.read_bytes() != args["content"].encode():
                    raise Blocked(
                        "The saved file does not match the requested content."
                    )
                self.state.setdefault("created_files", []).append(str(path))
                result = (
                    "Verified file contents at "
                    + str(path)
                    + "\n"
                    + args["content"][:2400]
                )
            self.state.pop("inflight", None)
            self.memory.observe(action, args, result, d.get("expect"))
            if len(evidence) >= 3 and evidence[-3] == evidence[-2] == evidence[-1]:
                raise Blocked(
                    "I stopped because three attempts returned the same result."
                )
            self.checkpoint("Observed " + action)
        raise Blocked("I reached the step limit without a verified result.")


def control(text, manager):
    cmd = text.strip().lower().rstrip(".?!")
    correction = re.match(
        r"(?:actually[, ]+.*|(?:correction|change of plan)[,: ]+.+|(?:change|make|update) (?:the |my )?(?:budget|dates|trip|duration)\b)",
        cmd,
    )
    resume = cmd in (
        "continue from where you left off",
        "resume my task",
        "continue my task",
    )
    status = cmd in (
        "what are you doing right now",
        "what are you doing",
        "do that in the background",
    )
    if not (correction or resume or status):
        return
    with manager._lock:
        active = [
            t
            for t in manager._tasks.values()
            if t.status in ("pending", "running", "waiting_approval", "paused")
        ]
    if status:
        return (
            "; ".join(
                t.name + " — " + getattr(t._agent, "state", {}).get("step", t.status)
                for t in active
            )
            or "No active tasks."
        )
    if active:
        if len(active) == 1 and isinstance(active[0]._agent, Mission):
            t = active[0]
            if correction:
                if t.status == "waiting_approval":
                    manager.provide_input(text, t.id)
                else:
                    t._agent.add_user_update(text)
                return "Updating that."
            return "I'm still working on it."
        return
    last = store("latest")
    job = store("job:" + last) if last else None
    if not job or (
        correction
        and (
            job["kind"] != "travel"
            or not re.search(r"budget|dates|trip|duration|₹|rupees", cmd)
        )
    ):
        return "There is no saved task to resume." if resume else None
    if job["kind"] == "screen_repair" and job["step"] != "Verified":
        manager.submit(
            name="screen repair",
            goal=job["turns"][0],
            execution_mode="screen_repair",
            resume_state=job,
        )
        return "Checking that."
    if job["step"] == "Verified" and not correction:
        return "That task already finished. " + job.get("result", "")[:200]
    if correction:
        job["turns"].append(filtered(text))
        job.pop("result", None)
    manager.submit(
        name=job["kind"],
        goal=job["turns"][0],
        execution_mode="mission",
        resume_state=job,
    )
    return "On it."
