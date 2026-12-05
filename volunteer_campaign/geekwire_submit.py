#!/usr/bin/env python3
"""
GeekWire community calendar submitter (real Chrome via CDP + persistent profile).

Safety:
  - Uses the persistent profile at .profiles/geekwire (no fresh login; the form
    is a free anonymous community submission, no account).
  - `--dry` fills every field and dumps state WITHOUT submitting (for review).
  - The real run submits exactly once; on a visible reCAPTCHA challenge it
    stops and reports instead of retrying.

Usage:
  python3 geekwire_submit.py --dry      # fill + dump, no submit
  python3 geekwire_submit.py            # fill + submit once
"""

import argparse
import subprocess
import sys
import time
import shutil
from pathlib import Path

from playwright.sync_api import sync_playwright

PROJECT_ROOT = Path(__file__).resolve().parent
REPO_ROOT = PROJECT_ROOT.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from volunteer_campaign import _db  # noqa: E402

PROFILE = PROJECT_ROOT / ".profiles" / "geekwire"
CDP_PORT = 9226
FORM_URL = "https://www.geekwire.com/calendar/community/add"

TITLE = "Seattle GiveCamp 2026: Weekend Hackathon for Nonprofits"

DESCRIPTION = (
    "Join us at Seattle GiveCamp this October 16th, 2026, at Microsoft Building 122, "
    "Redmond, WA, for our 15th annual hackathon. As a volunteer-led 501(c)(3) nonprofit, "
    "Seattle GiveCamp has been empowering Seattle-area non-profits with pro bono software "
    "development since 2011. Over the years, we've supported over 150 local organizations "
    "by delivering hundreds of thousands of dollars in professional technical services, "
    "enabling charities to focus their resources on their core missions.\n\n"
    "This weekend, we'll bring together a diverse group of tech professionals, including "
    "software developers, designers, database administrators, and project managers, to "
    "create impactful digital solutions. Our hackathon will focus on building websites, "
    "mobile apps, and custom database tools tailored to the needs of nonprofits lacking "
    "dedicated tech budgets.\n\n"
    "By participating, you'll be part of a community dedicated to bridging the tech "
    "equity gap and enhancing the operational capacity of local charities. Your skills "
    "and time will directly contribute to scalable solutions that transform community "
    "goodwill into functional digital tools.\n\n"
    "Join us in making a difference. Sign up now at "
    "__TRACKED_LINK__.\n\n"
    "For more information, contact Mike Roshak, Membership Coordinator, at "
    "michael@seattlegivecamp.org or call (425) 405-0301."
)

def tracked_link() -> str:
    channel = _db.channel("geekwire") or {}
    link = (channel.get("tracked_link") or "").strip()
    if not link:
        raise SystemExit("geekwire channel has no tracked_link in MongoDB; run link_generator.py")
    return link


def wait_cdp(port, timeout=60):
    import requests
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if requests.get(f"http://127.0.0.1:{port}/json/version", timeout=1).status_code == 200:
                return True
        except Exception:
            pass
        time.sleep(1)
    return False


def dismiss_cookies(page):
    for label in ("Accept", "Decline"):
        try:
            btn = page.locator(f"button:has-text('{label}')").first
            if btn.count() and btn.is_visible():
                btn.click()
                page.wait_for_timeout(800)
                return
        except Exception:
            pass


def linked_post_create(page, select_selector, term):
    """Open a TEC linked-post Select2 and choose 'Create: <term>'."""
    sel = page.locator(f"{select_selector} + .select2-container .select2-selection").first
    sel.click()
    page.wait_for_timeout(600)
    search = page.locator(".select2-container--open .select2-search__field").first
    try:
        search.fill(term)
    except Exception:
        search.type(term, delay=30)
    page.wait_for_timeout(1200)
    # TEC freeform renders a "Create: <term>" option.
    opt = page.locator(".select2-results__option").filter(has_text="Create:").first
    if opt.count() == 0:
        opt = page.locator(".select2-results__option").filter(has_text=term).first
    if opt.count() == 0:
        return False
    opt.click()
    page.wait_for_timeout(1000)
    return True


def select2_choose(page, select_selector, term):
    """Open a TEC Select2 dropdown and pick the option whose text contains <term>."""
    sel = page.locator(f"{select_selector} + .select2-container .select2-selection").first
    sel.click()
    page.wait_for_timeout(600)
    search = page.locator(".select2-container--open .select2-search__field").first
    try:
        search.fill(term)
    except Exception:
        search.type(term, delay=30)
    page.wait_for_timeout(1000)
    opt = page.locator(".select2-results__option").filter(has_text=term).first
    if opt.count() == 0:
        return False
    opt.click()
    page.wait_for_timeout(700)
    return True


def fill_form(page):
    # Title + description
    page.fill("#post_title", TITLE)
    desc = page.locator("#post_content")
    if desc.count() and desc.is_visible():
        desc.fill(DESCRIPTION.replace("__TRACKED_LINK__", tracked_link()))
    else:
        # Possibly TinyMCE iframe
        frame = page.frame_locator("iframe[id*='post_content']")
        body = frame.locator("body")
        body.fill(DESCRIPTION.replace("__TRACKED_LINK__", tracked_link())) if body.count() else None

    # Dates / times (weekend: Fri Oct 16 6pm -> Sun Oct 18 5pm)
    page.fill("#EventStartDate", "2026-10-16")
    page.fill("#EventStartTime", "6:00pm")
    page.fill("#EventEndDate", "2026-10-18")
    page.fill("#EventEndTime", "5:00pm")

    # Venue (new) — name auto-fills from the "Create:" term.
    linked_post_create(page, "#saved_tribe_venue", "Microsoft Building 122")
    page.wait_for_timeout(800)
    page.fill("input[name='venue[Address][]']", "15120 NE 40th St")
    page.fill("input[name='venue[City][]']", "Redmond")
    page.fill("input[name='venue[Zip][]']", "98052")
    select2_choose(page, "select[name='venue[Country][]']", "United States")
    select2_choose(page, "select[name='venue[State][]']", "Washington")

    # Organizer (new) — name auto-fills from the "Create:" term.
    linked_post_create(page, "#saved_tribe_organizer", "Seattle GiveCamp")
    page.wait_for_timeout(800)
    page.fill("input[name='organizer[Email][]']", "michael@seattlegivecamp.org")
    page.fill("input[name='organizer[Phone][]']", "(425) 405-0301")
    page.fill("input[name='organizer[Website][]']", "https://seattlegivecamp.org")

    # External link + cost
    page.fill("#EventURL", tracked_link())
    page.fill("#EventCost", "Free")


