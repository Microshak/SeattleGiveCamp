**SEATTLE GIVECAMP**

**University Career Centers**

_Product Requirements Document — DRAFT SKELETON_

Version 0.1 — Draft | Author: Mike | Parent: `0-volunteer-channel-campaign.md`

# 1. Summary

Email the CS department career centers of local universities — a separate, broader channel from the student clubs already emailed — with a student-friendly pitch and a tracked link.

# 2. Problem / Why

Career centers run their own mailing lists that reach more students than a club list. The email layer (GMailer) already works; this just needs the right recipient list and copy.

# 3. Goals & Success Metrics

- Email the career-center coordinators for UW (Seattle/Bothell/Tacoma) and other local CS departments.
- ≥1 signup attributed to `utm_source=university`.

# 4. Approach

- Copy already drafted (`outreach/university-career-centers.md`, student/resume/portfolio angle).
- Reuse `GMailer`'s send pattern (Google Sheet source list + HTML template + SMTP) or send manually.

# 5. Implementation Phases

1. **Build the coordinator list** — CS career-center emails (separate from club contacts).
2. **Send** — student-friendly email + tracked link.
3. **Track** — `utm_source=university`.

# 6. Open Questions

- Which universities/coordinators to target? (UW Seattle, UW Bothell, UW Tacoma, Seattle U, others.)
- Do we have their email addresses, or need to find them?

# 7. Risks

- Low pickup from a generic career-center inbox → personalize with a specific coordinator name and student benefit.

---

> **Completion rule:** when this PRD is complete (implemented and verified), move this file into `docs/prds/completed/`.

_- End of Document -_
