"""Peers: who jarvis can act on, and the task mailbox between them.

One brain, two bodies. The desktop is this process and needs no transport.
The phone is a separate agent on another box, so work for it has to survive
the trip: it gets a task with a state, a deadline and an artifact, and the
phone collects that task from a mailbox it polls. That is the A2A shape
(agent card, task states, artifacts) with a private binding, because a phone
on mobile data cannot accept an inbound connection.

States are the A2A set. Two of them matter for us beyond bookkeeping:
INPUT_REQUIRED is the approval gate (the phone will not do something
irreversible without an answer) and FAILED is terminal, so a task that timed
out is never executed late.
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

SUBMITTED = "SUBMITTED"
WORKING = "WORKING"
INPUT_REQUIRED = "INPUT_REQUIRED"
COMPLETED = "COMPLETED"
FAILED = "FAILED"
CANCELED = "CANCELED"
REJECTED = "REJECTED"

TERMINAL = {COMPLETED, FAILED, CANCELED, REJECTED}

# Cap on how much delegation may chain. Two autonomous agents without this
# will hand work back and forth until the bill arrives.
MAX_DEPTH = 2


@dataclass
class Device:
    id: str
    label: str
    kind: str                 # "desktop" | "phone"
    capabilities: List[str] = field(default_factory=list)
    last_seen: float = 0.0
    info: Dict[str, Any] = field(default_factory=dict)

    def online(self, stale_s: float = 90.0) -> bool:
        return self.kind == "desktop" or (time.time() - self.last_seen) < stale_s

    def card(self) -> Dict[str, Any]:
        return {
            "device": self.id,
            "label": self.label,
            "kind": self.kind,
            "online": self.online(),
            "capabilities": sorted(self.capabilities),
            **({"info": self.info} if self.info else {}),
        }


class Registry:
    """Known peers, persisted so a renamed phone survives a restart."""

    def __init__(self, path: Path, desktop_label: str = "this laptop"):
        self.path = Path(path)
        self._lock = threading.Lock()
        self._devices: Dict[str, Device] = {
            "desktop": Device("desktop", desktop_label, "desktop",
                              ["screen", "click", "type", "shell", "files",
                               "browser", "model"]),
        }
        self._load()

    def _load(self) -> None:
        try:
            raw = json.loads(self.path.read_text())
        except (OSError, ValueError):
            return
        for item in raw.get("devices", []):
            try:
                device = Device(
                    id=str(item["id"]), label=str(item.get("label") or item["id"]),
                    kind=str(item.get("kind") or "phone"),
                    capabilities=list(item.get("capabilities") or []),
                    last_seen=float(item.get("last_seen") or 0.0),
                    info=dict(item.get("info") or {}),
                )
            except (KeyError, TypeError, ValueError):
                continue
            # The desktop is this process; its stored row is never authoritative.
            if device.id != "desktop":
                self._devices[device.id] = device

    def _save(self) -> None:
        rows = [d.__dict__ for d in self._devices.values() if d.id != "desktop"]
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"devices": rows}, indent=2) + "\n")
            tmp.replace(self.path)
        except OSError:
            pass  # a registry that cannot persist still works for this run

    def touch(self, device_id: str, label: str = "", kind: str = "phone",
              capabilities: Optional[List[str]] = None,
              info: Optional[Dict[str, Any]] = None) -> Device:
        with self._lock:
            device = self._devices.get(device_id)
            if device is None or device.kind == "desktop":
                device = Device(device_id, label or device_id, kind)
                self._devices[device_id] = device
            if label:
                device.label = label
            if capabilities:
                device.capabilities = list(capabilities)
            if info:
                device.info = dict(info)
            device.last_seen = time.time()
            self._save()
            return device

    def get(self, device_id: str) -> Optional[Device]:
        with self._lock:
            return self._devices.get(device_id)

    def all(self) -> List[Device]:
        with self._lock:
            return list(self._devices.values())

    def has(self, device_id: str) -> bool:
        return self.get(device_id) is not None

    def prompt_block(self) -> str:
        """One compact line per device for the model's prompt.

        The model only needs to know which body has which hands; the labels
        double as the values of the "device" field it may emit.
        """
        rows = []
        for device in self.all():
            state = "online" if device.online() else "offline"
            rows.append(f"{device.id} ({device.label}, {state}): "
                        + ", ".join(sorted(device.capabilities)[:10]))
        return " | ".join(rows)


@dataclass
class Task:
    id: str
    intent: str
    device: str
    payload: Dict[str, Any] = field(default_factory=dict)
    state: str = SUBMITTED
    created: float = field(default_factory=time.time)
    updated: float = field(default_factory=time.time)
    deadline: float = 0.0
    lineage: List[str] = field(default_factory=list)
    depth: int = 0
    result: Optional[Dict[str, Any]] = None
    question: str = ""

    def __post_init__(self) -> None:
        if not self.deadline:
            self.deadline = self.created + 120.0

    def as_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "intent": self.intent,
            "device": self.device,
            "payload": self.payload,
            "state": self.state,
            "created": round(self.created, 3),
            "updated": round(self.updated, 3),
            "deadline": round(self.deadline, 3),
            "lineage": self.lineage,
            "depth": self.depth,
            "result": self.result,
            **({"question": self.question} if self.question else {}),
        }


class TaskStore:
    """The mailbox. One condition variable, no broker.

    A phone turn blocks on `run_task` for at most the task's deadline, which
    is why the deadline is on the task and not on the HTTP client.
    """

    def __init__(self, keep: int = 200):
        self._tasks: Dict[str, Task] = {}
        self._lock = threading.Lock()
        self._changed = threading.Condition(self._lock)
        self._keep = keep

    # ---------------------------------------------------------------- lifecycle
    def submit(self, intent: str, device: str, payload: Optional[Dict[str, Any]] = None,
               deadline_s: float = 120.0, lineage: Optional[List[str]] = None,
               depth: int = 0) -> Task:
        if depth > MAX_DEPTH:
            raise ValueError(f"delegation depth {depth} exceeds {MAX_DEPTH}")
        task = Task(
            id=uuid.uuid4().hex[:12],
            intent=intent,
            device=device,
            payload=dict(payload or {}),
            deadline=time.time() + max(1.0, deadline_s),
            lineage=list(lineage or []),
            depth=depth,
        )
        with self._changed:
            self._tasks[task.id] = task
            self._prune()
            self._changed.notify_all()
        return task

    def get(self, task_id: str) -> Optional[Task]:
        with self._lock:
            return self._tasks.get(task_id)

    def expire(self) -> None:
        """Fail anything past its deadline, even if nobody is asking."""
        with self._changed:
            self._expire_locked()
            self._changed.notify_all()

    def next_for(self, device: str, wait_s: float = 0.0) -> Optional[Task]:
        """Long-poll: hand the device its next task, or wait for one.

        A task that has passed its deadline is failed here, before the phone
        can collect and execute it late.
        """
        end = time.time() + max(0.0, wait_s)
        with self._changed:
            while True:
                self._expire_locked()
                for task in self._tasks.values():
                    if task.device == device and task.state == SUBMITTED:
                        task.state = WORKING
                        task.updated = time.time()
                        return task
                remaining = end - time.time()
                if remaining <= 0:
                    return None
                self._changed.wait(min(remaining, 1.0))

    def complete(self, task_id: str, state: str = COMPLETED,
                 result: Optional[Dict[str, Any]] = None,
                 question: str = "") -> Optional[Task]:
        with self._changed:
            task = self._tasks.get(task_id)
            if task is None or task.state in TERMINAL:
                return task
            task.state = state if state in (COMPLETED, FAILED, REJECTED,
                                            INPUT_REQUIRED) else COMPLETED
            task.result = result
            task.question = question
            task.updated = time.time()
            self._changed.notify_all()
            return task

    def resolve(self, task_id: str, answer: Any) -> Optional[Task]:
        """Answer an INPUT_REQUIRED task and let the device run it again."""
        with self._changed:
            task = self._tasks.get(task_id)
            if task is None or task.state != INPUT_REQUIRED:
                return task
            task.payload = {**task.payload, "answer": answer}
            task.state = SUBMITTED
            task.question = ""
            task.updated = time.time()
            self._changed.notify_all()
            return task

    def cancel(self, task_id: str) -> Optional[Task]:
        with self._changed:
            task = self._tasks.get(task_id)
            if task is None:
                return None
            if task.state not in TERMINAL:
                task.state = CANCELED
                task.updated = time.time()
                self._changed.notify_all()
            return task

    def wait(self, task_id: str, timeout_s: float) -> Optional[Task]:
        end = time.time() + max(0.0, timeout_s)
        with self._changed:
            while True:
                task = self._tasks.get(task_id)
                if task is None:
                    return None
                if task.state in TERMINAL or task.state == INPUT_REQUIRED:
                    return task
                remaining = end - time.time()
                self._expire_locked()
                if remaining <= 0:
                    return task
                self._changed.wait(min(remaining, 1.0))

    def pending(self, device: str) -> List[Task]:
        with self._lock:
            return [t for t in self._tasks.values()
                    if t.device == device and t.state not in TERMINAL]

    # ------------------------------------------------------------------ helpers
    def _expire_locked(self) -> None:
        now = time.time()
        for task in self._tasks.values():
            if task.state in (SUBMITTED, WORKING) and now > task.deadline:
                task.state = FAILED
                task.updated = now
                task.result = {"ok": False, "error": "deadline passed"}

    def _prune(self) -> None:
        if len(self._tasks) <= self._keep:
            return
        done = sorted((t for t in self._tasks.values() if t.state in TERMINAL),
                      key=lambda t: t.updated)
        for task in done[:len(self._tasks) - self._keep]:
            self._tasks.pop(task.id, None)


class DeviceLink:
    """How the model's actions reach another box.

    The Executor calls this for any action whose "device" is not the desktop;
    it blocks for the result so a turn can still speak about what happened.
    """

    def __init__(self, registry: Registry, tasks: TaskStore,
                 max_depth: int = MAX_DEPTH, timeout_s: float = 25.0):
        self.registry = registry
        self.tasks = tasks
        self.max_depth = max_depth
        self.timeout_s = timeout_s

    def has(self, device_id: str) -> bool:
        device = self.registry.get(device_id)
        return bool(device and device.id != "desktop")

    def run(self, device_id: str, action: Dict[str, Any], kind: str = "",
            timeout_s: Optional[float] = None, lineage: Optional[List[str]] = None,
            depth: int = 0) -> str:
        timeout_s = float(timeout_s or self.timeout_s)
        device = self.registry.get(device_id)
        if device is None:
            return f"no device named {device_id!r}"
        if not device.online():
            return f"{device_id} is offline (last seen {int(time.time() - device.last_seen)}s ago)"
        if depth > self.max_depth:
            return f"refused: delegation depth {depth} > {self.max_depth}"
        kind = kind or str(action.get("type") or "exec")
        task = self.tasks.submit(kind, device_id, {"action": action},
                                 deadline_s=timeout_s, lineage=lineage, depth=depth)
        done = self.tasks.wait(task.id, timeout_s + 5.0)
        if done is None or done.state not in TERMINAL:
            return f"{device_id} did not answer {kind} in {int(timeout_s)}s"
        if done.state != COMPLETED:
            reason = (done.result or {}).get("error") or done.question or done.state.lower()
            return f"{device_id}: {kind} {done.state.lower()} ({reason})"
        result = done.result or {}
        detail = result.get("detail") or result.get("text") or f"{kind} ok"
        return f"{device_id}: {detail}"
