# GMailer — the live sender

This directory is Seattle GiveCamp's production email sender. It is a script a human runs from a terminal,
not the console. Running it **sends real email**; there is no dry run and no approval prompt in here.

## Run it

```bash
./run_emailer.sh                 # default profile, .env
./run_emailer.sh sponsor         # .env.sponsor
.venv/bin/python send_org_emails.py sponsor
```

`run_emailer.sh` sources `.env.<profile>` (or `.env`), then runs `send_org_emails.py <profile>`.

## Profiles and templates

The profile files are `.env` plus ten `.env.<profile>` variants: `alumn`, `college`, `consulting`, `sponsor`,
`studentgroup`, `university`, `v1d`, `v1m`, `venue`, `volunteer`. A profile sets the campaign, template and
SMTP settings, e.g. `EMAIL_HTML_FILE=email/venue.html`, `EMAIL_SUBJECT=…`, `SENDER_EMAIL=…`,
`SENDER_PASSWORD=…`, `SMTP_HOST=smtp.gmail.com`, `SMTP_PORT=465`. Templates are in `email/`.

## How a send is protected

Before SMTP, `_claim()` writes an `outreach` row with
`event_key = claim|<campaign>|<email_normalized>|<run_date>`. A second run cannot claim the same recipient on
the same day. The address is re-checked against `suppressions`, sent with an explicit RFC-822 `Message-ID`,
then `_confirm()` records that Message-ID and status `sent`. Failures call `_fail()` with a reason. A claim
older than 30 minutes is reported as `ambiguous` and is never retried automatically.

`clean_bounces.py` is the live bounce cleaner: it scans the inbox for delivery failures and records
suppressions (`--dry-run` previews, no writes, no deletions).

## Security warning — the `.env` files are treated as committed and hold a live password

Every `.env*` profile here contains the same Gmail **app password** in plaintext (`SENDER_PASSWORD`; one value
repeated in all eleven files). `GMailer/.gitignore` excludes them from new commits, but they are still
plaintext credentials in a public repository's working tree, and any copy or earlier commit of this directory
exposes them. Treat the `.env` files as committed and leaked.

Rotate the app password by hand and follow `../SECURITY.md`. Never add a new secret to these files and never
paste one into a test, fixture, log or chat message.

## Notes

- SMTP only: `smtp.gmail.com`, SSL 465 by default, app password, no OAuth.
- The outreach ledger lives in MongoDB through `sgc/`; this directory does not own the schema.
- Do not import from `archive/` — the retired reply reader there is history only, and the live bounce path is
  `clean_bounces.py`.
