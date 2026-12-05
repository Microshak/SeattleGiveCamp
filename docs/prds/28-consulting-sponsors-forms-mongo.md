**SEATTLE GIVECAMP**

**Consulting Firms, Sponsor Prospects & Application Forms on Mongo**

_Product Requirements Document_

Version 1.0 — Ready to execute

Author: Mike (Volunteer & Fundraising Lead)

| **Status** | **Version** | **Last Updated** | **Classification** |
| ---------- | ----------- | ---------------- | ------------------ |
| Ready      | 1.0         | 2026-12-05       | Internal           |

> **Depends on:** PRDs 24 and 25. **Blocks:** PRD 30.
> Targets: `Consulting/normalize.py`, `Consulting/verify_emails.py`,
> `FormFillerouter/{google_sheets,config,main}.py`, `FormFillerouter/targets.yaml`.

# 1. Executive Summary

Two pipelines still write spreadsheets directly and both are one run away from destroying live data:

1. `Consulting/normalize.py --sheet` does `ws.clear()` + full rewrite of `Consulting Companies` from the
   in-memory build output, which **blanks the 107 verified emails and their `email_status`**, i.e. it would
   break the `.env.consulting` mailer that is about to be used.
2. `FormFillerouter` tracks submissions by appending `[company, "Mike", url]` into the **same column** that the
   sponsor mailer uses for email addresses. Its dedupe is "is this exact URL a string in column C?", with no
   normalization.

This PRD moves both to `organizations` (kind `consulting_firm` / `sponsor_prospect`) and `forms`, and makes
every write a merge that cannot delete a verified email or a recorded submission.

# 2. Background & Problem Statement

| Today | Consequence |
|---|---|
| `normalize.py` re-serializes only `build()` output; `email`, `contact_name`, `dnb_url`, `company_size`, `send_status` are hard-coded `""` | A single `--sheet` run erases 107 emails + 3 status values |
| `verify_emails.py` documents re-uploading the sheet but never does | The verification pipeline's output only exists in `data/registry.csv`; the sheet is a stale snapshot |
| Consulting tab is rewritten sorted by company name | Row order changes every run; any external reference by row breaks |
| `targets.yaml` hard-codes a spreadsheet id and column indices | Reordering a sheet column silently mis-maps the form filler |
| Form dedupe compares raw URL strings in column C | `http` vs `https`, trailing `/`, tracking params ⇒ duplicate submissions |
| Column C is now dual-purpose (emails + URLs) | Any reader of that tab gets a mixed set; nothing enforces shape |
| `Forms` has 2 columns while config expects 3 | `forms_notes_col` is always empty |
| Failures (`failed`, `skipped`, `requires_w9`) are never recorded | Every run retries them forever |

# 3. Goals & Success Metrics

| Goal | Metric |
|---|---|
| No destructive rewrite | Running the normalizer twice changes 0 documents other than `updated_at`; 107 emails and their statuses survive both runs |
| Form dedupe is structural | `url_normalized` unique index; submitting the same form twice with different URL spellings records one submission |
| Failures are visible | Every attempt (submitted/failed/skipped/requires_w9) is an entry in `forms.attempts` |
| No Sheets | `grep -rn gspread Consulting/ FormFillerouter/` → 0 hits |

# 4. Scope

**In:** the four files above, `FormFillerouter/mikeTODO.md` notes, plus a `forms` CLI surface.

**Out:** the Clutch scraper (`clutch.py`), email resolution/verification algorithms (`resolve_emails.py`,
`verify_emails.py` logic beyond write-back), the actual form-filling Playwright code, the sponsor mailer
(PRD 26), and any change to which companies/forms are targeted.

# 5. Design

## 5.1 Consulting firms

- `Consulting/normalize.py`:
  - Keep `build()` exactly as is (it produces merged firm records from `data/clutch_raw.csv` etc.).
  - Replace `upload_to_sheet()` with `push_to_mongo(merged)`:
    for each firm, `sgc.repo.organizations.upsert_org("consulting_firm", name, domain=…, city="Seattle, WA",
    attributes={source, services, tracked_link}, emails=[…])`.
  - **Merge semantics:** never blank an existing field. `email`/`email_status`/`contact_name`/`notes` are only
    set when the incoming value is non-empty; `attributes.source` is unioned as a list.
  - `--sheet` becomes a no-op that prints a deprecation warning and exits 2 (do not keep a working destructive
    path). `--push` is the new flag. `runs` doc kind `consulting_normalize`.
- `Consulting/verify_emails.py`:
  - After writing `data/registry.csv`, also update Mongo: `set_email_status(org_id, address, status,
    detail=…)` with `status ∈ verified-published | unconfirmed | invalid`; record `verified_at`.
  - Remove nothing. Its docstring must stop claiming it uploads a sheet.
- The 119 rows keep `tracked_link` (needed for attribution) and `notes` as a `notes[]` entry dated
  `2026-09-10` with `by:"normalize"` (the import already preserved the text; do not duplicate it — only append
  if the `notes` array is empty).

