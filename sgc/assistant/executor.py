"""Apply and undo a plan through the console's own HTTP routes (PRD 54 §6.4).

The assistant is not a second data path.  Every write in this module is an HTTP
request to the running app, sent through :class:`httpx.ASGITransport` so the
routes, their validation, their ``runs`` audit rows and their redirects are the
real ones a person's browser hits.  The transport is in-process: nothing goes
over the network and nothing is sent to anyone.

Three rules hold here:

``path_allowed``
    before every request, so an op cannot reach a part of the app its section
    does not own (PRD 54 §7.9);
``guards.ensure_op_allowed``
    before every step, so a forbidden op in a stored plan is refused even if it
    somehow got past the ask route;
inverses
    each executed op returns the operation that reverses it (or nothing, when
    the app has no route for that reversal).  :meth:`Executor.undo` runs them in
    reverse order and stops at the first failure, naming it.
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping, Optional
from urllib.parse import quote

import httpx

from sgc import pipeline
from sgc.assistant import guards, ops
from sgc.normalize import slugify

class StepError(RuntimeError):
    """One op's request was refused or failed.

    ``status`` is the HTTP status the app returned (``0`` for a transport
    failure) and ``inverse`` carries the part of the op that did happen, so the
    plan's undo plan stays truthful even after a half-applied step.
    """

    def __init__(
        self,
        message: str,
        *,
        status: int = 0,
        code: str = "",
        inverse: Optional[list[dict[str, Any]]] = None,
    ) -> None:
        self.status = status
        self.code = code
        self.inverse = inverse or []
        super().__init__(message)


def _error_detail(response: httpx.Response) -> str:
    """The app's own sentence for a refusal, never a traceback."""
    try:
        body = response.json()
    except ValueError:
        body = None
    if isinstance(body, Mapping):
        text = str(body.get("error") or "").strip()
        if text:
            return text
    return f"The app refused this change (HTTP {response.status_code})."


def _campaign_ref(step: Mapping[str, Any]) -> str:
    return str(step.get("campaign") or "").strip()


