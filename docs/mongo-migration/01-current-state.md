# 01 — Current state: every place we use Google Sheets

> **Measured 2026-12-05** by connecting to all seven spreadsheets with the service account
> (`GMailer/seattlegivecamp-1373-0bf9a18afc34.json`) and dumping title, tab list, headers, row counts,
> fill rates and duplicate emails. Numbers below are live data, not estimates.
>
> Scope: the seven spreadsheets the code opens, the 24 tabs inside them (20 holding data), the 18 scripts that import
> `gspread`, and the 4 that call into them. Financial workbooks (Vanguard/donor monthly reports), Google Forms responses and the
> GiveButter signup data are **not** touched by any script in this repo and are out of scope.

---

## 1. The seven spreadsheets

| # | Spreadsheet (id) | Title | Tabs | Data rows | What it really is |
|---|------------------|-------|------|-----------|-------------------|
| 1 | `1R9abQ2pbaiypiI3tnsqcdT05F4kk9p79hmaVC9meRGA` | *Filtered Charities* | 7 | 10,309 | The workhorse: nonprofit prospect directory + email ledger + consulting firms + venue pipeline |
| 2 | `1B4YouiAPKy_kRUdYcjxtpPk7zKpdURdoSncXSNjIFc0` | *Sponsors* | 4 | 1,738 | Sponsor companies, the forms we fill, and a mixed email/URL log |
| 3 | `14ydq_hhb1zivbkfWn4koSA5CwGlLpPmKNsqB51ITk8A` | *Alumn* | 2 | 512 | Past-volunteer email list + its ledger |
| 4 | `1N-O4aNEIrv2louiTeEOaSEkGiKGOcxezONqDzLBdU3c` | *Volunteer* | 3 | 403 | 2026 volunteers, 2025/26 alumni, an **empty headerless** ledger |
| 5 | `1z0Xck2Ux51zLFzfAj7BAtKVYVAX_s67lCXKeIl9p5Hk` | *Volunteer Channel* | 4 | 38 | Channel registry (26 rows) + university career centers |
| 6 | `15VaS7JSNN8p8eOI98eBPShnQHVWA4cB4lc-xuX1ZiO4` | *Student Groups* | 2 | 14 | 7 campus clubs |
| 7 | `16zH7bcmosd1dCum3_kiojb4ovOfr9NjcBfmNsDH7-dk` | *Colleges* | 2 | 12 | 6 college departments |

**Totals:** 7 spreadsheets · 24 tabs (20 with data) · **13,027 data rows** · roughly **7,900 distinct email
addresses** before cross-tab dedupe.

### Tab inventory

