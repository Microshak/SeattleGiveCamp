**SEATTLE GIVECAMP**

**Listing Sites (Idealist / VolunteerMatch / Benevity / GeekWire)**

_Product Requirements Document — DRAFT SKELETON_

Version 0.2 — Actioned 2026-09-06 | Author: Mike | Parent: `0-volunteer-channel-campaign.md`

# 1. Summary

Ensure the volunteer opportunity is live and findable on the listing platforms: Idealist.org, VolunteerMatch.org, Benevity, and the GeekWire event calendar — each with a tracked link where the platform allows.

# 2. Problem / Why

These are the places volunteers actually *search*. Several listings already exist (VolunteerMatch, Idealist "for 2026"), but they need to be confirmed live and pointed at a tracked link so signups are attributable.

# 3. Goals & Success Metrics

- Confirm/renew the 2026 listing on Idealist and VolunteerMatch.
- Submit to GeekWire's free event calendar.
- Ask Benevity how to get featured/promoted (corporate CSR angle).
- ≥1 signup attributed to `utm_source=idealist|volunteermatch|benevity|geekwire`.

# 4. Approach

- Copy already drafted (`outreach/idealist.md`, `volunteermatch.md`, `benevity.md`, `geekwire.md`).
- **Form-based auto-submit** where automation is allowed (GeekWire calendar) via an adapted `FormFillerouter` engine — deferred per PRD #0 §5.5.
- **Manual/assisted** for account-managed listings (Idealist, VolunteerMatch, Benevity) — verify live, update the tracked link, request promotion.

# 5. Implementation Phases

## 5.1 Audit findings (2026-09)

| Platform | Status | URL |
|----------|--------|-----|
| Idealist | ✅ LIVE — "Go to Website" → `givebutter.com/WlAKAi?utm_source=idealist&utm_medium=referral` (Idealist strips our UTM; points at signup) | https://www.idealist.org/en/volunteer-opportunity/47a3f83d402849199484c6c4b245f083-seattle-givecamp-2026-build-tech-solutions-for-local-nonprofits-seattle-givecamp-redmond |
| VolunteerMatch | ✅ Merged into Idealist — `volunteermatch.org/search/org970080.jsp` redirects to Idealist org page → same 2026 opportunity → signup link | https://www.idealist.org/en/nonprofit/6f82b7c50a22463dab1bf3119f1b974c-seattle-givecamp-seattle |
| Benevity | ✅ LIVE cause page (EIN 47-2723225); featured/promoted request NOT sent — needs Benevity Causes account login (not held) | https://causes.benevity.org/causes/840-472723225 |
| UWKC (United Way) | ✅ LIVE — bare `givebutter.com/WlAKAi` (no UTM) | https://volunteer.uwkc.org/need/detail/?need_id=1307075 |
| GeekWire | ❌ BLOCKED — reCAPTCHA ("Invalid value for the Anti-Spam Check") on 2026-09-06; needs manual human submission | form: https://www.geekwire.com/calendar/community/add |

1. **Submit GeekWire** — fill the free community-calendar form (event name/date/location/description + tracked link).
2. **Verify + fix links** — confirm Idealist / VolunteerMatch / UWKC point at the tracked link (or a bare givebutter link if UTM isn't allowed); update where editable.
3. **Benevity promotion ask** — request featured/promoted from the Benevity contact.
4. **Track** — per-platform `utm_source`.

# 6. Open Questions

- Which listing fields allow UTM-tagged links, or only a bare URL?
- Benevity: is a "get featured" contact known?
- VolunteerMatch: is the README listing still live and does it point at a 2026 signup link?

# 7. Risks

- Listings pointing at stale links → signups unattributed; mitigate by auditing + updating links first.
- Form auto-submit fragility (GeekWire) → fall back to manual submission.

---

> **Completion rule:** when this PRD is complete (implemented and verified), move this file into `docs/prds/completed/`.

_- End of Document -_
