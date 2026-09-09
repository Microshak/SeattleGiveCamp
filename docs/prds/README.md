# Seattle GiveCamp — PRD Index

Numbered files in this directory are the plan for the 2026 volunteer-recruitment push. Convention: `N-name.md` (numeric prefix = ordering). Completed PRDs are moved to `completed/`.

**Legend:** ✅ implemented/verified · 🟡 in progress · 📝 draft skeleton (to be filled in before acting)

| # | File | Status | What it covers |
|---|------|--------|----------------|
| 0 | `completed/0-volunteer-channel-campaign.md` | ✅ | The overall channel campaign + attribution toolkit (registry, tracked links, copy generator, `send_next.py` autopilot) — signup target 251 |
| 1 | `1-meetup-outreach.md` | 🟡 | Meetup organizer outreach — 2/6 sent (New Tech, Seattle Python), 3 drafted (GDG, DevOps, AWS/Azure), 1 skipped→replace (Seattle JS, messaging disabled); next send ~15:35Z |
| 2 | `2-reddit-outreach.md` | 🟡 | Reddit subreddit posting (7 subs) — 2 posted (r/hackathon, r/SeattleWA), 2 rejected (r/csMajors, r/webdev), 2 skipped, 1 pending (r/Seattle weekly-thread comment) |
| 3 | `3-discord-outreach.md` | 📝 | Discord server posting (UW CSE/ACM, Seattle tech) |
| 4 | `completed/4-linkedin-outreach.md` | ✅ | LinkedIn PNW groups + past-volunteer reshare — main post + Tech for Good group post live; more groups + company page deferred |
| 5 | `5-listing-sites.md` | 🟡 | Idealist / VolunteerMatch / Benevity / GeekWire listings — Idealist+VolunteerMatch+UWKC verified live (→ signup link); GeekWire blocked by reCAPTCHA (needs manual); Benevity featured ask needs login |
| 6 | `completed/6-university-career-centers.md` | ✅ | CS department career-center email — sent to 6 coordinators (UW Seattle/Bothell/Tacoma, Seattle U, SPU, WWU) |
| 7 | `completed/7-ambassador-referral.md` | ✅ | Ambassador / team-captain peer referral |
| 9 | `9-sponsor-corporate-outreach.md` | 📝 | Sponsor cross-promotion + corporate/ERG outreach |
| 10 | `completed/10-hackathon-platforms.md` | ✅ | Hackathon directories (Unstop / Devpost / MLH / HackerEarth) — Unstop + Devpost listings live; MLH/HackerEarth evaluated → skipped |
| 11 | `completed/11-nonprofit-engage-campaign.md` | ✅ | Nonprofit outreach via GiveButter Engage — CSV prep, import+tag, send, write-back |

## Shared infrastructure (already built)

- **Google Sheet** `Volunteer Channels` tab — channel registry with status + tracked links + copy.
- **Tracked links** — `https://givebutter.com/WlAKAi?utm_source=<platform>&utm_medium=<type>&utm_campaign=volunteer2026&utm_content=<channel>`.
- **Copy generator** — `volunteer_campaign/copy_generator.py` (local LLM, Phi-4).
- **Autopilot** — `volunteer_campaign/send_next.py` (Meetup DMs; rate-limited, logged-out detection, Telegram alert).
- **Secrets** — `volunteer_campaign/.env` (gitignored), template in `.env.example`.
- **Profile facts** — `FormFillerouter/givecamp_profile.yaml` (org/contact/event/mission).

## How to act on a draft PRD

1. Read the skeleton, answer its "Open Questions" with Mike.
2. Flesh out the Approach into concrete steps (or point it at the existing scripts).
3. Implement, then update this index's status column.
4. When the PRD is complete (implemented + verified), move it into `completed/`.
