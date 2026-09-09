**SEATTLE GIVECAMP**

**Discord Outreach**

_Product Requirements Document — DRAFT SKELETON_

Version 0.1 — Draft | Author: Mike | Parent: `0-volunteer-channel-campaign.md`

# 1. Summary

Post the volunteer signup in high-fit Seattle tech Discords — UW CSE, UW/UWB ACM, and general Seattle-tech servers — in their `#volunteer` / `#jobs` channels, with per-server tracked links.

# 2. Problem / Why

Discord is where students and devs hang out day-to-day, but you can't cold-join and spam. Access requires either a server admin's permission (for a bot) or a human in the server posting to the right channel.

# 3. Goals & Success Metrics

- Land the signup link in ≥2 target servers.
- 100% use a per-server tracked link (`utm_content=uw_cse`, `uw_acm`, etc.).
- ≥1 signup attributed to `utm_source=discord`.

# 4. Approach

- Copy already drafted (`outreach/discord-*.md`).
- **Default: human posts.** A `DISCORD_BOT_TOKEN` alone is insufficient — the bot must be *invited* by each server's admin, so treat bot posting as a "nice-to-have" only where an admin invites it.
- For each server: identify the right channel, respect its rules, post once.

# 5. Implementation Phases

1. **Access check** — for each server, confirm Mike is a member and can post in a `#volunteer`/`#jobs` channel (or get an admin invite for a bot).
2. **Post** — human posts the drafted message + tracked link.
3. **Track** — mark `posted`, watch `utm_source=discord`.

# 6. Open Questions

- Which of these servers is Mike already in? Which have a volunteer/jobs channel?
- Do any admins want to invite a bot, or is human posting fine?

# 7. Risks

- Posting in the wrong channel / spamming → mitigate by respecting per-server rules and posting once.
- Bot access friction → default to human posting.

---

> **Completion rule:** when this PRD is complete (implemented and verified), move this file into `docs/prds/completed/`.

_- End of Document -_
