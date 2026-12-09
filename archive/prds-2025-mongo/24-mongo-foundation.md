**SEATTLE GIVECAMP**

**Mongo Foundation: `sgc/` package, config, schema, CLI**

_Product Requirements Document_

Version 1.0 — Ready to execute

Author: Mike (Volunteer & Fundraising Lead)

| **Status** | **Version** | **Last Updated** | **Classification** |
| ---------- | ----------- | ---------------- | ------------------ |
| Ready      | 1.0         | 2026-12-05       | Internal           |

> **Parent:** [`docs/mongo-migration/`](../../docs/mongo-migration/README.md) — read `02-target-schema.md` before starting.
> **Blocks:** PRDs 25–30. No other PRD may create a Mongo client, collection, index or field.
> **This PRD ships no data migration and touches no existing script.**

# 1. Executive Summary

We are replacing seven Google Sheets with MongoDB. Before anything can move, the repo needs one shared
library that owns the connection, the configuration, the collection schema, the indexes, and the data-access
functions every script will use. Without it, seven pipelines will each invent their own client and the
migration turns into seven half-schemas.

This PRD delivers a small Python package, `sgc/`, importable from any script in the repo without an install
step, plus a `python -m sgc.cli` admin tool and unit tests. It also gates on the one thing that is currently
broken: **the Atlas credentials in `.env` do not authenticate**.

# 2. Background & Problem Statement

- 18 scripts touch Google Sheets today; each opens its own `gspread` client, resolves its own
  `SERVICE_ACCOUNT_FILE`, and duplicates constants (`HEADERS` lists are copy-pasted five times).
- The target schema ([`02-target-schema.md`](../../docs/mongo-migration/02-target-schema.md)) defines 9 collections,
  ~30 indexes, 7 status enums and 7 normalization rules. If those live in nine scripts, they drift immediately.
- Verified 2026-12-05: `mongodb+srv://microshak:…@seattlegivecamp.5ojqca1.mongodb.net/` resolves, TLS
  connects, and the server rejects the credentials with
  `OperationFailure: bad auth : Authentication failed. (code 8000, AtlasError)`. Everything downstream is
  blocked until a working database user exists.

# 3. Goals & Success Metrics

| Goal | Metric |
|---|---|
| One connection path | `grep -rn "MongoClient(" --include=*.py .` returns exactly one hit (`sgc/db.py`) |
| One schema definition | `grep -rn "create_index\|collMod" --include=*.py .` returns only `sgc/schema.py` |
| Any script can use it | The documented 4-line path shim works from a subdirectory (`cd GMailer && python -c "…"`) |
| Secrets stay secret | `python -m sgc.cli ping --verbose` output contains no password; URI redaction is unit-tested |
| Idempotent schema | `schema apply` run twice produces no changes and exits 0 |

# 4. Scope

**In:** `sgc/config.py`, `sgc/db.py`, `sgc/schema.py`, `sgc/normalize.py`, `sgc/repo/*`, `sgc/cli.py`,
`tests/`, root `requirements.txt`, root `.env.example`, docs update.

**Out:** data import (PRD 25), any change to `GMailer/`, `volunteer_campaign/`, `Venues/`, `Consulting/`,
`FormFillerouter/`, `email_monitor/`, deleting spreadsheets, an admin UI.

# 5. Phase 0 — credential gate (do this first)

**Stop-condition PRD.** If you cannot get an authenticated connection, stop and report; do not substitute a
local database, a different cluster, or invented credentials.

1. Install deps: `.venv/bin/pip install -r requirements.txt` (`pymongo>=4.6` is already present as of
   2026-12-05; `pytest` and `python-dotenv` are also needed).
2. Set **`SGC_MONGODB_URI`** in the repo-root `.env`. Keep the existing lowercase `mongodb=` line untouched —
   other tooling may still read it, and this PRD's config falls back to it.
3. Run `.venv/bin/python -m sgc.cli ping`. Interpret:

