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
#   4. asks for a GitHub token only if none is saved yet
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

cd ~
if command -v pkg >/dev/null 2>&1; then
    pkg update -y
    pkg install -y python git curl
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

# Token: ask only if none is saved yet (or with --ask-token to replace it).
# Stored privately, never committed.
if [ "$DRY_RUN" -eq 0 ] && { [ -n "${GITHUB_TOKEN:-}" ] || [ -s ~/.woodic_token ]; } && [ "$ASK_TOKEN" -eq 0 ]; then
    echo "GitHub token: using saved token (run with --ask-token to enter a new one)"
elif [ "$DRY_RUN" -eq 0 ] && { [ "$ASK_TOKEN" -eq 1 ] || { [ -z "${GITHUB_TOKEN:-}" ] && [ ! -s ~/.woodic_token ]; }; }; then
    printf 'GitHub Personal Access Token (classic, scope: repo) - paste and Enter: '
    stty -echo
    IFS= read -r TOKEN || true
    stty echo
    printf '\n'
    if [ -n "${TOKEN:-}" ]; then
        printf '%s' "$TOKEN" > ~/.woodic_token
        chmod 600 ~/.woodic_token
        echo "token saved to ~/.woodic_token"
    else
        echo "no token given; running dry-run instead"
        DRY_RUN=1
    fi
    unset TOKEN
fi

if [ "$DRY_RUN" -eq 1 ]; then
    python3 -u woodic_daily.py --dry-run
else
    python3 -u woodic_daily.py
fi
