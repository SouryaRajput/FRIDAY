"""Summarize observed business outcomes from FRIDAY and Team-X records."""

import re
import sqlite3

from .teamx_brief import bridge_online, project_work


def _count(noun, count):
    return f"{count} {noun}{'' if count == 1 else 's'}"


def business_report(store, profile, key, *, current=False):
    with store.connection() as db:
        delivery = dict(db.execute("""SELECT channel,count(*) FROM drafts WHERE goal=? AND state='sent'
                                 AND provider_id IS NOT NULL AND provider_id!='' GROUP BY channel""", (key,)))
        review = dict(db.execute("""SELECT channel,count(*) FROM drafts WHERE goal=? AND state='review'
                                 GROUP BY channel""", (key,)))
        prospects = [row[0] for row in db.execute(
            "SELECT contact FROM prospects WHERE goal=? ORDER BY contact", (key,)
        ) if "@" not in row[0]]
        bookings = db.execute("""SELECT coalesce(sum(amount),0) FROM outcomes WHERE goal=? AND metric='bookings'""",
                              (key,)).fetchone()[0]
        eligible = db.execute("""SELECT count(*) FROM consent LEFT JOIN suppressed USING(address)
                                 WHERE consent.goal=? AND suppressed.address IS NULL""", (key,)).fetchone()[0]
        renders = db.execute("""SELECT count(*) FROM teamx_draft_jobs WHERE goal=? AND state='rendering'""",
                             (key,)).fetchone()[0]
        campaign = db.execute("SELECT 1 FROM acquisition_campaigns WHERE goal=?", (key,)).fetchone()
        stages = dict(db.execute("SELECT stage,count(*) FROM acquisition_accounts WHERE goal=? GROUP BY stage", (key,)))
        campaign_evidence = dict(db.execute("""SELECT kind,count(*) FROM acquisition_evidence
                                               WHERE goal=? GROUP BY kind""", (key,)))
        manual_review = db.execute("""SELECT count(*) FROM acquisition_reviews JOIN acquisition_work
            ON acquisition_work.id=acquisition_reviews.work WHERE acquisition_work.goal=? AND acquisition_reviews.state='review'""",
                                   (key,)).fetchone()[0]
        blocked = db.execute("""SELECT error FROM acquisition_work WHERE goal=? AND state='blocked'
                               ORDER BY updated DESC LIMIT 1""", (key,)).fetchone()

    try:
        work = project_work(profile, key)
    except (OSError, sqlite3.Error, ValueError):
        work = None
    online = bridge_online(profile)
    active = [f"{owner} is working on {title.rstrip('.')}" for title, owner, _, status in work or []
              if status == "running" and online]
    if renders:
        active.append(f"FRIDAY is rendering {_count('Reel', renders)}")
    activity = (". ".join(active[:2]) + "." if active else
                "Team-X is offline." if not online else
                "I couldn't verify live Team-X work." if work is None else
                "No agents are working right now.")
    funnel_bookings = sum(stages.get(stage, 0) for stage in ("demo booked", "demo held", "paid pilot"))
    bookings = max(bookings, funnel_bookings)
    totals = (f"FRIDAY has sent {_count('email', delivery.get('email', 0))} and posted "
              f"{_count('Reel', delivery.get('reel', 0))}. "
              f"There are {_count('demo booking', int(bookings) if bookings == int(bookings) else bookings)} recorded.")
    highlights = []
    if prospects:
        names = ", ".join(prospects[:5])
        rest = f" and {len(prospects) - 5} more" if len(prospects) > 5 else ""
        highlights.append(f"The prospect board lists {names}{rest}.")
    if work:
        marketing = next(((title, owner) for title, owner, role, status in work
                          if role in ("growth", "social") and status == "success"
                          and re.search(r"\b(?:linkedin|carousel|landing page|founder post|referral)\b", title, re.I)
                          and not re.search(r"\b(?:verify|check)\b", title, re.I)), None)
        if marketing:
            title, owner = marketing
            highlights.append(f"{owner} saved marketing material in Team-X under “{title.rstrip('.')}”.")
    decisions = []
    if campaign:
        highlights.append(f"The campaign has {_count('public discussion', campaign_evidence.get('watch', 0))} saved, "
                          f"{_count('demo request', campaign_evidence.get('demo_request', 0))}, "
                          f"and {_count('paid pilot', stages.get('paid pilot', 0))}.")
        if campaign_evidence.get("manual_reel"):
            highlights.append(f"You recorded {_count('manually published Reel', campaign_evidence['manual_reel'])}.")
        if blocked and blocked["error"]:
            highlights.append("A campaign task is blocked. " + blocked["error"][:150].rstrip(".") + ".")
    if manual_review:
        decisions.append(f"{_count('founder action', manual_review)} waiting for your review")
    if review.get("reel"):
        decisions.append(f"{_count('Reel draft', review['reel'])} waiting for your review")
    if review.get("email"):
        decisions.append(f"{_count('email draft', review['email'])} waiting for your review")
    if decisions:
        highlights.append("You have " + " and ".join(decisions) + ".")
    if not eligible:
        highlights.append("Email is waiting for a contact with recorded permission.")
    return " ".join([activity, totals, *highlights[-2:]] if current else [totals, *highlights, activity])