| Symptom | Meaning | Action |
|---|---|---|
| `bad auth` / code `8000` / `AtlasError` | User does not exist or password wrong | Create the user in Atlas → *Database Access*; then retry |
| `ServerSelectionTimeoutError` | Network / IP allowlist / cluster paused | Atlas → *Network Access*; resume cluster if paused |
| `code 13 Unauthorized` on `schema apply` | Authenticated but lacks DDL rights | Grant `dbAdmin` on `sgc` (needed for `collMod` validators) |
| Password contains `@ : / ? # [ ] %` | URI parsing breaks | Percent-encode those characters in the URI |

4. Recommended Atlas user roles for the migration account: **`readWrite` + `dbAdmin` on `sgc`**
   (Atlas built-ins: *Read and write to any database* + *Database Administrator*). Do not use `atlasAdmin`.
5. Record the outcome in the PR description: server version, database name, and whether `collMod` works.
   If it does not, run `schema apply --no-validators` and note it as a follow-up — the validators are required
   before PRD 30, not before PRD 25.

# 6. Deliverables

## 6.1 File layout

```
sgc/
  __init__.py          # __version__ = "0.1.0"; re-export get_db/get_client
  config.py            # Settings dataclass, env resolution, URI redaction
  db.py                # MongoClient singleton, get_db(), ping(), reset_client()
  schema.py            # COLLECTIONS specs, enums, apply(), check(), drop_all()
  normalize.py         # all seven normalizers + EMAIL_RE
  repo/
    __init__.py        # re-exports the modules
    campaigns.py  organizations.py  people.py  outreach.py
    suppressions.py  channels.py  forms.py  runs.py  settings.py
  cli.py               # python -m sgc.cli <cmd>
tests/
  test_normalize.py  test_config.py  test_schema.py  test_repo.py
requirements.txt       # pymongo>=4.6, python-dotenv>=1.0, pytest>=8
.env.example           # new, root-level, documents every var (no real values)
```

## 6.2 Import contract (no install step)

Every consumer script gets these four lines at the top, before any `sgc` import:

```python
import sys
from pathlib import Path
_REPO_ROOT = Path(__file__).resolve().parents[1]   # depth depends on the script's location
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))
from sgc.db import get_db                      # noqa: E402
```

`sgc/` must never import `gspread`, `google.*` or any project script.

## 6.3 `sgc/config.py`

| Item | Contract |
|---|---|
| `Settings` | frozen dataclass: `mongodb_uri: str`, `db_name: str`, `backend: str`, `env_file: Path \| None`, `source_key: str` |
| `load_settings(env_file=None) -> Settings` | Loads the **repo-root** `.env` (walk up from `sgc/config.py`), `load_dotenv(..., override=False)` so a real environment variable always wins |
| URI precedence | explicit arg → `SGC_MONGODB_URI` → `MONGODB_URI` → `mongodb` (legacy key) → raise `ConfigError("no MongoDB URI …")` |
| `db_name` | `SGC_DB_NAME`, default `sgc` |
| `backend` | `SGC_DATA_BACKEND` ∈ `mongo`\|`sheets`\|`dual`, default `mongo`; expose `is_mongo()`, `is_dual()` helpers |
| `redact(uri)` | replaces the password segment and query params with `***`; used by every log line |
| Secrets | never `repr()` or `print()` the URI raw; `Settings.__repr__` uses `redact()` |

## 6.4 `sgc/db.py`

| Item | Contract |
|---|---|
| `get_client(**overrides)` | module-level cached `MongoClient`; options `serverSelectionTimeoutMS=10000`, `connectTimeoutMS=10000`, `retryWrites=True`, `tz_aware=True`, `appname="sgc"` |
| `get_db(name=None)` | `client[name or settings.db_name]` |
| `ping()` | `{"ok": bool, "version": str, "db": str, "collections": int, "error": str \| None}` — returns, never raises |
| `reset_client()` | closes and clears the cache (tests) |
| Logging | `logging.getLogger("sgc")`, no handler configuration, no `print()` in the library |

