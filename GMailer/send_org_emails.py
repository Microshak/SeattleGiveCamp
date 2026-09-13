import time
import smtplib
import mimetypes
from email.message import EmailMessage
from email.utils import make_msgid
import gspread
import os
import argparse
import re
from dotenv import load_dotenv

# Basic RFC 5322-ish check: local@domain.tld
EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")

# --- NEW: Parse command-line argument for config selection ---
parser = argparse.ArgumentParser(description="Send emails using a selected config.")
parser.add_argument("profile", nargs="?", default="default", help="Profile to use (e.g., volunteer, donor)")
parser.add_argument("--limit", type=int, default=None, help="Max number of emails to send (default: all)")
parser.add_argument("--dry-run", action="store_true",
                    help="List the recipients that WOULD be emailed, then exit without sending")
args = parser.parse_args()

# --- NEW: Load the appropriate .env file based on the argument ---
env_file = f".env.{args.profile}" if args.profile != "default" else ".env"
if not os.path.exists(env_file):
    raise FileNotFoundError(f"Config file '{env_file}' not found.")
load_dotenv(env_file)

# --- CONFIGURATION ---
GOOGLE_SHEET_URL = os.getenv("GOOGLE_SHEET_URL")
GOOGLE_SHEET_NAME = os.getenv("GOOGLE_SHEET_NAME")
OUTREACH_TRACKING_TAB = os.getenv("OUTREACH_TRACKING_TAB")
EMAIL_SUBJECT = os.getenv("EMAIL_SUBJECT")
EMAIL_HTML_FILE = f'./email/{os.getenv("EMAIL_HTML_FILE")}'
# If ATTACHMENT_FILE env var is empty or unset, make ATTACHMENT_FILE an empty string
_attachment_file_env = os.getenv("ATTACHMENT_FILE", "").strip()
ATTACHMENT_FILE = f'./assets/{_attachment_file_env}' if _attachment_file_env else ""
SENDER_EMAIL = os.getenv("SENDER_EMAIL")
SENDER_PASSWORD = os.getenv("SENDER_PASSWORD")
FILTER = os.getenv("FILTER", "TRUE")
# Minimum 10-minute (600s) gap between sends — enforced regardless of profile config.
_raw_delay = int(os.getenv("DELAY_BETWEEN_EMAILS", "600"))
DELAY_BETWEEN_EMAILS = max(_raw_delay, 600)

SERVICE_ACCOUNT_FILE = os.getenv("SERVICE_ACCOUNT_FILE")

def get_gspread_client():
    gc = gspread.service_account(filename=SERVICE_ACCOUNT_FILE)
    return gc

def get_email_list():
    gc = get_gspread_client()
    sh = gc.open_by_url(GOOGLE_SHEET_URL)
    charities_ws = sh.worksheet(GOOGLE_SHEET_NAME)
    outreach_ws = sh.worksheet(OUTREACH_TRACKING_TAB)

    charities_data = charities_ws.get_all_values()
    header = charities_data[0]
    try:
        email_idx = header.index("Email")
        name_idx = header.index("Name")  # Change "Name" if your name column header is different
    except ValueError as e:
        raise Exception("Required column not found in header: " + str(e))

    email_list = []
    charity_names = []
    invalid_emails = []
    for row in charities_data[1:]:  # Skip header
        email = row[email_idx].strip() if len(row) > email_idx else ""
        name = row[name_idx].strip() if len(row) > name_idx else ""
        if not email:
            continue
        if not EMAIL_RE.fullmatch(email):
            invalid_emails.append((name, email))
            continue
        email_list.append(email)
        charity_names.append(name)

    if invalid_emails:
        print(f"Skipped {len(invalid_emails)} row(s) with invalid email addresses:")
        for bad_name, bad_email in invalid_emails[:10]:
            print(f"  - '{bad_name}' -> '{bad_email}'")

    # Dedupe by email (case-insensitive), keeping first occurrence
    seen = set()
    deduped_names, deduped_emails = [], []
    dup_count = 0
    for name, email in zip(charity_names, email_list):
        key = email.lower()
        if key in seen:
            dup_count += 1
            continue
        seen.add(key)
        deduped_names.append(name)
        deduped_emails.append(email)
    if dup_count:
        print(f"Removed {dup_count} duplicate email(s) from the list.")
    charity_names, email_list = deduped_names, deduped_emails

    # Get all previously contacted emails from Outreach Tracking, column C (index 3)
    outreach_data = outreach_ws.get_all_values()
    contacted_emails = set()
    for row in outreach_data[1:]:  # Skip header
        if len(row) > 2:
            contacted_emails.add(row[2].strip())

    stop_words = [
        "pta", "ptsa", "sport", "soccer", "festival", "russian", "hindu", "christian", "jewish",
        "ball", "school", "booster", "grange", "tennis", "farm", "teacher", "pto", "derby", "china",
        "friend", "sanctuary", "lake", "kiwanis", "bbb", "city", "guild", "alliance", "ministry",
        "ministries", "society", "histor", "nnana", "hs", "bbq", "club", "choir", "trust", "pony",
        "horse", "scout", "church", "temple", "meditation", "center", "academy", "prayer", "heal",
        "christ", "foundation", "linux", "evangel", "ministr", "theater", "pentecostal", "holy",
        "college", "nieghborhood", "council", "home", "chorale", "cities","P.T.A.", "P.T.S.A.","riding",
        "dance", "parent", "lutheran", "lutheran", "baptist", "catholic", "evangelical","music", "police",
        "fire", "faith"
    ]

    filtered_emails = []
    filtered_names = []

    if FILTER.upper() == "FALSE":
        # Only filter out already-contacted emails, not stop words
        for name, email in zip(charity_names, email_list):
            if email not in contacted_emails:
                filtered_emails.append(email)
                filtered_names.append(name)
        print(f"{len(filtered_emails)} emails (filtered only by outreach log).")
        return filtered_names, filtered_emails

    for name, email in zip(charity_names, email_list):
        if (
            email not in contacted_emails
            and not any(word in name.lower() for word in stop_words)
        ):
            filtered_emails.append(email)
            filtered_names.append(name)
    print(f"{len(filtered_emails)} emails based on criteria.")
    return filtered_names, filtered_emails

