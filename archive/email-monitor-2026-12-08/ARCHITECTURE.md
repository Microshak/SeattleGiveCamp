# Email Monitor — Architecture (LangGraph + Phoenix)

## Overview

The **Seattle GiveCamp Email Monitor** is an autonomous email processing pipeline built on **LangGraph** with **Arize Phoenix** observability:

1. **Polls** Gmail IMAP for unread messages (APScheduler, configurable interval)
2. **Processes** each email through a LangGraph state graph (fetch → prefilter → classify → KB search → route → respond)
3. **Classifies** each email using a local LLM (Qwen 3.5 via llama.cpp OpenAI-compatible API)
4. **Routes** emails based on intent + confidence thresholds (with LangGraph conditional edges)
5. **Responds** with templated or LLM-drafted replies via SMTP — or escalates to Telegram using LangGraph's `interrupt()` for human-in-the-loop
6. **Persists** full audit trail in SQLite + Milvus Lite, with LangGraph checkpointer for graph state
7. **Traces** every node transition via Phoenix + OpenInference for full observability
8. **Records** inbound inquiries and bounces in the MongoDB outreach ledger

> **Architecture**: LangGraph state graph with conditional routing + Phoenix OTel tracing. Human escalation uses LangGraph's `interrupt()` to pause the graph until the human replies via Telegram.

---

## Tech Stack

| Component | Technology |
|-----------|-----------|
| Language | Python 3.10+ |
| Graph Engine | **LangGraph** (`langgraph` ≥0.2.0) |
| Scheduling | APScheduler (BackgroundScheduler, interval trigger) |
| Observability | **Arize Phoenix** (self-hosted container) + OpenInference OTel |
| Checkpointer | **LangGraph SqliteSaver** (WAL mode) |
| LLM | Qwen 3.5 35B (`qwen3.5-35b-a3b`) via llama.cpp server (`localhost:8080/v1`) |
| LLM Client | OpenAI Python SDK (base_url override to llama.cpp) |
| Email Ingest | `imaplib` (stdlib) — Gmail IMAP |
| Email Send | `smtplib` (stdlib) — Gmail SMTP |
| Vector DB | Milvus Lite (embedded, file-based) |
| Embeddings | SentenceTransformers (`all-MiniLM-L6-v2`, 384-dim) |
| Audit Trail | SQLite 3 (WAL mode) — `response_log` table |
| Notification | Telegram (python-telegram-bot v20+) |
| Outreach ledger | MongoDB (`outreach` / `suppressions`) via the `sgc` package |
| Async | asyncio + threading (Telegram bot in background thread) |

---

## Directory Structure

```
email_monitor/
├── main.py            # Entry point, APScheduler + LangGraph lifecycle
├── graph.py           # LangGraph state graph (core pipeline)
├── phoenix_setup.py   # Phoenix OTel tracing setup
├── docker-compose.yml # Phoenix container for observability
├── config.py          # Centralized settings (env vars, 12-factor pattern)
├── auth.py            # Gmail IMAP/SMTP connection (app password auth)
├── poller.py          # IMAP fetch, SMTP send, spam folder management
├── classifier.py      # PhiClassifier — LLM intent classification & drafting
├── router.py          # Legacy — intent handlers (kept for reference)
├── composer.py        # Bridge between router decisions and SMTP send
├── templates.py       # HTML email templates (dropout, 501(c)(3), footer)
├── scheduler.py       # Legacy — APScheduler orchestration (replaced by graph.py)
├── db.py              # SQLite thread store + response audit log
├── kb.py              # KnowledgeBaseManager — Milvus indexing & search
├── ledger.py          # MongoDB outreach ledger + suppressions (PRD 26)
├── telegram_bot.py    # Telegram escalation alerts & human reply relay
├── requirements.txt   # Python dependencies
└── kb/                # Knowledge base markdown files (FAQ documents)
```

---

## LangGraph State Graph

The core pipeline is defined as a `StateGraph` in `graph.py`.  Every node transition is automatically traced by Phoenix.

### State (`EmailState`)

