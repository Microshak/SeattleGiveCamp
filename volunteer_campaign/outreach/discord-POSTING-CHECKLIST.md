# Discord Outreach — Copy-Paste Checklist for Mike

**PREP-ONLY.** Nothing has been posted. There is no bot token, so every post goes
through **your own Discord account**. Post once per server, in the right channel,
after reading that channel's rules + pinned messages.

Copy files (finalized, tracked links embedded as bare URLs):
`volunteer_campaign/outreach/discord-*.md`

| # | Server | Channel (confirm inside) | Message file | Tracked link (`utm_content`) |
|---|--------|--------------------------|--------------|------------------------------|
| 1 | **UW CSE Discord** | `#jobs` / `#opportunities` | `discord-uw-cse.md` | `uw_cse` |
| 2 | **UW ACM Discord** | `#announcements` / `#opportunities` | `discord-uw-acm.md` | `uw_acm` |
| 3 | **UW Bothell ACM Discord** | `#announcements` / `#opportunities` | `discord-uwb-acm.md` | `uwb_acm` |
| 4 | **Seattle tech Discords** | `#jobs` / `#opportunities` per server | `discord-seattle-tech.md` | `seattle_tech` |

---

## 1. UW CSE Discord
- **Server:** join via the Paul G. Allen School community (or the SWECC Discord).
- **Channel:** `#jobs` / `#opportunities` — member-only, confirm the exact name.
- **Message + link (paste as-is):**
  > Hey UW CSE! 👋
  >
  > Seattle GiveCamp is a 501(c)(3) nonprofit that provides pro bono software development to Seattle-area nonprofits. We're running our 2026 weekend hackathon on October 16th, 2026, at Microsoft Building 122 in Redmond, and we're recruiting ~100 tech volunteers (devs, designers, PMs).
  >
  > Since 2011 we've served 150+ local nonprofits — a great way to ship real software, build your portfolio, and give back at the same time.
  >
  > Sign up here: https://givebutter.com/WlAKAi?utm_source=discord&utm_medium=post&utm_campaign=volunteer2026&utm_content=uw_cse
  >
  > — Mike, Membership Coordinator (michael@seattlegivecamp.org)

## 2. UW ACM Discord
- **Server:** UW ACM chapter (Seattle campus) Discord.
- **Channel:** `#announcements` / `#opportunities` — member-only, confirm the exact name.
- **Message + link (paste as-is):**
  > Hey everyone! 👋
  >
  > Seattle GiveCamp is a 501(c)(3) nonprofit that provides pro bono software development to Seattle-area nonprofits. We're hosting our 2026 weekend hackathon on October 16th, 2026, at Microsoft Building 122 in Redmond, and we're looking for ~100 volunteers (developers, designers, PMs).
  >
  > Since 2011 we've served 150+ local nonprofits — a great chance to hack for a cause, meet people, and build real experience.
  >
  > Sign up here: https://givebutter.com/WlAKAi?utm_source=discord&utm_medium=post&utm_campaign=volunteer2026&utm_content=uw_acm
  >
  > — Mike, Membership Coordinator (michael@seattlegivecamp.org)

## 3. UW Bothell ACM Discord
- **Server:** UW Bothell ACM (active — they run UWB Hacks).
- **Channel:** `#announcements` / `#opportunities` — member-only, confirm the exact name.
- **Message + link (paste as-is):**
  > Hey everyone! 👋
  >
  > Seattle GiveCamp is a 501(c)(3) nonprofit that provides pro bono software development to Seattle-area nonprofits. We're running our 2026 weekend hackathon on October 16th, 2026, at Microsoft Building 122 in Redmond, and we're recruiting ~100 tech volunteers (devs, designers, PMs).
  >
  > Since 2011 we've served 150+ local nonprofits — come build something real for a good cause and get hands-on experience.
  >
  > Sign up here: https://givebutter.com/WlAKAi?utm_source=discord&utm_medium=post&utm_campaign=volunteer2026&utm_content=uwb_acm
  >
  > — Mike, Membership Coordinator (michael@seattlegivecamp.org)

## 4. Seattle tech Discords (catch-all)
- **Servers found (public):** Seattle Indies — `discordbotlist.com/servers/join-seattle-indies/join`; GDG Bellevue (Google Developer Group) via the Google Developer community page.
- **Channel:** `#jobs` / `#opportunities` — confirm per server.
- **Message + link (paste as-is):**
  > Hey Seattle tech! 👋
  >
  > Seattle GiveCamp is a 501(c)(3) nonprofit that provides pro bono software development to Seattle-area nonprofits. We're hosting our 2026 weekend hackathon on October 16th, 2026, at Microsoft Building 122 in Redmond, and we're recruiting ~100 tech volunteers (devs, designers, PMs).
  >
  > Since 2011 we've served 150+ local nonprofits. Come build real software for a good cause and meet the local community.
  >
  > Sign up here: https://givebutter.com/WlAKAi?utm_source=discord&utm_medium=post&utm_campaign=volunteer2026&utm_content=seattle_tech
  >
  > — Mike, Membership Coordinator (michael@seattlegivecamp.org)

---

**After posting:** run `python -m sgc.cli channel set-status <channel_id> posted`
"Volunteer Channels" tab, and watch `utm_source=discord` in GiveButter.
