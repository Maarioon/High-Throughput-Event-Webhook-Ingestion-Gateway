"""Idempotent, version-aware event processing."""
from __future__ import annotations

import json


class Permanent(Exception):
    """Payload can never succeed: send to DLQ without retrying."""


class Processor:
    def __init__(self):
        self.seen: set[str] = set()
        self.state: dict[str, dict] = {}

    def handle(self, raw: bytes) -> str:
        try:
            ev = json.loads(raw)
            eid, entity, version = ev["id"], ev["entity"], int(ev["version"])
        except (ValueError, KeyError, TypeError) as e:
            raise Permanent(f"malformed event: {e}") from e
        if eid in self.seen:
            return "duplicate"
        self.seen.add(eid)
        cur = self.state.get(entity)
        if cur is not None and cur["version"] >= version:
            return "stale"
        self.state[entity] = {"version": version, "data": ev.get("data")}
        return "applied"