```python
class EmailState(TypedDict):
    messages: list[dict]        # batch of unread emails from IMAP
    msg_index: int              # pointer into the batch
    current_msg: dict           # email being processed right now
    classification: dict        # LLM output (intent, confidence, slots)
    kb_hits: list[dict]         # Milvus search results
    action: str                 # sent | escalated | moved_to_spam | deleted
    handler: str                # template | phi_draft | human_relay | spam_handler
    response_body: str          # drafted email body (if any)
    escalated: bool             # whether human escalation was triggered
    cycle_complete: bool        # whether the poll cycle is done
```

### Graph Flow

```
START
  │
  ▼
node_fetch_emails          ←── cycle start
  │ (no unread → END)
  ▼
node_load_current_msg       ←── loop back per email ──────┐
  │                                                       │
  ▼                                                       │
node_prefilter                                            │
  ├─ spam  → node_handle_spam  ──────────┐               │
  ├─ bounce → node_handle_bounce ────────┤               │
  └─ ok    → node_classify               │               │
               │                          │               │
               ▼                          │               │
          node_safe_override              │               │
               │                          │               │
               ▼                          │               │
          node_kb_retrieval               │               │
               │                          │               │
               ▼                          │               │
          node_route_by_intent            │               │
     ┌─────────┼─────────┐               │               │
     ▼         ▼         ▼               │               │
  volunteer  sponsor  event_question      │               │
     │         │         │               │               │
     ▼         ▼         ▼               │               │
  media     general/unclear              │               │
     │         │                          │               │
     ▼         ▼                          │               │
  handler nodes ─────────────────────────┤               │
     │ (sent → node_send_response)       │               │
     │ (escalated → node_escalate)       │               │
     │ (spam/bounce → direct)            │               │
     │                                    │               │
     ▼                                    ▼               │
  node_send_response        node_escalate (interrupt!)    │
     │                           │                        │
     ▼                           ▼                        │
          node_log_result  ←──────┘                       │
               │                                          │
               ▼                                          │
          node_next_email ────────────────────────────────┘
               │ (no more emails)
               ▼
              END
```

### Conditional Routing

| Edge | Condition | Outcome |
|------|-----------|---------|
| `node_prefilter` → | spam pattern match | → `node_handle_spam` |
| | bounce pattern match | → `node_handle_bounce` |
| | otherwise | → `node_classify` |
| `node_route_by_intent` → | intent + confidence | → specific handler or `node_escalate` |
| `node_*_handler` → | has response body | → `node_send_response` |
| | escalated | → `node_escalate` |
| | spam/bounce | → `node_log_result` |

### Human-in-the-Loop with `interrupt()`

The `node_escalate` node uses LangGraph's `interrupt()` to **pause** the graph:

```python
def node_escalate(state: EmailState) -> dict:
    send_escalation_to_telegram(state)
    human_response = interrupt({"escalated": True, "thread_id": ...})
    # Graph PAUSES here until human replies
    if human_response:
        send_human_reply_as_email(human_response)
    return {"escalated": False, "action": "sent"}
```

This replaces the previous fragile pattern of:
- Background async thread for Telegram
- In-memory `_escalation_map` (message_id → thread_id)
- Separate reply handler in `telegram_bot.py`

The Telegram reply handler now calls `graph.update_state(config, values)` to resume.

## Module Details

### 1. `main.py` — Entry Point & Lifecycle

**Purpose**: Single entry point; initializes Phoenix tracing, starts APScheduler + LangGraph pipeline + Telegram bot.

**Key Functions**:
- `main()` — Setup Phoenix, init KB, register signal handlers, start scheduler + Telegram bot, wait on shutdown
- `_run_poll_cycle()` — Invoke the LangGraph graph with a fresh state (called by APScheduler)
- `_handle_signal()` — Graceful shutdown via `threading.Event`

**Lifecycle**:
```
main()
  → setup_phoenix()             [OTel tracing]
  → _init_kb()                  [Milvus indexing]
  → register SIGINT/SIGTERM handlers
  → start_polling()             [Telegram bot background thread]
  → APScheduler.add_job(_run_poll_cycle)  [interval + immediate]
  → wait on _shutdown_event
  → scheduler.shutdown()
  → stop_telegram()
  → shutdown_phoenix()
  → close_db()
  → kb.close()
```

---

### 2. `graph.py` — LangGraph State Graph (Core Pipeline)