## 6.5 `sgc/schema.py`

- `COLLECTIONS: dict[str, CollectionSpec]` for the **9 collections** in
  [`02-target-schema.md §3`](../../docs/mongo-migration/02-target-schema.md): `campaigns`, `organizations`, `people`,
  `outreach`, `suppressions`, `channels`, `forms`, `runs`, `settings`.
- Each spec: `name`, `validator` (`$jsonSchema`), `indexes: list[IndexSpec]`, `enums: dict[str, list[str]]`.
- `IndexSpec`: `keys`, `unique`, `name`, `sparse`, `partial`. Index names are stable strings
  (`ix_org_kind_dedupe`) and must match the schema doc.
- Validators: require the common envelope (`created_at`, `updated_at`, `schema_version`, `legacy` where
  applicable) plus the per-collection required fields and enum constraints, exactly as tabulated in
  `02-target-schema.md §3`. `additionalProperties` stays `true` for `attributes` / `meta` / `pipeline` only.
- `apply(db, *, validators=True, strict=False)`:
  - `create_collection` if missing, then `collMod` with the validator (`validationLevel="strict"` →
    `strict` mode, else `"moderate"`; `validationAction="error"` when `strict` else `"warn"`);
  - `create_indexes` for every spec (idempotent);
  - returns `ApplyReport(created=[], updated=[], indexes=[], problems=[], ok=bool)`.
  - If `collMod` raises `OperationFailure` code 13, record the problem and (unless `strict`) continue with
    `validators=False` behaviour, setting `ok=False` with an actionable message.
- `check(db)` → `CheckReport(ok, collections: dict[name, {count, indexes_ok, validator_ok}], problems=[])`.
- `drop_all(db)` → refuses unless `db.name` ends with `_test` **or** the caller passes
  `confirm="DROP-<dbname>"`.
- Enums exported as module constants and `Literal` aliases: `ORG_KINDS`, `CHANNEL_STATUS`,
  `OUTREACH_STATUS`, `SUPPRESSION_REASONS`, `FORM_STATUS`, `RUN_KINDS`, `RUN_STATUS`, `CAMPAIGN_KINDS`,
  `CAMPAIGN_STATUS`, `PIPELINE_STAGES` (per kind), `PHONE_STATUS`, `EMAIL_STATUS`.

Provide the full validator for `channels` in the PRD-implementation; the other eight follow the same shape and
are derived from the field tables in `02-target-schema.md §3.2–3.9`.

```json
{"$jsonSchema": {"bsonType": "object",
  "required": ["channel_id", "campaign_slug", "name", "platform", "status", "priority",
                "created_at", "updated_at", "schema_version"],
  "properties": {
    "channel_id": {"bsonType": "string"},
    "platform": {"enum": ["reddit","meetup","discord","linkedin","idealist","volunteermatch",
                          "benevity","geekwire","unstop","devpost","mlh","hackerearth","other"]},
    "status": {"enum": ["new","linked","drafted","ready","sent","posted","rejected","skipped"]},
    "priority": {"bsonType": "int"},
    "metrics": {"bsonType": "object", "properties": {
        "clicks": {"bsonType": ["int","null"]}, "signups": {"bsonType": ["int","null"]}}}
  }}}
```

## 6.6 `sgc/normalize.py`

Implement exactly the rules in [`02-target-schema.md §5`](../../docs/mongo-migration/02-target-schema.md) — every
function pure, no I/O, type-hinted, with docstring examples:

```python
EMAIL_RE: re.Pattern
normalize_email(value) -> str            # "" for invalid
is_valid_email(value) -> bool
normalize_domain(value) -> str
normalize_name(value) -> str
html_unescape(value) -> str              # sheets contain &#39; and &amp;
normalize_phone(value) -> {"e164": str, "raw": str}
normalize_url(value) -> str
parse_datetime(value) -> datetime | None # accepts "2026-09-12 11:34" and ISO with/without offset
to_int(value) -> int | None              # "0" -> 0, "" -> None
org_dedupe_key(kind, name, domain=None, city=None) -> str
person_dedupe_key(name, email=None, phone=None) -> str
legacy_event_key(campaign_slug, channel, email) -> str
```

