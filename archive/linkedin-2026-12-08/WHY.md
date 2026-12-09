# linkedin

Was: two Selenium Chrome scripts — one logs in and sends a "Hello world" DM to every row of `linkedin_contacts.csv`, the other scrapes contacts — plus a 1.2 MB `search_debug.html` dump.
Why it stopped: `selenium` is not installed in the repo's `.venv` and was never in `requirements.txt`, so the first `from selenium import webdriver` fails. The DM script also continues after missing credentials — it prints an error and calls `login_linkedin(driver, None, None)` — and automating DMs on a personal account is a platform risk, not a feature.
Replaced by: nothing. Consulting (Clutch) and Venues discover contacts without a logged-in browser; PRDs 47/48 post to channels with a human pressing submit.
Worth rescuing: `linkedin_contacts.csv` (ignored, local) only if it holds contacts not already in Mongo; the rest is debug output.
