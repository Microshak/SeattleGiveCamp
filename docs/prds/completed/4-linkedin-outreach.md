**SEATTLE GIVECAMP**

**LinkedIn Outreach**

_Product Requirements Document — DRAFT SKELETON_

Version 0.1 — Draft | Author: Mike | Parent: `0-volunteer-channel-campaign.md`

# 1. Summary

Reach PNW developer audiences on LinkedIn via (a) a post to PNW/Seattle-tech groups and the GiveCamp company page, and (b) asking past volunteers to reshare — each with tracked links.

# 2. Problem / Why

LinkedIn reaches working professionals who won't see Reddit/Discord posts. The highest-leverage action is *peer reshare*: a short post that past volunteers can reshare beats cold outreach. Automation on LinkedIn risks account restriction, so it is "assisted manual."

# 3. Goals & Success Metrics

- Publish 1 professional post (for reshare) + post to PNW dev groups where allowed.
- Ask past volunteers (alumni list) to reshare.
- ≥1 signup attributed to `utm_source=linkedin`.

# 4. Approach

- Copy already drafted (`outreach/linkedin-pnw-groups.md`).
- **Assisted manual** (per PRD #0 §5.6): real Chrome + persistent session via `chrome-devtools-mcp`/CDP; the tool preps and fills, Mike reviews and hits send. Never script a fresh LinkedIn login.
- Rate limit: ≤1 automation attempt per 12h; persistent profile (`LINKEDIN_PROFILE_DIR`) avoids re-login.

# 5. Implementation Phases

1. **Session seed** — one-time manual LinkedIn login in the persistent profile (like Meetup Phase A).
2. **Publish + reshare ask** — post the drafted copy; message past volunteers to reshare.
3. **Track** — `utm_source=linkedin`.

# 6. Open Questions

- Company page vs. personal feed — which account posts?
- Which PNW/Seattle-tech groups allow member posts?
- How many past volunteers will reshare?

# 7. Risks

- Account restriction from automation → mitigate via assisted-manual + 12h rate limit + persistent session.
- Group posts disabled → fall back to personal feed + direct reshare asks.

---

> **Completion rule:** when this PRD is complete (implemented and verified), move this file into `docs/prds/completed/`.

_- End of Document -_