**Purpose**: Defines the complete email processing pipeline as a LangGraph `StateGraph`. Replaces the orchestration previously in `scheduler.py` + `router.py`.

**Key Exports**:
- `build_email_graph() -> CompiledStateGraph` — Build and compile the graph
- `get_graph() -> CompiledStateGraph` — Singleton accessor

**Graph Nodes** (17 total):

| Node | Purpose |
|------|---------|
| `node_fetch_emails` | IMAP fetch unread batch |
| `node_load_current_msg` | Load next email from batch |
| `node_prefilter` | Spam pattern + bounce detection |
| `node_classify` | LLM intent classification |
| `node_safe_override` | Override spam if safe sender |
| `node_kb_retrieval` | Milvus semantic search |
| `node_route_by_intent` | Confidence gate + intent routing |
| `node_handle_spam` | Move to SPAM folder |
| `node_handle_bounce` | Delete + sheet removal + Telegram notify |
| `node_handle_volunteer_dropout` | CSV lookup + atomic row removal |
| `node_handle_sponsor_inquiry` | KB draft + 501(c)(3) footer + sheet dedup |
| `node_handle_event_question` | KB draft or escalate |
| `node_handle_media_inquiry` | Always escalate |
| `node_handle_general` | KB draft or escalate |
| `node_escalate` | **interrupt()** — pause graph, wait for human |
| `node_send_response` | SMTP send |
| `node_log_result` | SQLite audit log + thread update |
| `node_next_email` | Advance batch index or complete cycle |

**Checkpointer**: `SqliteSaver` (same DB as thread store) — enables crash recovery.

---

### 3. `phoenix_setup.py` — Observability

**Purpose**: Wire up Phoenix + OpenInference for automatic tracing of every LangGraph node transition.

**Key Function**: `setup_phoenix() -> bool` — Initialize OTel tracing.

**Environment Variables**:
- `PHOENIX_COLLECTOR_ENDPOINT` — gRPC endpoint (default: `http://localhost:4317`)
- `PHOENIX_API_KEY` — Optional (for Phoenix Cloud)
- `PHOENIX_PROJECT_NAME` — Project name in UI (default: `email-monitor`)

**What Phoenix Captures (zero-instrumentation)**:
- Every node invocation as a span
- Latency per node (LLM, KB search, IMAP, SMTP)
- Error rates per node
- Full input/output state at each step
- Intent distribution across all emails
- Per-email trace showing the complete path through the graph
- Human-in-the-loop wait time (how long between escalate → human reply)

**Access**: Open `http://localhost:6006` in a browser when the Docker container is running.

---

### 4. `docker-compose.yml` — Phoenix Container

```bash
# Start Phoenix observability UI + collector
docker compose -f email_monitor/docker-compose.yml up -d

# View traces
open http://localhost:6006

# Stop
docker compose -f email_monitor/docker-compose.yml down
```

The container exposes:
- Port `6006` — Phoenix web UI
- Port `4317` — OTLP gRPC collector (app sends traces here)
- Port `4318` — OTLP HTTP collector

---

### 5. `config.py` — Configuration

**Purpose**: Centralized settings via environment variables (12-factor app pattern).

**Key Class**: `Settings` (frozen dataclass, singleton instance `settings`)

| Variable | Default | Purpose |
|----------|---------|---------|
| `gmail_email`, `gmail_app_password` | — | Gmail credentials |
| `gmail_imap_host`, `gmail_imap_port` | `imap.gmail.com`, `993` | IMAP server |
| `gmail_smtp_host`, `gmail_smtp_port` | `smtp.gmail.com`, `465` | SMTP server |
| `llm_base_url` | `http://localhost:8080/v1` | llama.cpp API |
| `llm_model` | `qwen3.5-35b-a3b` | Model name for API |
| `telegram_bot_token`, `telegram_chat_id` | — | Telegram integration |
| `poll_interval_minutes` | `60` | Time between IMAP polls |
| `confidence_auto` | `0.85` | Threshold for auto-send |
| `confidence_review` | `0.70` | Threshold for audit flag |
| `milvus_db_path` | `milvus_lite.db` | Milvus Lite file path |
| `kb_dir` | `kb/` | Knowledge base markdown files |
| `db_path` | `thread_store.db` | SQLite thread store |
| `save_outputs_only` | `False` | Shadow mode (log only, no send) |
| `sponsor_campaign` | `sponsors-2026` | Campaign slug for sponsor replies |
| `volunteer_csv` | — | Volunteer roster CSV |

