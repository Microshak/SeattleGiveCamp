> **Archived 2026-12-08.** These PRDs built `sgc/` and moved the Google Sheets into MongoDB. The migration
> shipped, so they are history rather than a plan. Live code still cites them by number in comments —
> `sgc/enums.py` ("PRD 24", "PRD 27"), `sgc/normalize.py` ("PRD 28"), `sgc/repo/people.py` ("PRD 25"),
> `sgc/repo/outreach.py` ("PRD 26") and `sgc/cli.py` — read those references as pointing **here**, and as
> describing a contract that is now enforced by code and tests rather than by a document.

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
| 8 | `8-consulting-company-outreach.md` | � | Seattle consulting-firm discovery + GMailer outreach — 119 firms collected (Clutch + Management Consulted), MX-checked email candidates, sheet tab live; D&B/WTIA blocked; LinkedIn deferred (multi-day); sends NOT started (needs review) |
| 9 | `9-sponsor-corporate-outreach.md` | 📝 | Sponsor cross-promotion + corporate/ERG outreach |
| 10 | `completed/10-hackathon-platforms.md` | ✅ | Hackathon directories (Unstop / Devpost / MLH / HackerEarth) — Unstop + Devpost listings live; MLH/HackerEarth evaluated → skipped |
| 11 | `completed/11-nonprofit-engage-campaign.md` | ✅ | Nonprofit outreach via GiveButter Engage — CSV prep, import+tag, send, write-back |
| 12 | `12-college-department-outreach.md` | 📝 | College/university **department** outreach — scale from 6 career centers to 30+ schools × 80+ departments (CS, **informatics, MIS, design, UX, data**) + professors; scrape public `.edu` pages, send via GMailer |
| 13 | `13-staffing-agency-outreach.md` | 📝 | Staffing & IT recruiting agencies — reaches their **bench** of available devs/PMs/designers/data; reuses PRD #8 discovery + GMailer plumbing |
| 14 | `14-professional-organizations.md` | 📝 | Professional orgs/associations (AIGA, UXPA, PMI, IIBA, ACM, IEEE, civic tech, diversity-in-tech, student chapters) — newsletter/Slack share + email |
| 15 | `15-hackathon-peer-outreach.md` | 📝 | Peer hackathon & conference organizers (DubHacks, civic hacks, CascadiaJS…) — cross-promotion to their participants (distinct from PRD #10 listings) |
| 16 | `16-student-clubs.md` | 📝 | Student clubs & campus orgs (ACM, WiCS, Women in STEM, IEEE student branch, design/game-dev clubs) |
| 17 | `17-community-colleges.md` | 📝 | Community & technical colleges (Bellevue, Seattle Central, North Seattle, Edmonds…) |
| 18 | `18-bootcamps-apprenticeships.md` | 📝 | Coding bootcamps, apprenticeships & career-changers (Ada, Code Fellows, Galvanize, Flatiron, Apprenti) |
| 19 | `19-slack-communities.md` | 📝 | Slack communities — find, join, post where rules permit (`platform=slack` in the PRD #0 registry) |
| 20 | `20-press-and-content.md` | 📝 | Press, podcasts & owned content — press release, pitches, one impact-story article as the link target |
| 21 | `21-grassroots-listing-boards.md` | 📝 | Grassroots boards — Craigslist "volunteers", Eventbrite, Handshake, Volunteer.gov, Nextdoor, physical flyers/QR |

## Venue (event hosting) — separate program

> Triggered 2026-09 when **Microsoft Building 122 was lost** as the host venue. These are **event-logistics** PRDs, not volunteer recruitment.

| # | File | Status | What it covers |
|---|------|--------|----------------|
| 22 | `22-venue-contact-discovery.md` | 🟡 | Venue **contact discovery** — SearXNG URL resolution + phone/email scraping into the `Venue Sources` → `Venues` sheet flow. ✅ tooling built, 75/80 sites have URLs; 🟡 full contact scrape in progress |
| 23 | `23-venue-outreach-campaign.md` | 📝 | Venue **outreach campaign** — prioritized call list, one-page call script, GMailer `venue` profile + `venue.html`, outcome logging, and the post-confirmation **copy sweep** |
| — | `brainstorm-venues.md` | 📝 | Venue option brainstorm (repo root) |

> 💡 Informal idea backlog (unfiltered, no commitments): **`brainstorm.md`** (volunteer recruitment) and **`brainstorm-venues.md`** (event venue search — Microsoft host venue lost 2026-09) at the repo root.

## Database: Google Sheets → MongoDB (2026-12)

> Replaces the 7 spreadsheets / 24 tabs that were acting as our database. Analysis, schema and plan:
> [`docs/mongo-migration/`](../../docs/mongo-migration/README.md). Sheets are retired to a read-only mirror.

| # | File | Status | What it covers |
|---|------|--------|----------------|
| 24 | `24-mongo-foundation.md` | ✅ | `sgc/` package, config, 9-collection schema, indexes, CLI, tests |
| 25 | `25-mongo-etl-import.md` | ✅ | Repeatable import of all 24 tabs with provenance + reconciliation |
| 26 | `26-mailer-and-outreach-ledger.md` | ✅ | Mailer + `email_monitor` on `outreach`/`suppressions`; bounce = suppression, not deletion |
| 27 | `27-volunteer-campaign-mongo.md` | ✅ | Channel registry, copy, atomic send queue, aggregated reporting |
| 28 | `28-consulting-sponsors-forms-mongo.md` | ✅ | Consulting firms, sponsor prospects, application forms |
| 29 | `29-venues-mongo.md` | ✅ | Venue pipeline without `ws.clear()` |
| 30 | `30-cutover-and-sheets-retirement.md` | ✅ | Delta import, legacy deletion, read-only mirror, archive |

## Shared infrastructure (already built)

- **`channels` collection** — channel registry with status, priority, tracked links and copy (PRD 27).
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
