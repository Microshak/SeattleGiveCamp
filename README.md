# SeattleGiveCamp



# Volunteers
https://www.volunteermatch.org/s/auth/track/connections?download_type=single&opp_id=0&month=0&pageSize=0&org_id=970080&statusFilters=&prev=Previous+20&id=970080&sortedBy=s.registration&sortedDir=desc&pageStart=20





Submit Nonprofit Proposals here: https://forms.gle/5achqSG6CNWVyAat6


# 2026 Venue Search

We lost **Microsoft Building 122** as the host venue (Sept 2026). Everything about finding a replacement:

| What | Where |
| ---- | ----- |
| Options brainstorm | `brainstorm-venues.md` |
| Contact discovery (phones/emails → the sheet) | `docs/prds/22-venue-contact-discovery.md` · tooling in `Venues/` (see `Venues/README.md`) |
| Outreach campaign (call-first + email fallback) | `docs/prds/23-venue-outreach-campaign.md` · call script in `Venues/call_script.md` |
| **Start calling** | `Venues/call_list.md` (generated from MongoDB) — log calls with `python -m sgc.cli org call <domain> --outcome ...` |
| Email the email-only venues | `cd GMailer && python send_org_emails.py venue --dry-run` (review first!) |

> ⚠️ **After a venue is confirmed**, every "Microsoft Building 122" reference across the repo and the live
> listings must be updated in one pass — see PRD #23 §6.


# Volunteer Recruitment — Strategies

Everything we're doing to reach the **251-signup target** for 2026 (we started at ~40).

Two programs: **recruitment channels** (this section) and the **venue search** (above). Every channel gets its
own tracked link so we can tell what actually worked. Full plan + status: `docs/prds/README.md`.
Unfiltered idea backlog: `brainstorm.md`.

## 1. Already running

