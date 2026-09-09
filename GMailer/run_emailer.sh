#!/usr/bin/env bash
# Run the Seattle GiveCamp nonprofit emailer.
# Usage:
#   ./run_emailer.sh            # uses .env (default profile)
#   ./run_emailer.sh sponsor    # uses .env.sponsor
#   ./run_emailer.sh college    # uses .env.college
set -euo pipefail

# Resolve this script's directory so it works from anywhere
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROFILE="${1:-default}"

# Use the workspace venv if present, otherwise system python3
PYTHON="${SEATTLE_GIVECAMP_PYTHON:-}"
if [ -z "$PYTHON" ]; then
  if [ -x "$SCRIPT_DIR/../.venv/bin/python" ]; then
    PYTHON="$SCRIPT_DIR/../.venv/bin/python"
  else
    PYTHON="$(command -v python3)"
  fi
fi

# Load the .env so values print correctly, then launch the sender
cd "$SCRIPT_DIR"
set -a
# shellcheck disable=SC1091
[ -f ".env${PROFILE:+.$PROFILE}" ] && . ".env${PROFILE:+.$PROFILE}"
set +a

echo "Profile:    ${PROFILE}"
echo "Template:   ${EMAIL_HTML_FILE:-unset}"
echo "Sheet tab:  ${GOOGLE_SHEET_NAME:-unset}"
echo "Sender:     ${SENDER_EMAIL:-unset}"
echo "Delay:      ${DELAY_BETWEEN_EMAILS:-unset} sec between sends"
echo "----------------------------------------------"

exec "$PYTHON" send_org_emails.py ${PROFILE:+$PROFILE}
