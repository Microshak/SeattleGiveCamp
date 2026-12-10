#!/usr/bin/env bash
# Install the console's two systemd *user* units (PRD 56).
#
#   bash deploy/install.sh
#
# Idempotent: it copies both unit files over the installed copies, reloads the
# user manager and enables/starts the pair.  Running it twice leaves exactly the
# same two files and never duplicates a unit.  It refuses to run as root and
# installs nothing system-wide: sgc-web and sgc-worker belong to the console's
# own user.
#
# Testing without a user bus: put a fake `systemctl` first on PATH and point
# HOME at a throwaway directory.  The script takes the same path and leaves the
# installed units in "$HOME/.config/systemd/user/" where they can be diffed.
set -euo pipefail

readonly UNITS=(sgc-web.service sgc-worker.service sgc-tls.service)


# The directory the units are written for (deploy/*.service name it absolutely).
readonly UNIT_REPO_DIR="/home/microshak/Source/SeattleGiveCamp"

REPO_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"

# The TLS edge needs a leaf before it can listen.  Issued from the Caddy local
# authority the other micros.local apps use, so a device that already trusts
# that root trusts https://micros.local:8100 too.
CERT_FILE="$REPO_DIR/deploy/certs/micros.local.crt"
UNIT_DIR="${XDG_CONFIG_HOME:-${HOME:?HOME is not set}/.config}/systemd/user"

log() { printf 'install: %s\n' "$*"; }
die() { printf 'install: %s\n' "$*" >&2; exit 1; }

# ---------------------------------------------------------------------------
# Pre-flight.  Every refusal happens before anything is written.
# ---------------------------------------------------------------------------

if [ "$(id -u)" -eq 0 ]; then
    die "refusing to run as root.  sgc-web and sgc-worker are systemd *user* units for the console's own user; nothing is installed system-wide.  Run this as that user."
fi

[ -f "$REPO_DIR/deploy/sgc-web.service" ] \
    || die "cannot find deploy/sgc-web.service under $REPO_DIR.  Run this script from the repository checkout."

[ -x "$REPO_DIR/.venv/bin/python" ] \
    || die "no interpreter at $REPO_DIR/.venv/bin/python.  Create the repo venv first: python3 -m venv .venv && .venv/bin/pip install -r requirements.txt"

if [ "$REPO_DIR" != "$UNIT_REPO_DIR" ]; then
    die "this checkout is $REPO_DIR but the units hardcode $UNIT_REPO_DIR.  Move the checkout to $UNIT_REPO_DIR, or edit WorkingDirectory= and ExecStart= in deploy/sgc-web.service and deploy/sgc-worker.service first.  Nothing was installed."
fi

command -v systemctl >/dev/null 2>&1 \
    || die "systemctl is not on PATH, so the units cannot be enabled here.  They live in $REPO_DIR/deploy/; install them on the machine that runs the console.  Nothing was installed."

# A user bus is what `systemctl --user` talks to.  No bus = no install, because
# units written into a directory nothing reads would look installed but be dead.
if ! systemctl --user show-environment >/dev/null 2>&1; then
    die "no systemd user session: 'systemctl --user' cannot reach the user bus.  Run this from a normal login on the console's machine (not cron, not a bare container).  Nothing was installed."
fi

# ---------------------------------------------------------------------------
# Install.  Same bytes every run; two files, never more.
# ---------------------------------------------------------------------------

mkdir -p "$UNIT_DIR"

if [ ! -f "$CERT_FILE" ]; then
    log "no certificate yet; issuing one from the Caddy local authority"
    if ! "$REPO_DIR/deploy/tls-cert.sh"; then
        die "could not issue deploy/certs/micros.local.crt.  The TLS edge cannot listen without it, so nothing was installed.  Start the HomeRepair TLS proxy (docker container homerepair-tls), then re-run this script."
    fi
fi

for unit in "${UNITS[@]}"; do
    install -m 0644 "$REPO_DIR/deploy/$unit" "$UNIT_DIR/$unit"
    log "installed $UNIT_DIR/$unit"
done

systemctl --user daemon-reload
systemctl --user enable --now "${UNITS[@]}"

log "enabled and started: ${UNITS[*]}"
log "console:         https://micros.local:8100  (loopback: http://127.0.0.1:8100)"
log "tail the app:    journalctl --user -u sgc-web -f"
log "tail the worker: journalctl --user -u sgc-worker -f"
log "health:          .venv/bin/python -m sgc.cli doctor"
log "after editing a unit: systemctl --user daemon-reload && systemctl --user restart sgc-web"