def dump_state(page, label):
    print(f"\n===== {label} =====")
    print("URL:", page.url)
    print("TITLE:", page.title())
    try:
        print("post_title:", page.input_value("#post_title"))
    except Exception as e:
        print("post_title ERR", e)
    try:
        d = page.locator("#post_content").input_value()
        print("post_content len:", len(d))
        print("post_content head:", d[:160].replace("\n", " / "))
    except Exception:
        print("post_content not a plain textarea")
    for sel in ("#EventStartDate", "#EventStartTime", "#EventEndDate", "#EventEndTime", "#EventURL", "#EventCost"):
        try:
            print(f"{sel}: {page.input_value(sel)!r}")
        except Exception as e:
            print(f"{sel} ERR {e}")
    for nm in ("venue[Venue][]", "venue[Address][]", "venue[City][]", "venue[Zip][]"):
        loc = page.locator("input[name='" + nm + "']")
        try:
            v = loc.input_value()
            print(f"{nm}: {v!r} (visible={loc.is_visible()})")
        except Exception as e:
            print(f"{nm} ERR {e}")
    for sel in ("select[name='venue[State][]']", "select[name='venue[Country][]']"):
        try:
            v = page.eval_on_selector(sel, "el => { const o=el.options[el.selectedIndex]; return o ? o.text : ''; }")
            print(f"{sel}: {v!r}")
        except Exception as e:
            print(f"{sel} ERR {e}")
    for nm in ("organizer[Organizer][]", "organizer[Email][]", "organizer[Phone][]", "organizer[Website][]"):
        try:
            v = page.input_value(f"input[name='{nm}']")
            print(f"{nm}: {v!r}")
        except Exception as e:
            print(f"{nm} ERR {e}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true", help="fill + dump, do NOT submit")
    args = ap.parse_args()

    chrome = shutil.which("google-chrome") or "/opt/google/chrome/chrome"
    proc = subprocess.Popen(
        [chrome, f"--user-data-dir={PROFILE}", f"--remote-debugging-port={CDP_PORT}",
         "--no-first-run", "--no-default-browser-check", "--disable-crash-reporter",
         "--disable-gpu", "--disable-dev-shm-usage", "--window-size=1280,900", "about:blank"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    if not wait_cdp(CDP_PORT):
        print("CDP did not come up")
        proc.terminate()
        sys.exit(2)

    try:
        with sync_playwright() as p:
            browser = p.chromium.connect_over_cdp(f"http://127.0.0.1:{CDP_PORT}")
            ctx = browser.contexts[0]
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto(FORM_URL, wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(8000)

            fill_form(page)
            page.wait_for_timeout(1000)
            dump_state(page, "FILLED STATE (pre-submit)")
            page.screenshot(path=str(PROJECT_ROOT.parent / "logs" / "geekwire_filled.png"), full_page=True)

            if args.dry:
                print("\n[DRY] not submitting.")
                return 0

            # Submit once.
            print("\n[SUBMIT] clicking Submit Event ...")
            submit = page.locator("input[name='community-event'][type='submit']")
            submit.click()
            page.wait_for_timeout(12000)

            # Detect reCAPTCHA challenge
            recaptcha = page.evaluate("""() => {
                const frames = [...document.querySelectorAll('iframe')];
                const ch = frames.some(f => /recaptcha/.test(f.src) && (f.getClientRects().length>0 || f.offsetHeight>50));
                const cb = document.querySelector('.g-recaptcha') && document.querySelector('.g-recaptcha').offsetHeight > 0;
                return {challengeIframe: ch, visibleCheckbox: !!cb};
            }""")
            print("reCAPTCHA state:", recaptcha)
            print("\n===== POST-SUBMIT =====")
            print("URL:", page.url)
            print("TITLE:", page.title())
            body = page.locator("body").inner_text(timeout=10000)
            print("BODY (first 1500):")
            print(body[:1500])
            page.screenshot(path=str(PROJECT_ROOT.parent / "logs" / "geekwire_after_submit.png"), full_page=False)

            # Heuristics
            low = body.lower()
            if recaptcha["challengeIframe"] or recaptcha["visibleCheckbox"]:
                print("\n[RESULT] CAPTCHA challenge present — stopped, report to Mike.")
                return 3
            if any(k in low for k in ("thank you", "submitted", "pending review", "review", "success", "has been submitted", "thank")):
                print("\n[RESULT] likely SUCCESS (confirmation text found).")
                return 0
            if "error" in low or "required" in low or "please fill" in low:
                print("\n[RESULT] possible validation error — inspect body above.")
                return 4
            print("\n[RESULT] unclear — inspect body above.")
            return 5
    finally:
        proc.terminate()


if __name__ == "__main__":
    sys.exit(main())
