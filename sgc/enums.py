"""Status enums shared by validators, repositories and CLI.

These are the single source of truth for every enum in
``docs/mongo-migration/02-target-schema.md §3``.  Literal aliases are provided
for type checkers; the tuples are what the validator builder uses.
"""

from __future__ import annotations

from typing import Literal

ORG_KINDS = (
    "nonprofit",
    "sponsor_prospect",
    "consulting_firm",
    "venue",
    "college",
    "student_group",
)

CHANNEL_STATUS = (
    "new",
    "linked",
    "drafted",
    "ready",
    "sent",
    "posted",
    "rejected",
    "skipped",
)

CHANNEL_PLATFORMS = (
    "reddit",
    "meetup",
    "discord",
    "linkedin",
    "idealist",
    "volunteermatch",
    "benevity",
    "geekwire",
    "unstop",
    "devpost",
    "mlh",
    "hackerearth",
    # PRD 47: the remaining listing sites the design shows as tiles.  They are
    # platforms, not event data, so a row for one validates the same way.
    "eventbrite",
    "handshake",
    "craigslist",
    "nextdoor",
    "other",
)

OUTREACH_STATUS = (
    "queued",
    "sent",
    "delivered",
    "replied",
    "bounced",
    "failed",
    "skipped",
    "no_response",
)

OUTREACH_CHANNELS = (
    "email",
    "phone_call",
    "form",
    "reddit",
    "meetup_dm",
    "discord",
    "linkedin",
    "listing",
    "other",
)

# ``bounce`` and ``complaint`` are the literal reasons PRD 46 writes when the
# worker's sender reports a hard bounce or a spam complaint.  The more specific
# ``hard_bounce`` / ``spam_complaint`` values predate the console and are still
# written by the ledger importer; ``sgc.audience`` already treats all four as a
# block, so accepting them here keeps the validator and the reader in step.
SUPPRESSION_REASONS = (
    "hard_bounce",
    "soft_bounce",
    "unsubscribe",
    "manual",
    "spam_complaint",
    "bounce",
    "complaint",
)

FORM_STATUS = ("pending", "submitted", "failed", "skipped", "requires_w9")

#: PRD 50: a grant is either an application (a form to fill) or a report
#: (money already committed that has to be accounted for).
GRANT_KINDS = ("application", "report")

#: PRD 50: ``overdue`` is a *computed* status — the tile shows it when the due
#: date has passed and the row is not finished — but it is also a legal stored
#: value so a person can mark one by hand.
GRANT_STATUS = (
    "draft",
    "filling",
    "ready",
    "submitted",
    "awarded",
    "declined",
    "overdue",
    "report_due",
    "reported",
)

#: PRD 56: the worker's liveness row.  One a minute, written by the
#: ``sgc-worker`` unit, read by ``sgc.cli doctor``.  It is a run row so "is the
#: worker alive" stays a query the console can show, not a process check.
HEARTBEAT_RUN_KIND = "worker.heartbeat"

# ``meetup_send`` and ``reddit_post`` are needed by PRD 27's rate-limit state.
# They are declared here (PRD 24) so no later PRD has to change the schema.
# ``campaign.*`` records one audit row per campaign verb (PRD 43).
# ``campaign.audience.*`` records the audience writes (PRD 44).
RUN_KINDS = (
    "sheet_import",
    "email_send",
    "venue_scrape",
    "venue_push",
    "consulting_normalize",
    "form_fill",
    "report",
    "meetup_send",
    "reddit_post",
    # PRD 47: one audit row per listing-site browser run, and one for the
    # human's separate "this is posted" confirmation.
    "channel.run",
    "channel.mark_posted",
    # PRD 48: one audit row per community action — the browser draft, a copy
    # regeneration, and the human's outcome.
    "community.run",
    "community.copy",
    "community.mark",
    "campaign.create",
    "campaign.rename",
    "campaign.duplicate",
    "campaign.delete",
    "campaign.audience.add",
    "campaign.audience.remove",
    "campaign.audience.field",
    "campaign.audience.import",
    # PRD 51: one audit row per sponsor stage move and per benefit tick/undo.
    "sponsor.stage",
    "sponsor.benefit",
    # PRD 54: one row per applied assistant plan and one per undo, carrying the
    # plan id and the ops it ran.  There is no op for sending.
    "assistant.apply",
    "assistant.undo",
    # PRD 56: the worker's heartbeat, declared above so the doctor and the
    # worker import one name.
    HEARTBEAT_RUN_KIND,
)

