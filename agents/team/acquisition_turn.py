"""Execute the bounded acquisition tool associated with a native Team-X ticket."""

import re
from urllib.parse import quote, urlsplit

import requests

from .workflow import web_search


class PublicSearchUnavailable(RuntimeError):
    """The configured public search returned no usable coverage."""


def _recheck_listing(account):
    for url in dict.fromkeys(re.findall(r"https://[^\s<>]+", account["evidence"])):
        parsed = urlsplit(url)
        if parsed.hostname not in {"www.propertyfinder.ae", "www.bayut.com", "dubailand.gov.ae"}:
            continue
        if parsed.username or parsed.password or parsed.port not in (None, 443):
            continue
        try:
            with requests.get(url, timeout=5, stream=True, allow_redirects=False) as response:
                if response.status_code != 200 or "text/html" not in response.headers.get("Content-Type", ""):
                    continue
                page = response.raw.read(524_288, decode_content=True).decode(errors="replace").casefold()
        except (requests.RequestException, OSError):
            continue
        name = " ".join(account["name"].casefold().split()[:2])
        if name in page:
            return {"url": url, "detail": "The previously saved public listing or directory page still mentions "
                    f"{account['name']}. The page does not establish buying intent or an introduction."}
    return None


def _cta(config, work):
    tag = f"HOMIQ demo ACQ-{work['id']}"
    subject = quote(tag)
    body = quote("I'd like a HOMIQ walkthrough and agree to receive email about my demo request.")
    return f"mailto:{config['demo_mailbox']}?subject={subject}&body={body}"


def _source_results(context, search):
    work, account = context["work"], context["account"]
    if work["kind"] == "watch":
        queries = context["config"]["watch_queries"]
    else:
        queries = [f'"{account["name"]}" Dubai residential leasing Property Finder'[:180]]
    sources = []
    successful_queries = 0
    for query in queries:
        try:
            results = search(query)
        except Exception:
            continue
        successful_queries += 1
        scope = query.split()[0].removeprefix("site:").casefold() if query.startswith("site:") else ""
        for result in (results or [])[:4]:
            url = str(result.get("url") or "")
            detail = " — ".join(str(result.get(field) or "") for field in ("title", "excerpt")).strip(" —")
            parsed = urlsplit(url)
            if detail and parsed.scheme == "https" and parsed.hostname:
                if scope and not (parsed.hostname == scope.split("/")[0] or parsed.hostname == "www." + scope.split("/")[0]):
                    continue
                if account and account["name"].casefold() not in detail.casefold():
                    short_name = " ".join(account["name"].casefold().split()[:2])
                    if short_name not in detail.casefold():
                        continue
                sources.append({"url": url, "detail": detail[:900]})
    if not sources and account and (listing := _recheck_listing(account)):
        return {"sources": [listing], "summary": "Rechecked the original public account evidence."}
    if not successful_queries:
        raise PublicSearchUnavailable("Public search could not complete any configured queries")
    return {"sources": sources, "summary": f"Checked {successful_queries} public searches. "
            "Saved source excerpts for review. Treat reported pain as a discovery hypothesis."}


def _reel(context):
    mailbox = context["config"]["demo_mailbox"]
    tag = f"HOMIQ demo ACQ-{context['work']['id']}"
    return {"type": "reel", "hook": "A rental lead arrives during a viewing",
            "caption": f"Dubai leasing teams, who owns the next WhatsApp reply while your agent is doing a viewing? "
                       f"See a HOMIQ walkthrough using demo data. Email {mailbox} with subject {tag} to request yours. "
                       "Ask us to email you about the demo.",
            "cta": _cta(context["config"], context["work"]),
            "scenes": [
                {"layout": "chat", "headline": "A renter messages during a viewing",
                 "items": ["Is this apartment still available?", "The listing agent is at a viewing"],
                 "narration": "A rental enquiry lands while the listing agent is showing another flat."},
                {"layout": "inbox", "headline": "Collect the details in WhatsApp",
                 "items": ["Budget", "Move-in date", "Preferred viewing time"],
                 "narration": "HOMIQ asks for the renter’s budget, move-in date, and preferred viewing time."},
                {"layout": "listing", "headline": "Find a matching listing",
                 "items": ["Demo listing", "One bedroom", "Dubai Marina"],
                 "narration": "The renter can see a matching listing from the brokerage catalogue."},
                {"layout": "handoff", "headline": "Hand the request to the leasing team",
                 "items": ["Renter requirements", "Viewing request", "Shared team inbox"],
                 "narration": "The team receives the viewing request and the details needed for a human follow-up."},
                {"layout": "cta", "headline": "See the leasing workflow",
                 "items": [mailbox, tag],
                 "narration": "If you manage a leasing team, ask us for a fifteen minute walkthrough."},
            ]}


