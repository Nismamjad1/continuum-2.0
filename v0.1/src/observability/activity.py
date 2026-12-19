from __future__ import annotations

import threading
import time
from collections import deque
from datetime import UTC, datetime, timedelta, timezone
from typing import Any

try:  # Paris wall-clock time for the CEO screen; the container may ship without a tz database.
    from zoneinfo import ZoneInfo

    _PARIS: Any = ZoneInfo("Europe/Paris")
except Exception:  # noqa: BLE001
    _PARIS = timezone(timedelta(hours=1))

DECISION_WORDS = {"VALIDE": "Validé", "CORRIGE": "Corrigé", "REFUSE": "Refusé"}


class ActivityFeed:
    """What the assistants did, newest first: every request prepared and every decision signed.

    The feed is what the CEO screen shows as live notifications. New events are kept in memory
    (the workflow's own pause state is in memory too, so one server instance is the unit of truth).
    Signed decisions also live in the audit store: the feed reads them back at most once every
    `rehydrate_seconds`, so a restart or a second instance still shows what was decided, without
    spending a database read on every screen refresh.
    """

    def __init__(self, persistence: Any = None, max_events: int = 200, rehydrate_seconds: float = 120.0) -> None:
        self.persistence = persistence
        self._events: deque[dict[str, Any]] = deque(maxlen=max_events)
        self._seen: set[tuple[str, str]] = set()
        self._pending: dict[str, dict[str, Any]] = {}
        self._lock = threading.Lock()
        self._rehydrate_seconds = rehydrate_seconds
        self._last_rehydrate = 0.0

    # ── writing ──────────────────────────────────────────────────────────────
    def record(
        self,
        kind: str,
        role: str,
        request_id: str,
        *,
        title: str = "",
        client: str = "",
        actor: str = "",
        decision: str = "",
        amount_ht_eur: float | None = None,
        timestamp: str | None = None,
    ) -> dict[str, Any] | None:
        """kind: 'prepared' (waiting for a person), 'completed' (read-only, no decision), 'decided'."""
        key = (request_id, kind)
        event = {
            "timestamp": timestamp or datetime.now(UTC).isoformat(),
            "kind": kind,
            "role": role,
            "request_id": request_id,
            "title": (title or "")[:140],
            "client": (client or "")[:80],
            "actor": (actor or "")[:60],
            "decision": decision,
            "amount_ht_eur": amount_ht_eur,
        }
        with self._lock:
            if key in self._seen:
                return None
            self._seen.add(key)
            self._events.append(event)
            if kind == "prepared":
                self._pending[request_id] = event
            elif kind == "decided":
                self._pending.pop(request_id, None)
        return event

    def record_run(self, role: str, request_id: str, result: dict[str, Any]) -> None:
        """Called right after a workflow run: one line saying what was prepared and for whom."""
        state = result.get("state", {}) or {}
        facts = state.get("facts", {}) or {}
        draft = state.get("draft", {}) or {}
        invoice = facts.get("deterministic_invoice") or {}
        waiting = result.get("status") == "WAITING_HUMAN_APPROVAL"
        self.record(
            "prepared" if waiting else "completed",
            role,
            request_id,
            title=str(draft.get("subject_fr") or ""),
            client=str((facts.get("client_360") or {}).get("name") or state.get("client") or ""),
            amount_ht_eur=invoice.get("total_ht_eur") if role == "technician" else None,
        )

    def record_decision(self, role: str, request_id: str, decision: str, approver: str, client: str = "") -> None:
        pending = self._pending.get(request_id, {})
        self.record(
            "decided",
            role or pending.get("role", ""),
            request_id,
            title=pending.get("title", ""),
            client=client or pending.get("client", ""),
            actor=approver,
            decision=decision,
            amount_ht_eur=pending.get("amount_ht_eur"),
        )

    # ── reading ──────────────────────────────────────────────────────────────
    def _rehydrate(self) -> None:
        """Pull signed decisions back from the audit store (cheap: at most once per window)."""
        if self.persistence is None or time.monotonic() - self._last_rehydrate < self._rehydrate_seconds:
            return
        self._last_rehydrate = time.monotonic()
        try:
            audits = self.persistence.list_audits(limit=20)
        except Exception:  # noqa: BLE001 - the feed must never break the screen
            return
        for record in audits or []:
            approval = record.get("approval") or {}
            decision = str(approval.get("decision") or "")
            if decision not in DECISION_WORDS or not record.get("request_id"):
                continue
            offer = record.get("followup_offer") or {}
            report = record.get("job_report") or {}
            self.record(
                "decided",
                str(record.get("role") or ""),
                str(record["request_id"]),
                client=str(offer.get("client_name") or report.get("client_name") or record.get("client") or ""),
                actor=str(approval.get("approver") or ""),
                decision=decision,
                timestamp=str(record.get("logged_at") or "") or None,
            )

    def recent(self, limit: int = 10) -> list[dict[str, Any]]:
        self._rehydrate()
        with self._lock:
            events = sorted(self._events, key=lambda e: e["timestamp"], reverse=True)
        return events[:limit]

    def counters(self) -> dict[str, int]:
        self._rehydrate()
        with self._lock:
            decided = [e for e in self._events if e["kind"] == "decided"]
            return {
                "waiting": len(self._pending),
                "validated": sum(1 for e in decided if e["decision"] == "VALIDE"),
                "corrected": sum(1 for e in decided if e["decision"] == "CORRIGE"),
                "refused": sum(1 for e in decided if e["decision"] == "REFUSE"),
                "total": len(self._events),
            }

    def reset(self) -> None:
        with self._lock:
            self._events.clear()
            self._seen.clear()
            self._pending.clear()
            self._last_rehydrate = 0.0


def paris_clock(iso_timestamp: str) -> str:
    """'18:42' in Paris time, or '' when the timestamp cannot be read."""
    try:
        moment = datetime.fromisoformat(iso_timestamp)
    except (TypeError, ValueError):
        return ""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(_PARIS).strftime("%H:%M")


def age_words(iso_timestamp: str, now: datetime | None = None) -> str:
    """'à l'instant', 'il y a 3 min', 'il y a 2 h', or the date for older events."""
    try:
        moment = datetime.fromisoformat(iso_timestamp)
    except (TypeError, ValueError):
        return ""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    seconds = ((now or datetime.now(UTC)) - moment).total_seconds()
    if seconds < 45:
        return "à l'instant"
    if seconds < 3600:
        return f"il y a {max(1, round(seconds / 60))} min"
    if seconds < 86400:
        return f"il y a {round(seconds / 3600)} h"
    return moment.astimezone(_PARIS).strftime("%d/%m")
