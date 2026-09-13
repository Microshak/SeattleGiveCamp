# Venue Call Script — Seattle GiveCamp 2026

> One page. Print it or keep it open while you dial. See PRD #23 for the full plan.
>
> **Working the list:** open the **`Venues`** tab, filter to rows with a `phone`, sort by `priority`.
> Log every call in `call_status` / `call_outcome` / `call_date` **before** dialing the next one.

---

## Before you dial (10 seconds)

- Have ready: **dates** (Fri Oct 16 → Sun Oct 18, 2026), **headcount** (~100), **duration** (Fri evening → Sun afternoon).
- Know the venue's `phone_label` (e.g. "Venue rentals" vs "Main") and `department` — that tells you who to ask for.
- If `call_status` already shows `called`/`declined`, skip unless it's a scheduled follow-up.

## Best times to call

Tue–Thu, **9:30–11:30am** and **1:30–3:30pm**. Avoid Monday mornings and Friday afternoons.

---

## The opener

> "Hi, this is Mike Roshak with Seattle GiveCamp — we're a local 501(c)(3) that runs a weekend hackathon where tech volunteers build software for nonprofits. I'm looking for a space to host this year's event in October, and I'm calling to see if you host community events."

If they say "what's this about?" → jump straight to the 20-second ask.

## The ask (20 seconds)

> "We need a room for about **100 people** on **Friday evening October 16 through Sunday afternoon October 18**. We bring tables-and-laptops, our own catered food, and our own insurance certificate. The main things we need are **tables, power, and guest WiFi for ~100 devices**, plus a projector for our kickoff and Sunday demos. Do you rent space for that kind of event?"

## Route to the right person

If they're not the decision-maker:

> "Who handles **event rentals / facility use** for outside groups? Could you transfer me, or give me their name and email?"

Write down: **name, title, direct email** → put it in `contact_name` / `email`.

---

## What we need (if they ask for details)

| Need | Detail |
| ---- | ------ |
| Capacity | ~100 people seated at tables (8 project teams) |
| Dates | Fri Oct 16 evening → Sun Oct 18 afternoon (setup access earlier on Fri ideal) |
| Space | Long tables + chairs; power for ~100 laptops; ADA accessible |
| **WiFi** | **Guest WiFi for ~120 devices — our #1 requirement** |
| A/V | Projector / big screen + mic |
| Food | Room for catered meals (we bring our own) or a kitchenette nearby |
| Parking | Free or cheap parking for ~100 |
| Access | Evening access Fri/Sat |
| Cost | Donated or nonprofit rate preferred; we can also offer **"Venue Sponsor"** recognition |
| Paperwork | We can send 501(c)(3) proof + certificate of insurance (COI) |

---

## Objections → responses

**"We don't rent space."**
> "No problem — do you ever host community or nonprofit events, or know another space in the area that does? Even a referral would help a lot."

**"We're booked that weekend."**
> "Understood. If we had flexibility on the date, is there a weekend in October or November that works better?" (log their availability in `call_outcome`)

**"What does it cost?"**
> "We're a nonprofit, so we're hoping for donated space or a nonprofit rate. We can also offer sponsor recognition — logo on materials and event mentions. What do you usually charge for a weekend?"

**"How many people, and is it overnight?"**
> "About 100 volunteers, and **nobody sleeps over** — we're in and out each day. Friday evening kickoff, full day Saturday, wrap up Sunday afternoon."

**"Do you have insurance?"**
> "Yes — we're a registered 501(c)(3) and can provide a certificate of insurance and a COI naming you as additional insured."

**"Send me something in writing."**
> "Absolutely — I'll email you the details today. What's the best address?" → send the follow-up email below, same day.

---

## Voicemail (30 seconds)

> "Hi, this is Mike Roshak with Seattle GiveCamp, a local nonprofit. We're looking for a venue for about 100 people the weekend of October 16th. If your space hosts community events, I'd love to talk — I'm at **425-405-0301** and the email is **michael@seattlegivecamp.org**. Thanks!"

Then **send the follow-up email** and retry once in 2 business days.

---

## Follow-up email (paste-ready)

**Subject:** Venue for a 100-person nonprofit hackathon, Oct 16–18?

> Hi [Name],
>
> Thanks for taking my call. Seattle GiveCamp is a local 501(c)(3) — for 15 years we've run a weekend where ~100 tech volunteers build software for local nonprofits, free of charge. This year's event is **October 16–18, 2026** (Friday evening kickoff through Sunday afternoon).
>
> Could you host us, or point me to the right person?
>
> **What we need:** space for ~100 people at tables, power, **guest WiFi for ~100 devices**, and a projector. Room for catered meals is a plus (we bring our own food) and we need free or cheap parking.
>
> **What we bring:** our own catering, our own insurance certificate (COI), 100 engaged local tech volunteers, and sponsor recognition for your organization. Nobody stays overnight.
>
> If a donation or nonprofit rate is possible, that's ideal — otherwise happy to talk numbers.
>
> Thanks for your time,
> **Mike Roshak** · Membership Coordinator, Seattle GiveCamp
> michael@seattlegivecamp.org · (425) 405-0301 · SeattleGiveCamp.org

---

## After the call — log it (don't skip)

Set in the `Venues` tab:

- `call_status` → `called` | `voicemail` | `no_answer` | `callback` | `interested` | `scheduled` | `declined` | `dead`
- `call_outcome` → who you spoke to, what they said, the next step and date
- `call_date` → today

**If interested:** send the follow-up email the same day and ask for a **site visit** — tours are what actually close venues.

---

## Escalation / fallbacks

- **No venue by ~Sep 26?** Fall back to the plan in `brainstorm-venues.md` §11: one-day event, capped headcount, hybrid, or a sponsor-funded hotel.
- **Date flexibility unlocked?** Re-run the call list with the date question first — it opens a lot more rooms.
