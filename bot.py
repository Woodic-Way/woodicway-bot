#!/usr/bin/env python3
"""WoodicWay: collect public subscriptions, check endpoints, publish to Telegram.
Python 3.12, standard library only. Run `python bot.py --self-test` offline.
"""
import base64
import hashlib
import html
import http.client
import ipaddress
import json
import os
import random
import re
import socket
import sys
import time
import urllib.error
import urllib.parse as url
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from pathlib import Path


def env(name, default=''):
    return os.getenv(name, '').strip() or default


BOT_TOKEN = env('BOT_TOKEN')
CHANNEL = env('CHANNEL_ID', '@woodicway')
TAG = env('CONFIG_TAG', '@woodicway')
POST_TYPE = env('POST_TYPE', 'rotate').lower()
SUBLINKS_URL = env('SUBLINKS_URL', 'https://raw.githubusercontent.com/Woodic-Way/WoodicWay/main/sublinks.txt')
IRAN_CHECK = env('IRAN_CHECK', 'on').lower()
DRY_RUN = env('DRY_RUN', 'false').lower() in ('1', 'true', 'yes', 'on')
PER_POST = 10
MIN_POST = int(env('MIN_POST', '10'))
STATE_FILE = Path('state.json')
MAX_HISTORY = 5000
MAX_TEST = 1500
LOCAL_POOL = 60
TIMEOUT = 5
CH = 'https://check-host.net'
IR_BATCH = 10
IR_WAIT = 8
TEHRAN = timezone(timedelta(hours=3, minutes=30))
ORDER = ('ss', 'http', 'socks5', 'vless', 'trojan', 'mtproto')
CONFIGS = ('ss', 'vless', 'trojan')
TITLES = {
    'ss': '🔐 Shadowsocks', 'http': '🌐 HTTP', 'socks5': '🧦 SOCKS5',
    'vless': '⚡️ VLESS', 'trojan': '🛡 Trojan', 'mtproto': '✈️ MTProto',
}
RAW = 'https://raw.githubusercontent.com/'
SOURCES = {
    kind: [RAW + repo + '/main/Splitted-By-Protocol/' + kind + '.txt'
           for repo in ('barry-far/V2ray-Config', 'Epodonios/v2ray-configs')]
    for kind in CONFIGS
}
for protocol in ('http', 'socks5'):
    SOURCES[protocol] = [RAW + 'monosans/proxy-list/main/proxies/' + protocol + '.txt',
                         RAW + 'TheSpeedX/PROXY-List/master/' + protocol + '.txt']
SOURCES['mtproto'] = [RAW + 'SoliSpirit/mtproto/master/all_proxies.txt',
                      RAW + 'ALIILAPRO/MTProtoProxy/main/mtproto.txt']


def log(*args):
    print(*args, flush=True)


def b64bytes(s):
    try:
        return base64.b64decode(s + '=' * (-len(s) % 4), altchars=b'-_', validate=True)
    except (ValueError, UnicodeError):
        return b''


def to_raw(link):
    return re.sub(r'^https?://github\.com/([^/]+)/([^/]+)/(?:blob|raw)/',
                  RAW + r'\1/\2/', link, flags=re.I)


def public_ip(addr):
    ip = ipaddress.ip_address(addr)
    return ip.is_global and not ip.is_multicast and not ip.is_reserved


