"""Inbox import: find candidate emails, keep the ones with events, extract and store them."""

from __future__ import annotations

from dataclasses import dataclass, field

from ..llm import LLM
from ..store import Store
from .gmail import Gmail

TRIAGE_BATCH = 25


@dataclass
class SyncReport:
    candidates: int = 0
    already_processed: int = 0
    skipped_not_events: int = 0
    emails_with_events: int = 0
    events_saved: int = 0
    errors: list[str] = field(default_factory=list)


def sync_inbox(store: Store, gmail: Gmail, llm: LLM, user_id: str, days: int = 30,
               max_messages: int = 300) -> SyncReport:
    prefs = store.get_preferences(user_id)
    report = SyncReport()
    ids = gmail.list_candidates(days, max_messages)
    report.candidates = len(ids)
    new_ids = [i for i in ids if not store.is_processed(user_id, i)]
    report.already_processed = len(ids) - len(new_ids)

    summaries = []
    for mid in new_ids:
        try:
            summaries.append(gmail.summary(mid))
        except Exception as exc:  # one unreadable email shouldn't stop the sync
            report.errors.append(f"{mid}: {exc}")
            store.mark_processed(user_id, mid, None, "error")

    for i in range(0, len(summaries), TRIAGE_BATCH):
        batch = summaries[i:i + TRIAGE_BATCH]
        keep = llm.triage(
            [{k: s[k] for k in ("id", "sender", "subject", "snippet")} for s in batch], prefs
        )
        for s in batch:
            if s["id"] not in keep:
                store.mark_processed(user_id, s["id"], s["sender"], "skipped")
                report.skipped_not_events += 1
                continue
            try:
                text = gmail.body_text(s["id"])
                events = llm.extract(
                    text, context=f"Email from {s['sender']}, sent {s['date']}, subject: {s['subject']}", prefs=prefs
                )
                for ev in events:
                    store.upsert_event(user_id, ev, "email", s["sender"])
                store.mark_processed(user_id, s["id"], s["sender"], "events", len(events))
                report.emails_with_events += 1
                report.events_saved += len(events)
            except Exception as exc:
                report.errors.append(f"{s['id']}: {exc}")
                store.mark_processed(user_id, s["id"], s["sender"], "error")
    return report
