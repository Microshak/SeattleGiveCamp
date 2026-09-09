**SEATTLE GIVECAMP**

**Nonprofit Outreach via GiveButter Engage**

_Product Requirements Document — DRAFT_

Version 0.1 — Draft | Author: Mike | Campaign: Nonprofit recruitment

# 1. Summary

Send nonprofit-application outreach emails via **GiveButter Engage** instead of Gmail SMTP (which rate-limits bulk sending). Read the nonprofit list from the **"Filtered Charities"** Google Sheet, import them as GiveButter contacts, send the email via the Engage UI (browser-automated), and write the result back to **"Outreach Tracking"**.

# 2. Problem / Why

Gmail throttles bulk sends ("getting taxed out"). GiveButter Engage is already set up and has sent email before, so it is the natural replacement — with one constraint: **Engage has no API for sending email**, so the send step is UI-driven and must be automated through the browser (like the Meetup/Reddit work).

# 3. Goals & Success Metrics

- Email every eligible nonprofit in "Filtered Charities".
- 100% write-back to "Outreach Tracking" (same contract as GMailer).
- Send from `michael@seattlegivecamp.org` (verified).

# 4. Approach / Components

1. **Read** — gspread reads "Filtered Charities" (Name, Email), applying the same dedupe/filter rules as GMailer (`send_org_emails.py`).
2. **Import** — add nonprofits as GiveButter contacts (tagged `nonprofit-2026`) via the dashboard **Imports** (CSV) flow.
3. **Compose + Send** — Engage → New Email: subject + body from `GMailer/email/email.html`, audience = the `nonprofit-2026` tag, send from `michael@`.
4. **Write back** — append `[name, "Mike", email]` to "Outreach Tracking".

# 5. Verified findings (2026-09)

- **Engage is set up:** domain `seattlegivecamp.org` connected + DNS-verified.
- **Senders:** `michael@` ✅, `toss@` ✅, `josh@` ✅ (verified); `general@` ⚠️ unverified.
- **No email-send API** — Engage send is UI-only. The public API (`api.givebutter.com/v1`) covers campaigns/contacts/transactions/data only; key is at *Settings → Integrations → API Keys* (not visible in this account's UI currently).
- **Contacts import** lives under *Settings → Imports*.

# 6. Implementation Phases

1. **Sheet → import CSV** — script reads "Filtered Charities", dedupes against "Outreach Tracking", emits a GiveButter import CSV.
2. **Automate import** — drive the GiveButter Imports flow (upload CSV, tag `nonprofit-2026`).
3. **Automate send** — drive Engage New Email (subject/body from template, audience = tag, send). Pilot first with review-before-send.
4. **Write-back** — append to "Outreach Tracking" after a successful send.

# 7. Open Questions

- Sender display name: "Mike Roshak" vs "Seattle GiveCamp"?
- Send to the full filtered list, or a pilot subset first?
- Contact tag naming: `nonprofit-2026` ok?

# 8. Risks

- Engage UI automation fragility (editor + audience selectors) → mitigate with a review-before-send pilot and by reusing selectors from a manual run.
- Cold-outreach deliverability in Engage → send in small batches; respect Engage's audience/rate guidance.

_- End of Document -_