| Strategy | How it works | Where it runs | Status |
| -------- | ------------ | ------------- | ------ |
| **Past-volunteer / alumni email** | One-way email to everyone who's volunteered before | GMailer | ✅ sent |
| **Student group email** | Emails to ~6 campus clubs | GMailer | ✅ sent |
| **College group email** | Broader college lists | GMailer (`.env.college`) | ✅ sent |
| **University career centers** | CS career-center coordinators at 6 schools | GMailer (`.env.university`) | ✅ sent ([PRD #6](docs/prds/completed/6-university-career-centers.md)) |
| **Ambassador / peer referral** | Past volunteers each recruit 2–3 people | Direct asks | ✅ ([PRD #7](docs/prds/completed/7-ambassador-referral.md)) |
| **LinkedIn groups + reshare** | PNW tech groups + past-volunteer reshares | LinkedIn | ✅ main + group post live ([PRD #4](docs/prds/completed/4-linkedin-outreach.md)) |
| **Meetup organizer DMs** | Pitch the *organizer*, ask for a share / lightning slot | `send_next.py` autopilot | 🟡 2 of 6 sent ([PRD #1](docs/prds/1-meetup-outreach.md)) |
| **Reddit posting** | 7 relevant subs, respecting each one's self-promo rules | Manual posts | 🟡 2 posted, 2 rejected ([PRD #2](docs/prds/2-reddit-outreach.md)) |
| **Listing sites** | Idealist, VolunteerMatch, UWKC, GeekWire | Web forms | 🟡 3 live; GeekWire reCAPTCHA-blocked ([PRD #5](docs/prds/5-listing-sites.md)) |
| **Hackathon directories** | List GiveCamp where hackathon-goers browse | Unstop, Devpost | ✅ live ([PRD #10](docs/prds/completed/10-hackathon-platforms.md)) |
| **Nonprofit outreach** | Ask the nonprofits we serve to share with their networks | GiveButter Engage | ✅ ([PRD #11](docs/prds/completed/11-nonprofit-engage-campaign.md)) |
| **Consulting firms** | Cold-email Seattle consulting firms (they send teams) | GMailer (`.env.consulting`) | 🟡 119 firms collected, sends not started ([PRD #8](docs/prds/8-consulting-company-outreach.md)) |
| **Attribution toolkit** | Registry + tracked UTM links + local-LLM copy generator | Sheet + `copy_generator.py` | ✅ ([PRD #0](docs/prds/completed/0-volunteer-channel-campaign.md)) |

## 2. New strategies (written up as PRDs, not yet run)

| # | Strategy | Why it works | Type |
| - | -------- | ------------ | ---- |
| [12](docs/prds/12-college-department-outreach.md) | **College departments** — CS, **informatics, MIS, design/UX, data** + professors at 30+ schools | Goes past the career-center front desk to the people who know the students | Email (GMailer) |
| [13](docs/prds/13-staffing-agency-outreach.md) | **Staffing & recruiting agencies** | One recruiter forwarding it reaches a whole bench of available devs/PMs/designers | Email |
| [14](docs/prds/14-professional-organizations.md) | **Professional orgs/associations** — AIGA, UXPA, PMI, IIBA, ACM, IEEE, civic tech, diversity-in-tech | Formal newsletters/Slacks we haven't touched; opens the **design + PM gap** | Email + share ask |
| [15](docs/prds/15-hackathon-peer-outreach.md) | **Peer hackathons & conferences** — DubHacks, civic hacks, CascadiaJS | Their participants are *already* hackathon people — ask organizers to cross-promote | Relationship |
| [16](docs/prds/16-student-clubs.md) | **Student clubs** — ACM, WiCS, IEEE student branch, design/game-dev clubs | Student-run lists convert better than a generic campus inbox | Email |
| [17](docs/prds/17-community-colleges.md) | **Community & technical colleges** — Bellevue, Seattle Central, North Seattle, Edmonds… | Under-contacted, local, and their students want portfolio projects | Email |
| [18](docs/prds/18-bootcamps-apprenticeships.md) | **Bootcamps & apprenticeships** — Ada, Code Fellows, Galvanize, Apprenti | Career-changers actively building portfolios | Email |
| [19](docs/prds/19-slack-communities.md) | **Slack communities** | Slack is where *employed* tech people are during the workday | Human posts |
| [20](docs/prds/20-press-and-content.md) | **Press, podcasts & an impact-story article** | Earned credibility; gives every other channel something to link to | Pitches |
| [21](docs/prds/21-grassroots-listing-boards.md) | **Grassroots boards** — Craigslist "volunteers", Eventbrite, Handshake, Volunteer.gov, Nextdoor, **flyers + QR** | Cheap, local, geographical precision | Listings + physical |
| [9](docs/prds/9-sponsor-corporate-outreach.md) | **Sponsors, ERGs & corporate volunteer platforms** — Benevity/YourCause, ERG leads | ERG/volunteer champions actually post it in team channels; HR aliases don't | Relationship |
| [3](docs/prds/3-discord-outreach.md) | **Discord servers** — UW CSE/ACM, Seattle tech | Where students + hobbyists hang out | Human posts |

**Venue program (separate, urgent — triggered by losing Microsoft Building 122):**

| # | Strategy | Why it works | Status |
| - | -------- | ------------ | ------ |
| [22](docs/prds/completed/22-venue-contact-discovery.md) | **Venue contact discovery** — SearXNG + scraping to find phones/emails | You can't call what you can't find | ✅ done — 69 of 80 venues have phones |
| [23](docs/prds/completed/23-venue-outreach-campaign.md) | **Call-first venue campaign** (+ email fallback for email-only rows) | Facilities decisions happen on the phone, not in a cold inbox | 🟡 launching — `Venues/call_list.md` + `call_script.md` |

## 3. Cross-cutting mechanics (every channel gets these)

- **Tracked links** — `givebutter.com/WlAKAi?utm_source=<platform>&utm_medium=<type>&utm_campaign=volunteer2026&utm_content=<channel>`.
  Every channel has its own, so signups are attributable.
- **Human review gate** — nothing sends or posts without a human approving the first batch. Applies to GMailer and every social platform.
- **Dedupe** — by email/domain/name so no person or venue gets contacted twice across channels.
- **Politeness** — ≥1s crawl delay, `robots.txt` respected, no auth-walled content, no purchased lists.
- **Local LLM for copy** — `llm-server` drafts channel-specific text at zero cloud cost; facts come only from `givecamp_profile.yaml`.
- **Rate limits as a feature** — GMailer ≥600s between sends (deliverability + anti-spam); social posting is rate-limited by design.
- **Local search** — self-hosted **SearXNG** (`Venues/searxng/`) for venue URL resolution; no paid search APIs.
- **Prioritisation** — venues are ranked priority 1–3 then by category likelihood; the cheapest/highest-probability asks go first.
- **Measurement** — after the push, compare signups **and signup quality** per channel, then drop the losers next year.

## 4. Suggested order of attack

1. **Past-volunteer 1:1 asks** — highest conversion of anything (PRD #7) — *plus* the priority-1 venue calls (PRD #23).
2. **Design + MIS/Informatics departments** (PRD #12) — the biggest untouched audience with our exact skills.
3. **Staffing agencies** (PRD #13) — one share reaches a whole bench.
4. **Professional orgs** (PRD #14) — opens design + PM/BA gaps.
5. **Peer hackathons** (PRD #15) — the warmest audience we have.
6. **Community colleges + bootcamps** (PRDs #17, #18).
7. **Slack, grassroots boards, press** (PRDs #19–#21).
8. **Sponsor/ERG cross-promo** (PRD #9) — once sponsors are locked.


## 5. Data platform — MongoDB (2026-12)

Seven spreadsheets, 24 tabs and 13,028 rows used to be the database. They are now **archived and retired**;
MongoDB (`sgc`) is the source of truth and Google Sheets is only a read-only review mirror.

| What | Where |
| ---- | ----- |
| Import reconciliation (counts only) | [`docs/mongo-migration/import-report.md`](docs/mongo-migration/import-report.md) |
| Per-spreadsheet retirement record + restore procedure | [`docs/mongo-migration/sheets-retired.md`](docs/mongo-migration/sheets-retired.md) |
| Collections, fields, indexes, sheet→collection mapping | [`docs/mongo-migration/02-target-schema.md`](docs/mongo-migration/02-target-schema.md) |
| Phasing, safety model, verification gates | [`docs/mongo-migration/03-migration-plan.md`](docs/mongo-migration/03-migration-plan.md) |
| The executable work | PRDs [24](docs/prds/24-mongo-foundation.md)–[30](docs/prds/30-cutover-and-sheets-retirement.md) |

Use `python -m sgc.cli` for edits, `python tools/export_sheet_view.py` for the read-only mirror, and
`python tools/migrate_sheets.py` only to rebuild from the archived CSVs.