## 5.2 Sponsor prospects

Already imported by PRD 25 (`Nonprofits` 898 + `Companies` 809 merged by domain). This PRD only removes the
last read path: nothing in `FormFillerouter` may open a spreadsheet.

## 5.3 Forms

- `FormFillerouter/targets.yaml` keeps only: `spreadsheet` block deleted; replaced by
  `campaign: sponsor-forms-2026` and `audience: {kind: sponsor_prospect}`. Column-index config is deleted.
- `FormFillerouter/google_sheets.py` → rename to `FormFillerouter/targets_db.py`:
  - `get_targets()` → `sgc.repo.forms.next_pending(limit)`;
  - `is_already_submitted(url)` → `forms.is_submitted(url_normalized)`;
  - `record_submission(company, url, status, error=None)` → `forms.mark_submitted(url_normalized, …)` **plus**
    an `outreach` event (`channel:"form"`, `status:"sent"` when submitted, `"failed"` otherwise,
    `event_key=f"form|{form_id}|{attempt_no}"`, `campaign_slug:"sponsor-forms-2026"`);
  - delete `get_tracked_urls()` (the mixed-column hack).
- `FormFillerouter/main.py`: `--dry-run` prints the pending list; on every outcome call
  `record_submission(..., status)` so failures are no longer invisible. Keep the existing status vocabulary
  (`submitted|error|no_form_found|requires_w9|skipped|dry_run`) but map onto `forms.status`
  (`submitted|failed|skipped|requires_w9|pending`).
- `forms.url_normalized` must strip scheme case, trailing `/`, and tracking params before uniqueness is
  enforced; PRD 25 imported 13 forms through that normalizer, so the count must remain 13 (a raise here means
  the normalizer is wrong, not the data).

# 6. CLI additions

```
python -m sgc.cli forms list [--status pending|submitted|failed]
python -m sgc.cli forms add --company "Acme" --url "https://…"
python -m sgc.cli org note <org_id|domain> "text"
```

`forms add` is the replacement for appending a row to the `Forms` tab.

# 7. Testing

| Test | Assertion |
|---|---|
| `test_normalize_merge.py` | Build fixture with a firm whose Mongo doc has `email` + `email_status`; `push_to_mongo` twice leaves both intact, `notes` appended once |
| `test_url_normalize.py` | `http://x.com/f/`, `https://X.com/f`, `https://x.com/f?utm_source=a` collapse to one `url_normalized`; the 13 imported forms produce 13 unique keys |
| `test_forms_flow.py` | `next_pending` → `mark_submitted` → `is_submitted` true → `next_pending` excludes it; failure path records an attempt without marking submitted |
| `test_no_sheets.py` | Both packages fail if `gspread` is imported |

# 8. Acceptance Criteria

1. `python -m sgc.cli stats` after `normalize.py --push`: `organizations[kind=consulting_firm]` = 119, of which
   **107 have an email** and the `email_status` distribution is unchanged
   (`verified-published 55 / unconfirmed 56 / unverified 8`).
2. Running `normalize.py --push` a second time changes no document content (diff of a full export, envelope
   excluded).
3. `python FormFillerouter/main.py --dry-run` lists **13 pending forms** and writes nothing.
4. Marking one form submitted makes the next dry-run list 12.
5. `python -m sgc.cli query outreach --where channel=form --limit 5` shows the submission event with
   `campaign_slug=sponsor-forms-2026`.
6. `grep -rn "gspread\|GOOGLE_SHEET_URL\|spreadsheet" Consulting/*.py FormFillerouter/*.py` → 0 hits.
7. No document in `forms` has an `@` in `url` and no `outreach` doc with `channel:"form"` has an email in
   `recipient.email` — the two namespaces are finally separate.

# 9. Risks

| Risk | Mitigation |
|---|---|
| Agent "re-runs normalize" during testing and wipes emails | The destructive path is removed in step 1; tests run against `sgc_test` fixtures, and acceptance #1/#2 are run back-to-back on the same data |
| URL normalizer over-merges two different forms | Uniqueness is asserted at 13; a mismatch fails the PRD rather than silently merging |
| `FormFillerouter` has no tests today | Add the three fixture tests above; do not rely on a live browser run |
| `targets.yaml` consumers elsewhere | `grep -rn targets.yaml .` before editing; only `config.py` reads it |

# 10. Implementation Notes

- `normalize.py` currently sets `city="Seattle, WA"` for all rows; keep that as `address.city`.
- `verify_emails.py` writes `registry.csv`; do not move that file, other tooling reads it.
- `FormFillerouter` requires both tabs today and fails on `WorksheetNotFound`; the new target source has no such
  failure mode, but `main.py` must still handle an empty pending list gracefully (exit 0, "nothing to do").
- Preserve `FormFillerouter/config.py`'s `dry_run`, `max_submissions`, and rate settings untouched.