RUN_STATUS = ("running", "ok", "failed", "partial")

CAMPAIGN_KINDS = (
    "volunteer_recruitment",
    "sponsor_outreach",
    "nonprofit_applications",
    "consulting_outreach",
    "venue_search",
    "form_fill",
    "donor_appeal",
    "sponsor_renewal",
)

# ``draft`` is the state a campaign is created in (PRD 43); the other four
# values predate the console and already exist on the 11 imported rows.
CAMPAIGN_STATUS = ("draft", "active", "paused", "done", "archived")

#: PRD 46's campaign pipeline.  ``status`` stays the PRD 43 lifecycle field;
#: ``state`` is the send pipeline and is what the delivery and queue tabs use.
PIPELINE_STATES = (
    "draft",
    "needs_review",
    "approved",
    "queued",
    "sending",
    "sent",
    "paused",
    "cancelled",
)

#: The events the state endpoint accepts.  The worker uses the two internal
#: events in ``sgc.pipeline.WORKER_EVENTS`` and never exposes them over HTTP.
PIPELINE_EVENTS = (
    "submit_for_review",
    "approve",
    "start",
    "pause",
    "resume",
    "cancel",
)

#: PRD 51: the sponsor pipeline the board renders, in order.  A new sponsor row
#: with no ``pipeline.stage`` is a ``prospect``; every later stage is a move the
#: console validates with ``sgc.repo.sponsors.TRANSITIONS``.
SPONSOR_STAGES = (
    "prospect",
    "contacted",
    "negotiating",
    "signed",
    "paid",
    "fulfilled",
)

#: PRD 51: the promises an agreement can carry.  ``label`` is display text, the
#: key is what is stored in ``sponsorship_agreements.benefits[].key``.
BENEFIT_KEYS = (
    "logo_shirt",
    "logo_site",
    "social_post",
    "booth",
    "email_mention",
    "program_ad",
    "other",
)

PIPELINE_STAGES: dict[str, tuple[str, ...]] = {
    "nonprofit": (),
    # PRD 51 replaces the four imported values with the six-stage board.  The
    # old four stay legal so the 709 imported sponsor rows keep validating;
    # ``sgc.repo.sponsors.stage_of`` maps them onto the new columns.
    "sponsor_prospect": SPONSOR_STAGES
    + ("not_contacted", "replied", "declined"),
    "consulting_firm": ("not_contacted", "queued", "contacted", "replied"),
    "venue": ("new", "contacted", "visit_scheduled", "declined", "no_response"),
    "college": (),
    "student_group": (),
}

#: Union of every per-kind stage, for the shared validator.
ALL_PIPELINE_STAGES = tuple(
    dict.fromkeys(stage for stages in PIPELINE_STAGES.values() for stage in stages)
)

PHONE_STATUS = ("new", "verified", "bad")
PHONE_SOURCES = ("regex", "llm", "search-snippet", "manual")

EMAIL_STATUS = (
    "unverified",
    "verified-published",
    "unconfirmed",
    "mx-candidate",
    "bounced",
    "invalid",
)

PEOPLE_ROLES = (
    "volunteer",
    "alumni",
    "sponsor_contact",
    "venue_contact",
    "student_club_contact",
)

ORG_KIND_LITERAL = Literal[
    "nonprofit",
    "sponsor_prospect",
    "consulting_firm",
    "venue",
    "college",
    "student_group",
]
CHANNEL_STATUS_LITERAL = Literal[
    "new", "linked", "drafted", "ready", "sent", "posted", "rejected", "skipped"
]
OUTREACH_STATUS_LITERAL = Literal[
    "queued", "sent", "delivered", "replied", "bounced", "failed", "skipped", "no_response"
]
