# Scratch files at the repo root

Was: `debug.html` (1.9 MB — a saved browser page) and `image.png` (630 KB — a screenshot), both tracked at the repo root.
Why they went: neither is referenced by a template, route, test or README, and `debug.html` is a saved DOM snapshot that no build step reads. They made every clone 2.5 MB heavier and made the repo root look like a dump.
Replaced by: nothing.
Worth rescuing: nothing; git history keeps both.