def hostname(value):
    name = value.strip().removesuffix('.').lower()
    if name.startswith('[') and name.endswith(']'):
        name = name[1:-1]
    if not name or '%' in name or len(name) > 253:
        raise ValueError('bad host')
    try:
        ip = ipaddress.ip_address(name)
    except ValueError:
        name = name.encode('idna').decode('ascii')
        labels = name.split('.')
        if (len(labels) < 2 or labels[-1].isdigit() or labels[-1] in ('local', 'localhost', 'internal')
                or not all(re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', x) for x in labels)):
            raise ValueError('bad domain')
        return name
    if not public_ip(ip):
        raise ValueError('non-public address')
    return str(ip)


def connect_public(address, timeout=TIMEOUT, source_address=None):
    # Dial a checked numeric address; do not resolve the name a second time.
    host, port = address
    records = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    for family, mode, proto, _, dest in records[:4]:
        if not public_ip(dest[0]):
            continue
        sock = socket.socket(family, mode, proto)
        try:
            sock.settimeout(timeout)
            if source_address:
                sock.bind(source_address)
            sock.connect(dest)
            return sock
        except OSError:
            sock.close()
    raise OSError('no reachable public address')


def download(link):
    for _ in range(5):
        p = url.urlsplit(link)
        if p.scheme not in ('https', 'http') or p.username is not None:
            raise ValueError('unsupported source')
        cls = http.client.HTTPSConnection if p.scheme == 'https' else http.client.HTTPConnection
        conn = cls(hostname(p.hostname or ''), p.port, timeout=15)
        conn._create_connection = connect_public
        try:
            path = url.quote(p.path or '/', safe="/%:!$&'()*+,;=@-._~")
            if p.query:
                path += '?' + url.quote(p.query, safe="/%:!$&'()*+,;=@-._~?")
            conn.request('GET', path, headers={'User-Agent': 'Mozilla/5.0', 'Accept-Encoding': 'identity'})
            with conn.getresponse() as r:
                if r.status in (301, 302, 303, 307, 308) and r.getheader('Location'):
                    link = url.urljoin(link, r.getheader('Location'))
                    continue
                if r.status != 200:
                    raise OSError('source HTTP error')
                data = r.read(30_000_001)
                if len(data) > 30_000_000:
                    raise ValueError('source too large')
                return data.decode('utf-8-sig', 'ignore')
        finally:
            conn.close()
    raise ValueError('too many redirects')


def decode_subscription(text):
    if ':' not in text[:2000]:
        raw = b64bytes(''.join(text.split()))
        if b':' in raw:
            return raw.decode('utf-8-sig', 'ignore')
    return text


def fetch(link):
    try:
        return decode_subscription(download(to_raw(link)))
    except Exception as exc:
        # Subscription URLs may contain access tokens. Never log them.
        log('[!] source unavailable:', type(exc).__name__)
        return ''


# ------------------------- Parsing -------------------------
TG_LINK = re.compile(r'(?:(?:https?://)?(?:t\.me|telegram\.me)/|tg://)(proxy|socks)\?([^\s<>"\']+)', re.I)
BARE = re.compile(r'(?:(https?|socks5?h?|socks4a?)://)?(\d{1,3}(?:\.\d{1,3}){3}):(\d{1,5})/?', re.I)


def endpoint(host, port):
    return f'[{host}]:{port}' if ':' in host else f'{host}:{port}'


def make(host, port, key=None, value=None):
    host = hostname(host or '')
    if not re.fullmatch(r'[0-9]{1,5}', str(port)) or not 1 <= int(port) <= 65535:
        raise ValueError('bad port')
    addr = endpoint(host, int(port))
    return {'key': key or addr, 'host': host, 'port': int(port), 'value': value or addr}


def parse_config(line, kind):
    base = line.split('#', 1)[0].strip()
    if len(base) > 3400 or re.search(r'[\s\x00-\x1f<>]', base):
        return None
    if kind == 'ss':
        body = base[5:].split('?', 1)[0]
        if '@' not in body:
            body = b64bytes(url.unquote(body)).decode('utf-8')
        auth, sep, addr = body.rpartition('@')
        if not sep or not auth:
            return None
        p = url.urlsplit('//' + addr)
    else:
        p = url.urlsplit(base)
        if p.scheme != kind or not p.username or not p.netloc:
            return None
    # Keep transport, TLS/Reality settings, escaping and credentials byte-for-byte.
    return make(p.hostname, p.port, base, base + '#' + url.quote(TAG, safe=''))


def valid_secret(secret):
    if not 22 <= len(secret) <= 600 or not re.fullmatch(r'[A-Za-z0-9_+/-]+={0,2}', secret):
        return False
    if len(secret) >= 32 and len(secret) % 2 == 0 and re.fullmatch('[a-fA-F0-9]+', secret):
        raw = bytes.fromhex(secret)
    else:
        raw = b64bytes(secret)
    return (len(raw) == 16 or (len(raw) == 17 and raw[0] == 0xdd)
            or (len(raw) > 17 and raw[0] == 0xee))


def parse_tg(match, kind):
    path = 'proxy' if kind == 'mtproto' else 'socks'
    if match[1].lower() != path:
        return None
    query = html.unescape(match[2]).split('#', 1)[0].rstrip(')]},')
    q = url.parse_qs(query.replace('+', '%2B'), max_num_fields=24)
    if any(len(q.get(k, [])) != 1 for k in ('server', 'port')) or 'user' in q or 'pass' in q:
        return None
    it = make(q['server'][0], q['port'][0])
    fields = {'server': it['host'], 'port': it['port']}
    if kind == 'mtproto':
        if len(q.get('secret', [])) != 1 or not valid_secret(q['secret'][0]):
            return None
        fields['secret'] = q['secret'][0]
    it['link'] = 'https://t.me/' + path + '?' + url.urlencode(fields)
    if kind == 'mtproto':
        it['key'] = it['link']
    return it


def parse_line(line, kind, hint=''):
    try:
        line = line.strip()
        if not line or line.startswith('#') or len(line) > 8192:
            return None
        if kind in CONFIGS:
            if line[:len(kind)+3].lower() == kind + '://':
                return parse_config(line, kind)
            return None
        if kind in ('mtproto', 'socks5'):
            match = TG_LINK.search(line)
            if match:
                return parse_tg(match, kind)
        if kind == 'mtproto':
            return None
        match = BARE.fullmatch(line.split('#', 1)[0].strip())
        if not match:
            return None
        scheme = (match[1] or hint).lower()
        if scheme.startswith('socks4') or (scheme and scheme.startswith('http') != (kind == 'http')):
            return None
        return make(match[2], match[3])
    except (ValueError, TypeError, UnicodeError, OverflowError):
        return None


def source_hint(link):
    name = url.urlsplit(link).path.rsplit('/', 1)[-1].lower()
    return next((s for s in ('socks4', 'socks5', 'http') if s in name), '')


def collect(kind):
    # Direct Telegram links inside the index are data, not subscription URLs.
    index = fetch(SUBLINKS_URL)
    found = {}
    links = {}
    for line in index.splitlines():
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        it = parse_line(line, kind)
        if it:
            found[it['key']] = it
        if TG_LINK.search(line) or BARE.fullmatch(line) or line.lower().startswith(tuple(k + '://' for k in CONFIGS)):
            continue
        for link in re.findall(r'https?://[^\s<>"\']+', line, re.I):
            links[to_raw(link.rstrip('),]'))] = None
    log('[*] sublinks:', len(links), '| direct entries:', len(found))
    links.update(dict.fromkeys(SOURCES[kind]))
    urls = list(links)
    loaded = 0
    with ThreadPoolExecutor(max_workers=12) as pool:
        for start in range(0, len(urls), 12):
            jobs = {pool.submit(fetch, u): u for u in urls[start:start+12]}
            for job in as_completed(jobs):
                text = job.result()
                if not text:
                    continue
                loaded += 1
                hint = source_hint(jobs[job])
                for line in text.splitlines():
                    it = parse_line(line, kind, hint)
                    if it:
                        found.setdefault(it['key'], it)
    log(f'[*] sources read: {loaded}/{len(urls)} | unique {kind}: {len(found)}')
    return list(found.values())


# ------------------------- Connectivity -------------------------
def local_check(it, kind):
    try:
        with connect_public((it['host'], it['port'])) as sock:
            if kind == 'socks5':
                sock.sendall(b'\x05\x01\x00')
                return sock.recv(2, socket.MSG_WAITALL) == b'\x05\x00'
            if kind == 'http':
                sock.sendall(b'CONNECT www.google.com:443 HTTP/1.1\r\nHost: www.google.com:443\r\n\r\n')
                with sock.makefile('rb') as stream:
                    return bool(re.match(rb'HTTP/1\.[01] 200\b', stream.readline(256)))
            return True  # TCP only; no protocol authentication for configs or MTProto.
    except (OSError, ValueError):
        return False


def pick_alive(items, kind, need):
    alive = []
    # Check the same host/port just once per run, even for multiple config names.
    unique = {}
    for it in items:
        unique.setdefault((it['host'], it['port']), it)
    with ThreadPoolExecutor(max_workers=48) as pool:
        jobs = {pool.submit(local_check, it, kind): it for it in list(unique.values())[:MAX_TEST]}
        for job in as_completed(jobs):
            if job.result():
                alive.append(jobs[job])
                if len(alive) >= need:
                    break
        for job in jobs:
            job.cancel()
    return alive


def ch_get(path):
    req = urllib.request.Request(CH + path, headers={'Accept': 'application/json', 'User-Agent': 'Mozilla/5.0'})
    with urllib.request.urlopen(req, timeout=12) as r:
        return json.load(r)


def iran_nodes():
    data = ch_get('/nodes/hosts')
    return [n for n, info in data.get('nodes', {}).items()
            if (info.get('location') or [''])[0].lower() == 'ir']


def iran_submit(it, nodes):
    query = url.urlencode([('host', endpoint(it['host'], it['port']))] + [('node', n) for n in nodes])
    rid = ch_get('/check-tcp?' + query).get('request_id')
    return rid if isinstance(rid, str) and re.fullmatch(r'[\w-]+', rid) else None


def iran_result(data, nodes):
    pending = False
    for node in nodes:
        rows = data.get(node)
        if not rows:
            pending = True
            continue
        for row in rows:
            if (isinstance(row, dict) and not row.get('error')
                    and type(row.get('time')) in (float, int) and row['time'] >= 0):
                return True, False
    return False, pending


def iran_filter(items, need):
    nodes = iran_nodes()
    if not nodes:
        raise RuntimeError('no Iranian nodes available')
    log('[*] Iranian nodes:', len(nodes))
    passed = []
    for start in range(0, len(items), IR_BATCH):
        jobs = []
        for it in items[start:start+IR_BATCH]:
            try:
                rid = iran_submit(it, nodes)
                if rid:
                    jobs.append((it, rid))
            except urllib.error.HTTPError as exc:
                if exc.code in (403, 429):
                    log('[!] check-host unavailable or rate limited:', exc.code)
                    return passed[:need]
            except (OSError, ValueError):
                continue
            time.sleep(0.7)
        if not jobs:
            log('[!] no check-host requests accepted')
            break
        for attempt in range(3):
            time.sleep(IR_WAIT if attempt == 0 else 3)
            waiting = []
            for it, rid in jobs:
                try:
                    ok, pending = iran_result(ch_get('/check-result/' + rid), nodes)
                except (OSError, ValueError):
                    ok, pending = False, True
                if ok:
                    passed.append(it)
                    if len(passed) >= need:
                        return passed
                elif pending:
                    waiting.append((it, rid))
            jobs = waiting
            if not jobs:
                break
        log('[*] Iran TCP successes:', len(passed))
    return passed


# ------------------------- Telegram -------------------------
def build_message(kind, items, iran_ok, stamp, offset=0, part=''):
    unit = 'کانفیگ' if kind in CONFIGS else 'پروکسی'
    lines = [f'<b>{TITLES[kind]}</b>  •  {len(items)} {unit}{part}',
             f'🕒 {stamp} به وقت تهران', '']
    if kind in CONFIGS:
        lines.extend(['برای کپی، روی هر کانفیگ بزنید.', ''])
    for i, it in enumerate(items, offset + 1):
        value = html.escape(it['value'], quote=False)
        if kind in CONFIGS:
            lines.extend([f'<b>{i:02}</b>  ·  <code>{value}</code>', ''])
        elif kind in ('socks5', 'mtproto'):
            link = it.get('link') or 'https://t.me/socks?' + url.urlencode({'server': it['host'], 'port': it['port']})
            lines.append(f'{i:02}  ·  <code>{value}</code>  →  <a href="{html.escape(link)}">اتصال در تلگرام</a>')
        else:
            lines.append(f'{i:02}  ·  <code>{value}</code>')
    if lines[-1]:
        lines.append('')
    if iran_ok:
        lines.append('🇮🇷 اتصال TCP از حداقل یک نود ایران برقرار شد.')
    else:
        lines.append('🌐 بررسی از سرور گیت‌هاب؛ بدون تست از ایران.')
    if kind in CONFIGS or kind == 'mtproto':
        lines.append('فقط پورت بررسی شده؛ اتصال کامل تست نشده.')
    else:
        lines.append('تست روی گیت‌هاب: ' + ('SOCKS5 handshake' if kind == 'socks5' else 'HTTP CONNECT'))
    lines.append('📢 ' + html.escape(CHANNEL))
    return '\n'.join(lines)


def text_units(message):
    # Telegram limits the rendered text, not the length of href attributes.
    visible = html.unescape(re.sub(r'<[^>]+>', '', message))
    return len(visible.encode('utf-16-le')) // 2


def batches(kind, items, iran_ok):
    stamp = datetime.now(TEHRAN).strftime('%Y-%m-%d · %H:%M')
    parts, current = [], []
    for it in items:
        sample = build_message(kind, current + [it], iran_ok, stamp)
        if current and text_units(sample) > 4000:
            parts.append(current)
            current = []
        current.append(it)
    if current:
        parts.append(current)
    result = []
    offset = 0
    for i, group in enumerate(parts, 1):
        part = f'  |  بخش {i}/{len(parts)}' if len(parts) > 1 else ''
        message = build_message(kind, group, iran_ok, stamp, offset, part)
        if text_units(message) > 4096:
            raise ValueError('one config exceeds Telegram limits')
        result.append((group, message))
        offset += len(group)
    return result


def send_message(text):
    data = url.urlencode({'chat_id': CHANNEL, 'text': text, 'parse_mode': 'HTML',
                          'disable_web_page_preview': 'true'}).encode()
    api = f'https://api.telegram.org/bot{BOT_TOKEN}/sendMessage'
    try:
        with urllib.request.urlopen(api, data=data, timeout=30) as response:
            if not json.load(response).get('ok'):
                raise RuntimeError('Telegram rejected the post')
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f'Telegram HTTP {exc.code}') from None
    except OSError:
        raise RuntimeError('Telegram connection failed') from None


# ------------------------- State and entry point -------------------------
def fingerprint(key):
    return 'sha256:' + hashlib.sha256(key.encode()).hexdigest()


def load_state():
    if not STATE_FILE.exists():
        return {'next': 0, 'posted': []}
    state = json.loads(STATE_FILE.read_text(encoding='utf-8'))
    state['posted'] = [s if s.startswith('sha256:') else fingerprint(s) for s in state.get('posted', [])]
    return state


def save_state(state):
    if DRY_RUN:
        return
    state['posted'] = state['posted'][-MAX_HISTORY:]
    temp = STATE_FILE.with_suffix('.tmp')
    temp.write_text(json.dumps(state, indent=0) + '\n', encoding='utf-8')
    temp.replace(STATE_FILE)


def main():
    if not BOT_TOKEN and not DRY_RUN:
        sys.exit('BOT_TOKEN is not set')
    if POST_TYPE not in (*ORDER, 'rotate') or IRAN_CHECK not in ('on', 'off') or not 1 <= MIN_POST <= PER_POST:
        sys.exit('Invalid POST_TYPE, IRAN_CHECK or MIN_POST')
    state = load_state()
    index = state.get('next', 0) % len(ORDER)
    kind = ORDER[index] if POST_TYPE == 'rotate' else POST_TYPE
    if POST_TYPE == 'rotate':
        state['next'] = (index + 1) % len(ORDER)
    iran = IRAN_CHECK == 'on'
    log(f'[*] type: {kind} | Iran TCP: {iran} | dry run: {DRY_RUN}')
    items = collect(kind)
    posted = set(state['posted'])
    random.shuffle(items)
    items.sort(key=lambda it: fingerprint(it['key']) in posted)
    final = pick_alive(items, kind, LOCAL_POOL if iran else PER_POST)
    log('[*] passed local checks:', len(final))
    if iran and len(final) >= MIN_POST:
        try:
            final = iran_filter(final, PER_POST)
        except Exception as exc:
            log('[!] Iran check unavailable:', type(exc).__name__)
            final = []
    if len(final) < MIN_POST:
        log(f'[!] insufficient results ({len(final)}/{MIN_POST}); no post')
        save_state(state)
        return
    messages = batches(kind, final, iran)
    log(f'[*] selected: {len(final)} | Telegram messages: {len(messages)}')
    if DRY_RUN:
        log('[+] dry run: no Telegram messages sent; state untouched')
        return
    for i, (group, message) in enumerate(messages):
        if i:
            time.sleep(1.2)
        send_message(message)
        state['posted'].extend(fingerprint(it['key']) for it in group)
        save_state(state)
        log('[+] posted:', len(group))


def self_test():
    # Synthetic fixtures only. No HTTP, sockets, state updates or Telegram calls.
    host = 'node.example.org'
    secret = 'ab' * 16
    for kind in CONFIGS:
        user = 'YWVzLTI1Ni1nY206cGFzcw==' if kind == 'ss' else '12345678-1234-1234-1234-123456789012'
        base = f'{kind}://{user}@{host}:443?type=ws&path=%2Fa%3Fb%3D1'
        it = parse_line(base + '#old', kind)
        assert it and it['key'] == base and it['value'].split('#')[0] == base
        assert parse_line(base + '#new', kind)['key'] == it['key']
        assert decode_subscription(base64.b64encode(base.encode()).decode()) == base
        assert '&amp;path=' in build_message(kind, [it], True, '12:00')
    mt = parse_line(f'tg://proxy?server={host}&port=443&secret={secret}', 'mtproto')
    assert mt and parse_line(mt['link'], 'mtproto') == mt
    assert '&amp;secret=' in build_message('mtproto', [mt], True, '12:00')
    assert not parse_line(f'https://t.me/proxy?server={host}&port=443&secret=bad', 'mtproto')
    assert not parse_line('vless://id@127.0.0.1:443', 'vless')
    assert not parse_line('trojan://pw@node.example.org:70000', 'trojan')
    assert parse_line('http://1.1.1.1:8080', 'http')
    assert parse_line('tg://socks?server=node.example.org&port=1080', 'socks5')
    assert not parse_line('socks4://1.1.1.1:1080', 'socks5')
    assert iran_result({'other': [{'time': 0.1}], 'ir': None}, ['ir']) == (False, True)
    assert iran_result({'ir': [{'time': 0.2}]}, ['ir']) == (True, False)
    long_item = make(host, 443, value='trojan://pw@node.example.org:443?path=' + 'a' * 900)
    parts = batches('trojan', [long_item] * 10, False)
    assert len(parts) > 1 and sum(len(group) for group, _ in parts) == 10
    assert all(text_units(message) <= 4096 and '🇮🇷' not in message for _, message in parts)
    log('[+] offline self-test passed')


if __name__ == '__main__':
    if sys.argv[1:] == ['--self-test']:
        self_test()
    elif sys.argv[1:]:
        sys.exit('Usage: python bot.py [--self-test]')
    else:
        main()
