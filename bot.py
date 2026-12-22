#!/usr/bin/env python3
"""
Auto-poster for Telegram channel.
Fetches Shadowsocks configs / HTTP proxies / SOCKS5 proxies from GitHub sources,
tests them, and posts 10 items per post. Types rotate on each run: ss -> http -> socks5.
No external dependencies (standard library only).
"""
import base64
import html
import json
import os
import random
import re
import socket
import sys
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

# ------------------------- Settings -------------------------
BOT_TOKEN = os.environ.get("BOT_TOKEN", "").strip()
CHANNEL = os.environ.get("CHANNEL_ID", "").strip() or "@woodicway"
TAG = os.environ.get("CONFIG_TAG", "").strip() or "@woodicway"   # name shown in v2ray client
POST_TYPE = os.environ.get("POST_TYPE", "").strip().lower()      # ss / http / socks5 / empty = rotate
PER_POST = 10
STATE_FILE = "state.json"
MAX_HISTORY = 5000          # how many posted items are remembered (to avoid repeats)
MAX_TEST = 400              # max candidates tested per run
TIMEOUT = 5                 # seconds per test

ORDER = ["ss", "http", "socks5"]

SOURCES = {
    "ss": [
        "https://raw.githubusercontent.com/barry-far/V2ray-Config/main/Splitted-By-Protocol/ss.txt",
        "https://raw.githubusercontent.com/Epodonios/v2ray-configs/main/Splitted-By-Protocol/ss.txt",
    ],
    "http": [
        "https://raw.githubusercontent.com/monosans/proxy-list/main/proxies/http.txt",
        "https://raw.githubusercontent.com/TheSpeedX/PROXY-List/master/http.txt",
    ],
    "socks5": [
        "https://raw.githubusercontent.com/monosans/proxy-list/main/proxies/socks5.txt",
        "https://raw.githubusercontent.com/TheSpeedX/PROXY-List/master/socks5.txt",
    ],
}

TITLES = {
    "ss": "🔐 <b>کانفیگ Shadowsocks</b>",
    "http": "🌐 <b>پروکسی HTTP</b>",
    "socks5": "🧦 <b>پروکسی SOCKS5</b>",
}


# ------------------------- Helpers -------------------------
def log(*a):
    print(*a, flush=True)


def b64d(s: str) -> str:
    s = s.strip()
    s += "=" * (-len(s) % 4)
    for fn in (base64.urlsafe_b64decode, base64.b64decode):
        try:
            return fn(s).decode("utf-8", "ignore")
        except Exception:
            pass
    return ""