---

### 6. `auth.py` — Authentication

**Purpose**: Gmail IMAP/SMTP connection management using app passwords.

**Key Functions**:
- `imap_connect() -> imaplib.IMAP4_SSL` — Authenticated IMAP session
- `smtp_connect() -> smtplib.SMTP_SSL` — Authenticated SMTP session
- `validate_gmail_credentials()` — Test auth on startup

---

### 7. `poller.py` — Email Ingest & Actions

**Purpose**: IMAP fetch unread messages, extract text, send SMTP replies, manage spam folder.

**Key Functions**:

| Function | Purpose |
|----------|---------|
| `fetch_unread(top=50)` | Poll IMAP INBOX, extract headers + body, return list of email dicts |
| `send_email(to, subject, body_html)` | Send via SMTP |
| `delete_email(uid)` | Mark `\Deleted` + expunge |
| `move_to_spam(uid)` | Copy to `[Gmail]/Spam`, delete from INBOX |
| `get_processed_ids()` | Return set of already-processed message IDs (dedup via SQLite) |

**Email Dict Structure**:
```python
{
    "id": "12345",
    "conversationId": "parent-msg-id",
    "subject": "Volunteer Question",
    "sender_email": "john@example.com",
    "sender_name": "John Doe",
    "body_text": "Plain text...",
    "received": "RFC 2822 date"
}
```

**Text Extraction**: Prefers `text/plain`, falls back to `text/html` (strip tags, decode entities), handles multipart MIME.

---

### 8. `classifier.py` — Intent Classification & Drafting

**Purpose**: Local LLM-based email classification and response drafting.

**Key Class**: `PhiClassifier`

**Classification Output**:
```python
{
    "intent": "volunteer_dropout|sponsor_inquiry|event_question|media_inquiry|bounce|spam|general|unclear",
    "confidence": 0.0 - 1.0,
    "slots": {
        "contact_name": str or None,
        "contact_email": str or None,
        "specific_question": str or None,
        "event_year": str or None
    },
    "suggested_kb_query": "short query string",
    "requires_human": bool
}
```

**LLM Settings**:
- Model: `qwen3.5-35b-a3b` (llama.cpp server, local)
- Endpoint: `http://localhost:8080/v1/chat/completions`
- Temperature: 0.0 (classification), 0.3 (drafting)
- Timeout: 300s (CPU inference)
- Qwen uses `<think>...</think>` reasoning tokens; code handles both `.content` and `.reasoning_content`

**JSON Parsing Robustness**: Tries `json.loads()` → `ast.literal_eval()` → quote replacement → regex extraction → safe default (`unclear`, 0.0)

---

### 9. `router.py` — Intent Routing & Response Dispatch (Legacy)

**Purpose**: Route classified emails to intent-specific handlers based on confidence thresholds.

**Key Function**: `route(email_data, classification, kb_hits) -> dict`

**Confidence Gating** (before handler dispatch):
```
confidence >= 0.85  →  auto-handle (send immediately)
0.70 <= c < 0.85   →  handle + flag for audit
c < 0.70            →  escalate to Telegram (skip handler)
```

**Intent Handlers**:

| Intent | Handler | Logic |
|--------|---------|-------|
| `volunteer_dropout` | `_handle_volunteer_dropout` | Check CSV, remove row if found, send template |
| `sponsor_inquiry` | `_handle_sponsor_inquiry` | KB lookup → draft reply + 501(c)(3) footer → dedup sheet |
| `event_question` | `_handle_event_question` | KB lookup (min score 0.55) → draft or escalate |
| `media_inquiry` | `_handle_media_inquiry` | Always escalate (sensitive) |
| `bounce` | `_handle_bounce` | Delete from Gmail, remove from sheet, notify Telegram |
| `spam` | `_handle_spam` | Move to SPAM, log only |
| `general` / `unclear` | `_handle_general` | Same as event_question (KB → draft or escalate) |

