#!/usr/bin/env python3
"""WoodicWay phone tester: run this on Termux (Iranian IP), test configs
for real, then send only the alive ones to GitHub.

Testing (the original method):
  SOCKS5        direct curl with socks5h:// (remote DNS), HTTPS check
  SS/VMess/VLESS Xray-core outbound -> local SOCKS -> curl HTTPS check
A config counts as alive only if a real HTTPS request through it
returns HTTP 200-299. Latency (ms) is recorded for every alive config.

GitHub then publishes them via .github/workflows/woodic-phone-publish.yml:
  ss / vmess / vless -> TXT files, socks5 -> clickable Telegram messages.


Usage (Termux, from any folder):
    python3 woodic_daily.py --dry-run          # test only, send nothing
    GITHUB_TOKEN='...' python3 woodic_daily.py  # test + dispatch to GitHub

Standalone single file: no other repo file is needed.
Standard library only. Offline checks: python3 woodic_daily.py --self-test
"""
import argparse
import base64
import hashlib
import io
import ipaddress
import json
import os
import random
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse as url
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

REPO = os.getenv('WOODIC_REPO', 'Woodic-Way/woodicway-bot')
API = 'https://api.github.com/repos/' + REPO + '/dispatches'
TYPES = ('ss', 'vless', 'vmess', 'socks5')
# Original phone-tester tuning: 3s timeout, 20 parallel, 2000 SOCKS5 / 500 others.
TEST_LIMITS = {'socks5': 2000, 'ss': 500, 'vless': 500, 'vmess': 500}
CONNECT_TIMEOUT = 3
MAX_TIMEOUT = 5
TEST_URL = 'https://www.cloudflare.com/cdn-cgi/trace'
LOCAL_SOCKS_BASE = 10808
XRAY_VERSION = '26.12.22'
XRAY_URL = ('https://github.com/XTLS/Xray-core/releases/download/v'
            + XRAY_VERSION + '/Xray-android-arm64-v8a.zip')
XRAY_SHA256 = 'ba5dd0993cb79f43f061cdc786d1b01bd7476782696d787b4e43388daf129373'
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
        query = {}
        detail = {}
        if kind == 'ss':
            body, _, qpart = line[5:].partition('?')
            if qpart:
                query = {k: v[0] for k, v in url.parse_qs(qpart).items()}
            if '@' not in body:
                try:
                    body = b64decode_padded(url.unquote(body)).decode()
                except UnicodeDecodeError:
                    return None
            auth, sep, addr = body.rpartition('@')
            if not sep or not auth:
                return None
            if ':' not in auth:
                # SIP002 form: userinfo is base64 of "method:password".
                try:
                    auth = b64decode_padded(auth).decode()
                except UnicodeDecodeError:
                    return None
            method, sep, password = auth.partition(':')
            if not sep or not method or not password:
                return None
            if method.lower() in ('none', 'plain'):
                return None  # Xray 26.7.11+ refuses to start on these ciphers
            detail = {'method': method, 'password': password, 'query': query}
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
            query = {k: v[0] for k, v in url.parse_qs(parsed.query).items()}
            detail = {'uuid': parsed.username, 'query': query}
        port = _port(parsed)
        if not parsed.hostname or not port or not valid_host(parsed.hostname, port):
            return None
        return {'type': kind, 'link': line, 'host': parsed.hostname, 'port': port,
                'detail': detail}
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
        detail = {'id': str(data.get('id', '')), 'aid': int(data.get('aid', 0) or 0),
                  'net': str(data.get('net', 'tcp') or 'tcp'),
                  'type': str(data.get('type', 'none') or 'none'),
                  'host': str(data.get('host', '') or ''),
                  'path': str(data.get('path', '') or ''),
                  'tls': str(data.get('tls', '') or ''),
                  'sni': str(data.get('sni', '') or data.get('serverName', '') or ''),
                  'fp': str(data.get('fp', '') or ''),
                  'alpn': str(data.get('alpn', '') or '')}
        return {'type': kind, 'link': line, 'host': host, 'port': port,
                'detail': detail}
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
    return {'type': kind, 'link': link, 'host': host, 'port': int(port), 'detail': {}}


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
                # Dedup by the full link, NOT host:port: the same server
                # appears with many different passwords/UUIDs and only one
                # credential is valid, so every distinct link must be tested.
                found.setdefault(item['link'], item)
    log(f'[*] {kind}: {len(found)} unique candidates')
    return list(found.values())


