"""Save an event from a web page: read its schema.org Event data, or fall back to Claude."""

from __future__ import annotations

import ipaddress
import json
import socket
import urllib.request
from typing import Any
from urllib.parse import urlparse

from bs4 import BeautifulSoup
from dateutil import parser as dateparser

from ..models import Event
from .gmail import html_to_text

USER_AGENT = "Mozilla/5.0 (compatible; Recess/0.1)"


def fetch(url: str, timeout: float = 15) -> str:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("Only http(s) URLs can be saved")
    for info in socket.getaddrinfo(parsed.hostname, None):
        if not ipaddress.ip_address(info[4][0]).is_global:
            raise ValueError("That address is not a public website")
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 (scheme checked above)
        return resp.read(3_000_000).decode("utf-8", errors="replace")


def events_from_jsonld(html: str, page_url: str | None = None) -> list[Event]:
    soup = BeautifulSoup(html, "html.parser")
    found: list[Event] = []
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or "")
        except json.JSONDecodeError:
            continue
        for node in _walk(data):
            types = node.get("@type")
            types = types if isinstance(types, list) else [types]
            if any(isinstance(t, str) and t.endswith("Event") for t in types):
                ev = _to_event(node, page_url)
                if ev:
                    found.append(ev)
    return found


def page_text(html: str) -> str:
    return html_to_text(html)


def _walk(data: Any):
    if isinstance(data, list):
        for item in data:
            yield from _walk(item)
    elif isinstance(data, dict):
        yield data
        for key in ("@graph", "subEvent", "event"):
            if key in data:
                yield from _walk(data[key])


def _to_event(node: dict, page_url: str | None) -> Event | None:
    name, start = node.get("name"), node.get("startDate")
    if not name or not start:
        return None
    try:
        start_dt = dateparser.isoparse(start)
    except (ValueError, TypeError):
        return None
    end_dt = None
    if node.get("endDate"):
        try:
            end_dt = dateparser.isoparse(node["endDate"])
        except (ValueError, TypeError):
            pass
    has_time = "T" in start
    loc = node.get("location") or {}
    if isinstance(loc, list):
        loc = loc[0] if loc else {}
    venue = loc.get("name") if isinstance(loc, dict) else (loc if isinstance(loc, str) else None)
    address = loc.get("address") if isinstance(loc, dict) else None
    city = None
    if isinstance(address, dict):
        city = address.get("addressLocality")
        address = ", ".join(str(address[k]) for k in ("streetAddress", "addressLocality", "addressRegion") if address.get(k))
    offers = node.get("offers") or {}
    if isinstance(offers, list):
        prices = [_num(o.get("price") or o.get("lowPrice")) for o in offers if isinstance(o, dict)]
        prices = [p for p in prices if p is not None]
        pmin, pmax = (min(prices), max(prices)) if prices else (None, None)
    else:
        pmin = _num(offers.get("lowPrice") or offers.get("price"))
        pmax = _num(offers.get("highPrice") or offers.get("price"))
    free = node.get("isAccessibleForFree")
    is_free = True if free in (True, "true", "True") or pmax == 0 else None
    return Event(
        title=str(name).strip(),
        start_date=start_dt.date().isoformat(),
        start_time=start_dt.strftime("%H:%M") if has_time else None,
        end_date=end_dt.date().isoformat() if end_dt and end_dt.date() != start_dt.date() else None,
        end_time=end_dt.strftime("%H:%M") if end_dt and "T" in node.get("endDate", "") else None,
        venue=venue, address=address if isinstance(address, str) else None, city=city,
        price_min=pmin, price_max=pmax, is_free=is_free,
        url=node.get("url") or page_url,
        description=(str(node.get("description"))[:300] if node.get("description") else None),
    )


def _num(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