## 6.7 `sgc/repo/` — the API every later PRD calls

Signatures are frozen. Implementations are thin PyMongo; no business rules beyond what is written here.
All writes set `updated_at`; inserts set `created_at`, `updated_at`, `schema_version=1`.

| Module | Functions |
|---|---|
| `campaigns.py` | `get_campaign(slug)`, `upsert_campaign(doc) -> ObjectId`, `list_campaigns(status=None)` |
| `organizations.py` | `upsert_org(kind, name, *, domain=None, city=None, emails=None, phones=None, attributes=None, pipeline=None, legacy=None) -> ObjectId`, `get_org(id)`, `find_orgs(kind=None, has_email=None, stage=None, tags=None, limit=None)`, `find_org_by_domain(domain)`, `add_note(org_id, text, by)`, `set_pipeline(org_id, *, stage=None, priority=None, **kw)`, `set_email_status(org_id, address, status, detail=None)`, `set_do_not_contact(org_id, flag)` |
| `people.py` | `upsert_person(name, *, emails=None, phones=None, roles=None, legacy=None) -> ObjectId`, `add_role(person_id, role)`, `find_people(roles=None, limit=None)` |
| `outreach.py` | `log_event(doc, *, on_duplicate="skip") -> ObjectId`, `contacted_emails(campaign_slug) -> set[str]`, `already_contacted(campaign_slug, email) -> bool`, `last_sent_at(campaign_slug) -> datetime \| None`, `events(campaign_slug=None, channel=None, limit=None)` |
| `suppressions.py` | `suppress(email, reason, *, detail=None, source=None, campaign_slug=None, expires_at=None)`, `unsuppress(email)`, `is_suppressed(email) -> bool`, `active_emails() -> set[str]` |
| `channels.py` | `next_channel(campaign_slug, platform=None)`, `list_channels(campaign_slug=None, status=None)`, `set_status(channel_id, status, *, posted_at=None, skip_reason=None, by=None)`, `set_copy(channel_id, text, **meta)` |
| `forms.py` | `next_pending(limit=None)`, `mark_submitted(url_normalized, **meta)`, `is_submitted(url_normalized) -> bool` |
| `runs.py` | `start_run(kind, params=None) -> ObjectId`, `finish_run(run_id, status, counts=None, error=None)`, `last_run(kind) -> dict \| None` |
| `settings.py` | `get_setting(key, default=None)`, `set_setting(key, value)` |

Later PRDs may add **repository helpers** (e.g. `channels.claim_next` in PRD 27,
`outreach.pending_recipients` in PRD 26) but must not add collections, fields or indexes — those change
`sgc/schema.py` and require a new PRD.

`outreach.log_event` requires `event_key`; on duplicate it returns the existing `_id` and, when
`on_duplicate="skip"` (default), does not modify the doc. `contacted_emails` is the canonical implementation of
the contact contract in `02-target-schema.md §3.4` and **must** include active suppressions.

## 6.8 `sgc/cli.py`

```
python -m sgc.cli ping [--verbose]
python -m sgc.cli stats [--json]
python -m sgc.cli schema apply [--no-validators] [--strict]
python -m sgc.cli schema check
python -m sgc.cli schema drop --yes
python -m sgc.cli get <collection> <id|natural-key> [--json]
python -m sgc.cli query <collection> --where field=value [--limit 20] [--json]
```

- `ping` prints `server version`, `db`, `collections`, and `backend`; exit 0 on success, 3 on auth/network
  failure, 1 on schema problems.
- Every command is non-interactive; `--json` prints machine-readable output for the executing agent's checks.
- `schema drop` requires `--yes` **and** a `_test`-suffixed db name.
- No command prints the URI or any password.