**Action Return Value**:
```python
{
    "action": "sent|escalated|moved_to_spam|deleted_and_notified",
    "handler": "template|phi_draft|human_relay|spam_handler",
    "response": "<html body> or None",
    "escalated": bool,
    "flagged_for_audit": bool
}
```

---

### 10. `composer.py` — Response Composition

**Purpose**: Bridge between router decisions and SMTP send. Supports shadow mode.

- `compose_and_send(to, subject, body_html)` — Send via SMTP or log-only (shadow mode)
- Shadow mode (`SAVE_OUTPUTS_ONLY=true`): logs what would be sent, doesn't send

---

### 11. `templates.py` — Email Templates

**Purpose**: Static HTML templates for common responses.

| Method | Use |
|--------|-----|
| `volunteer_dropout_confirmation(name)` | Confirm removal from roster |
| `volunteer_not_found(email)` | Email not in CSV |
| `sponsor_501c3_footer()` | Tax deductibility info (appended to sponsor replies) |
| `standard_footer()` | Unsubscribe + website link |

All templates use inline CSS. HTML injection prevented via `_escape()`. EIN is currently placeholder (`XX-XXXXXXX`).

---

### 12. `scheduler.py` — Poll Orchestration (Legacy)

**Purpose**: The central orchestrator tying all modules together. APScheduler-based interval polling.

**Key Class**: `EmailPoller`

**Poll Cycle** (`run_once()`):
```
1. Validate Gmail credentials
2. Fetch 50 unread messages
3. For each message:
   a. Pre-filter spam (SPAM_SENDER_PATTERNS → move to SPAM, skip)
   b. Pre-detect bounces (sender/subject patterns → skip LLM)
   c. Get or create thread (db.py)
   d. Classify with Phi (classifier.py)
   e. Safe-sender override (if safe-sender classified as spam → general)
   f. KB retrieval (kb.py, if not dropout/unclear)
   g. Route (router.py)
   h. Sponsorship dedup (ledger.py, if subject matches)
   i. Send response or escalate (poller.py / telegram_bot.py)
```

**Spam Pre-Detection**: ~60+ sender patterns including Nextdoor, Indeed, Instacart, Temu, Facebook, Bloomberg, Kent school district, etc. Safe-sender whitelist: `your-email@gmail.com`, `@seattlegivecamp.org`.

**Bounce Pre-Detection**: Sender patterns (`mailer-daemon@*`, `postmaster@*`) + subject patterns (`"delivery status notification"`, `"undeliverable"`, `"returned mail"`, etc.)

**APScheduler Config**: `BackgroundScheduler` with interval trigger (default 60 min). Also runs once immediately on startup.

---

### 13. `db.py` — Thread State Store

**Purpose**: Persistent audit log + conversation state. Deduplicates processed messages.

**Schema** (SQLite, WAL mode):

```sql
CREATE TABLE threads (
    thread_id       TEXT PRIMARY KEY,        -- Conversation ID (IMAP Message-ID)
    contact_email   TEXT NOT NULL,
    contact_name    TEXT DEFAULT '',
    intent_history  TEXT DEFAULT '[]',       -- JSON array of {intent, confidence, timestamp}
    message_history TEXT DEFAULT '[]',       -- JSON array of {role, content, timestamp} (last 10)
    status          TEXT DEFAULT 'open'      -- open | resolved | escalated | awaiting_human
);

CREATE TABLE response_log (
    log_id              INTEGER PRIMARY KEY AUTOINCREMENT,
    thread_id           TEXT REFERENCES threads(thread_id),
    message_id          TEXT NOT NULL,       -- IMAP UID
    classification_json TEXT NOT NULL,       -- Full Phi JSON output
    kb_hits             TEXT DEFAULT '[]',   -- JSON array of Milvus results
    response_sent       TEXT DEFAULT '',     -- Email body or empty
    handler             TEXT DEFAULT '',     -- template | phi_draft | human_relay
    escalated           INTEGER DEFAULT 0
);
```

**Thread Status Lifecycle**: `open → resolved` (auto-handled) | `open → escalated` (low confidence) | `escalated → resolved` (human reply via Telegram)

---

### 14. `kb.py` — Knowledge Base & Semantic Search

