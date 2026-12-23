#!/usr/bin/env python3
"""LEGACY phone tester (pre-PR #11): kept only as a fallback / reference.

This is the original TCP-only checker: it proves a port answers from the
phone's IP, but does NOT verify that a config actually works (no HTTP
traffic through the proxy, no credentials check). Its "alive" verdicts
therefore over-count badly. The current tester is woodic_daily.py, which
tests SOCKS5 with curl socks5h:// and SS/VMess/VLESS through Xray-core.

Do not install this file with install-termux.sh; it is not used by default.

GitHub publishes results via .github/workflows/woodic-phone-publish.yml:
  ss / vmess / vless -> TXT files, socks5 -> clickable Telegram messages.

Usage (Termux):
    python3 legacy_phone_test.py --dry-run       # test only, send nothing
    GITHUB_TOKEN='...' python3 legacy_phone_test.py  # test + dispatch

Standard library only. Offline checks: python3 legacy_phone_test.py --self-test
"""
import argparse
import base64
import ipaddress
import json
import os
import random
import re
import socket
import sys
import urllib.error
import urllib.parse as url
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

REPO = os.getenv('WOODIC_REPO', 'Woodic-Way/woodicway-bot')
API = 'https://api.github.com/repos/' + REPO + '/dispatches'
TYPES = ('ss', 'vless', 'vmess', 'socks5')
# Original phone-tester tuning: 3s timeout, 20 parallel, 2000 SOCKS5 / 500 others.
TEST_LIMITS = {'socks5': 2000, 'ss': 500, 'vless': 500, 'vmess': 500}
RAW = 'https://raw.githubusercontent.com/'
SOURCES = {
    kind: [RAW + repo + '/main/Splitted-By-Protocol/' + kind + '.txt'
           for repo in ('barry-far/V2ray-Config', 'Epodonios/v2ray-configs')]
    for kind in ('ss', 'vless', 'vmess')
}
# SOCKS5 sources are kept separate: sublinks.txt holds v2ray bundles only.
# monosans is re-checked hourly; TheSpeedX/SOCKS-List is the current
# canonical home of that list (PROXY-List was its old name).
SOURCES['socks5'] = [
    RAW + 'monosans/proxy-list/main/proxies/socks5.txt',
    RAW + 'TheSpeedX/SOCKS-List/master/socks5.txt',
]
# Mixed-protocol subscription bundles, shared with bot.py.
SUBLINKS_URL = os.getenv('WOODIC_SUBLINKS_URL',
    'https://raw.githubusercontent.com/Woodic-Way/WoodicWay/main/sublinks.txt')
_SUBLINK_URLS = None
TG_SOCKS = re.compile(r'(?:https?://)?(?:t\.me|telegram\.me)/socks\?([^\s<>"\']+)', re.I)
BARE_IP = re.compile(r'(\d{1,3}(?:\.\d{1,3}){3}):(\d{1,5})')


def log(*args):
    print(*args, flush=True)


def b64decode_padded(value):
    try:
        return base64.b64decode(value + '=' * (-len(value) % 4), altchars=b'-_', validate=True)
    except (ValueError, UnicodeError):
        return b''


def valid_host(host, port):
    try:
        if not host or not (1 <= int(port) <= 65535):
            return False
        if ':' in host:  # IPv6 literal, keep it simple: accept only if parseable
            ipaddress.ip_address(host)
        else:
            try:
                ip = ipaddress.ip_address(host)
            except ValueError:
                return bool(re.fullmatch(r'[A-Za-z0-9.-]+', host)) and '.' in host
            return ip.is_global
        return True
    except (TypeError, ValueError):
        return False


def _port(parsed):
    """urlsplit().port raises ValueError on malformed ports like '8080l';
    treat any such line as invalid instead of crashing the whole run."""
    try:
        return parsed.port
    except ValueError:
        return None