# 7. Non-Functional Requirements

- Python 3.10 compatible (the repo `.venv` is 3.10.12); no syntax above 3.10.
- Type hints on all public functions; `from __future__ import annotations` where useful.
- No new runtime dependencies beyond `pymongo` (already installed) and `python-dotenv`/`pytest` for dev.
- Library code logs via `logging`, never `print`; the CLI is the only place that prints.
- No file under `sgc/` may exceed ~400 lines; split by collection if needed.

# 8. Testing (`pytest tests/ -q`)

| Test | Coverage |
|---|---|
| `test_normalize.py` | Table-driven: `"Diane.Jacobsen@parivedasolutions.com "` → lower/trimmed; `"http://www.TIG.com/Path/"` → `tig.com`; `"(206) 555-0100"` → `+12065550100`; `"1B4You…"` non-email rejected; `"2026-09-12 11:34"` and `"2026-09-07T05:36:59.435035+00:00"` both parse; `"0"` → `0`; `"Belevue College"` → `belevue college` (no silent spelling fixes) |
| `test_config.py` | Precedence order; `redact()` removes password; missing URI raises `ConfigError`; `SGC_DATA_BACKEND` parsing |
| `test_schema.py` | `apply()` twice → second report empty; `check()` ok; unique index on `organizations.kind+dedupe_key` rejects a duplicate; validator rejects `channels.status="bogus"` in `--strict` mode |
| `test_repo.py` | `upsert_org` idempotency; `log_event` dedupe by `event_key`; `contacted_emails` unions suppressions; `next_channel` ordering by `priority` then `_id`; `drop_all` guard |

Repo tests require a live connection: skip with `pytest.mark.skipif(not ping()["ok"])` and use
`SGC_DB_NAME=sgc_test`. **Never** run tests against `sgc`.

# 9. Acceptance Criteria

1. `.venv/bin/python -m sgc.cli ping` → exit 0, prints server version + `sgc` + `0..N collections`.
2. `.venv/bin/python -m sgc.cli schema apply` → exit 0; a second run prints no changes; `schema check` → exit 0.
3. `python -m sgc.cli stats` lists all 9 collections (counts 0 immediately after this PRD).
4. `.venv/bin/python -m pytest tests/ -q` → all green (repo tests may skip only if no credentials).
5. From `GMailer/`: `.venv/bin/python -c "<the four-line shim>; from sgc.db import ping; print(ping())"`
   returns `ok=True`.
6. `grep -rn "MongoClient(" --include=*.py .` → one hit, in `sgc/db.py`.
7. `git status` shows no change to `.env`; `.env.example` exists with every variable documented and no values.
8. `python -m sgc.cli ping --verbose 2>&1 | grep -i <password>` → no output.

# 10. Risks & Open Questions

| Risk | Mitigation |
|---|---|
| Credentials never arrive | Phase 0 stop-condition; report before writing code |
| `collMod` denied on the chosen Atlas role | `--no-validators` path is supported; validators become a PRD 30 prerequisite |
| Executor expands scope into migration | §4 scope is explicit; PRD 25 is the only importer |
| Schema churn later | `schema.py` is the single source; changes require a new PRD and `schema_version` bump |

**Open:** the database name stays `sgc` unless the owner says otherwise; the Atlas tier is whatever exists
(free/shared is sufficient — see `02-target-schema.md §7`).

# 11. Implementation Notes

- Prefer `pymongo.collection.Collection.with_options` per call over global tuning.
- Set `datetime.now(timezone.utc)` (never `utcnow()`) for envelopes.
- `upsert_org` must merge `emails`/`phones` by normalized value instead of replacing the arrays.
- `legacy` entries append only when the `(sheet_id, tab, row, key)` tuple is new.
- Keep `sgc/repo/__init__.py` exporting nothing heavy — importing `sgc.repo` must not open a connection.