def _truthy(value):
    return str(value).strip().lower() in ('1', 'true', 'yes', 'on')


def _tls_settings(detail, query):
    settings = {'serverName': detail.get('sni') or query.get('sni') or detail.get('host') or ''}
    if detail.get('fp') or query.get('fp'):
        settings['fingerprint'] = detail.get('fp') or query.get('fp')
    if _truthy(query.get('allowInsecure', query.get('insecure', ''))):
        settings['allowInsecure'] = True
    alpn = detail.get('alpn') or query.get('alpn') or ''
    if alpn:
        settings['alpn'] = [part.strip() for part in alpn.split(',') if part.strip()]
    return settings


def _stream_settings(item):
    """Build Xray streamSettings from a parsed config's detail."""
    kind, detail = item['type'], item.get('detail', {})
    query = detail.get('query', {}) if kind != 'vmess' else {}
    network = detail.get('net', 'tcp') if kind == 'vmess' else query.get('type', 'tcp')
    security = detail.get('tls', '') if kind == 'vmess' else query.get('security', '')
    settings = {'network': network}
    if security == 'reality':
        reality = {'serverName': detail.get('sni') or query.get('sni') or '',
                   'publicKey': query.get('pbk', ''), 'shortId': query.get('sid', '')}
        if query.get('fp'):
            reality['fingerprint'] = query['fp']
        settings['security'] = 'reality'
        settings['realitySettings'] = reality
    elif security == 'tls':
        settings['security'] = 'tls'
        settings['tlsSettings'] = _tls_settings(detail, query)
    if network == 'ws':
        host = detail.get('host') or query.get('host') or ''
        settings['wsSettings'] = {'path': detail.get('path') or query.get('path') or '/',
                                  'headers': {'Host': host} if host else {}}
    elif network == 'grpc':
        settings['grpcSettings'] = {'serviceName': query.get('serviceName', '') or detail.get('path', ''),
                                    'authority': query.get('authority', ''),
                                    'multiMode': query.get('mode', '') == 'multi'}
    elif network == 'h2':
        settings['h2Settings'] = {'path': detail.get('path') or query.get('path') or '/',
                                  'headers': {'Host': detail.get('host') or query.get('host') or ''}}
    elif network == 'tcp':
        header = detail.get('type') if kind == 'vmess' else query.get('headerType', 'none')
        if header == 'http':
            host = detail.get('host') or query.get('host') or ''
            settings['tcpSettings'] = {'header': {'type': 'http', 'request': {
                'path': [detail.get('path') or query.get('path') or '/'],
                'headers': {'Host': [host]} if host else {}}}}
    elif network == 'xhttp':
        settings['xhttpSettings'] = {'path': detail.get('path') or query.get('path') or '/',
                                     'host': detail.get('host') or query.get('host') or ''}
    elif network == 'kcp':
        settings['kcpSettings'] = {'header': {'type': detail.get('type') if kind == 'vmess' else 'none'}}
    return settings


