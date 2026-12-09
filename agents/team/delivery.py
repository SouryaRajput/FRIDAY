"""Approval-gated sending, publishing, and ingestion of provider outcomes."""

import re
from datetime import datetime
from pathlib import Path

from .connectors import ProviderError, address, digest
from .store import decode, encode, event, rows

STOP_STATES = ("bounced", "complained", "suppressed")
EMAIL_RETRY_WINDOW = 23 * 3600
FOLLOW_UP_DELAY = 2 * 86400
MAX_EMAIL_SEQUENCE = 3


def _timestamp(value, default):
    if value:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    return default


def opt_out(db, now, recipient, reason):
    db.execute("INSERT OR IGNORE INTO suppressed VALUES(?,?,?)", (recipient, reason, now))
    db.execute("""UPDATE drafts SET state=CASE WHEN uncertain=1 THEN 'reconcile' ELSE 'blocked' END,error=? WHERE channel='email'
               AND state IN ('review','approved') AND json_extract(payload,'$.to')=?""",
               (reason, recipient))


def eligible(db, goal, payload, draft_id=None):
    recipient = payload["to"]
    if db.execute("SELECT 1 FROM suppressed WHERE address=?", (recipient,)).fetchone():
        raise ValueError("Recipient is suppressed")
    if not db.execute("SELECT 1 FROM consent WHERE goal=? AND address=?", (goal, recipient)).fetchone():
        raise ValueError("Recipient needs recorded opt-in for this goal")
    if not payload.get("reply_id") and not 1 <= payload["sequence"] <= MAX_EMAIL_SEQUENCE:
        raise ValueError("Email sequences allow an initial message and two follow-ups")
    duplicate = db.execute("""SELECT 1 FROM drafts WHERE channel='email'
        AND id!=? AND state NOT IN ('rejected','blocked','failed')
        AND lower(json_extract(payload,'$.sender'))=lower(?)
        AND json_extract(payload,'$.to')=?
        AND ((? IS NULL AND json_extract(payload,'$.reply_id') IS NULL AND json_extract(payload,'$.sequence')=?)
          OR json_extract(payload,'$.reply_id')=?)""",
        (draft_id or 0, payload["sender"], recipient, payload.get("reply_id"), payload["sequence"],
         payload.get("reply_id"))).fetchone()
    if duplicate:
        raise ValueError("Recipient already has this sequence step in the sender's queue")
    if payload.get("personalization"):
        normalized = " ".join(payload["message_body"].casefold().split())
        for (body,) in db.execute("""SELECT json_extract(payload,'$.message_body') FROM drafts
            WHERE channel='email' AND id!=? AND state NOT IN ('rejected','blocked','failed')
            AND json_extract(payload,'$.message_body') IS NOT NULL""", (draft_id or 0,)):
            if " ".join(body.casefold().split()) == normalized:
                raise ValueError("This email body is already in the send history or review queue")


def _followup_parent(db, draft, payload, step):
    return db.execute("""SELECT drafts.*,
        (SELECT max(created) FROM events WHERE events.goal=drafts.goal AND kind IN ('outbound','reconciled')
         AND json_extract(events.data,'$.draft')=drafts.id) AS sent_at
        FROM drafts WHERE goal=? AND channel='email' AND id!=?
          AND lower(json_extract(payload,'$.sender'))=lower(?) AND json_extract(payload,'$.to')=?
          AND json_extract(payload,'$.reply_id') IS NULL AND json_extract(payload,'$.sequence')=?
        ORDER BY (state='sent') DESC,id DESC LIMIT 1""",
        (draft["goal"], draft["id"], payload["sender"], payload["to"], step)).fetchone()


def _followup_time(db, draft, payload, now):
    initial = _followup_parent(db, draft, payload, 1)
    parent = initial if payload["sequence"] == 2 else _followup_parent(db, draft, payload, 2)
    if initial and initial["state"] == "sent":
        since = initial["first_attempt"] or initial["sent_at"] or initial["created"]
        if db.execute("SELECT 1 FROM inbound WHERE sender=? AND created>=?", (payload["to"], since)).fetchone():
            raise ValueError("Recipient replied or an incoming message needs review")
    if not parent or parent["state"] in ("rejected", "blocked", "failed"):
        raise ValueError("The preceding sequence message is unavailable")
    if (parent["state"] != "sent" or parent["provider_status"] != "delivered"
            or not re.fullmatch(r"<[^<>\s]+>", parent["message_id"] or "")):
        return now + 60
    due = (parent["sent_at"] or parent["first_attempt"] or now) + FOLLOW_UP_DELAY
    payload["in_reply_to"] = parent["message_id"]
    return due