def parse_config(line, kind):
    """Return {'type', 'link', 'host', 'port'} or None."""
    line = line.strip().split('#', 1)[0].strip() if kind != 'vmess' else line.strip()
    if not line:
        return None
    if kind in ('ss', 'vless'):
        if not line.lower().startswith(kind + '://'):
            return None
        if kind == 'ss':
            body = line[5:].split('?', 1)[0]
            if '@' not in body:
                try:
                    body = b64decode_padded(url.unquote(body)).decode()
                except UnicodeDecodeError:
                    return None
            _, _, addr = body.rpartition('@')
            try:
                parsed = url.urlsplit('//' + addr)
            except ValueError:
                return None
        else:
            try:
                parsed = url.urlsplit(line)
            except ValueError:
                return None
            if not parsed.username:
                return None
        port = _port(parsed)
        if not parsed.hostname or not port or not valid_host(parsed.hostname, port):
            return None
        return {'type': kind, 'link': line, 'host': parsed.hostname, 'port': port}
    if kind == 'vmess':
        if not line.lower().startswith('vmess://'):
            return None
        try:
            data = json.loads(b64decode_padded(line[8:].split('#', 1)[0]).decode())
            host, port = str(data['add']), int(data['port'])
        except (ValueError, KeyError, TypeError, UnicodeDecodeError):
            return None
        if not valid_host(host, port):
            return None
        return {'type': kind, 'link': line, 'host': host, 'port': port}
    # socks5: t.me/socks link, socks5://host:port, or bare host:port
    match = TG_SOCKS.search(line)
    if match:
        q = url.parse_qs(match[1])
        if len(q.get('server', [])) != 1 or len(q.get('port', [])) != 1:
            return None
        host, port = q['server'][0], q['port'][0]
    else:
        bare = BARE_IP.fullmatch(line)
        if bare:
            host, port = bare.groups()
        elif line.lower().startswith('socks5://'):
            try:
                parsed = url.urlsplit(line)
            except ValueError:
                return None
            port = _port(parsed)
            if not parsed.hostname or not port:
                return None
            host, port = parsed.hostname, port
        else:
            return None
    if not valid_host(host, port):
        return None
    link = 'https://t.me/socks?' + url.urlencode({'server': host, 'port': int(port)})
    return {'type': kind, 'link': link, 'host': host, 'port': int(port)}


def fetch_text(source):
    req = urllib.request.Request(source, headers={'User-Agent': 'Mozilla/5.0'})
    try:
        with urllib.request.urlopen(req, timeout=15) as response:
            return response.read(30_000_000).decode('utf-8-sig', 'ignore')
    except (urllib.error.URLError, OSError, ValueError) as exc:
        log('[!] source unavailable:', source, type(exc).__name__)
        return ''


def decode_subscription(text):
    if ':' not in text[:2000]:
        raw = b64decode_padded(''.join(text.split()))
        if b':' in raw:
            return raw.decode('utf-8-sig', 'ignore')
    return text


def sublink_urls_from_text(text):
    urls = []
    for line in text.splitlines():
        for url in re.findall(r'https?://[^\s<>"\']+', line, re.I):
            url = url.rstrip('),]')
            if url not in urls:
                urls.append(url)
    return urls


def sublink_urls():
    global _SUBLINK_URLS
    if _SUBLINK_URLS is None:
        _SUBLINK_URLS = sublink_urls_from_text(fetch_text(SUBLINKS_URL))
        log(f'[*] sublinks.txt: {len(_SUBLINK_URLS)} subscription sources')
    return _SUBLINK_URLS


def collect(kind):
    found = {}
    sources = list(SOURCES[kind])
    if kind != 'socks5':
        sources += sublink_urls()  # mixed bundles; parse_config filters by kind
    for source in sources:
        for line in decode_subscription(fetch_text(source)).splitlines():
            item = parse_config(line, kind)
            if item:
                # One entry per host:port per type; keep the first link seen.
                found.setdefault((item['host'], item['port']), item)
    log(f'[*] {kind}: {len(found)} unique candidates')
    return list(found.values())


def is_alive(item, timeout=3):
    """TCP connect for configs; real SOCKS5 handshake for socks5."""
    try:
        with socket.create_connection((item['host'], item['port']), timeout=timeout) as sock:
            if item['type'] == 'socks5':
                sock.settimeout(timeout)
                sock.sendall(b'\x05\x01\x00')
                return sock.recv(2, socket.MSG_WAITALL) == b'\x05\x00'
            return True
    except (OSError, ValueError):
        return False


def test_type(kind, limit, test_limit, timeout):
    candidates = collect(kind)
    random.shuffle(candidates)
    alive = []
    with ThreadPoolExecutor(max_workers=20) as pool:
        jobs = {pool.submit(is_alive, item, timeout): item
                for item in candidates[:test_limit]}
        for job in as_completed(jobs):
            if job.result():
                alive.append(jobs[job])
                if limit > 0 and len(alive) >= limit:
                    break
    log(f'[*] {kind}: {len(alive)} alive (tested up to {test_limit})')
    return alive


