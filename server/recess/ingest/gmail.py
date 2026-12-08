"""Gmail: find event emails with no user setup, and turn email bodies into readable text."""

from __future__ import annotations

import base64
import re
from email.utils import parseaddr

from bs4 import BeautifulSoup

from ..config import gmail_query


class Gmail:
    def __init__(self, service):
        self.service = service

    def list_candidates(self, days: int, max_messages: int = 300) -> list[str]:
        ids: list[str] = []
        page_token = None
        while len(ids) < max_messages:
            resp = self.service.users().messages().list(
                userId="me", q=gmail_query(days), pageToken=page_token,
                maxResults=min(100, max_messages - len(ids)),
            ).execute()
            ids += [m["id"] for m in resp.get("messages", [])]
            page_token = resp.get("nextPageToken")
            if not page_token:
                break
        return ids

    def summary(self, message_id: str) -> dict:
        """Sender, subject, date and Gmail's snippet: all the quick event check needs."""
        msg = self.service.users().messages().get(
            userId="me", id=message_id, format="metadata", metadataHeaders=["From", "Subject", "Date"],
        ).execute()
        headers = {h["name"].lower(): h["value"] for h in msg["payload"].get("headers", [])}
        return {
            "id": message_id,
            "sender": parseaddr(headers.get("from", ""))[1] or headers.get("from", ""),
            "subject": headers.get("subject", ""),
            "date": headers.get("date", ""),
            "snippet": msg.get("snippet", ""),
        }

    def body_text(self, message_id: str) -> str:
        msg = self.service.users().messages().get(userId="me", id=message_id, format="full").execute()
        html, plain = _collect_parts(msg["payload"])
        return html_to_text(html) if html else plain


def _decode(data: str) -> str:
    return base64.urlsafe_b64decode(data.encode()).decode("utf-8", errors="replace")


def _collect_parts(payload: dict) -> tuple[str, str]:
    html, plain = "", ""
    stack = [payload]
    while stack:
        part = stack.pop()
        stack.extend(part.get("parts", []))
        data = part.get("body", {}).get("data")
        if not data:
            continue
        if part.get("mimeType") == "text/html" and not html:
            html = _decode(data)
        elif part.get("mimeType") == "text/plain" and not plain:
            plain = _decode(data)
    return html, plain


def html_to_text(html: str) -> str:
    """Readable text that keeps link targets, so events keep their URLs."""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "head", "img"]):
        tag.decompose()
    for a in soup.find_all("a"):
        href = a.get("href", "")
        label = a.get_text(" ", strip=True)
        if href.startswith("http") and label and "unsubscribe" not in label.lower():
            a.replace_with(f"{label} <{href}>")
        else:
            a.replace_with(label)
    text = soup.get_text("\n")
    text = re.sub(r"[ \t ‌͏]+", " ", text)
    return re.sub(r"\n\s*\n+", "\n\n", text).strip()