def send_email(to_email, html_body, attachment_path):
    msg = EmailMessage()
    msg["Subject"] = EMAIL_SUBJECT
    msg["From"] = SENDER_EMAIL
    msg["To"] = to_email
    msg.set_content("This email requires an HTML-compatible email client.")
    msg.add_alternative(html_body, subtype="html")

    # Attach sgc.png inline
    with open("./assets/sgc.png", "rb") as img:
        img_data = img.read()
        msg.get_payload()[1].add_related(
            img_data,
            maintype="image",
            subtype="png",
            cid="sgc.png"
        )

    # Only attach when a valid file path is provided and exists
    if attachment_path:
        if os.path.isfile(attachment_path):
            ctype, encoding = mimetypes.guess_type(attachment_path)
            if ctype is None or encoding is not None:
                ctype = "application/octet-stream"
            maintype, subtype = ctype.split("/", 1)
            with open(attachment_path, "rb") as f:
                # Attach with the base filename, not the full path
                filename = os.path.basename(attachment_path)
                msg.add_attachment(f.read(), maintype=maintype, subtype=subtype, filename=filename)
        else:
            print(f"Attachment path '{attachment_path}' does not exist or is not a file; skipping attachment.")

    # Send email via Gmail SMTP
    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as smtp:
        smtp.login(SENDER_EMAIL, SENDER_PASSWORD)
        smtp.send_message(msg)

def log_outreach(name, email):
    # Log outreach to the Outreach Tracking tab: [name, "Mike", email]
    gc = get_gspread_client()
    sh = gc.open_by_url(GOOGLE_SHEET_URL)
    outreach_ws = sh.worksheet(OUTREACH_TRACKING_TAB)
    outreach_ws.append_row([name, "Mike", email])
    print(f"Logged outreach for {name} ({email})")

if __name__ == "__main__":
    # Step 1: Gather emails
    names, emails = get_email_list()
   # print("Emails to contact:", emails)

    # Step 2: Read HTML template
    with open(EMAIL_HTML_FILE, "r", encoding="utf-8") as f:
        html_body = f.read()

    # Step 3: Send emails one at a time with delay
    sent = 0
    if args.dry_run:
        print(f"DRY RUN — would email {len(names)} recipient(s) with subject: {EMAIL_SUBJECT}")
    for name, email in zip(names, emails):
        if args.limit is not None and sent >= args.limit:
            print(f"Limit of {args.limit} reached; stopping.")
            break
        sent += 1
        if args.dry_run:
            print(f"  [{sent}] {name} <{email}>")
            continue
        print(f"Sending to {email}...")
        try:
            send_email(email, html_body, ATTACHMENT_FILE)
            log_outreach(name, email)
            
            print(f"Sent to {email}. Waiting {DELAY_BETWEEN_EMAILS // 60} minutes before next send.")
            
            time.sleep(DELAY_BETWEEN_EMAILS)

        except Exception as err:
            print(f'It failed on {email}: {err}')
            time.sleep(DELAY_BETWEEN_EMAILS)
            print(DELAY_BETWEEN_EMAILS)

    if args.dry_run:
        print(f"DRY RUN complete — {sent} recipient(s) listed, nothing sent.")