TOKEN_RE = re.compile(r'^(?:gh[pousr]_|github_pat_)[A-Za-z0-9_]+$')


def valid_token(token):
    return bool(TOKEN_RE.fullmatch((token or '').strip()))


def load_token():
    token = os.getenv('GITHUB_TOKEN', '').strip()
    if token:
        if valid_token(token):
            log('[*] GitHub token: from GITHUB_TOKEN environment')
            return token
        log('[!] GITHUB_TOKEN is set but is not a GitHub token format; ignoring it')
        return ''
    token_file = os.path.expanduser('~/.woodic_token')
    if os.path.exists(token_file):
        lines = open(token_file, encoding='utf-8', errors='ignore').read().splitlines()
        token = lines[0].strip() if lines else ''
        if valid_token(token):
            log('[*] GitHub token: using saved ~/.woodic_token')
            return token
        log('[!] saved ~/.woodic_token is not a valid GitHub token; '
            'delete it and re-run with --ask-token')
    return ''


def dispatch(configs, tested, token):
    if not valid_token(token):
        log('[!] invalid GitHub token; nothing sent')
        return False
    payload = json.dumps({
        'event_type': 'woodic_test_results',
        'client_payload': {'tested': tested, 'configs': configs},
    }).encode()
    req = urllib.request.Request(
        API, data=payload, method='POST',
        headers={'Authorization': 'Bearer ' + token,
                 'Accept': 'application/vnd.github+json',
                 'X-GitHub-Api-Version': '2022-11-28',
                 'Content-Type': 'application/json',
                 'User-Agent': 'woodic-phone-test'})
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            log(f'[+] GitHub dispatch accepted: HTTP {response.status}')
            return True
    except urllib.error.HTTPError as exc:
        log(f'[!] GitHub rejected dispatch: HTTP {exc.code} '
            f'({exc.read(500).decode("utf-8", "ignore")})')
        return False
    except (OSError, ValueError) as exc:
        # ValueError covers UnicodeEncodeError from bad header values.
        log('[!] GitHub connection failed:', type(exc).__name__)
        return False


MAX_PAYLOAD_CHARS = 60000  # GitHub caps client_payload at 65,535 chars


def _payload_text(batch, tested):
    return json.dumps({'event_type': 'woodic_test_results',
                       'client_payload': {'tested': tested, 'configs': batch}},
                      ensure_ascii=False)


def dispatch_all(configs, tested, token):
    """Send one type per dispatch, chunked so each payload fits GitHub's
    limit. The publish workflow posts one document/message per dispatch."""
    sent_batches = 0
    for kind in TYPES:
        batch = []
        for item in [c for c in configs if c['type'] == kind]:
            if batch and len(_payload_text(batch + [item], tested)) > MAX_PAYLOAD_CHARS:
                if not dispatch(batch, tested, token):
                    return False
                sent_batches += 1
                batch = []
            batch.append(item)
        if batch and not dispatch(batch, tested, token):
            return False
        if batch:
            sent_batches += 1
    log(f'[+] dispatch batches sent: {sent_batches}')
    return True


def main():
    parser = argparse.ArgumentParser(description='WoodicWay phone config tester')
    parser.add_argument('--dry-run', action='store_true',
                        help='test only; do not send anything to GitHub')
    parser.add_argument('--only', default='',
                        help='comma-separated types, e.g. ss,socks5 (default: all)')
    parser.add_argument('--max-per-type', type=int, default=0,
                        help='keep at most N alive per type (0 = all alive; default)')
    parser.add_argument('--test-per-type', type=int, default=None,
                        help='test at most N candidates per type (default: auto: '
                             '2000 for socks5, 500 for others)')
    parser.add_argument('--timeout', type=float, default=3.0)
    parser.add_argument('--tested', default='',
                        help='label sent with results (default: date + UTC time)')
    parser.add_argument('--payload-out', default='',
                        help='also write the JSON payload to this file')
    args = parser.parse_args()
    kinds = tuple(args.only.split(',')) if args.only else TYPES
    if any(k not in TYPES for k in kinds) or not 0 <= args.max_per_type <= 1000 \
            or (args.test_per_type is not None and not 1 <= args.test_per_type <= 10000) \
            or args.timeout <= 0:
        parser.error('invalid --only / --max-per-type / --test-per-type / --timeout')
    configs = []
    for kind in kinds:
        test_limit = args.test_per_type if args.test_per_type else TEST_LIMITS.get(kind, 500)
        configs.extend(test_type(kind, args.max_per_type, test_limit, args.timeout))
    if not configs:
        log('[!] no alive configs; nothing sent')
        return 1
    tested = args.tested or 'phone ' + datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')
    summary = {k: sum(1 for c in configs if c['type'] == k) for k in kinds}
    log('[*] alive summary:', summary, '| tested label:', tested)
    if args.payload_out:
        with open(args.payload_out, 'w', encoding='utf-8') as handle:
            json.dump({'event_type': 'woodic_test_results',
                       'client_payload': {'tested': tested, 'configs': configs}},
                      handle, ensure_ascii=False, indent=2)
    if args.dry_run:
        log('[+] dry run: payload NOT sent. Run without --dry-run to publish.')
        return 0
    token = load_token()
    if not token:
        log('[!] No valid GitHub token. Create a classic PAT (scope: repo), '
            'then run: sh ~/install-woodic.sh --ask-token')
        return 1
    return 0 if dispatch_all(configs, tested, token) else 1