**Purpose**: Index FAQ markdown files, search semantically for context injection into LLM drafts.

**Key Class**: `KnowledgeBaseManager`

| Component | Detail |
|-----------|--------|
| Embedding model | `all-MiniLM-L6-v2` (SBERT, 384-dim) |
| Vector DB | Milvus Lite (embedded, file-based, no Docker) |
| Similarity metric | Cosine distance |
| Similarity threshold | 0.55 |
| Index type | FLAT (exact search) |

**KB Documents** (in `kb/` directory):
- `general.md` — What is GiveCamp, how to apply
- `volunteer.md` — Roles, registration, code of conduct
- `sponsorship.md` — 4 tiers (Platinum $5K → Bronze $500)
- `logistics.md` — Venue, parking, meals, tech stack
- `nonprofit_status.md` — 501(c)(3), EIN, tax deductibility
- `givebutter_sponsor.md` — GiveButter campaign copy

**Change Detection**: SHA-256 hashes of markdown files in `kb_hashes.json` sidecar. On restart, only re-indexes changed documents.

---

### 15. `ledger.py` — MongoDB outreach ledger

**Purpose**: Record inbound inquiries and bounces without deleting any sheet row.

- `record_inquiry(email, subject, thread_id)` — writes an `outreach` event (`status="replied"`) and matches the subject to a campaign slug.
- `record_bounce(email, detail, campaign_slug)` — writes an active `suppressions` entry and marks the organization's address `bounced`; the organization is never removed.
- `extract_bounced_address(msg, classification)` — extracts the real recipient from the bounce body and ignores `mailer-daemon`/`postmaster` senders.
- `record_sponsor_reply(email)` — records a manual suppression when a sponsor replies to the sponsorship subject.

---

### 16. `telegram_bot.py` — Telegram Escalation

**Purpose**: Send structured escalation alerts to event owner; relay human replies back as email responses.

**Architecture**: Runs in background thread with its own persistent asyncio event loop. Maintains in-memory mapping `Telegram message_id → thread_id`.

**Escalation Message Format**:
```
🚨 Escalation: sponsor_inquiry
From: John Doe <john@example.com>
Subject: Sponsorship Question
Confidence: 0.55

[truncated email body, max 800 chars]

KB matches: [truncated]
Reply to this message to send your response as email.
```

**Reply Handler**: When the event owner replies to an escalation on Telegram, the bot looks up the `thread_id`, sends the reply as email via SMTP, marks the thread as `resolved`, and logs the action.

---

## Data Flow Diagram

```
                    ┌──────────────────┐
                    │   APScheduler    │  Interval trigger (default 60 min)
                    │  run_once()      │
                    └────────┬─────────┘
                             │
                             ▼
                    ┌──────────────────┐
                    │  Validate Gmail   │  auth.py:validate_gmail_credentials()
                    │  Credentials      │
                    └────────┬─────────┘
                             │
                             ▼
                    ┌──────────────────┐
                    │  Fetch Unread     │  poller.py:fetch_unread(top=50)
                    │  Messages (IMAP)  │  → list of 50 email dicts
                    └────────┬─────────┘
                             │
              ┌──────────────┼──────────────┐
              │ For each message:           │
              ▼                             │
     ┌─────────────────┐                    │
     │ Pre-filter Spam  │  scheduler._SPAM_SENDER_PATTERNS
     │ (instant match)  │  → move_to_spam() + skip
     └────────┬─────────┘
              │ (not spam)
              ▼
     ┌─────────────────┐
     │ Pre-detect       │  scheduler._is_bounce()
     │ Bounces          │  → skip LLM, route directly
     └────────┬─────────┘
              │ (not bounce)
              ▼
     ┌─────────────────┐
     │ Get/Create       │  db.py:get_or_create_thread()
     │ Thread           │
     └────────┬─────────┘
              │
              ▼
     ┌─────────────────┐
     │ Classify with    │  classifier.py:PhiClassifier.classify()
     │ Local LLM        │  → intent + confidence + slots
     └────────┬─────────┘
              │
              ▼
     ┌─────────────────┐
     │ Safe-Sender      │  If safe-sender classified as spam
     │ Override         │  → override to "general", confidence 0.5
     └────────┬─────────┘
              │
              ▼
     ┌─────────────────┐
     │ KB Retrieval     │  kb.py:KnowledgeBaseManager.search()
     │ (Milvus Lite)    │  → top-3 matches with cosine similarity
     └────────┬─────────┘
              │
              ▼
     ┌─────────────────┐
     │ Route & Handle   │  router.py:route()
     │ (Confidence      │  → dispatch to intent handler
     │  Gate + Handler) │  → return action dict
     └────────┬─────────┘
              │
              ▼
     ┌─────────────────┐
     │ Sponsorship      │  ledger.py (if subject matches)
     │ Dedup            │
     └────────┬─────────┘
              │
              ▼
     ┌─────────────────┐
     │ Log & Respond    │  db.py:log_response()
     │                  │  → send SMTP (poller) OR
     │                  │  → escalate Telegram (telegram_bot)
     └─────────────────┘
```