def build_xray_config(item, local_port):
    """One temporary Xray config: local SOCKS inbound -> single outbound."""
    kind, detail = item['type'], item.get('detail', {})
    query = detail.get('query', {}) if kind != 'vmess' else {}
    if kind == 'ss':
        outbound = {'tag': 'proxy', 'protocol': 'shadowsocks',
                    'settings': {'servers': [{'address': item['host'], 'port': item['port'],
                                               'method': detail.get('method', ''),
                                               'password': detail.get('password', '')}]}}
        if query.get('security') == 'tls':
            outbound['streamSettings'] = _stream_settings(item)
    elif kind == 'vmess':
        # Xray 26.x is AEAD-only: no alterId / encryption fields exist in the
        # config struct; 'security': 'auto' is the only valid cipher setting.
        outbound = {'tag': 'proxy', 'protocol': 'vmess',
                    'settings': {'vnext': [{'address': item['host'], 'port': item['port'],
                                            'users': [{'id': detail.get('id', ''),
                                                       'security': 'auto'}]}]},
                    'streamSettings': _stream_settings(item)}
    elif kind == 'vless':
        user = {'id': detail.get('uuid', ''),
                'encryption': query.get('encryption', 'none')}
        if query.get('flow'):
            user['flow'] = query['flow']
        outbound = {'tag': 'proxy', 'protocol': 'vless',
                    'settings': {'vnext': [{'address': item['host'], 'port': item['port'],
                                            'users': [user]}]},
                    'streamSettings': _stream_settings(item)}
    else:
        raise ValueError('no Xray outbound for ' + kind)
    return {'log': {'loglevel': 'error'},
            'inbounds': [{'tag': 'local', 'port': local_port, 'listen': '127.0.0.1',
                          'protocol': 'socks',
                          'settings': {'auth': 'noauth', 'udp': True}}],
            'outbounds': [outbound],
            'routing': {'domainStrategy': 'IPOnDemand',
                        'rules': [{'type': 'field', 'outboundTag': 'proxy',
                                   'network': 'tcp,udp'}]}}


def _proxy_url(host, port):
    return 'socks5h://[%s]:%d' % (host, port) if ':' in host else 'socks5h://%s:%d' % (host, port)


def parse_curl_output(text):
    """Parse curl -w '%{http_code} %{time_total}' output -> (code, latency_ms)."""
    parts = (text or '').strip().split()
    if len(parts) != 2:
        return None, None
    try:
        return int(parts[0]), round(float(parts[1]) * 1000)
    except ValueError:
        return None, None


def run_curl(proxy_url, connect_timeout=CONNECT_TIMEOUT, max_timeout=MAX_TIMEOUT):
    """Real HTTPS request through a SOCKS5 proxy (socks5h: remote DNS).
    Alive only on HTTP 200-299. Returns (alive, latency_ms)."""
    if not shutil.which('curl'):
        return False, None
    try:
        result = subprocess.run(
            ['curl', '-sS', '-o', '/dev/null', '-w', '%{http_code} %{time_total}',
             '--connect-timeout', str(connect_timeout), '--max-time', str(max_timeout),
             '--proxy', proxy_url, TEST_URL],
            capture_output=True, text=True, timeout=max_timeout + 2)
    except (OSError, subprocess.TimeoutExpired):
        return False, None
    code, latency = parse_curl_output(result.stdout)
    return bool(result.returncode == 0 and code is not None and 200 <= code <= 299), latency


def _xray_version_ok(binary):
    """True only if `binary version` reports the pinned XRAY_VERSION."""
    try:
        out = subprocess.run([binary, 'version'], capture_output=True,
                             text=True, timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired):
        return False
    return bool(out) and XRAY_VERSION in out.splitlines()[0]


