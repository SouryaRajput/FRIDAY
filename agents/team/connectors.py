"""Narrow provider adapters. Credentials stay on the FRIDAY side of the socket."""

import hashlib
import os
import re
import time
from datetime import datetime
from email.utils import parseaddr

import requests


class ProviderError(RuntimeError):
    def __init__(self, message, *, retry=False, uncertain=False):
        super().__init__(message)
        self.retry = retry
        self.uncertain = uncertain


def address(value):
    email = parseaddr(str(value))[1].lower()
    if not re.fullmatch(r"[^\s@<>;,]+@[a-z0-9-]+(?:\.[a-z0-9-]+)+", email):
        raise ValueError("A valid email address is required")
    return email


def digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest() if hasattr(hashlib, "file_digest") else _hash(file)


def _hash(file):
    result = hashlib.sha256()
    for chunk in iter(lambda: file.read(65_536), b""):
        result.update(chunk)
    return result.hexdigest()


def request(method, url, *, timeout=15, **kwargs):
    try:
        response = requests.request(method, url, timeout=timeout, allow_redirects=False, **kwargs)
    except requests.RequestException:
        raise ProviderError("Provider connection failed", retry=True, uncertain=True) from None
    if not 200 <= response.status_code < 300:
        status = response.status_code
        raise ProviderError(f"Provider returned HTTP {status}", retry=status == 429 or status >= 500,
                            uncertain=status >= 500)
    try:
        return response.json()
    except ValueError:
        raise ProviderError("Provider returned an invalid response", retry=True, uncertain=True) from None


