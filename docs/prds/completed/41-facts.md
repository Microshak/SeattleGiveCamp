
**Closed by PRD 45 (2026-12-08).** The template screen now exists at the campaign Template tab, and both clauses
deferred above are verified against the committed tree: the preview body renders `venue announced soon` while
`facts.yaml` has `venue: null`, the console preview line names the real recipient from the campaign audience, and
`test_saving_a_venue_changes_the_next_preview_with_no_code_edit` proves that saving a venue on `/settings/facts`
changes the next preview with no code edit. The previews call the registered `venue_line` / `event_dates` globals
and hardcode neither.
