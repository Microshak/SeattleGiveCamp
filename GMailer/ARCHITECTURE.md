# Architecture

This document provides an overview of the system architecture for the Seattle GiveCamp Nonprofit Email Outreach project.

---

## Overview

The application automates outreach to nonprofit organizations by sending personalized emails using recipient and ledger data from MongoDB. Google Sheets remains only as a read-only review mirror (and, until PRD 30, as a deprecated shadow-diff input). It runs as a script and uses environment variables for configuration and secrets.

---

## Components

### 1. MongoDB (source of truth)

- **Purpose:** `organizations` / `people` supply recipients; `outreach` is the append-only send ledger; `suppressions` blocks bounced or opted-out addresses.
- **Access:** `sgc.db` (`pymongo`), one client for the repo.
- **Libraries:** `pymongo`, `python-dotenv`.
- **Legacy Sheets:** the read-only `get_email_list_sheets()` path remains only for `--backend sheets` and `tools/shadow_diff.py`; it is deleted in PRD 30.

### 2. Email Sending

- **Purpose:** Sends HTML emails (with inline images and optional attachments) to filtered nonprofit contacts.
- **SMTP:** Gmail SMTP server (`smtp.gmail.com`).
- **Authentication:** Uses an app password for the sender account.
- **Libraries:** `smtplib`, `email`.

### 3. Configuration and Secrets

- **File:** `.env`
- **Contents:** API keys, credentials, and configuration values.
- **Loading:** Via `python-dotenv`.

### 4. Filtering Logic

- Excludes addresses already contacted for the campaign (queried from `outreach`).
- Excludes active `suppressions`, `do_not_contact` organizations, and `invalid`/`bounced` addresses.
- Applies the stop-word list stored in `settings["filters"]` unless the campaign's `filter_mode` is `FALSE`.

---

## Data Flow

1. **Load Configuration:**  
   The script loads environment variables from `.env`.

2. **Resolve recipients from MongoDB:**  
   `pending_recipients(campaign_slug)` resolves the campaign audience, drops contacted/suppressed addresses, dedupes by normalized email, and applies the stop-word list.

3. **Claim → guard → send → confirm:**  
   Each send is claimed in `outreach` with a unique event key, re-checked against suppressions, sent with an RFC-822 `Message-ID`, then confirmed on the same document. A crashed claim is reported as ambiguous and never retried automatically.

4. **Send Emails:**  
   For each recipient, sends a personalized HTML email with an inline logo and optional attachment.

5. **Delay:**  
   Waits a configurable amount of time between emails (600-second floor) to avoid rate limits.

---

## Security

- All secrets and credentials are stored in `.env` and ignored by git.
- Service account credentials are also ignored by git.
- No secrets are hardcoded in the source code.

---

## Deployment

- Designed to run as a command-line script on Linux.
- Requires Python 3.10+ and the listed dependencies in `requirements.txt`.

---

## Extensibility

- Additional filtering or personalization logic can be added in the main script.
- Email templates can be updated in `email.html`.