class Resend:
    base = "https://api.resend.com"

    def __init__(self, env=os.environ):
        self.read_key = env.get("FRIDAY_RESEND_READ_KEY", "")
        self.send_key = env.get("FRIDAY_RESEND_SEND_KEY", "")
        self.sender = env.get("FRIDAY_RESEND_FROM", "")
        self.inbox = env.get("FRIDAY_RESEND_INBOX", "").lower()
        self.inbox_id = env.get("FRIDAY_RESEND_INBOX_ID", "")
        if self.inbox_id and not re.fullmatch(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", self.inbox_id):
            raise ValueError("Invalid Resend Inbox ID")
        self._inbox_verified = False
        self.domain_id = env.get("FRIDAY_RESEND_DOMAIN_ID", "")
        self.business_address = env.get("FRIDAY_RESEND_BUSINESS_ADDRESS", "")
        self.daily_limit = int(env.get("FRIDAY_RESEND_DAILY_LIMIT", "20"))
        self._verified_until = 0
        self._last_call = 0
        if not 1 <= self.daily_limit <= 10_000:
            raise ValueError("FRIDAY_RESEND_DAILY_LIMIT must be between 1 and 10000")

    @property
    def configured(self):
        return bool(self.read_key and self.inbox)

    def call(self, method, path, *, send=False, headers=None, **kwargs):
        key = self.send_key if send else self.read_key
        if not key:
            raise ProviderError("Resend credentials are missing")
        time.sleep(max(0, 0.25 - (time.monotonic() - self._last_call)))
        self._last_call = time.monotonic()
        return request(method, self.base + path,
                       headers={"Authorization": f"Bearer {key}", **(headers or {})}, **kwargs)

    def message(self, to, subject, body, sequence, batch, experiment=None, reply=None):
        if not (self.sender and self.inbox and self.business_address):
            raise ValueError("Configure the Resend sender, inbound address, and business address")
        inbox = address(self.inbox)
        address(self.sender)
        payload = dict(sender=self.sender, to=address(to), subject=subject, reply_to=inbox,
                       body=f"{body}\n\n{self.business_address}\nUnsubscribe: email {inbox} with subject Unsubscribe.",
                       sequence=sequence, batch=batch, experiment=experiment)
        if reply:
            payload["in_reply_to"] = reply
        return payload

    def verify(self, payload):
        if payload["sender"] != self.sender or payload["reply_to"] != self.inbox:
            raise ProviderError("Sender configuration changed. Revise and approve the message again")
        if not self.send_key or not self.domain_id or not self.configured:
            raise ProviderError("Configure Resend reading, sending, and the verified domain ID")
        if time.monotonic() < self._verified_until:
            return
        if not re.fullmatch(r"[A-Za-z0-9-]+", self.domain_id):
            raise ProviderError("Invalid Resend domain ID")
        domain = self.call("GET", f"/domains/{self.domain_id}")
        sender_domain = address(self.sender).split("@", 1)[1]
        records = [record for record in domain.get("records", []) if record.get("record") in ("SPF", "DKIM")]
        if (domain.get("name") != sender_domain or {record["record"] for record in records} != {"SPF", "DKIM"}
                or any(record.get("status") != "verified" for record in records)):
            raise ProviderError("Resend sender domain needs verified SPF and DKIM")
        self._verified_until = time.monotonic() + 300

    def send(self, payload, key):
        headers = {"List-Unsubscribe": f"<mailto:{payload['reply_to']}?subject=Unsubscribe>"}
        if payload.get("in_reply_to"):
            headers["In-Reply-To"] = headers["References"] = payload["in_reply_to"]
        result = self.call("POST", "/emails", send=True, headers={"Idempotency-Key": key},
                           json={"from": payload["sender"], "to": [payload["to"]],
                                 "subject": payload["subject"], "text": payload["body"],
                                 "reply_to": payload["reply_to"], "headers": headers})
        if not result.get("id"):
            raise ProviderError("Resend did not return a message ID", retry=True, uncertain=True)
        return str(result["id"])

    def sent_pages(self):
        return self._pages("/emails")

    def received_pages(self):
        return self._pages("/emails/receiving", to=self.inbox)

    def inbox_replies(self, cutoff):
        path = f"/inboxes/{self.inbox_id}"
        if not self._inbox_verified:
            inbox = self.call("GET", path)
            if inbox.get("email_address", "").casefold() != self.inbox:
                raise ProviderError("The Resend Inbox ID does not match the Reply-To address")
            self._inbox_verified = True
        for folder in ("inbox", "archive"):
            for page in self._pages(f"{path}/threads", folder=folder):
                for thread in page:
                    last_received = thread.get("received_at")
                    if last_received and datetime.fromisoformat(last_received.replace("Z", "+00:00")).timestamp() < cutoff:
                        continue
                    thread_id = thread["id"]
                    if not re.fullmatch(r"[A-Za-z0-9-]+", thread_id):
                        raise ProviderError("Resend returned an invalid thread ID")
                    outbound = set()
                    for messages in self._pages(f"{path}/threads/{thread_id}/emails"):
                        for message in messages:
                            if message.get("direction") == "outbound" and message.get("message_id"):
                                outbound.add(message["message_id"])
                            elif message.get("direction") == "inbound":
                                yield message, next(iter(outbound)) if len(outbound) == 1 else None

    def _pages(self, path, **filters):
        after = None
        while True:
            params = {"limit": 100, **filters}
            if after:
                params["after"] = after
            result = self.call("GET", path, params=params)
            items = result.get("data", [])
            yield items
            if not result.get("has_more") or not items or items[-1]["id"] == after:
                break
            after = items[-1]["id"]

    def received(self, email_id):
        return self.call("GET", f"/emails/receiving/{email_id}", params={"html_format": "cid"})


class Instagram:
    def __init__(self, env=os.environ):
        self.account = env.get("FRIDAY_INSTAGRAM_ACCOUNT_ID", "")
        self.token = env.get("FRIDAY_INSTAGRAM_TOKEN", "")
        self.version = env.get("FRIDAY_INSTAGRAM_API_VERSION", "v27.0")
        if (self.account and not self.account.isdecimal()) or not re.fullmatch(r"v\d+\.\d+", self.version):
            raise ValueError("Invalid Instagram account ID or API version")

    @property
    def configured(self):
        return bool(self.account and self.token)

    def call(self, method, path, **kwargs):
        return request(method, f"https://graph.facebook.com/{self.version}/{path}",
                       headers={"Authorization": f"Bearer {self.token}"}, **kwargs)

    def upload(self, payload, video, save_container):
        if not self.configured or payload.get("account") != self.account:
            raise ProviderError("Configure the Instagram account shown in the approved draft")
        if digest(video) != payload["sha256"]:
            raise ProviderError("The reviewed video changed. Render and approve it again")
        container = str(self.call("POST", f"{self.account}/media",
                                  data={"media_type": "REELS", "upload_type": "resumable",
                                        "caption": payload["caption"]})["id"])
        if not container.isdecimal():
            raise ProviderError("Meta returned an invalid container ID")
        save_container(container)
        with video.open("rb") as file:
            result = request("POST", f"https://rupload.facebook.com/ig-api-upload/{self.version}/{container}",
                             headers={"Authorization": f"OAuth {self.token}", "offset": "0",
                                      "file_size": str(video.stat().st_size)}, data=file, timeout=120)
        if not result.get("success"):
            raise ProviderError("Instagram rejected the Reel upload")
        return container

    def status(self, container):
        return self.call("GET", container, params={"fields": "status_code"}).get("status_code")

    def publish(self, container):
        result = self.call("POST", f"{self.account}/media_publish", data={"creation_id": container})
        if not result.get("id"):
            raise ProviderError("Instagram did not return a published media ID", uncertain=True)
        return str(result["id"])

    def insights(self, post_id):
        return self.call("GET", f"{post_id}/insights", params={"metric": "views,reach,saved,shares,comments"})
