**SEATTLE GIVECAMP**

**Mailer & Outreach Ledger on Mongo**

_Product Requirements Document_

Version 1.0 — Ready to execute

Author: Mike (Volunteer & Fundraising Lead)

| **Status** | **Version** | **Last Updated** | **Classification** |
| ---------- | ----------- | ---------------- | ------------------ |
| Ready      | 1.0         | 2026-12-05       | Internal           |

> **Depends on:** PRDs 24 (package/schema) and 25 (data imported). **Blocks:** PRD 30.
> **Highest-risk PRD in the program:** email cannot be unsent. §7's shadow diff is mandatory before any
> Mongo-driven send.
> Targets: `GMailer/send_org_emails.py`, `GMailer/clean_bounces.py`, `email_monitor/`.

# 1. Executive Summary

Every outbound email currently reads a spreadsheet, sends, then appends `[name, "Mike", email]` to a tracking
tab with no timestamp, no message id, no status, and no locking. That is the entire double-send defence, and the
ledger already drifts: the alumni ledger holds 267 distinct addresses against a 245-address list, with no way to
tell whether the extra 22 were deleted, renamed, or sent twice.

This PRD moves recipient selection and send logging onto the `organizations` / `people` / `outreach` /
`suppressions` collections. The ledger becomes append-only with a real event key (the RFC-822 Message-ID),
"already contacted" becomes one indexed query per campaign (today's dedupe compares column C of a tab that
sometimes holds a URL), and a bounce records a suppression instead of **deleting the prospect row** — which
today loses the company and guarantees its re-import.

# 2. Background & Problem Statement

| Today | Consequence |
|---|---|
| `get_email_list()` downloads the whole source tab + ledger per run | 6,417-row download; already 429s |
| Dedupe = `row[2]` string membership, case-sensitive | Case change ⇒ duplicate send; wrong column ⇒ total dedupe failure |
| `Volunteer/Tracking` has no header row | First append becomes the "header", skipped next run ⇒ **everyone re-sent** |
| Log written *after* send, one API call per email, re-opening the spreadsheet each time | Crash after send ⇒ duplicate next run |
| No campaign on the ledger row | `Filtered Charities` is mailed by 4 different profiles into one log |
| Bounce handling = `delete_rows()` on the source tab | Prospect destroyed; next `normalize`/`push` resurrects them |
| Bounce path uses `msg["sender_email"]` in the live graph | Suppression targets `mailer-daemon` instead of the real address |

# 3. Goals & Success Metrics

| Goal | Metric |
|---|---|
| No re-sends | Second run of any profile sends 0; a previously contacted address is never selected again for the same campaign |
| Every send is auditable | 100% of sends have `message.message_id`, `at`, `campaign_slug`, `template` |
| Bounces cost nobody a record | 0 rows deleted; 100% of bounces create an active suppression + `emails[].status="bounced"` |
| Behaviour preserved | For all 10 profiles the Mongo recipient set equals the sheet recipient set (shadow diff, exit 0) |
| Crash-safe | A send interrupted between claim and confirmation is reported as ambiguous and **not** retried automatically |

# 4. Scope

**In:** `GMailer/send_org_emails.py`, `GMailer/clean_bounces.py`, `email_monitor/config.py`,
`email_monitor/graph.py`, `email_monitor/router.py`, `email_monitor/scheduler.py`,
`email_monitor/bounce_handler.py`, `email_monitor/sheets.py` (deleted, replaced), new
`tools/shadow_diff.py`, `email_monitor/ARCHITECTURE.md` + `GMailer/ARCHITECTURE.md` updates.

**Out:** the HTML templates and subjects themselves (they move to `campaigns.email_defaults` but their text is
unchanged), the SMTP transport, the 600-second delay floor, the `email_monitor` SQLite thread store, unsubscribe
link implementation (not present today), and any change to who gets which campaign.

# 5. Profile → campaign map (must be honoured exactly)

| `.env` profile | Campaign slug | Audience |
|---|---|---|
| `default` / `.env.volunteer` | `nonprofits-2026` | `organizations[kind=nonprofit]` |
| `.env.alumn` | `alumni-2026` | `people[roles⊇alumni]` |
| `.env.college` | `college-2026` | `organizations[kind=college]` |
| `.env.university` | `university-2026` | `organizations[kind=college]` (career centers) |
| `.env.studentgroup` | `student-groups-2026` | `organizations[kind=student_group]` |
| `.env.v1d`, `.env.v1m` | `volunteer-2026` | `people[roles⊇volunteer]` |
| `.env.sponsor` | `sponsors-2026` | `organizations[kind=sponsor_prospect]` |
| `.env.consulting` | `consulting-2026` | `organizations[kind=consulting_firm]` |
| `.env.venue` | `venue-2026` | `organizations[kind=venue]` |

Two profiles map to `college`/`kind=college`; the audience must be narrowed by
`campaigns.audience.filter` (e.g. `{"tags": ["career-center"]}` seeded by PRD 25's data — if that tag does not
exist, use `attributes.school` presence, and record the choice in the PRD notes rather than changing the mapping).

