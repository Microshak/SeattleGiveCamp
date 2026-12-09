
**Superseded in part by PRD 54 (2026-12-08).** §7.5 read "curl of the page contains `<svg` and no `<script`".
That was true when this PRD shipped and is no longer literally true: PRD 54 puts the ✦ Ask assistant on *every*
page, so the report page now carries exactly one `<script>` — the single shared self-hosted `console.js` with a
defer, no inline script and no CDN.

The substance of §7.5 is unchanged and still verified: the charts are server-generated inline `<svg>`, the page
makes no external requests, and nothing on the report needs JavaScript to render or switch tabs. PRD 54 scoped
this PRD's own assertion to "exactly one shared tag, no inline and no external" rather than deleting it.
