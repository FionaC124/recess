"""Look up a friend's email by name in Google Contacts, for invites."""

from __future__ import annotations


class Contacts:
    def __init__(self, people_service):
        self.service = people_service
        self._warmed = False

    def find(self, name: str, limit: int = 5) -> list[dict]:
        if not self._warmed:  # Google asks for one empty search first to warm its cache
            self.service.people().searchContacts(query="", readMask="names").execute()
            self._warmed = True
        resp = self.service.people().searchContacts(
            query=name, readMask="names,emailAddresses", pageSize=limit
        ).execute()
        out = []
        for r in resp.get("results", []):
            person = r.get("person", {})
            names = person.get("names", [{}])
            for e in person.get("emailAddresses", []):
                out.append({"name": names[0].get("displayName"), "email": e.get("value")})
        return out