# 6. Design

## 6.1 Recipient selection (one implementation, in `sgc/repo/outreach.py` + `sgc/repo/organizations.py`)

```
pending_recipients(campaign_slug, *, limit=None) -> list[dict]
  1. load campaign; resolve audience → orgs/people with ≥1 valid email
  2. drop orgs with do_not_contact=True
  3. drop addresses in contacted_emails(campaign_slug)   # sent|delivered|replied ∪ suppressions
  4. dedupe by email_normalized, keep first by (name)
  5. apply settings["filters"].stop_words to names when campaign.email_defaults.filter_mode != "FALSE"
  6. sort by name; apply limit
```

The stop-word filter must be **list-for-list identical** to `send_org_emails.py:107-117` today (including the
duplicated `"lutheran"` entry) — populate `settings["filters"]` from the code, do not retype it.

## 6.2 Send flow (crash-safe)

For each recipient:

1. **Claim.** Insert `outreach` with
   `event_key = f"claim|{campaign_slug}|{email_normalized}|{run_date}"`, `status:"queued"`,
   `at=now`, `actor:"autopilot"`, `template.subject`, `recipient{...}`, `org_id`/`person_id`.
   If the insert already exists, skip this recipient and report it.
2. **Guard.** Before sending, re-check `is_suppressed(email)`; if suppressed, update the claim to
   `status:"skipped"`, `meta.reason:"suppressed"`, and continue.
3. **Send.** Generate `message_id = make_msgid(domain="seattlegivecamp.org")` **before** sending; set it in the
   message headers; send via the existing SMTP code.
4. **Confirm.** Update the claim doc: `status:"sent"`, `at=now`, `message.message_id`, `meta.duration_s`.
   One `update_one`, not an append.
5. **Failure.** Update the claim: `status:"failed"`, `meta.reason=str(exc)`.

**Ambiguity rule (required):** any `status=="queued"` event older than 30 minutes is ambiguous — it may have
been sent. At the start of every run, mark them `status:"failed"`, `meta.reason:"ambiguous-claim"`, print them,
and **never** auto-select those addresses again in that campaign (they are reported for manual verification).
This is the only correct answer to "did the crash happen before or after the SMTP hand-off?".

**Concurrency:** the `event_key` unique index is the lock. Two concurrent runs cannot both claim the same
address/day. Document that two runs on *different* days are prevented by the `queued`→`sent` check.

## 6.3 `send_org_emails.py` changes

- Keep: positional `profile` arg, `--limit`, `--dry-run`, `DELAY_BETWEEN_EMAILS` with its 600 s floor,
  `load_dotenv(f".env.{profile}")`, `FILTER` semantics.
- Add: `--campaign SLUG` (default from §5), `--backend {mongo,sheets}` (default `mongo`), `--report` (write the
  per-run recipient list to `migration/reports/send-<ts>.csv`).
- Replace `get_email_list()` with `pending_recipients()`; keep the old implementation as
  `get_email_list_sheets()` **only** for `--backend sheets` and `tools/shadow_diff.py`, marked deprecated.
- Replace `log_outreach()` with the claim/confirm flow in §6.2. Delete the per-email `open_by_url`/`worksheet()`
  calls.
- Template/subject/attachment still come from the env file for now; also write them into
  `campaigns.email_defaults` on first run (idempotent) so PRD 30 can drop the env duplication.
- On completion, `runs.finish_run(counts={selected, sent, failed, skipped, ambiguous})`.

## 6.4 `clean_bounces.py` changes

- `remove_from_sheet()` → `suppress(email, reason="hard_bounce", detail=…, source="clean_bounces",
  campaign_slug=…)` + `set_email_status(org_id, address, "bounced", detail=…)`.
- **No `delete_rows`.** The source org stays; it simply becomes unselectable.
- Keep Gmail-side bounce cleanup unchanged, including `--dry-run` and the all-profiles walk.
- Per-profile summary at the end: suppressions added, already suppressed, orgs not found (reported, not failed).

## 6.5 `email_monitor` changes

- **Delete `email_monitor/sheets.py`.** Add `email_monitor/ledger.py`:
  - `record_inquiry(email, subject, thread_id)` → `outreach` event `channel:"email"`, `status:"replied"`,
    `campaign_slug` derived from the matched `.env.*` subject (existing logic in `bounce_handler.build_campaign_index`).
  - `record_bounce(email, detail, campaign_slug)` → `suppressions.suppress(...)` + `set_email_status(...,"bounced")`.
- Fix the live bug: `graph.node_handle_bounce` and `_handle_sponsorship_dedup` must use the **extracted
  recipient address**, never `msg["sender_email"]`. If extraction fails, log a warning and do nothing. Add a
  unit test with a synthetic `Mail Delivery Subsystem <mailer-daemon@googlemail.com>` message.