def self_test():
    # Synthetic fixtures only; no network, no GitHub call.
    ss = 'ss://YWVzLTI1Ni1nY206cGFzcw==@example.org:8388#test'
    item = parse_config(ss, 'ss')
    assert item and item['host'] == 'example.org' and item['port'] == 8388
    assert parse_config('vless://id-1@example.org:443', 'vless') is not None
    assert parse_config('vless://example.org:443', 'vless') is None  # no user id
    assert parse_config('ss://x@127.0.0.1:8388', 'ss') is None  # private IP
    assert TEST_LIMITS == {'socks5': 2000, 'ss': 500, 'vless': 500, 'vmess': 500}
    assert valid_token('ghp_' + 'a' * 20) and valid_token('github_pat_' + 'a' * 20)
    assert not valid_token('') and not valid_token('توکن') and not valid_token('ghp_bad token')
    big = [{'type': 'ss', 'link': 'ss://x@example.org:8388', 'host': 'example.org', 'port': 8388}]
    assert len(_payload_text(big, 'test')) <= MAX_PAYLOAD_CHARS < 65535
    # sublinks.txt: base64 bundles decode, index URLs extract in order.
    bundle = base64.b64encode((ss + '\n').encode()).decode()
    assert parse_config(decode_subscription(bundle).splitlines()[0], 'ss') is not None
    index = 'Name | https://example.org/sub.txt\nhttps://example.org/other.txt'
    assert sublink_urls_from_text(index) == ['https://example.org/sub.txt',
                                            'https://example.org/other.txt']
    # Malformed ports must be skipped, never crash the run (regression).
    assert parse_config('ss://x@example.org:8080l', 'ss') is None
    assert parse_config('vless://id-1@example.org:443x', 'vless') is None
    assert parse_config('socks5://example.org:1080x', 'socks5') is None
    vmess_body = base64.urlsafe_b64encode(
        json.dumps({'add': 'example.org', 'port': 443}).encode()).decode()
    assert parse_config('vmess://' + vmess_body, 'vmess')['host'] == 'example.org'
    sock = parse_config('https://t.me/socks?server=example.org&port=1080', 'socks5')
    assert sock and sock['link'].startswith('https://t.me/socks?')
    assert parse_config('1.2.3.4:1080', 'socks5') is not None
    assert parse_config('1.2.3.4:99999', 'socks5') is None
    # Live check against a real local listener (no public-IP rule here).
    listener = socket.socket()
    listener.bind(('127.0.0.1', 0))
    listener.listen(1)
    port = listener.getsockname()[1]
    assert is_alive({'type': 'ss', 'host': '127.0.0.1', 'port': port}, timeout=2)
    listener.close()
    # fetch_text against a local HTTP server (guards the Request/urlopen call).
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from threading import Thread

    class _Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = (ss + '\n').encode()
            self.send_response(200)
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        def log_message(self, *args):
            pass

    server = HTTPServer(('127.0.0.1', 0), _Handler)
    Thread(target=server.serve_forever, daemon=True).start()
    try:
        assert parse_config(fetch_text(f'http://127.0.0.1:{server.server_address[1]}/').splitlines()[0], 'ss') is not None
    finally:
        server.shutdown()
    log('[+] phone_test self-test passed')


if __name__ == '__main__':
    if sys.argv[1:] == ['--self-test']:
        self_test()
    else:
        sys.exit(main())