class Delivery:
    def __init__(self, store, clock, resend, instagram, media_root):
        self.store = store
        self.clock = clock
        self.resend = resend
        self.instagram = instagram
        self.media_root = media_root
        self.inbound_checked = None
        self.last_sync_attempt = None
        self.last_insights = {}

    def tick(self):
        now = self.clock()
        if self.resend.configured and (self.last_sync_attempt is None or now - self.last_sync_attempt >= 60):
            self.last_sync_attempt = now
            self._sync_email(now)
        self._insights(now)
        with self.store.connection() as db:
            if db.execute("SELECT 1 FROM settings WHERE key='afk' AND value='true'").fetchone():
                return
            batch = rows(db.execute("""
                SELECT drafts.* FROM drafts JOIN goals ON goals.key=drafts.goal
                WHERE drafts.state IN ('approved','uploading') AND drafts.approved_version=drafts.version
                  AND drafts.retry_at<=? AND goals.state!='paused' ORDER BY drafts.id LIMIT 10
                """, (now,)))
        for draft in batch:
            try:
                if draft["channel"] == "email":
                    self._email(draft, now)
                else:
                    self._instagram(draft, now)
            except (ProviderError, ValueError, OSError, KeyError) as exc:
                self._failure(draft, now, exc)

    def _can_send(self, db, draft):
        return db.execute("""SELECT 1 FROM drafts JOIN goals ON goals.key=drafts.goal
            WHERE drafts.id=? AND drafts.version=? AND drafts.state=? AND goals.state!='paused'
              AND drafts.approved_version=drafts.version
              AND NOT EXISTS (SELECT 1 FROM settings WHERE key='afk' AND value='true')""",
            (draft["id"], draft["version"], draft["state"])).fetchone()

    def _email(self, draft, now):
        if not self.resend.configured:
            raise ProviderError("Configure Resend before sending")
        if self.inbound_checked is None or now - self.inbound_checked > 120:
            raise ProviderError("Resend reply and opt-out sync is unavailable", retry=True)
        payload = decode(draft["payload"])
        first = draft["first_attempt"]
        if first is not None and now - first >= EMAIL_RETRY_WINDOW:
            self._update(draft["id"], "reconcile" if draft["uncertain"] else "failed",
                         "Email retry window expired. Check Resend before sending again.")
            return
        self.resend.verify(payload)
        with self.store.transaction() as db:
            if not self._can_send(db, draft):
                return
            try:
                eligible(db, draft["goal"], payload, draft["id"])
                self._check_experiment(db, payload)
                if db.execute("SELECT 1 FROM settings WHERE key=?", ("email_hold:" + address(payload["sender"]),)).fetchone():
                    raise ValueError("Sender is paused after a spam complaint")
                if payload["sequence"] > 1 and not payload.get("reply_id"):
                    due = _followup_time(db, draft, payload, now)
                    if due > now:
                        db.execute("UPDATE drafts SET retry_at=? WHERE id=?", (due, draft["id"]))
                        return
            except ValueError as exc:
                state = "reconcile" if draft["uncertain"] else "blocked"
                db.execute("UPDATE drafts SET state=?,error=? WHERE id=?", (state, str(exc), draft["id"]))
                return
            sent = db.execute("""SELECT count(*) FROM drafts WHERE channel='email'
                AND (state IN ('sending','sent','reconcile') OR uncertain=1) AND first_attempt>=? AND id!=?""",
                (now - 86400, draft["id"])).fetchone()[0]
            if sent >= self.resend.daily_limit:
                db.execute("UPDATE drafts SET retry_at=?,error=? WHERE id=?",
                           (now + 900, "Daily sending limit reached", draft["id"]))
                return
            db.execute("""UPDATE drafts SET state='sending',attempts=attempts+1,
                first_attempt=coalesce(first_attempt,?) WHERE id=?""", (now, draft["id"]))
        key = f"friday-team/{self.store.instance}/{draft['id']}/{draft['version']}"
        provider_id = self.resend.send(payload, key)
        self._sent(draft, now, provider_id)

    @staticmethod
    def _check_experiment(db, payload):
        experiment = payload.get("experiment")
        if experiment and db.execute("SELECT 1 FROM experiments WHERE id=? AND state IN ('review','revised')",
                                     (experiment,)).fetchone():
            raise ValueError("Experiment is awaiting review or has been superseded")

    def _instagram(self, draft, now):
        payload = decode(draft["payload"])
        if not self.instagram.configured or payload["account"] != self.instagram.account:
            raise ProviderError("Connect the Instagram account shown in the approved Reel")
        if draft["state"] == "approved":
            video = self._video(payload)
            with self.store.transaction() as db:
                if not self._can_send(db, draft):
                    return
                try:
                    self._check_experiment(db, payload)
                except ValueError as exc:
                    db.execute("UPDATE drafts SET state='blocked',error=? WHERE id=?", (str(exc), draft["id"]))
                    return
                db.execute("UPDATE drafts SET state='preparing',first_attempt=?,attempts=attempts+1 WHERE id=?",
                           (now, draft["id"]))
            container = self.instagram.upload(payload, video, lambda value: self._container(draft["id"], value))
            with self.store.transaction() as db:
                db.execute("UPDATE drafts SET state='uploading',provider_id=?,retry_at=?,error=NULL WHERE id=?",
                           (container, now + 10, draft["id"]))
            return
        container = draft["provider_id"]
        status = self.instagram.status(container)
        if status in ("ERROR", "EXPIRED"):
            self._update(draft["id"], "failed", f"Instagram container {status.lower()}")
        elif status == "PUBLISHED":
            self._update(draft["id"], "reconcile", "Container is already published. Record its media ID.")
        elif status == "FINISHED":
            if digest(self._video(payload)) != payload["sha256"]:
                raise ValueError("The reviewed video changed")
            with self.store.transaction() as db:
                if not self._can_send(db, draft):
                    return
                try:
                    self._check_experiment(db, payload)
                except ValueError as exc:
                    db.execute("UPDATE drafts SET state='blocked',error=? WHERE id=?", (str(exc), draft["id"]))
                    return
                db.execute("UPDATE drafts SET state='publishing' WHERE id=?", (draft["id"],))
            self._sent(draft, now, self.instagram.publish(container))
        elif now - draft["first_attempt"] >= 3600:
            self._update(draft["id"], "failed", "Instagram video processing timed out")
        else:
            with self.store.transaction() as db:
                db.execute("UPDATE drafts SET retry_at=? WHERE id=?", (now + 30, draft["id"]))

    def _video(self, payload):
        video = Path(payload["video"])
        if video.resolve() != video or not video.is_relative_to(self.media_root) or not video.is_file():
            raise ValueError("The reviewed Reel file is unavailable")
        return video

    def _container(self, draft_id, value):
        with self.store.transaction() as db:
            db.execute("UPDATE drafts SET provider_id=? WHERE id=?", (value, draft_id))

    def _update(self, draft_id, state, error):
        with self.store.transaction() as db:
            db.execute("UPDATE drafts SET state=?,error=? WHERE id=?", (state, error, draft_id))

    def _sent(self, draft, now, provider_id):
        with self.store.transaction() as db:
            db.execute("UPDATE drafts SET state='sent',provider_id=?,provider_status='accepted',error=NULL,uncertain=0 WHERE id=?",
                       (provider_id, draft["id"]))
            event(db, now, draft["goal"], "outbound", {"draft": draft["id"], "channel": draft["channel"]}, draft["cycle"])

    def _failure(self, draft, now, exc):
        error = str(exc) if isinstance(exc, (ProviderError, ValueError)) else "Provider operation failed"
        with self.store.transaction() as db:
            current = db.execute("SELECT * FROM drafts WHERE id=?", (draft["id"],)).fetchone()
            if not current or current["state"] in ("sent", "rejected", "blocked", "review"):
                return
            state = current["state"]
            retry = isinstance(exc, ProviderError) and exc.retry
            uncertain = state in ("sending", "publishing") and isinstance(exc, ProviderError) and exc.uncertain
            email_uncertain = bool(current["uncertain"] or (state == "sending" and uncertain))
            retry_at = now + min(900, 30 * 2 ** min(current["attempts"], 5))
            if state in ("preparing", "publishing"):
                state = "reconcile" if state == "publishing" and uncertain else "failed"
            elif retry and current["attempts"] < 5:
                state = "uploading" if state == "uploading" else "approved"
            elif email_uncertain:
                state = "reconcile"
            else:
                state = "failed"
            db.execute("UPDATE drafts SET state=?,retry_at=?,error=?,uncertain=? WHERE id=?",
                       (state, retry_at, error, int(email_uncertain), draft["id"]))
            if state in ("failed", "reconcile"):
                event(db, now, current["goal"], "outbound_blocked",
                      {"draft": draft["id"], "reason": error}, current["cycle"])

    def _sync_email(self, now):
        try:
            with self.store.connection() as db:
                sent = rows(db.execute("""SELECT * FROM drafts WHERE channel='email' AND state='sent'
                    AND first_attempt>=? AND (provider_status IS NULL OR provider_status NOT IN ('bounced','complained','suppressed'))
                    ORDER BY first_attempt DESC""", (now - 30 * 86400,)))
                source = "resend_cursor:" + (self.resend.inbox_id or self.resend.inbox)
                frontier = db.execute("SELECT value FROM settings WHERE key=?", (source,)).fetchone()
            by_id = {draft["provider_id"]: draft for draft in sent}
            recent = min((draft["first_attempt"] for draft in sent), default=now) - 300
            if by_id:
                for page in self.resend.sent_pages():
                    for item in page:
                        if item["id"] in by_id:
                            self._sync_sent(by_id.pop(item["id"]), now, item)
                    if not by_id or any(_timestamp(item.get("created_at"), now) < recent for item in page):
                        break
            cutoff = float(frontier[0]) - 300 if frontier else 0
            if self.resend.inbox_id:
                for item, original in self.resend.inbox_replies(cutoff):
                    received_at = _timestamp(item.get("received_at"), now)
                    if received_at >= cutoff and not self._inbound_exists(item["id"]):
                        self._sync_reply(item["id"], received_at, item=item, original=original)
            else:
                for page in self.resend.received_pages():
                    reached_frontier = False
                    for item in page:
                        received_at = _timestamp(item.get("created_at"), now)
                        if received_at < cutoff:
                            reached_frontier = True
                            continue
                        if self.resend.inbox not in [value.lower() for value in item.get("to", [])]:
                            continue
                        if not self._inbound_exists(item["id"]):
                            self._sync_reply(item["id"], received_at)
                    if reached_frontier:
                        break
            with self.store.transaction() as db:
                db.executemany("INSERT OR REPLACE INTO settings VALUES(?,?)",
                               [(source, str(now)), ("resend_frontier", str(now))])
            self.inbound_checked = self.clock()
        except (ProviderError, ValueError, KeyError):
            self.inbound_checked = None

    def _sync_sent(self, draft, now, result):
        status = result.get("last_event", draft["provider_status"])
        with self.store.transaction() as db:
            db.execute("UPDATE drafts SET provider_status=?,message_id=coalesce(?,message_id) WHERE id=?",
                       (status, result.get("message_id"), draft["id"]))
            if status in STOP_STATES:
                payload = decode(draft["payload"])
                opt_out(db, now, payload["to"], f"Resend {status}")
                if status == "complained":
                    db.execute("INSERT OR REPLACE INTO settings VALUES(?,?)",
                               ("email_hold:" + address(payload["sender"]), str(now)))
                    db.execute("""UPDATE drafts SET state=CASE WHEN uncertain=1 THEN 'reconcile' ELSE 'blocked' END,
                                  error='Sender paused after a spam complaint'
                                  WHERE channel='email' AND state IN ('review','approved')
                                  AND json_extract(payload,'$.sender')=?""", (payload["sender"],))
                event(db, now, draft["goal"], "delivery_problem", {"draft": draft["id"], "status": status}, draft["cycle"])

    def _inbound_exists(self, email_id):
        with self.store.connection() as db:
            return db.execute("SELECT 1 FROM inbound WHERE id=?", (email_id,)).fetchone() is not None

    def _sync_reply(self, email_id, now, *, item=None, original=None):
        if item is None:
            item = self.resend.received(email_id)
        try:
            sender = address(item.get("from"))
        except ValueError:
            return
        body = str(item.get("text") or "")[:10_000]
        if not body and item.get("html"):
            from bs4 import BeautifulSoup
            body = BeautifulSoup(item["html"][:50_000], "html.parser").get_text(" ", strip=True)[:10_000]
        headers = {key.lower(): value for key, value in (item.get("headers") or {}).items()}
        references = " ".join(str(headers.get(name, "")) for name in ("in-reply-to", "references"))
        links = set(re.findall(r"<[^<>\s]+>", references))
        if not links and original:
            links.add(original)
        incoming_id = str(item.get("message_id") or "")
        unsub = bool(re.match(r"^\s*(?:unsubscribe|opt[ -]?out|remove me|stop emailing)\b",
                               str(item.get("subject") or "") + " " + body, re.I)
                     or re.match(r"^\s*(?:unsubscribe|opt[ -]?out|remove me|stop emailing)\b", body, re.I))
        automatic = str(headers.get("auto-submitted", "no")).lower() != "no"
        if (item.get("authentication") or {}).get("dmarc") == "fail":
            with self.store.transaction() as db:
                db.execute("INSERT OR IGNORE INTO inbound VALUES(?,NULL,?,?,'ambiguous',?,?)",
                           (email_id, sender, body, now, incoming_id))
            return
        with self.store.transaction() as db:
            matches = rows(db.execute("""SELECT id,goal,cycle,message_id,payload FROM drafts
                WHERE channel='email' AND state='sent' AND message_id IS NOT NULL AND json_extract(payload,'$.to')=?""",
                (sender,)))
            matches = [draft for draft in matches if draft["message_id"] in links]
            direct = [draft for draft in matches if draft["message_id"] == str(headers.get("in-reply-to", "")).strip()]
            if direct:
                matches = direct
            match = matches[0] if len(matches) == 1 else None
            state = "unsubscribe" if unsub else "automatic" if automatic else "matched" if match else "ambiguous"
            db.execute("INSERT OR IGNORE INTO inbound VALUES(?,?,?,?,?,?,?)",
                       (email_id, match["id"] if match else None, sender, body, state, now, incoming_id))
            campaign = re.search(r"\bHOMIQ demo ACQ-(\d{1,12})\b", str(item.get("subject") or ""), re.I)
            if campaign and state not in ("unsubscribe", "automatic"):
                work = db.execute("""SELECT goal,account FROM acquisition_work WHERE id=?
                    AND kind IN ('growth','reel','community','linkedin')""", (int(campaign[1]),)).fetchone()
                if work and db.execute("""INSERT OR IGNORE INTO acquisition_evidence
                        (goal,account,kind,reference,detail,created) VALUES(?,?,'demo_request',?,?,?)""",
                        (work["goal"], work["account"], email_id, "Review inbound demo request and its consent evidence", now)).rowcount:
                    event(db, now, work["goal"], "acquisition_request", {"inbound": email_id, "work": int(campaign[1])})
            if unsub:
                opt_out(db, now, sender, "Recipient opted out")
            if match:
                event(db, now, match["goal"], "reply", {"draft": match["id"], "status": state}, match["cycle"])

    def _insights(self, now):
        if not self.instagram.configured:
            return
        with self.store.connection() as db:
            posts = rows(db.execute("""SELECT * FROM drafts WHERE channel='reel' AND state='sent'
                                      AND first_attempt>=?""", (now - 30 * 86400,)))
        for post in posts:
            if now - self.last_insights.get(post["id"], float("-inf")) < 3600:
                continue
            self.last_insights[post["id"]] = now
            if decode(post["payload"])["account"] != self.instagram.account:
                continue
            try:
                raw = self.instagram.insights(post["provider_id"])
            except ProviderError:
                continue
            with self.store.transaction() as db:
                db.execute("UPDATE drafts SET provider_status=? WHERE id=?", (encode(raw), post["id"]))
