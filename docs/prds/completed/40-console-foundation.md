# PRD 40 · Console foundation

| Status | Version | Depends on | Size |
|---|---|---|---|
| Ready | 1.0 | nothing (read `00-BRIEF.md` first) | ~1 day |

**Goal.** A running FastAPI + Jinja2 application at `127.0.0.1:8100` with the console shell — sidebar, top
bar, ribbon, dark theme — so every later PRD has somewhere to hang a screen. This PRD ships the frame, the
home section (Volunteers → Roster placeholder), and the conventions every route will follow.

---

## 2 · Context you need

- The repo has a working data layer (`sgc/`) and 34 static mockups (`redesign/`). Nothing serves HTTP yet.
- `redesign/assets/console.css` is the finished stylesheet — dark palette, responsive to 390px, 23 blocks.
  **Port it verbatim into `app/static/console.css`.** Do not rewrite it, do not add a CSS framework.
- Mockup `redesign/volunteers.html` shows the intended shell: ribbon on top, 236px sidebar, 56px top bar,
  `.page` content area.
- The sidebar has five groups in this order: **Volunteers, Nonprofits, Money, Event, Settings**. Items that are
  not built yet render as `.nav-item.soon` (non-clickable, hatched) rather than 404 links.
- There is one user and no auth (BRIEF rule 1).

## 3 · In scope

- `app/main.py` — FastAPI app, Jinja2 env, static mount, one router per section, start-up that does not touch
  Mongo unless a request needs it.
- `app/settings.py` — port, host, db name, template dir; reads env with sane local defaults.
- `app/templating.py` — Jinja env + globals (`nav_groups()`, `chip()`, `stat()`), so templates do not repeat
  markup.
- `app/middleware.py` — `Host` header guard (allow `127.0.0.1`, `localhost`, `[::1]`), 400 otherwise.
- `app/routes/__init__.py` + `app/routes/home.py` — `/` redirects to `/volunteers`.
- `app/routes/volunteers.py` — `GET /volunteers` renders the roster screen **with an empty table and honest
  empty state** (real data lands in PRD 42).
- `app/templates/base.html` — the shell from `redesign/volunteers.html`, with `{% block content %}`.
- `app/templates/partials/{sidebar,topbar,ribbon,chip,stat,empty}.html`.
- `app/static/console.css` — copied from `redesign/assets/console.css`.
- `tests/test_app_shell.py` — shell renders, nav order is right, unknown host is rejected.

## 4 · Out of scope

Rosters with real data (42), campaigns (43), any write endpoint, any JavaScript. The assistant button is
**not** added here (54); leave the corner empty.

## 5 · Data

None. `/volunteers` renders an empty table. Do not import `sgc.repo` in this PRD except to prove the import
path works in a test that skips without a database.

## 6 · Build

1. `app/main.py` with `create_app()`, mounted static dir, routers registered.
2. `app/settings.py` — `Settings` dataclass: `host="127.0.0.1"`, `port=8100`, `db_name="sgc"`,
   `templates_dir`, `static_dir`. Env overrides: `SGC_HOST`, `SGC_PORT`, `SGC_DB`.
3. `app/middleware.py` — `HostGuardMiddleware`. Must not reject TestClient requests with `testserver`; add
   that to the allowlist **only when `SGC_ENV=test`**.
4. `app/templating.py` — one `Jinja2Templates` instance; register `nav_groups()` returning the five groups with
   their items and `soon` flags, so the sidebar is data, not 40 lines of HTML repeated per page.
5. `app/templates/base.html` — copy the structure and class names from `redesign/volunteers.html`
   (`.app`, `.ribbon`, `.sidebar`, `.brand`, `.search`, `.nav`, `.sb-foot`, `.topbar`, `.crumbs`, `.page`).
   Keep the sidebar search disabled (`disabled` + title "Not in this prototype") — it is not wired.
6. `app/routes/volunteers.py` — `GET /volunteers` → `volunteers/roster.html`, context: `items=[]`,
   `total=0`.
7. `app/templates/volunteers/roster.html` — page head (title "Roster", the subtitle from the mockup) and the
   table markup with `<thead>` only, plus the empty state partial: *"No one on the roster yet. Import a CSV or
   add someone by hand."*
8. Copy the CSS. Add `app/static/` to the tree. Do **not** edit the copied CSS — if a rule is wrong, record it
   in Execution notes.
9. Tests.

## 7 · Acceptance criteria

1. `uvicorn app.main:app --host 127.0.0.1 --port 8100` starts with no database running and serves `/` → 307 to
   `/volunteers`.
2. `GET /volunteers` returns 200 and renders the sidebar with exactly five group headers in this order:
   Volunteers, Nonprofits, Money, Event, Settings.
3. Unbuilt items render as `<span class="nav-item soon">` — never as a link — and clicking is impossible.
4. A request with `Host: evil.example` returns 400. `Host: 127.0.0.1:8100` and `Host: localhost` return 200.
5. The page uses `app/static/console.css`; no inline `<style>` block, no CDN link, no `<script>`.
6. Empty roster shows the empty-state partial, not an empty table with no explanation.
7. `GET /nope` returns a styled 404 page (same shell), not a stack trace.
8. `pytest -q` passes and `ruff check app` is clean.