| Spreadsheet | Tab | Rows | Header row | Role (from code + docs) |
|---|---|---|---|---|
| Filtered Charities | `Filtered Charities` | 6,417 | 23 cols: `CharityId, Name, Status, EntityWebsite, FederalTaxExemptText, Email, Purpose, EntityPhoneNumber, Legal*Address, Entity*Address, Mailing*Address` | **Read-only import.** IRS-style 501(c)(3) export; `CharityId` is the only stable key in the whole system |
| | `Outreach Tracking` | 3,613 | `Charity, Assignee, Notes` | Append-only email ledger. **Column C holds the email**, not notes |
| | `Consulting Companies` | 119 | 14 cols incl. `email_status, send_status, tracked_link` | Consulting-firm prospects (Clutch + Management Consulted) |
| | `Consulting Tracking` | 0 | `Name, Who, Email` | Created by GMailer, never used |
| | `Venue Sources` | 80 | 15 cols `status, found, phone, email, last_run, url_status…` | Venue discovery input/state |
| | `Venues` | 80 | 25 cols incl. `phone, phone_alt, email_status, call_status, call_outcome, send_status, tracked_link` | Venue call/email output — **same 80 entities as `Venue Sources`** |
| | `Venue Tracking` | 0 | `Name, Who, Email` | Never used (venue program closed) |
| Sponsors | `Nonprofits` | 898 | `Name, Email` | **Misnamed: these are companies** (Filter Digital, Pariveda…), sponsor prospects |
| | `Companies` | 809 | **no header — row 1 is data**, columns reversed: `website, name` | 809 sponsor companies, **read by no code** |
| | `Tracking` | 19 | `Name, Who, Email` | Log with **mixed semantics**: 19 emails from GMailer + form URLs from FormFillerouter |
| | `Forms` | 13 | `Company, URL` | Manual list of sponsorship application forms (config expects 3 cols, sheet has 2) |
| Alumn | `Alumn` | 245 | `Name, Email` (title is misspelled "Alumn") | Alumni list used by the `.env.alumn` mailer profile and by `report_extract` |
| | `Tracking` | 267 | `Name, Sender, Email` | Email ledger — **267 distinct addresses against a 245-address list**; 22 ledger addresses are not in the list and nothing records whether they were deleted, renamed, or sent twice |
| Volunteer | `Volunteer` | 128 | `Name, Email, When, Phone, Comment` | 2026 volunteer signups (last 3 columns 100% empty) |
| | `Tracking` | 0 | **none — no header row** | Empty. The first future append lands in row 1 and is then skipped as a "header" ⇒ guaranteed double-send |
| | `Alum` | 275 | `Name, Email` | Second alumni list (overlaps #3; 7 duplicate emails internally) |
| Volunteer Channel | `Volunteer Channels` | 26 | 10 cols `channel_id … clicks_signups` | The channel registry — 5 statuses, tracked UTM links, copy, posted_at |
| | `University Career Centers` | 6 | `Name, Email` | 6 coordinators |
| | `University Tracking` | 6 | `Name, Sender, Email` | Ledger |
| | `Sheet1` | 0 | none | Dead tab |
| Student Groups | `Group` | 7 | `Name, Email, School, LinkedIn` | Campus clubs |
| | `Tracking` | 7 | `Charity, Assignee, Notes` | Ledger (labels are wrong: data is `name, Mike, email`) |
| Colleges | `College` | 6 | `Name, Email` | Departments |
| | `Tracking` | 6 | `Charity, Assignee, Notes` | Ledger |

---

## 2. Who reads and writes what

18 scripts import `gspread`; 4 more depend on it through `email_monitor/sheets.py`. 15 write, 3 read only. Two do a
full-tab `ws.clear()` + rewrite, and two delete rows.

| Script | Sheets touched | Access pattern | Cols it depends on |
|---|---|---|---|
| `GMailer/send_org_emails.py` | any of 9 (source tab + ledger) via `.env.<profile>` | `get_all_values()` ×2, then **one `append_row([name,"Mike",email])` per email**, re-opening the spreadsheet *per message* | source: `Email`,`Name` **by name**; ledger: **column C by position** |
| `GMailer/clean_bounces.py` | walks **all 10 `.env.*` profiles**, 9 tabs | read all, `ws.delete_rows(i)` **first match only**, per bounce | `Email` by name |
| `email_monitor/sheets.py` (+ `graph.py`, `router.py`, `scheduler.py`, `bounce_handler.py`) | Sponsors/`Nonprofits`, or whichever campaign matches the subject | read all, `delete_rows` by email | `Email` by name |
| `Venues/venue_contacts.py` | `Venue Sources`, `Venues`, `Venue Tracking` | `read_tab()` **by header name**; writes with **`ws.clear()` then full rewrite** (300×25 grid) | all 25/15 columns; `HUMAN_COLS` whitelist |
| `Consulting/normalize.py` | `Consulting Companies` | `ws.clear()` + full rewrite, **hard-coded tab name** | 14 fixed columns |
| `FormFillerouter/google_sheets.py` | Sponsors/`Forms` + `Tracking` | read `Forms` (skip row 1 as header), append `[company,"Mike",url]` to `Tracking` | YAML-configured indices |
| `volunteer_campaign/link_generator.py` | Volunteer Channel/`Volunteer Channels` | **creates the tab**, rewrites headers if they differ, appends 26 rows in fixed order, `update_cell(5)` | 10 fixed columns |
| `volunteer_campaign/copy_generator.py` | same | read whole tab, `update_cell(F)` + `update_cell(G,"drafted")` | copy/status |
| `volunteer_campaign/send_next.py` | same | read whole tab, **row order = send queue**, `update_cell(G/H/I)` | platform/status/copy/target_url |
| `volunteer_campaign/reddit_post.py` | same | read whole tab; posts the **`.md` file body, not the sheet copy** | status/target_url |
| `volunteer_campaign/meetup_{fill,send,pilot_send,finalize,strip_footer}.py` | same | blind rewrites of column F (`copy`); `meetup_send.py` writes `"sent"` into **`posted_at`** (off-by-one) | positional `[5]`, `[6]`, and a hard-coded `8` |
| `volunteer_campaign/nonprofit_engage.py` | Filtered Charities + Outreach Tracking | read all (6,417 + 3,613 rows) every run; writes a local CSV | **the only name-based reader** |
| `volunteer_campaign/nonprofit_track.py` | Outreach Tracking | `append_rows` in 500-row chunks | positional 3 cols |
| `volunteer_campaign/report_extract.py` | all 7 spreadsheets, 13 full-tab reads per run | `len(get_all_values())-1` counts | hard-coded ids + `r[6]` status |
| `volunteer_campaign/geekwire_submit.py` | none (but hard-codes a duplicate tracked link) | — | — |

Everything else in the repo (`Fundraising/`, `linkedin/`, `llm-server/`, `telegram-mcp/`) has **no**
Sheets code.

---

## 3. What is actually in the data

| Signal | Finding |
|---|---|
| Nonprofit directory | 6,417 orgs, all `501(c)(3)`, 3 statuses (`Active` 6,088 / `Delinquent` 200 / `Merged` 129), 77% have a website, 100% have an email, **120 duplicate emails** (one address appears 9×) |
| Email contact history | 3,613 rows, 3,610 distinct addresses, **single assignee "Mike"**, no timestamp, no subject, no campaign, no status |
| Consulting | 119 firms, 107 emails, `email_status` ∈ `verified-published` 55 / `unconfirmed` 56 / `unverified` 8, **`send_status` 100% empty** ⇒ sends never started |
| Venues | 80 rows duplicated across two tabs, 69 phones, **19 emails (17 unique)**, `call_status` 100% `new` ⇒ **no calls logged**, `email_status` ∈ `unresolved` 59 / `mx-candidate` 21 |
| Sponsors | 898 companies with email; 809 companies with **no header row** and reversed columns; 13 forms; ledger mixes 19 emails + URLs |
| Volunteers | 128 signups, **0 phone numbers**; alumni exist twice (245 + 275 rows) with 7 internal dupes |
| Channels | 26 channels: `drafted` 7, `posted` 7, `sent` 5, `skipped` 5, `rejected` 2. `linked` (the documented initial state) no longer exists; `sent` is **not** in the PRD's state machine |
| Volume | Full-tab reads of the big tabs already return **`429 Quota exceeded`** on a cold cache — the tooling is at the Sheets API limit today |

## 4. Why the sheets hurt

These are the concrete failure modes the migration has to remove. Each is evidence from code, not theory.

1. **No stable identity.** No script reads or writes an id. Join keys are exact `Name` (Venues), exact
   `Email` string (bounce cleanup), exact URL (`FormFillerouter`), or `norm_domain` (Consulting). Reorder
   a tab, rename an org, or change an email's case and the record is orphaned, duplicated or deleted
   wrongly. `CharityId` is the only real key in the system and nothing uses it as a foreign key.
2. **Column C means three different things.** Email (5 tabs), a URL (Sponsors `Tracking`), and "Notes"
   (its own header). Two codebases append to the same tab with conflicting meaning.
3. **Three incompatible ledger schemas** for the same concept: `Name/Sender/Email`,
   `Charity/Assignee/Notes`, and `Name/Who/Email`. Any header-based reader mis-maps two of the three.
4. **Destructive rewrites collide with row deletes.** `venue_contacts.py` and `normalize.py` do
   `ws.clear()` + full rewrite from a **local CSV**; `clean_bounces.py` and `email_monitor` delete rows.
   A bounce-removed org returns on the next push, and any human edit outside a whitelist is destroyed.
5. **Bounce handling deletes the source record.** `email_monitor` removes the *prospect* row instead of
   recording a suppression — losing the company and its history, and re-adding it next import.
6. **Double-send surface is wide open.** The only ledger is an append-after-send with no message id, no
   timestamp, no status, and no run marker. Crash between send and log ⇒ duplicate. A headerless ledger
   (`Volunteer/Tracking`) ⇒ *every* recipient is re-sent. Case-differing emails bypass the check entirely.
   The Alumni ledger shows the drift: 267 distinct addresses against a 245-address list, with no timestamp or message id to tell whether the extra 22 were deleted, renamed, or sent twice.
7. **Column order is the schema.** 5 scripts duplicate the same `HEADERS` list; adding a column needs 5
   synchronized edits. About 15 call sites use raw indices (`r[5]`, `r[6]`, a hard-coded `8` that writes
   `"sent"` into `posted_at`). `copy_generator` identifies rows by `values.index(row)` — value equality,
   so two identical rows hit the same row number.
8. **Row order is business logic.** `send_next.py`/`reddit_post.py` take "the first matching row" as the
   next send; `link_generator` append order is the priority order. There is no explicit `priority` field,
   so any sort/insert silently reorders the queue.
9. **Two sources of truth per channel.** `reddit_post.py` posts `outreach/<id>.md`, while `copy_generator`
   writes the sheet `copy` column and four Meetup scripts rewrite that file. Editing in the sheet can have
   no effect on what gets posted.
10. **Hard-coded ids and config drift.** `report_extract.py` hard-codes 7 spreadsheet ids + tab names and
    ignores the env vars; `FormFillerouter/targets.yaml` hard-codes a spreadsheet id; `normalize.py`
    hard-codes the tab name. Six scripts hard-code the service-account path.
11. **Naming lies.** `Sponsors/Nonprofits` holds companies. `Alumn` vs `Alum` are two different lists.
    `College` has 6 rows while `University Career Centers` has 6 different ones. `Companies` has no header.
12. **Quota.** 13 full-tab reads per report run; a 6,417-row download per bounce. Already 429s.

## 5. What is *not* a Google Sheet (and stays)

| Store | Where | Decision |
|---|---|---|
| Email-thread state + audit log | `email_monitor/thread_store.db` (SQLite, WAL) | Keep as-is in this program; it is already a database. Optional later consolidation. |
| Knowledge base vectors | `email_monitor/mail_service/.../milvus_lite.db` | Out of scope |
| Per-send rate-limit state | `logs/meetup_send_state.json`, `logs/reddit_send_state.json` (`{"last_send": …}`) | Fold into `runs` collection (PRD 27) |
| Local CSV mirrors | `Venues/data/*.csv`, `Consulting/data/registry.csv`, `GMailer/data/*.csv` | Superseded by Mongo; keep as seed/snapshot inputs, stop treating as source of truth |
| Browser profiles, LinkedIn exports, outreach copy `.md` | `volunteer_campaign/.profiles/`, `linkedin/`, `outreach/` | Out of scope; `.md` copy becomes a **generated export** (PRD 27) |
| Financial workbooks, donor reports | Not in this repo | Out of scope |

## 6. Assumptions recorded

- The Mongo *idea* came from the connection string already present in the repo-root `.env`
  (`mongodb=mongodb+srv://…@seattlegivecamp.5ojqca1.mongodb.net/`). That is treated as the intended target
  cluster. **The credentials in it do not currently authenticate** — PRD 24 gates on fixing that.
- Multiple campaigns share one tab (`Filtered Charities` is used by `.env`, `.env.volunteer`, `.env.venue`
  and `nonprofit_*`), so campaign identity must become an explicit field, not "which spreadsheet am I in".
- The venue program is closed (PRD 22/23 marked ✅ 2026-09-25), so venue data is migrated for completeness
  and read-only use, not because anyone is about to call 80 venues.
- Sending is live and irreversible: the mailer PRD requires a shadow-diff against the sheet before any
  Mongo-driven send is enabled.
