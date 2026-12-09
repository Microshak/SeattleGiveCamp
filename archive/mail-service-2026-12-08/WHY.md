# Fundraising/mail_service

Was: `email3.py` (plus a near-duplicate `email3 copy.py`) — a top-level Microsoft Graph device-code script that tried to send M365 mail.
Why it stopped: it reads `Application_id`, `Tenant_id` and `email_address` from `Fundraising/.env`; no app registration or tenant exists in the repo, so `msal.PublicClientApplication(None, authority=.../None)` cannot acquire a token. It is a demo script with no functions, a duplicate copy and a gitignored `token_cache.bin`. It never sent an email (0 attempts).
Replaced by: `GMailer/` — the SMTP sender with the 3,918-send outreach ledger.
Worth rescuing: nothing. If the org ever gets a Microsoft tenant, write a small adapter against `sgc/repo/outreach.py` instead of reviving this.