def ensure_xray():
    """Return a usable Xray binary (pinned v26.12.22), downloading if needed.

    A found binary with the wrong version is not trusted: the zip is
    downloaded again and its sha256 verified. GitHub CDN connections from
    Iran are often reset mid-download, so the fetch is retried 3 times.
    """
    env_bin = os.getenv('XRAY_BIN', '').strip()
    if env_bin and os.access(env_bin, os.X_OK):
        return env_bin  # explicit override; trusted as-is
    for candidate in (os.path.expanduser('~/xray/xray'), shutil.which('xray')):
        if candidate and os.access(candidate, os.X_OK) and _xray_version_ok(candidate):
            log('[*] Xray:', XRAY_VERSION, candidate)
            return candidate
    dest_dir = os.path.expanduser('~/xray')
    dest = os.path.join(dest_dir, 'xray')
    last_exc = None
    for attempt in (1, 2, 3):
        try:
            os.makedirs(dest_dir, exist_ok=True)
            req = urllib.request.Request(XRAY_URL, headers={'User-Agent': 'Mozilla/5.0'})
            with urllib.request.urlopen(req, timeout=120) as response:
                data = response.read()
            got = hashlib.sha256(data).hexdigest()
            if got != XRAY_SHA256:
                raise ValueError(f'Xray zip sha256 mismatch: got {got}, expected {XRAY_SHA256}')
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                member = next(n for n in archive.namelist() if n.rsplit('/', 1)[-1] == 'xray')
                with open(dest, 'wb') as handle:
                    handle.write(archive.read(member))
            os.chmod(dest, 0o755)
            if not _xray_version_ok(dest):
                raise ValueError('extracted Xray is not version ' + XRAY_VERSION)
            log(f'[+] Xray {XRAY_VERSION} installed:', dest)
            return dest
        except (OSError, ValueError, KeyError, zipfile.BadZipFile, urllib.error.URLError) as exc:
            last_exc = exc
            log(f'[!] Xray download attempt {attempt}/3 failed:', type(exc).__name__, exc)
            if attempt < 3:
                time.sleep(2)
    log('[!] Xray download failed:', type(last_exc).__name__, last_exc)
    return None


class _LocalPorts:
    """Hand out unique local SOCKS ports starting at LOCAL_SOCKS_BASE."""

    def __init__(self):
        self._lock = threading.Lock()
        self._next = LOCAL_SOCKS_BASE
        self._used = set()

    def alloc(self):
        with self._lock:
            while True:
                port = self._next
                self._next += 1
                if port not in self._used:
                    self._used.add(port)
                    return port

    def release(self, port):
        with self._lock:
            self._used.discard(port)