## 8 · Verification

```bash
python3 -m pytest tests/test_app_shell.py -q
ruff check app
uvicorn app.main:app --host 127.0.0.1 --port 8100 &
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8100/volunteers        # 200
curl -s -H 'Host: evil.example' -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8100/  # 400
curl -s http://127.0.0.1:8100/volunteers | grep -c 'nav-group'                   # 5
```

## 9 · Done means

A new person can clone the repo, `uvicorn app.main:app`, and see the console shell with a working sidebar and
an honestly empty roster — and every later screen has a `base.html` to extend and a CSS file to style it.

---

## Execution notes

Implemented 2026-12-08. Every §7 criterion passes and the §8 commands were run; `pytest` was invoked
through `.venv/bin/python` because that is the only interpreter with pytest installed (environment note
on the task), and `uvicorn` was exercised both as `.venv/bin/python -m uvicorn` and as the global binary.

### Deviations from the mockup, with reasons

- **Ribbon copy.** `redesign/volunteers.html`'s ribbon is prototype chrome — "Design prototype · static
  mockup · sample data · not connected to anything" — with an "all screens" link to a gallery that is not
  built. The `.ribbon` markup and classes are ported, but the copy is the truthful running-console text
  (`Local console · loopback only · no auth · single user`), and the gallery link is omitted because it
  would 404.
- **Sidebar counts omitted.** The mockup's count pills (5, 3, 7, 2, 9, 68, 3) are sample data; PRD 40
  reads no counts and BRIEF rule 7 forbids inventing data. Labels and icons are ported verbatim. The
  `.count` rules stay in the copied CSS for the PRD that can calculate them.
- **`sb-foot` copy.** The mockup says "last backup 2h ago"; no backup exists yet, so the footer reads
  `local · no auth` / `single user · 127.0.0.1 only`.
- **Roster subtitle.** The mockup reads "268 people — … Edit any cell in place, or add someone in the
  empty row at the bottom." The 268 is sample data and editing is not in this PRD, so the page renders
  the routed `total` ("0 people — the roster every list and every template reads from.") and makes no
  claim about controls that do not exist yet.
- **Page-head actions, toolbar, stat strip and foot cards omitted.** "Import CSV", "+ Add volunteer",
  the filters and the two explainer cards need write endpoints or data (PRD 42); dead buttons or invented
  numbers would be worse than the honest empty screen. The page head, the table header and the empty
  state are as specified.
- **Header "select all" checkbox is `disabled`.** There is no JavaScript or row selection in this PRD, so
  the control is shown but cannot pretend to do something.
- **`/docs`, `/redoc` and `/openapi.json` are disabled** (`docs_url=None`, …). This is a console, not an
  API; unknown routes should reach the styled 404.
- **No favicon.** The design source has none; the browser's automatic `/favicon.ico` request gets the
  styled 404. Out of scope.

### CSS (copied, not edited)

`app/static/console.css` is byte-identical to `redesign/assets/console.css` (`cmp` passes). Rules that
look wrong are recorded rather than changed, per §6.8:

- `.nav-item.soon` only dims (`opacity:.5; cursor:default`); there is no hatch pattern, although §2
  describes unbuilt items as "hatched".
- `.search input` sets `color:#19314d`, very low contrast on the dark field. The sidebar search is
  disabled per §6.5, so this is inert.
- The copied header comment still says "Design prototype stylesheet. Static mockup only." — §6.8 says
  port verbatim, so it was left alone.

### Notes for the next PRD

- Sidebar data lives in `app.templating.NAV_GROUPS`; to ship a screen, add `href`/`key` there and pass the
  matching `active_nav` from the route. No nav markup is repeated per template.
- Every page extends `app/templates/base.html` and passes `crumbs` (list of strings) and `active_nav`;
  the 404 handler does. Defaults exist if a page forgets.
- `app/routes/volunteers.py` always renders the empty state; PRD 42 must branch on `items` and replace the
  `<thead>`-only table body. The route's context contract is `items=[]`, `total=0`.
- `SGC_ENV=test` is what allows `Host: testserver` through the guard. New `TestClient` tests must set it,
  or the guard answers 400 by design.
- App settings are separate from `sgc.config`: `SGC_DB` is resolved but unused here. A DB-backed PRD
  should reuse `sgc.repo` lazily and keep startup DB-free.
- `tests/test_app_shell.py` includes one `sgc.repo` import-path check guarded by the repository's
  `live_available` fixture, so it skips when MongoDB is unreachable.
- Global `ruff check sgc tools tests` still reports 13 pre-existing errors in files PRD 40 did not touch;
  `ruff check app` is clean. That is not PRD 40 breakage.
- No cache-busting on `/static/console.css`; later CSS additions go into `app/static/console.css`, never
  into `redesign/assets/console.css`.
