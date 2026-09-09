**SEATTLE GIVECAMP**

**Hackathon Platforms (Unstop / Devpost / MLH / HackerEarth)**

_Product Requirements Document — DRAFT SKELETON_

Version 0.1 — Draft | Author: Mike | Parent: `0-volunteer-channel-campaign.md`

# 1. Summary

Create our own Seattle GiveCamp hackathon listings on the hackathon-discovery platforms — starting with Unstop and Devpost, and evaluating MLH and HackerEarth — each with a tracked link, so students and devs browsing for hackathons find us the same way they'd find any other event.

# 2. Problem / Why

Seattle GiveCamp *is* a hackathon, but today it only appears on volunteer-listing sites (PRD #5). It does not appear on the directories where hackathon-goers actually browse. Those audiences — students and developers actively looking for a hackathon — are exactly the volunteers we are short on. A reference listing already exists in this format, e.g. [2nd Washington Hackathon 2026 on Unstop](https://unstop.com/hackathons/2nd-washington-hackathon-2026-washington-university-of-science-and-technology-1743516?lb=LMPk75zq); we should create our own.

# 3. Goals & Success Metrics

- Live Seattle GiveCamp hackathon listing on **Unstop** and **Devpost** (the two highest-traffic, lowest-friction platforms).
- Evaluate **MLH** and **HackerEarth** for student reach vs. setup effort.
- 100% use a per-platform tracked link (`utm_source=unstop` / `devpost` / `mlh` / `hackerearth`).
- ≥1 signup attributed to `utm_source=unstop|devpost|mlh|hackerearth`.

# 4. Approach

- Reuse existing copy (`outreach/idealist.md`, `geekwire.md`, and `givecamp_profile.yaml` org/event/mission facts) to fill listing fields: event name, date/location (Oct 16–18, Microsoft Building 122, Redmond), description, mission.
- **Assisted manual** (like PRD #5): draft the fields locally, Mike creates/verifies each listing, and inserts the tracked link where the platform allows. Some platforms strip UTM params → fall back to bare `https://givebutter.com/WlAKAi` (or a per-platform short link).
- Defer FormFillerouter auto-submit per PRD #0 §5.5 (needs per-site selectors + approval).

# 5. Implementation Phases

## 5.1 Platform matrix (to verify)

| Platform | Audience / fit | Listing cost | Posting path | Priority |
|----------|----------------|--------------|--------------|----------|
| Unstop | Hackathon-goers (large + global) | Free (verify) | Create organizer account → "host a hackathon" form | **High** — reference listing already exists |
| Devpost | Largest global hackathon directory | Free (verify) | Create hackathon/event listing | **High** |
| MLH (Major League Hacking) | North American student hackathon league | Membership/partnership (verify) | Partner inquiry | Med |
| HackerEarth | Hackathon hosting platform | Free tier (verify) | Organizer signup | Med |
| Eventbrite / Luma | General event discovery | Free tier | Create event | Low (bonus) |

1. **Create the Unstop listing** — model fields on the reference URL (2nd Washington Hackathon) + `givecamp_profile.yaml`.
2. **Create the Devpost listing** — same content; Devpost is the biggest directory.
3. **Evaluate MLH + HackerEarth** — student reach vs. setup effort; add only if it is worth the overhead.
4. **Track** — per-platform `utm_source` (fall back to bare link / short link if UTM is stripped).

# 6. Open Questions

- Does Unstop allow a nonprofit/hackathon listing to point at an external signup (GiveButter), or does it require in-platform registration/attendance?
- Devpost: does it support a simple "event" listing, or does it require online judging/submissions?
- MLH: membership cost/requirements for a one-off community hackathon?
- Which fields strip UTM-tagged links (→ bare-link fallback)?

# 7. Risks

- Platform requires in-platform registration/attendance → we'd have to manually reconcile with GiveButter; mitigate by confirming field behavior before publishing.
- UTM params stripped → bare-link fallback loses attribution; mitigate with a per-platform short link if needed.
- Setup time vs. signups → prioritize the two highest-traffic platforms (Unstop + Devpost) first.

---

> **Completion rule:** when this PRD is complete (implemented and verified), move this file into `docs/prds/completed/`.

_- End of Document -_
