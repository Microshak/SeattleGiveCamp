# email_monitor

Was: a Gmail IMAP → LangGraph pipeline that classified replies with a local LLM, searched Milvus, replied or escalated to Telegram and kept threads in SQLite. It did run: `mail_service/email_monitor/thread_store.db` holds 574 threads / 534 response rows.
Why it stopped: `kb_dir` points at the missing `email_monitor/kb/` (the real docs are in `Fundraising/kb/`; Milvus lists `data_files: []`, zero vectors) and `volunteer_csv` at a missing `mail_service/data/`. The :8080 classifier returns 401 and is caught as `intent="unclear", confidence=0`, so every message escalates. `InMemorySaver` loses state on restart, `scheduler.py` has no importer or `__main__`, and `router.py` survives only through one helper import in `telegram_bot.py`.
Replaced by: nothing yet. The review's design is a plain worker over `inbox_messages`, the six KB files in the prompt, and approval in the console.
Worth rescuing: the thread store and the intent taxonomy / spam patterns — not the graph, Milvus or Phoenix runtime.
