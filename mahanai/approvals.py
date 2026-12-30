"""Action-approval queue shared by the terminal agent and the local web UI.

The gateway (``mahanai --server``) hosts an :class:`ApprovalQueue`. A terminal
agent started with ``--approval-url http://127.0.0.1:8080`` (or
``MAHANAI_APPROVAL_URL``) submits proposed file edits and shell commands and
blocks until a human clicks Approve/Deny in the browser. If the gateway cannot be
reached the agent silently falls back to the normal terminal prompt, so approvals
are never skipped.
"""
from __future__ import annotations

import difflib
import os
import threading
import time
import uuid
from typing import Any

import httpx

PENDING, APPROVED, DENIED, EXPIRED = "pending", "approved", "denied", "expired"
_MAX_TEXT = 400_000  # per side; larger proposals are rejected as a safety/DoS limit


def side_by_side(old: str, new: str, context: int = 3) -> list[dict[str, Any]]:
    """Aligned rows for a side-by-side diff.

    Each row: ``{"t": "eq|add|del|chg|skip", "l": str|None, "r": str|None,
    "ln": int|None, "rn": int|None}``. Long unchanged runs collapse into a
    single ``skip`` row so the view stays compact.
    """
    a, b = old.splitlines(), new.splitlines()
    rows: list[dict[str, Any]] = []
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            n = i2 - i1
            head = context if (i1 > 0 or j1 > 0) else 0  # context after a previous change
            tail = context if (i2 < len(a) or j2 < len(b)) else 0  # context before the next one

            def _eq(k: int) -> dict[str, Any]:
                return {"t": "eq", "l": a[i1 + k], "r": b[j1 + k], "ln": i1 + k + 1, "rn": j1 + k + 1}

            if (head == 0 and tail == 0) or n <= head + tail + 1:
                rows += [_eq(k) for k in range(n)]
            else:
                rows += [_eq(k) for k in range(head)]
                rows.append({"t": "skip", "l": None, "r": None, "ln": None, "rn": None, "n": n - head - tail})
                rows += [_eq(k) for k in range(n - tail, n)]
            continue
        n_l, n_r = i2 - i1, j2 - j1
        for k in range(max(n_l, n_r)):
            left = a[i1 + k] if k < n_l else None
            right = b[j1 + k] if k < n_r else None
            kind = "chg" if (left is not None and right is not None) else ("del" if left is not None else "add")
            rows.append({
                "t": kind, "l": left, "r": right,
                "ln": i1 + k + 1 if left is not None else None,
                "rn": j1 + k + 1 if right is not None else None,
            })
    return rows


class ApprovalQueue:
    """Thread-safe in-memory approval queue (nothing is persisted)."""

    def __init__(self, max_items: int = 200) -> None:
        self._items: dict[str, dict[str, Any]] = {}
        self._order: list[str] = []
        self._cond = threading.Condition()
        self._max = max_items

    def submit(self, kind: str, *, title: str = "", path: str = "", old: str = "",
               new: str = "", command: str = "", cwd: str = "") -> str:
        if kind not in ("file_edit", "shell"):
            raise ValueError("kind must be 'file_edit' or 'shell'")
        if len(old) > _MAX_TEXT or len(new) > _MAX_TEXT or len(command) > 20_000:
            raise ValueError("proposal too large")
        item: dict[str, Any] = {
            "id": uuid.uuid4().hex[:12], "kind": kind, "status": PENDING,
            "title": title or (path if kind == "file_edit" else command[:80]),
            "path": path, "command": command, "cwd": cwd,
            "created": time.time(), "decided": None, "note": "",
        }
        if kind == "file_edit":
            item["rows"] = side_by_side(old, new)
            item["added"] = sum(1 for r in item["rows"] if r["t"] in ("add", "chg"))
            item["removed"] = sum(1 for r in item["rows"] if r["t"] in ("del", "chg"))
        with self._cond:
            self._items[item["id"]] = item
            self._order.append(item["id"])
            while len(self._order) > self._max:
                self._items.pop(self._order.pop(0), None)
            self._cond.notify_all()
        return item["id"]

    def get(self, item_id: str) -> dict[str, Any] | None:
        with self._cond:
            it = self._items.get(item_id)
            return dict(it) if it else None

    def list(self) -> dict[str, list[dict[str, Any]]]:
        with self._cond:
            items = [dict(self._items[i]) for i in self._order if i in self._items]
        return {
            "pending": [i for i in items if i["status"] == PENDING],
            "history": [i for i in reversed(items) if i["status"] != PENDING][:30],
        }

    def decide(self, item_id: str, approve: bool, note: str = "") -> bool:
        """Record a decision. Returns False if unknown or already decided."""
        with self._cond:
            it = self._items.get(item_id)
            if not it or it["status"] != PENDING:
                return False
            it["status"] = APPROVED if approve else DENIED
            it["decided"] = time.time()
            it["note"] = note[:500]
            self._cond.notify_all()
            return True

    def wait(self, item_id: str, timeout: float) -> str:
        """Block until decided (or *timeout*); returns the current status."""
        deadline = time.monotonic() + timeout
        with self._cond:
            while True:
                it = self._items.get(item_id)
                if it is None:
                    return EXPIRED
                if it["status"] != PENDING:
                    return it["status"]
                left = deadline - time.monotonic()
                if left <= 0:
                    return PENDING
                self._cond.wait(left)


# ── Agent-side client ─────────────────────────────────────────────────────────

def approval_url() -> str:
    return os.environ.get("MAHANAI_APPROVAL_URL", "").strip().rstrip("/")


def remote_decide(
    kind: str, *, title: str = "", path: str = "", old: str = "", new: str = "",
    command: str = "", cwd: str = "", timeout: float = 300.0,
) -> tuple[bool, str] | None:
    """Ask the web UI to approve a proposal.

    Returns ``(approved, note)``, or ``None`` if no gateway is configured or it is
    unreachable (caller must then use the terminal prompt). A timeout counts as a
    denial: nothing runs unattended.
    """
    base = approval_url()
    if not base:
        return None
    headers = {}
    key = os.environ.get("MAHANAI_APPROVAL_KEY", "")
    if key:
        headers["Authorization"] = f"Bearer {key}"
    try:
        with httpx.Client(timeout=35.0, headers=headers) as http:
            r = http.post(base + "/api/approvals", json={
                "kind": kind, "title": title, "path": path, "old": old, "new": new,
                "command": command, "cwd": cwd,
            })
            r.raise_for_status()
            item_id = r.json()["id"]
            print(f"  Waiting for approval in the web UI: {base}/  (Ctrl+C to cancel)", flush=True)
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                st = http.get(f"{base}/api/approvals/{item_id}", params={"wait": 25}).json()
                if st["status"] == APPROVED:
                    return True, ""
                if st["status"] == DENIED:
                    return False, st.get("note") or "Denied in the web UI."
        return False, "Approval timed out."
    except (httpx.HTTPError, KeyError, ValueError):
        return None