---

## External Service Dependencies

| Service | Purpose | Auth Method |
|---------|---------|-------------|
| Gmail IMAP | Fetch unread emails | App password |
| Gmail SMTP | Send replies | App password |
| llama.cpp server | LLM classification & drafting | None (localhost) |
| Telegram API | Escalation alerts + human reply relay | Bot token |
| MongoDB | Outreach ledger + suppressions | `SGC_MONGODB_URI` |
| Milvus Lite | Vector search (embedded) | None (local file) |
| HuggingFace | Embedding model download (`all-MiniLM-L6-v2`) | None (public model) |

---

## Known Issues & Limitations

1. **LangGraph migration in progress** — `scheduler.py` and `router.py` still exist as legacy modules. The active pipeline is in `graph.py`.

2. **Telegram reply handler needs updating** — Currently uses `_escalation_map` in-memory mapping. After LangGraph migration, should use `graph.update_state()` instead.

3. **EIN placeholder** — `templates.py` sponsor footer uses `XX-XXXXXXX`. Needs real EIN.

4. **`givebutter_sponsor.md`** — Missing YAML frontmatter; KB manager won't index it correctly.

5. **Telegram entity parsing** — Some emails with special characters can trigger `Can't parse entities` (400 Bad Request) on sendMessage.

6. **Shadow mode** — `save_outputs_only` flag exists in config but is not fully plumbed through `graph.py`.

7. **Volunteer CSV path** — References `mail_service/data/volunteers.csv` which may not exist in the current directory layout.

8. **Phoenix container must be running** — Traces are silently dropped if the Phoenix container is not up. No queuing/retry. Start with `docker compose -f email_monitor/docker-compose.yml up -d`.

---

## Running the Monitor

```bash
# 1. Start Phoenix observability (optional but recommended)
docker compose -f email_monitor/docker-compose.yml up -d

# 2. Start llama.cpp server (if not already running)
# Ensure localhost:8080 is serving the model

# 3. Run the monitor
cd /home/microshak/Source/SeattleGiveCamp
python -m email_monitor.main

# 4. View traces
open http://localhost:6006
```

**Requirements**: llama.cpp server on `localhost:8080`, `.env` with Gmail + Telegram credentials, Phoenix container (optional).

**Stop**: Send SIGINT (Ctrl+C) or SIGTERM — triggers graceful shutdown.

---

## Key Architectural Decisions

1. **LangGraph over traditional pipeline** — Explicit, visualizable, debuggable graph. Conditional edges for routing. Built-in human-in-the-loop via `interrupt()`. Phoenix auto-traces every node.

2. **Local LLM over cloud API** — Privacy, no per-token cost, works offline. Tradeoff: slower inference (CPU).

3. **Phoenix over LangSmith** — Free, self-hosted, open-source. No usage-based pricing. Same OpenTelemetry standard.

4. **Milvus Lite over Pinecone/Weaviate** — Embedded, no external service, zero operational overhead.

5. **SQLite over PostgreSQL** — Zero setup, WAL + SqliteSaver for LangGraph checkpointing.

6. **APScheduler over LangGraph cron** — APScheduler triggers graph invocation on interval. Graph handles per-email iteration internally.

7. **Two-phase spam detection** — Instant pattern-match (no LLM cost) + LLM classification for unknowns. Saves ~80% of LLM calls.
