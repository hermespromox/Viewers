from __future__ import annotations

import asyncio
from collections import defaultdict
from copy import deepcopy
from datetime import datetime, timezone
from threading import RLock
from uuid import uuid4

from .schemas import Coverage, Event, Finding, FindingCreate, SessionStart, SessionState


class NotFound(KeyError):
    pass


class Conflict(RuntimeError):
    pass


class MemoryStore:
    """Thread-safe in-process MVP store; events make state transitions replayable."""

    def __init__(self) -> None:
        self._sessions: dict[str, SessionState] = {}
        self._findings: dict[str, dict[str, Finding]] = defaultdict(dict)
        self._events: dict[str, list[Event]] = defaultdict(list)
        self._subscribers: dict[str, set[asyncio.Queue[Event]]] = defaultdict(set)
        self._review_owners: dict[str, str] = {}
        self._image_bytes: dict[str, int] = defaultdict(int)
        self._lock = RLock()

    def create_session(self, request: SessionStart) -> SessionState:
        with self._lock:
            session = SessionState(id=str(uuid4()), study_id=request.study_id, coverage=Coverage())
            self._sessions[session.id] = session
            self.append_event(session.id, "session.started", {"study_id": request.study_id})
            return deepcopy(session)

    def get_session(self, session_id: str) -> SessionState:
        with self._lock:
            if session_id not in self._sessions:
                raise NotFound(session_id)
            return deepcopy(self._sessions[session_id])

    def stop_session(self, session_id: str) -> SessionState:
        with self._lock:
            session = self._active(session_id)
            session.status = "stopped"
            session.updated_at = datetime.now(timezone.utc)
            self.append_event(session_id, "session.stopped", {})
            return deepcopy(session)

    def finish_session(self, session_id: str, summary: str) -> SessionState:
        with self._lock:
            session = self._active(session_id)
            session.status = "finished"
            session.memory.append({"kind": "summary", "summary": summary})
            session.updated_at = datetime.now(timezone.utc)
            self.append_event(session_id, "session.finished", {"summary": summary})
            return deepcopy(session)

    def remember_tool_result(self, session_id: str, call_id: str, name: str, result: dict) -> None:
        with self._lock:
            session = self._active(session_id)
            session.memory.append({"kind": "tool_result", "call_id": call_id, "name": name, "result": result})
            session.updated_at = datetime.now(timezone.utc)

    def update_finding(self, session_id: str, finding_id: str, label=None, geometry=None) -> Finding:
        with self._lock:
            self._finding_mutable(session_id)
            try:
                finding = self._findings[session_id][finding_id]
            except KeyError as exc:
                raise NotFound(finding_id) from exc
            if label is not None:
                finding.label = label
            if geometry is not None:
                finding.geometry = geometry
            finding.updated_at = datetime.now(timezone.utc)
            self.append_event(session_id, "finding.updated", {"finding": finding.model_dump(mode="json")})
            return deepcopy(finding)

    def discard_finding(self, session_id: str, finding_id: str) -> None:
        with self._lock:
            self._active(session_id)
            if self._findings[session_id].pop(finding_id, None) is None:
                raise NotFound(finding_id)
            self.append_event(session_id, "finding.discarded", {"finding_id": finding_id})

    def _active(self, session_id: str) -> SessionState:
        if session_id not in self._sessions:
            raise NotFound(session_id)
        session = self._sessions[session_id]
        if session.status != "active":
            raise Conflict("session is not active")
        return session

    def _finding_mutable(self, session_id: str) -> SessionState:
        if session_id not in self._sessions:
            raise NotFound(session_id)
        session = self._sessions[session_id]
        if session.status == "stopped":
            raise Conflict("session is stopped")
        return session

    def claim_review(self, session_id: str) -> str:
        """Atomically claim the one review runtime permitted for a session."""
        with self._lock:
            self._active(session_id)
            if session_id in self._review_owners:
                raise Conflict("review is already running")
            owner = str(uuid4())
            self._review_owners[session_id] = owner
            return owner

    def release_review(self, session_id: str, owner: str) -> None:
        with self._lock:
            if self._review_owners.get(session_id) == owner:
                self._review_owners.pop(session_id, None)

    def reserve_image_bytes(self, session_id: str, amount: int, maximum: int) -> None:
        with self._lock:
            self._active(session_id)
            if amount < 0 or amount > maximum:
                raise Conflict("aggregate image payload is too large")
            if self._image_bytes[session_id] + amount > maximum:
                raise Conflict("session image byte budget exceeded")
            self._image_bytes[session_id] += amount

    def add_finding(self, session_id: str, request: FindingCreate) -> Finding:
        with self._lock:
            self._active(session_id)
            finding = Finding(id=str(uuid4()), session_id=session_id, **request.model_dump())
            self._findings[session_id][finding.id] = finding
            self.append_event(session_id, "finding.created", {"finding": finding.model_dump(mode="json")})
            return deepcopy(finding)

    def list_findings(self, session_id: str) -> list[Finding]:
        self.get_session(session_id)
        with self._lock:
            return deepcopy(list(self._findings[session_id].values()))

    def transition_finding(self, session_id: str, finding_id: str, status: str | None = None, note: str | None = None) -> Finding:
        with self._lock:
            self._finding_mutable(session_id)
            try:
                finding = self._findings[session_id][finding_id]
            except KeyError as exc:
                raise NotFound(finding_id) from exc
            event_type = "finding.reviewed"
            if status is not None:
                finding.status = status  # type: ignore[assignment]
                event_type = f"finding.{status}"
            if note is not None:
                finding.review_note = note
            finding.updated_at = datetime.now(timezone.utc)
            self.append_event(session_id, event_type, {"finding": finding.model_dump(mode="json")})
            return deepcopy(finding)

    def observe(self, session_id: str, image_id: str) -> Event:
        with self._lock:
            session = self._active(session_id)
            if image_id not in session.coverage.observed_images:
                session.coverage.observed_images.append(image_id)
            session.memory.append({"kind": "observation", "image_id": image_id})
            session.updated_at = datetime.now(timezone.utc)
            return self.append_event(session_id, "coverage.updated", {"image_id": image_id})

    def observe_range(self, session_id: str, start: int, end: int) -> Event:
        with self._lock:
            session = self._active(session_id)
            item = (start, end)
            if item not in session.coverage.observed_ranges:
                session.coverage.observed_ranges.append(item)
            session.memory.append({"kind": "observation_range", "start": start, "end": end})
            session.updated_at = datetime.now(timezone.utc)
            return self.append_event(session_id, "coverage.updated", {"start": start, "end": end})

    def append_event(self, session_id: str, event_type: str, data: dict) -> Event:
        with self._lock:
            event = Event(sequence=len(self._events[session_id]) + 1, session_id=session_id, type=event_type, data=data)
            self._events[session_id].append(event)
            for queue in tuple(self._subscribers[session_id]):
                try:
                    queue.put_nowait(deepcopy(event))
                except asyncio.QueueFull:
                    pass
            return deepcopy(event)

    def events(self, session_id: str, after: int = 0) -> list[Event]:
        self.get_session(session_id)
        with self._lock:
            return deepcopy([event for event in self._events[session_id] if event.sequence > after])

    def subscribe(self, session_id: str) -> asyncio.Queue[Event]:
        self.get_session(session_id)
        queue: asyncio.Queue[Event] = asyncio.Queue(maxsize=100)
        self._subscribers[session_id].add(queue)
        return queue

    def unsubscribe(self, session_id: str, queue: asyncio.Queue[Event]) -> None:
        self._subscribers[session_id].discard(queue)
