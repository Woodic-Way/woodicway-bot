#!/bin/sh
# One-time Termux setup. Run from the home directory:
#     sh install-termux.sh
# It installs python/git, gets the repo, backs up any old tester files,
# and puts the standalone woodic_daily.py in the tester folder.
set -eu

cd ~
if command -v pkg >/dev/null 2>&1; then
    pkg update -y
    pkg install -y python git
fi

if [ ! -d woodicway-bot ]; then
    git clone https://github.com/Woodic-Way/woodicway-bot.git woodicway-bot
else
    git -C woodicway-bot pull --ff-only
fi

mkdir -p ~/woodic-tester/woodic_termux_device_tester
cd ~/woodic-tester/woodic_termux_device_tester

# Keep old ChatGPT-era files, but out of the way. Never run them blindly.
for old in woodic_daily.py woodic_dispatch.py woodic_publish.py; do
    if [ -f "$old" ] && [ ! -f "../../woodicway-bot/$old" ]; then
        mv "$old" "$old.bak-$(date +%s)"
        echo "backed up old $old"
    fi
done

cp ~/woodicway-bot/woodic_daily.py .
chmod +x woodic_daily.py
python3 woodic_daily.py --self-test

echo
echo "Ready. Next, from this folder:"
echo "  python -u woodic_daily.py --dry-run    # test only, send nothing"
echo "  python -u woodic_daily.py              # test + publish to GitHub"
echo "(Token: printf '%s' 'YOUR_PAT' > ~/.woodic_token && chmod 600 ~/.woodic_token)"