- `config.py`: drop `SPONSOR_SHEET_URL` / `SPONSOR_SHEET_NAME` / `SPONSOR_SERVICE_ACCOUNT_FILE`; add
  `sponsor_campaign` (default `sponsors-2026`).
- Update `email_monitor/ARCHITECTURE.md` §15 (Google Sheets) → "Outreach ledger (MongoDB)".

## 6.6 `tools/shadow_diff.py`

```
python tools/shadow_diff.py --all            # every profile in GMailer/.env*
python tools/shadow_diff.py --profile alumn
```

- For a profile, compute the recipient set via `get_email_list_sheets()` and via `pending_recipients()`.
- Emit `<report>/<profile>.csv` with columns `email, in_sheets, in_mongo, reason`.
- Print a summary: `sheet_only=N mongo_only=M common=K`.
- Exit 0 only when `sheet_only == 0` **and** `mongo_only == 0`, or when every difference is on a documented
  allow-list (`tools/shadow_allowlist.txt`: one `email,reason` per line, reasons `merged-duplicate`,
  `bounce-deleted-row`, `suppressed`). Unexplained differences exit 1.
- This tool is temporary; PRD 30 deletes it with the sheet code path.

# 7. Rollout gate (do not skip)

1. PRD 25 import complete and `verify` PASS.
2. `tools/shadow_diff.py --all` exits 0 for all 10 profiles.
3. `--dry-run` for `default`, `consulting`, `sponsor` prints a list a human approves.
4. One real send with `--limit 1 --campaign <slug>` to an address the team controls; verify exactly one
   `outreach` doc with a Message-ID and that `pending_recipients` no longer returns that address.
5. Only then record the enablement in the PR description, with the shadow-diff summary pasted in.

# 8. Testing

| Test | Assertion |
|---|---|
| `test_selection.py` | Suppressed, `do_not_contact`, already-contacted and duplicate addresses are all excluded; stop-word filtering matches a fixture of the current 60-word list |
| `test_claim_flow.py` | Claim → confirm produces one `sent` doc; a stale `queued` claim (>30 min) becomes `failed/ambiguous-claim` and is not reselected; two claims for the same address/day raise the unique-index error and are handled as "skip" |
| `test_bounce.py` | `record_bounce` creates an active suppression, sets `emails[].status="bounced"`, deletes nothing; a `mailer-daemon` sender is ignored |
| `test_no_sheet_writes.py` | Monkeypatch `gspread` to raise on any `append_row`/`delete_rows`/`clear` and run both scripts end-to-end in dry-run |

# 9. Acceptance Criteria

1. `python GMailer/send_org_emails.py alumn --dry-run` prints the same recipients as the sheet path
   (`--backend sheets`) — the shadow diff is 0/0.
2. A real `--limit 1` send creates exactly one `outreach` doc with `message.message_id`; an immediate re-run
   selects nothing for that campaign and prints `0 recipients`.
3. `python GMailer/clean_bounces.py --dry-run` lists planned suppressions and performs no sheet operation.
4. `grep -rn "delete_rows\|append_row\|ws.clear()" GMailer email_monitor` → no matches.
5. `grep -rn "gspread" GMailer email_monitor` → only the deprecated `--backend sheets` path plus
   `tools/shadow_diff.py`.
6. `python -m sgc.cli query outreach --where campaign_slug=alumni-2026 --limit 3` shows Message-ID-less legacy
   rows plus new rows with Message-IDs.
7. `python -m sgc.cli query suppressions --limit 20` shows the test suppression; the org still exists.
8. `email_monitor` bounce unit test proves the extracted recipient (not `mailer-daemon`) is suppressed.

# 10. Risks

| Risk | Mitigation |
|---|---|
| Wrong recipient set ⇒ wrong people emailed | Shadow diff + human-approved dry-run + `--limit 1` canary |
| A real send happens during testing | Use a campaign of one test org, or point `SENDER_EMAIL` at a local SMTP catcher (`smtpd` debug server) for the automated tests; never use the production list |
| Claim row left `queued` blocks a real recipient | Ambiguity rule reports them; a `sgc.cli` command to resolve a claim is out of scope — the report tells a human to check Sent mail and delete the claim |
| `campaigns.email_defaults` seeds drift from `.env` | First run writes them; PRD 30 deletes the env copies, so there is one source afterwards |
| `email_monitor`'s subject→campaign index misses a campaign | Fallback `campaign_slug=null` + `tags:["unmatched-campaign"]`; never guess |

# 11. Implementation Notes

- Do not touch `DELAY_BETWEEN_EMAILS` or the 600 s floor. Sending behaviour must be byte-identical apart from
  the added `Message-ID` header.
- `make_msgid(domain="seattlegivecamp.org")` — the domain only needs to be plausible for the header.
- Keep `--dry-run` writing **nothing** to Mongo (not even claims); print the plan instead.
- `clean_bounces.py` currently walks every `.env.*`; preserve that order and its failure tolerance (one bad
  profile must not abort the rest).
- Log lines must not contain full email addresses at INFO in CI output (mask to `j***@example.com`) — the
  reports already carry the real values.