def fetch(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            text = r.read().decode("utf-8", "ignore")
    except Exception as e:
        log(f"[!] fetch failed {url}: {e}")
        return ""
    # some subscriptions are fully base64 encoded
    if "://" not in text and ":" not in text[:200]:
        dec = b64d(text.replace("\n", ""))
        if "://" in dec:
            text = dec
    return text


def split_hostport(hp: str):
    hp = hp.strip().rstrip("/")
    try:
        if hp.startswith("["):
            host, port = hp[1:].split("]:", 1)
        else:
            host, port = hp.rsplit(":", 1)
        port = int(re.match(r"\d+", port).group())
        if host and 0 < port < 65536:
            return host, port
    except Exception:
        pass
    return None


# ------------------------- Parsers -------------------------
def parse_ss(text: str):
    """returns list of dict(key, host, port, value)"""
    out = []
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("ss://"):
            continue
        base = line.split("#", 1)[0]
        body = base[5:].split("?", 1)[0].split("/?", 1)[0]
        if "@" not in body:                     # ss://BASE64(method:pass@host:port)
            body = b64d(body)
            if "@" not in body:
                continue
        hp = split_hostport(body.rsplit("@", 1)[1])
        if not hp:
            continue
        value = base + "#" + urllib.parse.quote(TAG)
        out.append({"key": base, "host": hp[0], "port": hp[1], "value": value})
    return out


PROXY_RE = re.compile(r"^(?:[a-z0-9]+://)?(\d{1,3}(?:\.\d{1,3}){3}):(\d{2,5})$", re.I)


def parse_proxy(text: str):
    out = []
    for line in text.splitlines():
        m = PROXY_RE.match(line.strip())
        if not m:
            continue
        host, port = m.group(1), int(m.group(2))
        out.append({"key": f"{host}:{port}", "host": host, "port": port, "value": f"{host}:{port}"})
    return out


# ------------------------- Testers -------------------------
def test_tcp(item):
    with socket.create_connection((item["host"], item["port"]), timeout=TIMEOUT):
        return True


def test_socks5(item):
    with socket.create_connection((item["host"], item["port"]), timeout=TIMEOUT) as s:
        s.settimeout(TIMEOUT)
        s.sendall(b"\x05\x01\x00")              # SOCKS5, 1 method, no-auth
        return s.recv(2) == b"\x05\x00"


def test_http(item):
    with socket.create_connection((item["host"], item["port"]), timeout=TIMEOUT) as s:
        s.settimeout(TIMEOUT)
        s.sendall(b"CONNECT www.google.com:443 HTTP/1.1\r\nHost: www.google.com:443\r\n\r\n")
        resp = s.recv(64)
        return resp.startswith(b"HTTP/1.") and b" 200" in resp[:16]


TESTERS = {"ss": test_tcp, "http": test_http, "socks5": test_socks5}


def safe_test(fn, item):
    try:
        return bool(fn(item))
    except Exception:
        return False


def pick_alive(items, kind, need):
    fn = TESTERS[kind]
    alive = []
    with ThreadPoolExecutor(max_workers=64) as ex:
        futures = {ex.submit(safe_test, fn, it): it for it in items[:MAX_TEST]}
        for f in as_completed(futures):
            if f.result():
                alive.append(futures[f])
                if len(alive) >= need:
                    break
        for f in futures:
            f.cancel()
    return alive[:need]


# ------------------------- Telegram -------------------------
def build_message(kind, items):
    lines = [TITLES[kind], ""]
    for i, it in enumerate(items, 1):
        val = html.escape(it["value"])
        if kind == "socks5":
            link = "https://t.me/socks?" + urllib.parse.urlencode(
                {"server": it["host"], "port": it["port"]})
            lines.append(f"{i}. <code>{val}</code>  |  <a href=\"{link}\">اتصال در تلگرام</a>")
        elif kind == "ss":
            lines.append(f"<code>{val}</code>\n")
        else:
            lines.append(f"{i}. <code>{val}</code>")
    lines += ["", f"📢 {html.escape(CHANNEL)}"]
    return "\n".join(lines)


def send_message(text):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    data = urllib.parse.urlencode({
        "chat_id": CHANNEL,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": "true",
    }).encode()
    with urllib.request.urlopen(urllib.request.Request(url, data=data), timeout=30) as r:
        res = json.loads(r.read().decode())
    if not res.get("ok"):
        raise RuntimeError(res)


# ------------------------- State -------------------------
def load_state():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"next": 0, "posted": []}


def save_state(state):
    state["posted"] = state["posted"][-MAX_HISTORY:]
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=0)


# ------------------------- Main -------------------------
def main():
    if not BOT_TOKEN:
        sys.exit("BOT_TOKEN is not set")

    state = load_state()
    kind = POST_TYPE if POST_TYPE in ORDER else ORDER[state.get("next", 0) % len(ORDER)]
    log(f"[*] type: {kind}")

    parser = parse_ss if kind == "ss" else parse_proxy
    items, seen = [], set()
    for url in SOURCES[kind]:
        for it in parser(fetch(url)):
            if it["key"] not in seen:
                seen.add(it["key"])
                items.append(it)
    log(f"[*] collected {len(items)} unique items")

    posted = set(state.get("posted", []))
    fresh = [it for it in items if it["key"] not in posted]
    old = [it for it in items if it["key"] in posted]
    random.shuffle(fresh)
    random.shuffle(old)
    candidates = fresh + old            # prefer never-posted items

    alive = pick_alive(candidates, kind, PER_POST)
    log(f"[*] alive: {len(alive)}")
    if len(alive) < PER_POST:
        log("[!] not enough working items, skipping post")
        state["next"] = (state.get("next", 0) + 1) % len(ORDER)
        save_state(state)
        return

    text = build_message(kind, alive)
    while len(text) > 4000 and len(alive) > 1:   # Telegram limit 4096
        alive.pop()
        text = build_message(kind, alive)

    send_message(text)
    log("[+] posted")

    state["posted"] = state.get("posted", []) + [it["key"] for it in alive]
    if not POST_TYPE:
        state["next"] = (state.get("next", 0) + 1) % len(ORDER)
    save_state(state)


if __name__ == "__main__":
    main()
