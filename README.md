Woodicway Telegram Auto Bot

## Flows

### 1. Phone-tested configs (semi-automatic)
Tested for real on a phone with an Iranian IP via Termux using
`woodic_daily.py` (3s connect / 5s total, 20 parallel, up to 2000
candidates for SOCKS5 and 500 for others, keep all alive ones): SOCKS5 is
tested directly with `curl --proxy socks5h://` against
`https://www.cloudflare.com/cdn-cgi/trace`; SS / VMess / VLESS run through
Xray-core 26.12.22 (local SOCKS) and the same HTTPS check. A config counts
as alive only on HTTP 200-299, and its latency is recorded. SS/VLESS/VMess candidates come from the built-in
repos plus the subscription bundles in
`WoodicWay/main/sublinks.txt` (same index as `bot.py`); SOCKS5 uses only
updated SOCKS5 lists (monosans, hourly; TheSpeedX/SOCKS-List), then sent to GitHub
(`repository_dispatch: woodic_test_results`). Published by
`.github/workflows/woodic-phone-publish.yml`:
SOCKS5 as clickable channel messages, SS / VMess / VLESS as TXT files.

```sh
pkg update && pkg install -y python git
git clone https://github.com/Woodic-Way/woodicway-bot.git
cd woodicway-bot
python3 phone_test.py --self-test
python3 phone_test.py --dry-run        # test only, send nothing
printf '%s' 'YOUR_PAT' > ~/.woodic_token && chmod 600 ~/.woodic_token
python3 phone_test.py                   # test + publish
```

`woodic_daily.py` is a standalone copy of the same tester (old habit:
`python -u woodic_daily.py`), so it works on its own in any folder.
One line in Termux (installs, updates, tests and sends the alive ones):

```sh
pkg update -y && pkg install -y python git curl -y && curl -fsSL https://raw.githubusercontent.com/Woodic-Way/woodicway-bot/main/install-termux.sh -o ~/install-woodic.sh && sh ~/install-woodic.sh
```

The first run asks for a GitHub token once and saves it privately; later
runs reuse it and say so (add `--ask-token` to enter a new one).
Re-run the same `sh ~/install-woodic.sh` any time to test and send again
(add `--dry-run` to test without sending).

To (re-)enter the token only — no test, no send:

```sh
sh ~/woodicway-bot/save-token.sh
```

### 2. Automatic proxy posts (manual)
`python bot.py` via `.github/workflows/autopost.yml` (workflow_dispatch,
`dry_run` defaults to `true`). Collects public configs, checks them locally
and from Iranian nodes, posts up to 10 per protocol.

### 3. Automatic news + SOCKS5 (GitHub Actions)
`python bot.py --news` via `.github/workflows/news-post.yml`, scheduled
five times a day (12:00, 16:00, 18:00, 20:00, 22:00 Tehran time).
Manual runs default to `dry_run=true`.

- One fresh Persian news item (title + short summary + source name and link
  only — no article text is copied) from Persian-language feeds:
  BBC فارسی, دویچه‌وله فارسی, یورونیوز فارسی.
- Categories rotate: ایران → ورزش ایران → جهان → تکنولوژی
  (force one with the `category` input; `NEWS_CATEGORY` env).
- Under it, exactly two SOCKS5 proxies that passed the local SOCKS5
  handshake and an Iran TCP check (same pipeline as flow 2).
- Nothing is posted when there is no fresh, unseen news item, or fewer
  than two healthy proxies.

### 4. Breaking news (GitHub Actions, no fixed slot)
`python bot.py --breaking` via `.github/workflows/breaking-news.yml`,
polling every 30 minutes, 07:00–23:00 Tehran time only (never at night).
A headline is posted only if it is very fresh (default: ≤60 minutes) and
scores as breaking — a strong word in the headline (زلزله، انفجار، حمله،
فوری، …), not a body-text match. Maximum 4 breaking posts per day.
This is a heuristic, so tune `NEWS_BREAKING_MAX_AGE_MINUTES` /
`NEWS_BREAKING_MIN_SCORE` (repository variables) and test with a manual
`dry_run` first.

State (posted proxies, posted news links, rotation counters) lives in
`state.json` and is committed by the workflows after a real post.

## Checks

```sh
python bot.py --self-test
```