def execute_acquisition(context, request, send, *, draft_email, search=web_search):
    work, account, config = context["work"], context["account"], context["config"]
    kind = work["kind"]
    if work["state"] in ("done", "blocked", "rendering"):
        return {"text": f"FRIDAY acquisition work {work['id']} is {work['state']}."}
    if kind in ("watch", "research"):
        result = _source_results(context, search)
    elif kind == "growth":
        cta = _cta(config, work)
        source = next((item["reference"].split(":", 1)[1] for item in context["sources"]
                       if item["kind"] == "research"), None)
        evidence = f" This is the public listing context I’m starting from: {source}" if source else ""
        result = {"destination": "A founder-confirmed contact who can introduce the " + account["name"] + " leasing manager",
                  "cta": cta,
                  "body": f"Hi [name], do you know someone on the leasing team at {account['name']}? "
                          "I’m exploring how Dubai brokerages handle WhatsApp enquiries while agents are doing viewings. "
                          "Would you ask if their leasing manager would be open to a short conversation? "
                          f"If they want to see the workflow first, I can share this demo request link: {cta}.{evidence}",
                  "summary": f"Prepared a conditional, account-specific introduction request for {account['name']}."}
    elif kind == "community":
        result = {"destination": work["instruction"], "cta": "Ask how the team assigns the next reply",
                  "body": "One workflow worth testing is to capture the listing, budget, move-in date and preferred viewing "
                          "time in the chat, then explicitly assign who owns the next reply. What does your team do when "
                          "the listing agent is already at another viewing?",
                  "summary": "Prepared a practical discussion reply. Verify fit and community rules before posting."}
    elif kind == "linkedin":
        cta = _cta(config, work)
        opener = ("Dubai leasing managers, where does a viewing handoff usually get stuck in your shared inbox?"
                  if work["instruction"] else
                  "Dubai leasing managers, when a WhatsApp enquiry arrives while an agent is doing a viewing, who owns the next reply?")
        result = {"destination": "Founder LinkedIn profile", "cta": cta,
                  "body": opener + " One handoff worth testing captures the listing, budget, move-in date "
                          "and preferred viewing time, then assigns the chat to one person. "
                          f"If you’d like to see the workflow with a demo listing, request a walkthrough here: {cta}",
                  "summary": "Prepared a founder LinkedIn post with a campaign-attributed request link."}
    elif kind == "demo":
        result = {"destination": f"Founder walkthrough for {account['name']}", "cta": "Agree on who owns the next step",
                  "body": "Confirm who currently owns the next WhatsApp reply and how missed handoffs are detected. "
                          "Show a demo rental enquiry, renter qualification, one catalogue match and the team inbox. "
                          "Use authorized or synthetic listings. Ask the manager what they would measure in a one-sender pilot.",
                  "summary": f"Prepared the walkthrough agenda for {account['name']}."}
    elif kind == "pilot":
        result = {"destination": f"Founder pilot decision for {account['name']}", "cta": "Agree on scope and ownership",
                  "body": "Review the buyer's confirmed pain and demo feedback. Propose one approved WhatsApp sender, "
                          "one catalogue and one responsible agent team. Confirm the starting workflow, time to handoff, "
                          "and success evidence. The founder approves price, terms and timing before sending.",
                  "summary": f"Prepared a pilot scoping decision for {account['name']}."}
    elif kind == "reel":
        receipt = send({**request, "command": "teamx-draft", "draft": _reel(context)})
        result = {"job": receipt["id"], "summary": "Submitted the campaign walkthrough to the FRIDAY renderer."}
    elif kind == "email":
        result = {"summary": draft_email()["text"][:1500]}
        result["blocker"] = result["summary"][:250]
    else:
        result = {"summary": context["review"]}
    receipt = send({**request, "command": "acquisition-result", "result": result})
    return {"text": f"FRIDAY acquisition work {work['id']} is {receipt['state']}. {result['summary']}"}
