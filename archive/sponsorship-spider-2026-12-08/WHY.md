# Fundraising/sponsorship-spider

Was: a crawler/analyzer/writer that walked startup-list sites, used the local LLM to pull sponsorship emails and contact forms, and wrote CSVs; `raw/` holds a 3.4 MB saved GeekWire page.
Why it stopped: it is dormant — no runs are recorded and it produced no output CSVs (`output/` is gitignored and empty). `--keep-llm` calls `llm_server` from the archived `llm-server` (401), and sibling imports (`from analyzer import …`) only resolve when the script is run from its own directory.
Replaced by: `Consulting/` (Clutch scrape → resolve addresses → Mongo) and `Venues/` for discovery; the sponsor pipeline is PRD 51. Both are live.
Worth rescuing: nothing. The GeekWire HTML is one saved page, not a dataset.
