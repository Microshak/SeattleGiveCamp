**SEATTLE GIVECAMP**

**Reddit Outreach**

_Product Requirements Document — DRAFT SKELETON_

Version 0.1 — Draft | Author: Mike | Parent: `0-volunteer-channel-campaign.md`

# 1. Summary

Post the volunteer signup to 7 high-fit subreddits — r/Seattle, r/SeattleWA, r/programming, r/webdev, r/csMajors, r/cscareerquestions, r/hackathons — each with its own tracked link and community-appropriate copy.

# 2. Problem / Why

Reddit reaches large developer and student audiences, but every sub has different self-promotion rules. One-size copy (or mass-posting) gets removed and can get the account banned. The value is *targeted, rules-respecting* posts in the right threads.

# 3. Goals & Success Metrics

- Post to all 7 subs (or the allowed weekly-thread equivalent).
- 100% use a per-sub tracked link (`utm_content=r_<sub>`).
- ≥1 signup attributed to `utm_source=reddit`.

# 4. Approach

- Copy is already drafted in the registry (`copy` column) and in `outreach/reddit-*.md`.
- **Human posts** (default). Automating Reddit posting is against sub norms; PRAW is used only to *draft, check rules, and inspect* — not to mass-post.
- Per-sub pre-flight: read each sub's sidebar/rules; note whether a top-level post is allowed or it must go in a weekly self-promo thread.

# 5. Implementation Phases

## 5.1 Subreddit posting matrix (rule sweep — 2026-09)

Sitewide note: Reddit's self-promotion guideline ("10% rule") applies everywhere — keep self-promo well under ~10% of total activity, and never post the same link to multiple subs in a row.

| Sub | Fit | Posting guidance | Confidence |
|-----|-----|------------------|-----------|
| r/hackathons | **High** (it's literally for hackathons) | Post top-level as an event announcement | High |
| r/csMajors | High (students) | Student/portfolio angle; check sidebar self-promo rules first | Med — verify live |
| r/Seattle | Medium (local event) | Weekly self-promotion/events thread, **not** a top-level post | Med — verify live |
| r/SeattleWA | Medium | More lax moderation; try weekly thread or a community-oriented post | Med — verify live |
| r/webdev | Medium | "Showoff Saturday" monthly thread (or similar) | Med — verify live |
| r/programming | Low | Strict: no self-promo/events → **SKIP** | High |
| r/cscareerquestions | Low | Career Q&A only, no events → **SKIP** | High |

> These are based on sitewide rules + known sub norms, not official rule pages (web sources were noisy aggregators). **Re-verify each sub's sidebar/rules in the actual sub before posting.**

1. **Verify + post** — start with r/hackathons (top-level), then r/csMajors (student angle); use weekly threads for r/Seattle / r/SeattleWA / r/webdev; skip r/programming and r/cscareerquestions.
2. **Track + iterate** — mark `posted`/`rejected`/`skipped` in the sheet, watch `utm_source=reddit` per `utm_content`.

# 6. Open Questions

- Which subs allow self-promotion vs. require a weekly thread?
- Does Mike's Reddit account meet age/karma minimums for the relevant subs?
- Should posts come from the personal account or a dedicated org account?

# 7. Risks

- Post removal / subreddit ban → mitigate by rules-respecting, non-spammy, one-post-per-sub approach.
- Low conversion if copy looks like marketing → the drafted copy is community-first by design.

---

> **Completion rule:** when this PRD is complete (implemented and verified), move this file into `docs/prds/completed/`.

_- End of Document -_
