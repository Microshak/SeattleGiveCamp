"""Stored plans and the assistant's one audit row (PRD 54 §5).

The nine collections have no ``assistant`` collection, so a plan is a
``settings`` document under ``assistant_plan:<id>`` — the same precedent the
list record (``list:<id>``) and the template record (``template:<id>``) use.
It carries the steps, the route they were planned for, the display copy and,
once applied, the inverse plan the Undo button runs.

The routes depend on :func:`get_plan_store` and :func:`get_audit_log`, so tests
inject in-memory fakes and never open a connection.
"""

from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from sgc.repo import runs as runs_repo
from sgc.repo import settings as settings_repo

#: The settings key a plan lives under.
PLAN_KEY_PREFIX = "assistant_plan:"

#: Plan ids are the URL-safe hex :func:`new_plan_id` writes; anything else is
#: not looked up, so a caller cannot address an arbitrary settings document.
PLAN_ID_RE = re.compile(r"^[a-f0-9]{16,64}$")


def new_plan_id() -> str:
    """A fresh, unguessable plan id."""
    return uuid.uuid4().hex


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def valid_plan_id(plan_id: Any) -> bool:
    return bool(PLAN_ID_RE.match(str(plan_id or "").strip()))


class PlanStore:
    """Read and write the ``settings`` documents that hold the plans."""

    def get(self, plan_id: str) -> Optional[dict[str, Any]]:
        clean = str(plan_id or "").strip()
        if not valid_plan_id(clean):
            return None
        value = settings_repo.get_setting(f"{PLAN_KEY_PREFIX}{clean}")
        if not isinstance(value, dict):
            return None
        plan = dict(value)
        plan.setdefault("id", clean)
        return plan

    def save(self, plan: dict[str, Any]) -> dict[str, Any]:
        clean = str(plan.get("id") or "").strip()
        if not valid_plan_id(clean):
            raise ValueError("A plan needs an id from new_plan_id().")
        document = dict(plan)
        document.setdefault("created_at", _now())
        settings_repo.set_setting(f"{PLAN_KEY_PREFIX}{clean}", document)
        return document

    def update(self, plan_id: str, **values: Any) -> Optional[dict[str, Any]]:
        plan = self.get(plan_id)
        if plan is None:
            return None
        plan.update(values)
        plan["updated_at"] = _now()
        settings_repo.set_setting(f"{PLAN_KEY_PREFIX}{plan['id']}", plan)
        return plan


class AuditLog:
    """One ``runs`` row per applied plan (and one per undo)."""

    def record(
        self,
        kind: str,
        params: dict[str, Any],
        counts: dict[str, Any],
        error: Optional[str] = None,
    ) -> str:
        run_id = runs_repo.start_run(kind, params)
        runs_repo.finish_run(
            run_id,
            "failed" if error else "ok",
            counts=counts,
            error=error,
        )
        return str(run_id)


def get_plan_store() -> PlanStore:
    return PlanStore()


def get_audit_log() -> AuditLog:
    return AuditLog()


__all__ = [
    "AuditLog",
    "PLAN_ID_RE",
    "PLAN_KEY_PREFIX",
    "PlanStore",
    "get_audit_log",
    "get_plan_store",
    "new_plan_id",
    "valid_plan_id",
]
