#!/bin/sh
# Save a GitHub token for the phone tester. Does NOT test or send anything.
# Run from anywhere:
#     sh ~/woodicway-bot/save-token.sh
# or, after cloning once:
#     sh save-token.sh
set -eu

valid_token() {
    printf '%s' "$1" | grep -Eq '^(gh[pousr]_|github_pat_)[A-Za-z0-9_]+$'
}

attempts=0
while [ "$attempts" -lt 3 ]; do
    echo "Enter your GitHub token (classic, scope: repo), then press Enter:"
    IFS= read -r TOKEN || true
    if valid_token "${TOKEN:-}"; then
        printf '%s' "$TOKEN" > ~/.woodic_token
        chmod 600 ~/.woodic_token
        echo "token saved to ~/.woodic_token"
        unset TOKEN
        exit 0
    fi
    echo "That does not look like a GitHub token (expected ghp_... or github_pat_...)"
    attempts=$((attempts + 1))
    unset TOKEN
done
echo "No valid token entered; nothing saved."
exit 1