def _wait_port(port, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with socket.create_connection(('127.0.0.1', port), timeout=0.2):
                return True
        except OSError:
            time.sleep(0.05)
    return False


def test_xray(item, xray_bin, ports, connect_timeout=CONNECT_TIMEOUT,
              max_timeout=MAX_TIMEOUT, debug=False):
    """Run Xray with this config, then curl HTTPS through its local SOCKS.
    Xray starting alone is not enough: the real request must succeed."""
    if not xray_bin:
        return False, None
    port = ports.alloc()
    config_file = None
    proc = None
    try:
        with tempfile.NamedTemporaryFile('w', suffix='.json', delete=False,
                                         encoding='utf-8') as handle:
            json.dump(build_xray_config(item, port), handle)
            config_file = handle.name
        proc = subprocess.Popen([xray_bin, 'run', '-c', config_file],
                                stdout=subprocess.DEVNULL,
                                stderr=subprocess.PIPE if debug else subprocess.DEVNULL)
        if not _wait_port(port) or proc.poll() is not None:
            if debug and proc is not None:
                try:
                    _, err = proc.communicate(timeout=2)
                    log('[debug] xray startup failed for', item.get('link', '')[:80],
                        ':', (err or b'').decode(errors='ignore').strip()[:300])
                except Exception:
                    pass
            return False, None
        return run_curl(_proxy_url('127.0.0.1', port), connect_timeout, max_timeout)
    except (OSError, ValueError):
        return False, None
    finally:
        if proc is not None:
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
        ports.release(port)
        if config_file:
            try:
                os.unlink(config_file)
            except OSError:
                pass


def test_one(item, xray_bin, ports, connect_timeout=CONNECT_TIMEOUT,
             max_timeout=MAX_TIMEOUT, debug=False):
    if item['type'] == 'socks5':
        return run_curl(_proxy_url(item['host'], item['port']), connect_timeout, max_timeout)
    return test_xray(item, xray_bin, ports, connect_timeout, max_timeout, debug=debug)


def test_type(kind, limit, test_limit, timeout, xray_bin=None, max_timeout=MAX_TIMEOUT,
              debug=False):
    candidates = collect(kind)
    random.shuffle(candidates)
    alive = []
    ports = _LocalPorts()
    with ThreadPoolExecutor(max_workers=20) as pool:
        jobs = {pool.submit(test_one, item, xray_bin, ports, timeout, max_timeout,
                            debug=debug): item
                for item in candidates[:test_limit]}
        for job in as_completed(jobs):
            ok, latency = job.result()
            if ok:
                item = jobs[job]
                item['latency_ms'] = latency
                alive.append(item)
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
    parser.add_argument('--timeout', type=float, default=3.0,
                        help='connect timeout in seconds (default: 3)')
    parser.add_argument('--max-timeout', type=float, default=5.0,
                        help='total curl timeout in seconds (default: 5)')
    parser.add_argument('--xray-bin', default='',
                        help='path to xray binary (default: ~/xray/xray or PATH)')
    parser.add_argument('--debug', action='store_true',
                        help='print Xray stderr when a config fails to start')
    parser.add_argument('--tested', default='',
                        help='label sent with results (default: date + UTC time)')
    parser.add_argument('--payload-out', default='',
                        help='also write the JSON payload to this file')
    args = parser.parse_args()
    kinds = tuple(args.only.split(',')) if args.only else TYPES
    if any(k not in TYPES for k in kinds) or not 0 <= args.max_per_type <= 1000 \
            or (args.test_per_type is not None and not 1 <= args.test_per_type <= 10000) \
            or args.timeout <= 0 or args.max_timeout <= 0:
        parser.error('invalid --only / --max-per-type / --test-per-type / --timeout')
    if not shutil.which('curl'):
        log('[!] curl not found; install it first (pkg install curl)')
        return 1
    xray_bin = None
    if any(kind in ('ss', 'vless', 'vmess') for kind in kinds):
        if args.xray_bin:
            xray_bin = args.xray_bin if os.access(args.xray_bin, os.X_OK) else None
            if not xray_bin:
                log('[!] --xray-bin not executable:', args.xray_bin)
        else:
            xray_bin = ensure_xray()
        if not xray_bin:
            log('[!] Xray unavailable; SS/VMess/VLESS will be skipped (SOCKS5 still tested)')
            kinds = tuple(k for k in kinds if k == 'socks5')
            if not kinds:
                log('[!] no testable kinds left')
                return 1
    configs = []
    for kind in kinds:
        test_limit = args.test_per_type if args.test_per_type else TEST_LIMITS.get(kind, 500)
        configs.extend(test_type(kind, args.max_per_type, test_limit, args.timeout,
                                  xray_bin=xray_bin, max_timeout=args.max_timeout,
                                  debug=args.debug))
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
    # SS detail: method/password survive parsing for the Xray outbound.
    assert item['detail']['method'] == 'aes-256-gcm' and item['detail']['password'] == 'pass'
    # Same host:port, different password => distinct links (collect dedups
    # by full link, so both credentials get tested, not just the first).
    other_ss = 'ss://' + base64.b64encode(b'aes-256-gcm:other').decode() + '@example.org:8388'
    assert parse_config(other_ss, 'ss')['detail']['password'] == 'other'
    assert parse_config(ss, 'ss')['link'] != parse_config(other_ss, 'ss')['link']
    # VMess detail carries UUID, network and TLS fields.
    vmess_item = parse_config('vmess://' + base64.urlsafe_b64encode(json.dumps(
        {'add': 'example.org', 'port': 443, 'id': 'uuid-1', 'aid': 0, 'net': 'ws',
         'host': 'cdn.example.org', 'path': '/ws', 'tls': 'tls',
         'sni': 'sni.example.org', 'fp': 'chrome'}).encode()).decode(), 'vmess')
    assert vmess_item['detail']['id'] == 'uuid-1' and vmess_item['detail']['net'] == 'ws'
    # VLESS Reality detail.
    vless_item = parse_config(
        'vless://uuid-2@example.org:443?type=ws&security=reality&pbk=PUBKEY&sid=abcd'
        '&flow=xtls-rprx-vision&sni=sni.example.org&path=/v&fp=chrome', 'vless')
    assert vless_item['detail']['query']['pbk'] == 'PUBKEY'
    # Xray configs: inbound SOCKS + correct outbound per protocol.
    ss_cfg = build_xray_config(item, 10808)
    assert ss_cfg['inbounds'][0]['protocol'] == 'socks' and ss_cfg['inbounds'][0]['port'] == 10808
    assert ss_cfg['outbounds'][0]['protocol'] == 'shadowsocks'
    assert ss_cfg['outbounds'][0]['settings']['servers'][0]['method'] == 'aes-256-gcm'
    vmess_cfg = build_xray_config(vmess_item, 10809)
    assert vmess_cfg['outbounds'][0]['protocol'] == 'vmess'
    # Xray 26.x vmess users carry only id + security (no alterId/encryption).
    assert vmess_cfg['outbounds'][0]['settings']['vnext'][0]['users'][0] == \
        {'id': 'uuid-1', 'security': 'auto'}
    assert vmess_cfg['outbounds'][0]['streamSettings']['security'] == 'tls'
    assert vmess_cfg['outbounds'][0]['streamSettings']['wsSettings']['path'] == '/ws'
    # SS ciphers Xray 26.7.11+ refuses to start on are skipped at parse time.
    assert parse_config('ss://bm9uZTpwYXNz@example.org:8388', 'ss') is None
    assert parse_config('ss://cGxhaW46cGFzcw==@example.org:8388', 'ss') is None
    vless_cfg = build_xray_config(vless_item, 10810)
    assert vless_cfg['outbounds'][0]['protocol'] == 'vless'
    assert vless_cfg['outbounds'][0]['streamSettings']['security'] == 'reality'
    assert vless_cfg['outbounds'][0]['streamSettings']['realitySettings']['publicKey'] == 'PUBKEY'
    # curl output parsing: only HTTP 200-299 counts, latency is recorded.
    assert parse_curl_output('200 0.123') == (200, 123)
    assert parse_curl_output('404 1.5') == (404, 1500)
    assert parse_curl_output('') == (None, None)
    assert _proxy_url('example.org', 1080) == 'socks5h://example.org:1080'
    assert _proxy_url('::1', 1080) == 'socks5h://[::1]:1080'
    # Xray version gate: only the pinned 26.12.22 counts as usable.
    fake_dir = tempfile.mkdtemp()
    good = os.path.join(fake_dir, 'xray-good')
    bad = os.path.join(fake_dir, 'xray-bad')
    for path, line in ((good, 'Xray 26.12.22 (Xray, Penetration Test Tools)'),
                       (bad, 'Xray 9.9.9 (Xray, Penetration Test Tools)')):
        with open(path, 'w', encoding='utf-8') as handle:
            handle.write('#!/bin/sh\necho "' + line + '"\n')
        os.chmod(path, 0o755)
    assert _xray_version_ok(good) and not _xray_version_ok(bad)
    assert not _xray_version_ok(os.path.join(fake_dir, 'missing'))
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
    log('[+] woodic_daily self-test passed')


if __name__ == '__main__':
    if sys.argv[1:] == ['--self-test']:
        self_test()
    else:
        sys.exit(main())