class Executor:
    """Run one plan, then its inverse, against the app the request came to."""

    def __init__(
        self,
        app: Any,
        *,
        store: Any = None,
        section: str = "",
        route: str = "",
    ) -> None:
        self.app = app
        self.store = store
        self.section = section
        self.route = route
        self._client: Optional[httpx.AsyncClient] = None

    async def __aenter__(self) -> "Executor":
        transport = httpx.ASGITransport(app=self.app)
        self._client = httpx.AsyncClient(
            transport=transport,
            base_url="http://127.0.0.1",
            timeout=30.0,
            follow_redirects=False,
        )
        return self

    async def __aexit__(self, *exc_info: Any) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    # -- the transport ----------------------------------------------------

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: Optional[Mapping[str, Any]] = None,
        json_body: Optional[Mapping[str, Any]] = None,
        form: Any = None,
    ) -> httpx.Response:
        """One internal request, refused here when the path is out of scope."""
        guards.assert_path(self.section, path)
        assert self._client is not None  # __aenter__ owns the client
        try:
            response = await self._client.request(
                method,
                path,
                params=dict(params or {}),
                json=dict(json_body) if json_body is not None else None,
                data=form,
                headers={"accept": "application/json"},
            )
        except httpx.HTTPError as exc:  # pragma: no cover - transport failure
            raise StepError(f"The console did not answer: {exc}") from None
        if response.status_code >= 400:
            raise StepError(
                _error_detail(response), status=response.status_code
            )
        return response

    @staticmethod
    def _json(response: httpx.Response) -> dict[str, Any]:
        if not response.headers.get("content-type", "").startswith(
            "application/json"
        ):
            return {}
        try:
            body = response.json()
        except ValueError:
            return {}
        return dict(body) if isinstance(body, dict) else {}

    # -- reading the source list (read-only) ------------------------------

    def _source_members(self, slug: str) -> list[dict[str, str]]:
        """The member references on the source campaign's materialised list."""
        if self.store is None or not slug:
            return []
        found: list[Any] = []
        try:
            card = self.store.get(slug) or {}
        except Exception:
            card = {}
        found = list(card.get("members") or [])
        if not found:
            try:
                view = self.store.audience(slug) or {}
            except Exception:
                view = {}
            found = list(view.get("rows") or [])
        return [
            {"kind": str(row.get("kind") or "person"), "id": str(row["id"])}
            for row in found
            if isinstance(row, Mapping) and row.get("id") not in (None, "")
        ]

    # -- apply ------------------------------------------------------------

    async def apply(self, steps: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
        """Run the plan in order; stop at the first failed op."""
        plan = [dict(step) for step in steps]
        planned_slug = next(
            (
                str(step.get("slug") or slugify(step.get("name") or ""))
                for step in plan
                if step.get("op") == "create_campaign"
            ),
            "",
        )
        created_slug = ""
        results: list[dict[str, Any]] = []
        inverse: list[dict[str, Any]] = []
        facts: dict[str, Any] = {}
        for raw in plan:
            step = dict(raw)
            if created_slug and _campaign_ref(step) in ("", planned_slug):
                step["campaign"] = created_slug
            try:
                result, undo = await self._execute(step, facts)
            except StepError as exc:
                inverse.extend(exc.inverse)
                results.append(
                    {
                        "op": str(step.get("op") or ""),
                        "summary": str(step.get("summary") or ""),
                        "ok": False,
                        "message": str(exc),
                    }
                )
                return {
                    "ok": False,
                    "status": "failed",
                    "results": results,
                    "inverse": inverse,
                    "facts": facts,
                    "message": (
                        f"Stopped at \u201c{step.get('summary') or step.get('op')}\u201d: "
                        f"{exc}"
                    ),
                }
            inverse.extend(undo)
            results.append(result)
            if step.get("op") == "create_campaign":
                created_slug = str(result.get("campaign") or planned_slug)
        card = self._card(facts, plan)
        return {
            "ok": True,
            "status": "ok",
            "results": results,
            "inverse": inverse,
            "facts": facts,
            "card": card,
            "campaign": card.get("campaign"),
            "undo": bool(inverse),
            "note": self._undo_note(inverse),
            "message": self._done_message(facts, plan),
        }

    async def _execute(
        self, step: Mapping[str, Any], facts: dict[str, Any]
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """One op: issue its request(s), return the result and its inverse."""
        name = guards.ensure_op_allowed(step.get("op"))
        handler = getattr(self, f"_op_{name}", None)
        if handler is None:  # pragma: no cover - every allowed op has a handler
            raise StepError(f"{name} has no executor.", code="unknown_op")
        return await handler(dict(step), facts)

    # -- one handler per allowed op ---------------------------------------

    async def _op_create_campaign(
        self, step: dict[str, Any], facts: dict[str, Any]
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        body: dict[str, Any] = {
            "name": step.get("name"),
            "kind": step.get("kind"),
        }
        for key in ("slug", "year", "list_id", "list_name", "audience"):
            value = step.get(key)
            if value not in (None, "", []):
                body[key] = value
        response = await self._request("POST", "/campaigns", json_body=body)
        payload = self._json(response).get("campaign") or {}
        slug = str(payload.get("slug") or body.get("slug") or slugify(str(body["name"])))
        name = str(payload.get("name") or body.get("name") or slug)
        facts["created"] = {"slug": slug, "name": name}
        result = {
            "op": "create_campaign",
            "summary": str(step.get("summary") or ""),
            "ok": True,
            "message": f"Created \u201c{name}\u201d as a draft",
            "campaign": slug,
        }
        inverse = [
            ops.make(
                "delete_campaign",
                summary=f"Delete \u201c{name}\u201d",
                detail="The campaign this plan created. Its list and template stay.",
                campaign=slug,
                sends=0,
                list_name="",
                list_people=0,
                template_name="",
            )
        ]
        return result, inverse

    async def _op_copy_list_from(
        self, step: dict[str, Any], facts: dict[str, Any]
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        target = _campaign_ref(step)
        source = str(step.get("source") or "")
        members = [
            member
            for member in step.get("members") or []
            if isinstance(member, Mapping) and member.get("id") not in (None, "")
        ]
        if not members:
            members = self._source_members(source)
        added: list[dict[str, Any]] = []
        already = 0
        for member in members:
            try:
                await self._request(
                    "POST",
                    f"/campaigns/{quote(target, safe='')}/audience/add",
                    form={
                        "kind": str(member.get("kind") or "person"),
                        "member_id": str(member["id"]),
                    },
                )
            except StepError as exc:
                if exc.status == 409:  # already on the list: the copy is idempotent
                    already += 1
                    continue
                raise StepError(
                    str(exc),
                    status=exc.status,
                    code=exc.code,
                    inverse=[self._remove_inverse(target, added)],
                ) from None
            added.append(dict(member))
        facts["people"] = len(added)
        message = f"Copied {len(added)} people"
        if already:
            message += f" ({already} were already on the list)"
        result = {
            "op": "copy_list_from",
            "summary": str(step.get("summary") or ""),
            "ok": True,
            "message": message,
            "people": len(added),
        }
        inverse = [self._remove_inverse(target, added)] if added else []
        return result, inverse

    @staticmethod
    def _remove_inverse(
        campaign: str, members: Iterable[Mapping[str, Any]]
    ) -> dict[str, Any]:
        people = [
            {
                "kind": str(member.get("kind") or "person"),
                "id": str(member["id"]),
                "name": str(member.get("name") or ""),
            }
            for member in members
            if isinstance(member, Mapping) and member.get("id") not in (None, "")
        ]
        return ops.make(
            "remove_people",
            summary=f"Remove {len(people)} copied people",
            detail="Only the references this plan added to the campaign's list.",
            campaign=campaign,
            people=people,
        )

    async def _op_copy_template_from(
        self, step: dict[str, Any], facts: dict[str, Any]
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        template = quote(str(step.get("template") or ""), safe="")
        await self._request(
            "POST",
            f"/templates/{template}/duplicate",
            form={"campaign": _campaign_ref(step)},
        )
        name = str(step.get("name") or step.get("template") or "")
        facts["template"] = name
        result = {
            "op": "copy_template_from",
            "summary": str(step.get("summary") or ""),
            "ok": True,
            "message": f"Copied the template \u201c{name}\u201d",
        }
        # A template is a file in GMailer/email and the console has no route
        # that deletes one, so undo leaves the copy in place and says so.
        return result, []

    async def _op_set_delivery(
        self, step: dict[str, Any], facts: dict[str, Any]
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        body: dict[str, Any] = {
            "interval_seconds": step.get("interval_seconds"),
            "window_start": step.get("window_start"),
            "window_end": step.get("window_end"),
        }
        if step.get("start_at"):
            body["start_at"] = step.get("start_at")
        await self._request(
            "POST",
            f"/campaigns/{quote(_campaign_ref(step), safe='')}/delivery",
            json_body=body,
        )
        seconds = int(step.get("interval_seconds") or 0)
        facts["interval"] = seconds
        facts["campaign"] = _campaign_ref(step)
        result = {
            "op": "set_delivery",
            "summary": str(step.get("summary") or ""),
            "ok": True,
            "message": f"Saved {pipeline.human_interval(seconds)} as the pace",
        }
        previous = step.get("previous")
        inverse: list[dict[str, Any]] = []
        if isinstance(previous, Mapping) and previous.get("interval_seconds"):
            inverse.append(
                ops.make(
                    "set_delivery",
                    summary="Restore the previous pace",
                    detail="The pace this plan replaced.",
                    campaign=_campaign_ref(step),
                    interval_seconds=previous.get("interval_seconds"),
                    window_start=previous.get("window_start"),
                    window_end=previous.get("window_end"),
                    start_at=previous.get("start_at") or "",
                )
            )
        return result, inverse

    async def _op_rename_campaign(
        self, step: dict[str, Any], facts: dict[str, Any]
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        campaign = _campaign_ref(step)
        name = str(step.get("name") or "")
        await self._request(
            "POST",
            f"/campaigns/{quote(campaign, safe='')}/rename",
            json_body={"name": name},
        )
        facts["renamed"] = name
        facts["campaign"] = campaign
        result = {
            "op": "rename_campaign",
            "summary": str(step.get("summary") or ""),
            "ok": True,
            "message": f"Renamed the campaign to \u201c{name}\u201d",
            "campaign": campaign,
        }
        previous = str(step.get("previous_name") or "")
        inverse: list[dict[str, Any]] = []
        if previous:
            inverse.append(
                ops.make(
                    "rename_campaign",
                    summary=f"Rename back to \u201c{previous}\u201d",
                    detail="The name this plan replaced.",
                    campaign=campaign,
                    name=previous,
                )
            )
        return result, inverse

    async def _op_duplicate_campaign(
        self, step: dict[str, Any], facts: dict[str, Any]
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        source = str(step.get("source") or "")
        response = await self._request(
            "POST", f"/campaigns/{quote(source, safe='')}/duplicate"
        )
        payload = self._json(response)
        slug = str(payload.get("slug") or "")
        if not slug:
            raise StepError("The duplicate was created but the app did not name it.")
        facts["created"] = {"slug": slug, "name": slug}
        result = {
            "op": "duplicate_campaign",
            "summary": str(step.get("summary") or ""),
            "ok": True,
            "message": f"Duplicated the campaign as a draft ({slug})" if slug else "Duplicated",
            "campaign": slug,
        }
        inverse = [
            ops.make(
                "delete_campaign",
                summary="Delete the duplicate",
                detail="The draft this plan created. The source is untouched.",
                campaign=slug,
                sends=0,
                list_name="",
                list_people=0,
                template_name="",
            )
        ]
        return result, inverse

    async def _op_delete_campaign(
        self, step: dict[str, Any], facts: dict[str, Any]
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        campaign = _campaign_ref(step)
        response = await self._request(
            "POST",
            f"/campaigns/{quote(campaign, safe='')}/delete",
            params={"confirm": "1"},
        )
        payload = self._json(response)
        facts["deleted"] = {
            "slug": campaign,
            "name": str(payload.get("name") or step.get("summary") or campaign),
            "sends": int(payload.get("sends") or step.get("sends") or 0),
        }
        result = {
            "op": "delete_campaign",
            "summary": str(step.get("summary") or ""),
            "ok": True,
            "message": "Deleted the campaign and its send records",
        }
        # A delete is permanent: the console has no restore route, so undo
        # offers nothing rather than pretending.
        return result, []

    async def _op_add_people(
        self, step: dict[str, Any], facts: dict[str, Any]
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        target = _campaign_ref(step)
        people = [
            person
            for person in step.get("people") or []
            if isinstance(person, Mapping) and person.get("id") not in (None, "")
        ]
        added: list[dict[str, Any]] = []
        for person in people:
            try:
                await self._request(
                    "POST",
                    f"/campaigns/{quote(target, safe='')}/audience/add",
                    form={
                        "kind": str(person.get("kind") or "person"),
                        "member_id": str(person["id"]),
                    },
                )
            except StepError as exc:
                if exc.status == 409:
                    continue
                raise StepError(
                    str(exc),
                    status=exc.status,
                    code=exc.code,
                    inverse=[self._remove_inverse(target, added)],
                ) from None
            added.append(dict(person))
        facts["people"] = len(added)
        result = {
            "op": "add_people",
            "summary": str(step.get("summary") or ""),
            "ok": True,
            "message": f"Added {len(added)} people to the list",
        }
        inverse = [self._remove_inverse(target, added)] if added else []
        return result, inverse

    async def _op_remove_people(
        self, step: dict[str, Any], facts: dict[str, Any]
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        target = _campaign_ref(step)
        people = [
            person
            for person in step.get("people") or []
            if isinstance(person, Mapping) and person.get("id") not in (None, "")
        ]
        ids = [str(person["id"]) for person in people]
        if not ids:
            raise StepError("No people were named to remove.", code="missing_param")
        await self._request(
            "POST",
            f"/campaigns/{quote(target, safe='')}/audience/remove",
            form={"ids": ids},
        )
        result = {
            "op": "remove_people",
            "summary": str(step.get("summary") or ""),
            "ok": True,
            "message": f"Removed {len(ids)} people from the list",
        }
        inverse = [
            ops.make(
                "add_people",
                summary=f"Add {len(people)} people back",
                detail="The references this plan removed.",
                campaign=target,
                people=people,
            )
        ]
        return result, inverse

    # -- undo -------------------------------------------------------------

    async def undo(self, steps: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
        """Run the inverse in reverse order; stop at the first failure."""
        plan = [dict(step) for step in steps if isinstance(step, Mapping)]
        results: list[dict[str, Any]] = []
        for step in reversed(plan):
            try:
                result, _ = await self._execute(step, {})
            except StepError as exc:
                results.append(
                    {
                        "op": str(step.get("op") or ""),
                        "summary": str(step.get("summary") or ""),
                        "ok": False,
                        "message": str(exc),
                    }
                )
                return {
                    "ok": False,
                    "status": "failed",
                    "results": results,
                    "message": (
                        f"Undo stopped at \u201c{step.get('summary') or step.get('op')}\u201d: "
                        f"{exc}. The rest of the plan was left alone."
                    ),
                }
            results.append(result)
        return {
            "ok": True,
            "status": "ok",
            "results": results,
            "message": "Undone.",
        }

    # -- the result card --------------------------------------------------

    def _card(
        self, facts: Mapping[str, Any], plan: Iterable[Mapping[str, Any]]
    ) -> dict[str, Any]:
        """What the result card shows: one title, one line, one link."""
        created = facts.get("created") or {}
        deleted = facts.get("deleted") or {}
        if created.get("slug"):
            bits: list[str] = []
            if facts.get("people") is not None:
                bits.append(f"{int(facts.get('people') or 0)} people")
            if facts.get("template"):
                bits.append(f"{facts['template']} (copy)")
            if facts.get("interval"):
                bits.append(f"{int(facts['interval'])} s")
            return {
                "title": str(created.get("name") or created.get("slug")),
                "detail": " \u00b7 ".join(bits),
                "badge": "draft",
                "campaign": {
                    "slug": str(created.get("slug")),
                    "name": str(created.get("name") or created.get("slug")),
                    "url": f"/volunteers/campaigns/{created.get('slug')}",
                },
            }
        if deleted:
            sends = int(deleted.get("sends") or 0)
            return {
                "title": str(deleted.get("name") or deleted.get("slug")),
                "detail": f"{sends} send record{'s' if sends != 1 else ''} removed",
                "badge": "deleted",
                "campaign": None,
            }
        existing = str(facts.get("campaign") or "")
        link = (
            {
                "slug": existing,
                "name": str(facts.get("renamed") or existing),
                "url": f"/volunteers/campaigns/{existing}",
            }
            if existing
            else None
        )
        if facts.get("renamed"):
            return {
                "title": str(facts["renamed"]),
                "detail": "renamed; the list and template keep their names",
                "badge": "renamed",
                "campaign": link,
            }
        if facts.get("interval"):
            return {
                "title": f"Pace {pipeline.human_interval(facts['interval'])}",
                "detail": "saved; nothing is queued",
                "badge": "saved",
                "campaign": link,
            }
        summary = next(
            (str(step.get("summary") or "") for step in plan), "Done"
        )
        return {"title": summary, "detail": "", "badge": "done", "campaign": None}

    def _done_message(
        self, facts: Mapping[str, Any], plan: Iterable[Mapping[str, Any]]
    ) -> str:
        created = facts.get("created") or {}
        if created.get("slug"):
            bits = []
            if facts.get("people") is not None:
                bits.append(f"{int(facts.get('people') or 0)} people")
            if facts.get("interval"):
                bits.append(f"a {pipeline.human_interval(facts['interval'])} pace")
            listed = " with " + " and ".join(bits) if bits else ""
            return (
                f"Done \u2014 \u201c{created.get('name') or created.get('slug')}\u201d "
                f"is a draft{listed}. Nothing is queued; press Approve on the "
                "campaign when you are ready."
            )
        deleted = facts.get("deleted") or {}
        if deleted:
            sends = int(deleted.get("sends") or 0)
            records = f"{sends} send record{'s' if sends != 1 else ''}"
            return (
                f"Done \u2014 \u201c{deleted.get('name')}\u201d is deleted, with "
                f"{records}. The list and the template are untouched."
            )
        if facts.get("renamed"):
            return f"Done \u2014 renamed to \u201c{facts['renamed']}\u201d."
        if facts.get("interval"):
            return (
                f"Done \u2014 the pace is now "
                f"{pipeline.human_interval(facts['interval'])}. Nothing is queued."
            )
        return "Done."

    @staticmethod
    def _undo_note(inverse: Iterable[Mapping[str, Any]]) -> str:
        steps = list(inverse)
        if not steps:
            return "There is nothing to undo; this plan cannot be reversed."
        return ""


__all__ = ["Executor", "StepError"]
