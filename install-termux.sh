#!/bin/sh
# WoodicWay one-command Termux setup + run.
#
# First time (one line, from anywhere):
#   pkg update -y && pkg install -y python git curl -y && \
#   curl -fsSL https://raw.githubusercontent.com/Woodic-Way/woodicway-bot/main/install-termux.sh -o ~/install-woodic.sh && \
#   sh ~/install-woodic.sh
#
# Every run after that:
#   sh ~/install-woodic.sh
#
# What it does, in order:
#   1. installs python/git if missing
#   2. clones (or updates) the repo on main
#   3. backs up any old tester files once, installs woodic_daily.py
#   4. asks for a GitHub token only if none valid is saved yet
#      (the installer itself self-updates from main first)
#   5. tests configs from this phone's IP and sends the alive ones
#      (use: sh ~/install-woodic.sh --dry-run to test without sending)
set -eu

DRY_RUN=0
ASK_TOKEN=0
for arg in "$@"; do
    case "$arg" in
        --dry-run) DRY_RUN=1 ;;
        --ask-token) ASK_TOKEN=1 ;;
        *) echo "unknown option: $arg" >&2; exit 2 ;;
    esac
done

# Token FIRST: if it is not entered here, nothing is tested or sent.
# (Paste with long-press on the keyboard, then press Enter.)
valid_token() {
    printf '%s' "$1" | grep -Eq '^(gh[pousr]_|github_pat_)[A-Za-z0-9_]+$'
}
if [ "$DRY_RUN" -eq 0 ] && [ "$ASK_TOKEN" -eq 0 ]; then
    if [ -n "${GITHUB_TOKEN:-}" ] && valid_token "$GITHUB_TOKEN"; then
        echo "GitHub token: using GITHUB_TOKEN from environment"
    elif [ -s ~/.woodic_token ] && valid_token "$(head -n 1 ~/.woodic_token)"; then
        echo "GitHub token: using saved ~/.woodic_token (run with --ask-token to replace it)"
    else
        ASK_TOKEN=1
    fi
fi
if [ "$DRY_RUN" -eq 0 ] && [ "$ASK_TOKEN" -eq 1 ]; then
    attempts=0
    while [ "$attempts" -lt 3 ]; do
        echo "Enter your GitHub token (classic, scope: repo), then press Enter:"
        IFS= read -r TOKEN || true
        if valid_token "${TOKEN:-}"; then
            printf '%s' "$TOKEN" > ~/.woodic_token
            chmod 600 ~/.woodic_token
            echo "token saved to ~/.woodic_token"
            unset TOKEN
            break
        fi
        echo "That does not look like a GitHub token (expected ghp_... or github_pat_...)"
        attempts=$((attempts + 1))
        unset TOKEN
    done
    if [ ! -s ~/.woodic_token ] || ! valid_token "$(head -n 1 ~/.woodic_token)"; then
        echo "No valid token entered; stopping before any test."
        exit 1
    fi
fi

cd ~
if command -v pkg >/dev/null 2>&1; then
    pkg update -y
    pkg install -y python git curl
fi

# Xray-core for SS/VMess/VLESS (pinned; verify before trusting it).
if [ ! -x ~/xray/xray ] || ! ~/xray/xray version 2>/dev/null | grep -q '26.12.22'; then
    echo "installing Xray 26.12.22 (android-arm64)..."
    mkdir -p ~/xray
    curl -fsSL https://github.com/XTLS/Xray-core/releases/download/v26.12.22/Xray-android-arm64-v8a.zip -o /tmp/xray.zip
    printf 'ba5dd0993cb79f43f061cdc786d1b01bd7476782696d787b4e43388daf129373  /tmp/xray.zip\n' | sha256sum -c -
    python3 -m zipfile -e /tmp/xray.zip ~/xray
    chmod +x ~/xray/xray
    ~/xray/xray version | head -1
fi

# Self-update: ~/install-woodic.sh is a separate download and goes stale.
# Fetch the latest installer from main and re-run it once.
if [ -z "${WOODIC_INSTALL_UPDATED:-}" ] && command -v curl >/dev/null 2>&1; then
    if curl -fsSL https://raw.githubusercontent.com/Woodic-Way/woodicway-bot/main/install-termux.sh \
            -o ~/install-woodic.sh.new; then
        if ! cmp -s ~/install-woodic.sh.new ~/install-woodic.sh 2>/dev/null; then
            mv ~/install-woodic.sh.new ~/install-woodic.sh
            echo "installer updated to latest; re-running..."
            WOODIC_INSTALL_UPDATED=1 exec sh ~/install-woodic.sh "$@"
        else
            rm -f ~/install-woodic.sh.new
        fi
    else
        echo "could not self-update installer; continuing with local copy"
        rm -f ~/install-woodic.sh.new
    fi
fi

# Always run from the latest merged code on main.
if [ ! -d woodicway-bot/.git ]; then
    git clone https://github.com/Woodic-Way/woodicway-bot.git woodicway-bot
else
    git -C woodicway-bot fetch origin
    git -C woodicway-bot checkout -B main origin/main
fi

mkdir -p ~/woodic-tester/woodic_termux_device_tester
cd ~/woodic-tester/woodic_termux_device_tester

# Keep old ChatGPT-era files, but out of the way. Never run them blindly.
for old in woodic_daily.py woodic_dispatch.py woodic_publish.py; do
    if [ -f "$old" ] && [ ! -f ~/woodicway-bot/"$old" ]; then
        mv "$old" "$old.bak-$(date +%s)"
        echo "backed up old $old"
    fi
done

cp ~/woodicway-bot/woodic_daily.py .
chmod +x woodic_daily.py
python3 woodic_daily.py --self-test

if [ "$DRY_RUN" -eq 1 ]; then
    python3 -u woodic_daily.py --dry-run
else
    python3 -u woodic_daily.py
fi
