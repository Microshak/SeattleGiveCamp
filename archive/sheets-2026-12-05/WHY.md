# Google Sheets export, 2026-12-05

Was: the CSV export of the Google Sheets that ran every GiveCamp audience before the Mongo migration — charities, alumni, volunteers, venues, channels, sponsors, forms and the outreach ledger (24 files, 13,026 rows).
Why it went: `sgc/` + MongoDB became authoritative at cutover (PRD 30). The files are a point-in-time snapshot of a migration that finished, and some rows are PII, so the CSVs are gitignored; this note is the tracked part.
Replaced by: the `sgc/` collections. Kept for audit and for re-deriving the import if the migration is ever questioned.
Worth rescuing: the manifests and row counts, not the live data.
