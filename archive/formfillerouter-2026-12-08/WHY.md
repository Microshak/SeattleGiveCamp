# FormFillerouter

Was: a Playwright + LLM agent that read pending forms from Mongo (`forms.next_pending`), navigated a sponsorship form, filled and submitted it, and logged the attempt to SQLite and the `outreach` ledger.
Why it stopped: it never ran. `targets.yaml` names the campaign but has no targets, and the review found 13 pending forms with 0 attempts. It needs the local LLM at :8080 (401) and imports its own modules by bare name, so it only works from its own directory. Its best asset — `givecamp_profile.yaml` — was promoted into root `facts.yaml` by PRD 41 and is kept here for provenance.
Replaced by: `sgc/repo/forms.py` keeps the form/attempt/outreach primitives the console still uses; PRD 50's Grants screen is the human path for filling forms.
Worth rescuing: use `facts.yaml` for facts; `sponsorship_deck.html` may still be useful as collateral.
