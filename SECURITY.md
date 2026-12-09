# Security — credentials that must be rotated

This repository is **public**. Treat every credential that has ever touched it as compromised. This file is the
rotation list; it deliberately does not repeat any secret value.

## Rotate by hand

| # | Credential | Where it is / was | What to do |
|---|---|---|---|
| 1 | Password for the `Michael@SeattleGiveCamp.org` mailbox | `Notes.md` (tracked, in public git history) | **The value is already in git history.** Replacing it in `Notes.md` on 2026-12-08 did not remove it from history and does not un-leak it. Sign in, change the password, revoke active sessions, then enable 2FA. A history rewrite is optional and is a human decision. |
| 2 | `SENDER_PASSWORD` — the Gmail app password the sender uses | `GMailer/.env*` profile files (plaintext; ignored by git today, but live in the working tree and in any copy made of this directory) | Revoke the app password in the Google account, generate a new one, and keep it only in the untracked local `.env`. Never commit an `.env*` file. |
| 3 | Gmail app password and Telegram bot token in the retired reply reader | `archive/email-monitor-2026-12-08/.env` (ignored, local only) | Revoke both if that archive ever leaves this machine. The code is retired; the secrets should be too. |
| 4 | Production MongoDB Atlas URI (user + password) | root `.env` (untracked; read-only for agents) | Never commit it. If it was ever copied off this machine, rotate the Atlas database user. Tests must use a local throwaway database via `SGC_MONGODB_URI`. |
| 5 | OAuth key file `GMailer/seattlegivecamp-1373-0bf9a18afc34.json` | local, untracked | The integration it served is retired. Revoke the key in the cloud console and delete the file. |

## Rules

- **No new secret in any file**: not `Notes.md`, not `.env*`, not tests, fixtures, docs, logs or chat.
- The root `.env` points at production. Agents treat it as read-only and never connect to it for tests.
- If you need to refer to a credential, describe it and link here; never paste the value.
- `.env*` files and `Notes.md` are public and must never gain a new secret (see `AGENTS.md`).

## History

`Notes.md` has been tracked in this public repository, so the old mailbox password must be assumed public no
matter what the file says today. Scrubbing the file reduces casual copying; it is not a fix. Rotation is the
fix, and it is a human step.
