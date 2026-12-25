#!/usr/bin/env python3
"""WoodicWay: collect public subscriptions, check endpoints, publish to Telegram.
Python 3.12, standard library only. Run `python bot.py --self-test` offline.
News mode: `python bot.py --news` posts one fresh Persian news item plus two
Iran-checked SOCKS5 proxies. The phone-tested flow is unchanged.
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
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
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
NEWS_CATEGORY = env('NEWS_CATEGORY', 'rotate').lower()
NEWS_MAX_AGE_HOURS = int(env('NEWS_MAX_AGE_HOURS', '24'))
NEWS_BREAKING_MAX_AGE_MINUTES = int(env('NEWS_BREAKING_MAX_AGE_MINUTES', '60'))
NEWS_BREAKING_MIN_SCORE = int(env('NEWS_BREAKING_MIN_SCORE', '3'))
BREAKING_DAILY_LIMIT = 4
NEWS_NEED = 2
NEWS_ORDER = ('iran', 'sport', 'world', 'technology')
NEWS_LABELS = {'iran': 'سیاست ایران', 'sport': 'ورزش ایران',
               'world': 'جهان', 'technology': 'تکنولوژی'}
# Persian-language feeds only. A dead feed is skipped; the others still run.
NEWS_FEEDS = (
    ('BBC فارسی', 'https://feeds.bbci.co.uk/persian/rss.xml'),
    ('دویچه‌وله فارسی', 'https://rss.dw.com/rdf/rss-per-all'),
    ('یورونیوز فارسی', 'https://www.euronews.com/rss/persian.xml'),
)
SPORT_KEYWORDS = ('فوتبال', 'ورزش', 'ورزشی', 'تیم ملی', 'پرسپولیس', 'استقلال',
                  'سپاهان', 'تراکتور', 'لیگ برتر', 'جام جهانی', 'جام ملت',
                  'بسکتبال', 'والیبال', 'کشتی', 'بوکس', 'المپیک', 'جام حذفی',
                  'سرمربی', 'مهاجم', 'دروازه‌بان')
TECH_KEYWORDS = ('فناوری', 'هوش مصنوعی', 'اینترنت', 'تلگرام', 'گوگل', 'اپل',
                 'مایکروسافت', 'موبایل', 'تلفن همراه', 'نرم‌افزار', 'اپلیکیشن',
                 'فیلتر', 'قطع اینترنت', 'استارلینک', 'ماهواره', 'هک',
                 'امنیت سایبری', 'داده', 'رایانه', 'شبکه اجتماعی', 'فیسبوک',
                 'اینستاگرام', 'یوتیوب')
IRAN_KEYWORDS = ('ایران', 'ایرانی', 'تهران', 'خلیج فارس', 'خلیج‌فارس',
                 'اصفهان', 'مشهد', 'شیراز', 'تبریز')
WORLD_KEYWORDS = ('جهان', 'بین‌الملل', 'آمریکا', 'اروپا', 'روسیه', 'چین',
                  'اوکراین', 'غزه', 'فلسطین', 'اسرائیل', 'ترامپ', 'بریتانیا',
                  'فرانسه', 'آلمان', 'اتحادیه اروپا', 'سوریه', 'لبنان',
                  'عراق', 'یمن', 'ژاپن', 'کره جنوبی', 'اسپانیا', 'ایتالیا',
                  'کانادا', 'مذاکره', 'جنگ', 'قطب')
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


# ------------------------- Persian news -------------------------
def normalize_fa(text):
    # Fold Arabic ي/ك and ZWNJ so keywords match regardless of source style.
    return (text or '').replace('ي', 'ی').replace('ك', 'ک') \
        .replace('\u200c', '').replace('\u200b', '').lower()


def clean_text(value):
    return re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', value or ''))).strip()


def parse_feed_date(value):
    value = (value or '').strip()
    if not value:
        return None
    try:
        dt = parsedate_to_datetime(value)
    except (TypeError, ValueError, OverflowError):
        try:
            dt = datetime.fromisoformat(value.replace('Z', '+00:00'))
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _local(tag):
    return tag.rsplit('}', 1)[-1] if isinstance(tag, str) else ''


def _child_text(elem, names):
    for child in elem:
        if _local(child.tag) in names:
            if _local(child.tag) == 'link' and child.get('href'):
                return child.get('href')
            return ''.join(child.itertext())
    return ''


def parse_feed(xml_text, source):
    """Parse one RSS/Atom feed into dicts; only Persian-titled items with a
    public https/http link survive. Malformed feeds yield []."""
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []
    items, seen_links = [], set()
    for elem in root.iter():
        if _local(elem.tag) not in ('item', 'entry'):
            continue
        title = clean_text(_child_text(elem, ('title',)))
        link = _child_text(elem, ('link', 'guid')).strip()
        if not title or not link or link in seen_links:
            continue
        parts = url.urlsplit(link)
        if parts.scheme not in ('http', 'https') or not parts.hostname:
            continue
        try:
            hostname(parts.hostname)
        except ValueError:
            continue
        if sum(1 for ch in title if '\u0600' <= ch <= '\u06ff') < 3:
            continue
        summary = clean_text(_child_text(elem, ('description', 'summary', 'content', 'encoded')))
        if summary == title:
            summary = ''
        seen_links.add(link)
        items.append({'title': title, 'link': link, 'summary': summary,
                      'source': source,
                      'published': parse_feed_date(
                          _child_text(elem, ('pubDate', 'published', 'updated', 'date')))})
    return items


def fetch_news():
    items = []
    for source, feed_url in NEWS_FEEDS:
        text = fetch(feed_url)  # fetch() already swallows errors and logs them
        if text:
            found = parse_feed(text, source)
            log(f'[*] news feed {source}: {len(found)} Persian items')
            items.extend(found)
    return items


def _matches_any(haystack, keywords):
    return any(normalize_fa(keyword) in haystack for keyword in keywords)


def matches_category(item, category):
    haystack = normalize_fa(item['title'] + ' ' + item.get('summary', ''))
    if category == 'sport':
        return _matches_any(haystack, SPORT_KEYWORDS)
    if category == 'technology':
        return _matches_any(haystack, TECH_KEYWORDS)
    if category == 'iran':
        return _matches_any(haystack, IRAN_KEYWORDS)
    if category == 'world':
        return _matches_any(haystack, WORLD_KEYWORDS) and not _matches_any(haystack, SPORT_KEYWORDS)
    return False


BREAKING_STRONG_KEYWORDS = ('فوری', 'زلزله', 'انفجار', 'حمله', 'جنگ', 'کشته',
                            'مجروح', 'بازداشت', 'استعفا', 'انتصاب', 'آتش‌بس',
                            'آتش بس', 'آتش‌سوزی', 'سیل', 'طوفان', 'آماده‌باش',
                            'پهپادی', 'موشکی', 'قربانی', 'درگذشت')
BREAKING_MODERATE_KEYWORDS = ('اعلام', 'توافق', 'قرارداد', 'تحریم', 'انتخابات',
                              'هشدار', 'اخطار', 'قطع', 'لغو', 'آغاز', 'پایان',
                              'مهم', 'لحظه‌ای', 'لحظه ای', 'breaking', 'urgent')


def importance_score(item, now=None):
    """Heuristic only: a strong word in the headline is the main signal,
    freshness is a small bonus. It is not a guarantee of importance."""
    title = normalize_fa(item['title'])
    summary = normalize_fa(item.get('summary', ''))
    score = 0
    for keyword in BREAKING_STRONG_KEYWORDS:
        norm = normalize_fa(keyword)
        if norm in title:
            score += 3
        elif norm in summary:
            score += 1
    for keyword in BREAKING_MODERATE_KEYWORDS:
        if normalize_fa(keyword) in title:
            score += 1
    published = item.get('published')
    if published and now and 0 <= (now - published).total_seconds() <= 900:
        score += 1
    return score


def select_breaking(items, seen, max_age_minutes, min_score, now=None):
    """Newest very-fresh item whose headline scores as breaking. The caller
    polls this on a short interval, so the age window must stay small."""
    now = now or datetime.now(timezone.utc)
    candidates = []
    for item in items:
        published = item.get('published')
        if not published or fingerprint(item['link']) in seen:
            continue
        age_minutes = (now - published).total_seconds() / 60
        if age_minutes > max_age_minutes or age_minutes < -10:
            continue
        score = importance_score(item, now)
        if score >= min_score:
            candidates.append((score, published, item))
    if not candidates:
        return None
    candidates.sort(key=lambda entry: (entry[0], entry[1]), reverse=True)
    return candidates[0][2]


def select_news(items, category, seen, max_age_hours, now=None):
    """Newest fresh item of one category, skipping links already posted."""
    now = now or datetime.now(timezone.utc)
    pool = [it for it in items
            if fingerprint(it['link']) not in seen and matches_category(it, category)]
    pool.sort(key=lambda it: (it['published'] is not None, it['published'] or datetime.min.replace(tzinfo=timezone.utc)),
              reverse=True)
    for item in pool:
        published = item['published']
        if published is not None:
            age = (now - published).total_seconds()
            if age > max_age_hours * 3600 or age < -3600:
                continue
        return item
    return None


def shorten_text(text, limit=240):
    text = text or ''
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(' ', 1)[0].strip()
    return cut + '…' if cut else text[:limit].rstrip() + '…'


def build_news_message(item, socks_items, iran_ok, stamp, category):
    lines = [f'📰 <b>خبر روز | {NEWS_LABELS.get(category, category)}</b>', '',
             f'<b>{html.escape(item["title"])}</b>']
    if item.get('summary'):
        lines.append(html.escape(shorten_text(item['summary'], 240)))
    lines.extend(['', f'🗞️ منبع: {html.escape(item["source"])}',
                  f'🔗 <a href="{html.escape(item["link"], quote=True)}">لینک خبر</a>',
                  f'🕒 {stamp} به وقت تهران', '',
                  f'🧦 {len(socks_items)} پروکسی SOCKS5 سالم برای تلگرام'])
    for i, it in enumerate(socks_items, 1):
        link = 'https://t.me/socks?' + url.urlencode({'server': it['host'], 'port': it['port']})
        lines.append(f'{i:02}  ·  <code>{html.escape(it["value"], quote=False)}</code>'
                     f'  →  <a href="{html.escape(link)}">اتصال در تلگرام</a>')
    lines.append('')
    if iran_ok:
        lines.append('📱 این دو SOCKS5 در تست دستی روی اینترنت گوشی تأیید شده‌اند.')
    else:
        lines.append('⚠️ منبع تست دستی گوشی در دسترس نیست؛ انتشار خبر متوقف می‌شود.')
    lines.append('تست روی گیت‌هاب: SOCKS5 handshake')
    lines.append('📢 ' + html.escape(CHANNEL))
    return '\n'.join(lines)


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
        lines.append('📱 این دو SOCKS5 در تست دستی روی اینترنت گوشی تأیید شده‌اند.')
    else:
        lines.append('⚠️ منبع تست دستی گوشی در دسترس نیست؛ انتشار خبر متوقف می‌شود.')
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


def _load_news_state():
    state = load_state()
    state['news_posted'] = [s if s.startswith('sha256:') else fingerprint(s)
                            for s in state.get('news_posted', [])]
    try:
        state['news_next'] = int(state.get('news_next', 0) or 0) % len(NEWS_ORDER)
    except (TypeError, ValueError):
        state['news_next'] = 0
    return state



def load_phone_tested_socks():
    """Read SOCKS5 links saved by the manual phone tester; never collect or retest."""
    import json
    from datetime import datetime, timezone, timedelta
    from urllib.parse import urlparse, parse_qs
    raw_url = 'https://raw.githubusercontent.com/Woodic-Way/woodicway-bot/main/data/phone-tested-socks5.json'
    try:
        raw = download(raw_url)
        if isinstance(raw, bytes): raw = raw.decode('utf-8', 'replace')
        data = json.loads(raw)
        if data.get('source') != 'manual_phone_test':
            log('[!] SOCKS5 file is not from manual phone test')
            return []
        stamp = datetime.fromisoformat(str(data.get('updated_at','')).replace('Z','+00:00'))
        if stamp.tzinfo is None: stamp = stamp.replace(tzinfo=timezone.utc)
        age = datetime.now(timezone.utc) - stamp.astimezone(timezone.utc)
        if age > timedelta(hours=36) or age < timedelta(minutes=-5):
            log('[!] Phone-tested SOCKS5 data is stale or timestamp invalid')
            return []
        result, seen = [], set()
        for row in data.get('configs', []):
            if str(row.get('type','')).lower() != 'socks5': continue
            link = str(row.get('link',''))
            if not link.startswith('https://t.me/socks?'): continue
            q = parse_qs(urlparse(link).query)
            host = (q.get('server') or [''])[0].strip()
            port_s = (q.get('port') or [''])[0].strip()
            if not host or not port_s.isdigit(): continue
            port = int(port_s)
            if not 1 <= port <= 65535 or (host,port) in seen: continue
            seen.add((host,port))
            result.append(make(host,port))
            if len(result) >= NEWS_NEED: break
        log('[*] Loaded phone-tested SOCKS5:',len(result))
        return result
    except Exception as exc:
        log('[!] Cannot load phone-tested SOCKS5:',type(exc).__name__,str(exc)[:160])
        return []

def _send_news_post(state, chosen, category, final, iran, advance_rotation=True):
    """Send one news+SOCKS5 post and record state. Returns True only if sent."""
    stamp = datetime.now(TEHRAN).strftime('%Y-%m-%d · %H:%M')
    message = build_news_message(chosen, final[:NEWS_NEED], iran, stamp, category)
    while text_units(message) > 4096 and chosen.get('summary'):
        chosen = dict(chosen, summary=shorten_text(chosen['summary'], max(40, len(chosen['summary']) // 2)))
        message = build_news_message(chosen, final[:NEWS_NEED], iran, stamp, category)
    if text_units(message) > 4096:
        log('[!] news message exceeds Telegram limits; no post')
        return False
    if DRY_RUN:
        log('[+] dry run: no Telegram message sent; state untouched\n' + message)
        return False
    send_message(message)
    state['news_posted'].append(fingerprint(chosen['link']))
    state['news_posted'] = state['news_posted'][-MAX_HISTORY:]
    state['posted'].extend(fingerprint(it['key']) for it in final[:NEWS_NEED])
    if advance_rotation:
        state['news_next'] = (NEWS_ORDER.index(category) + 1) % len(NEWS_ORDER)
    save_state(state)
    log('[+] news posted:', category, '| socks5:', len(final[:NEWS_NEED]))
    return True


def run_news():
    if not BOT_TOKEN and not DRY_RUN:
        sys.exit('BOT_TOKEN is not set')
    if NEWS_CATEGORY not in (*NEWS_ORDER, 'rotate') or IRAN_CHECK not in ('on', 'off') \
            or not 1 <= NEWS_MAX_AGE_HOURS <= 72:
        sys.exit('Invalid NEWS_CATEGORY, IRAN_CHECK or NEWS_MAX_AGE_HOURS')
    state = _load_news_state()
    if NEWS_CATEGORY == 'rotate':
        categories = NEWS_ORDER[state['news_next']:] + NEWS_ORDER[:state['news_next']]
    else:
        categories = [NEWS_CATEGORY]
    iran = IRAN_CHECK == 'on'
    log(f'[*] news: {categories} | max age {NEWS_MAX_AGE_HOURS}h | Iran TCP: {iran} | dry run: {DRY_RUN}')
    pool = fetch_news()
    seen = set(state['news_posted'])
    chosen = chosen_category = None
    for category in categories:
        chosen = select_news(pool, category, seen, NEWS_MAX_AGE_HOURS)
        if chosen:
            chosen_category = category
            break
    if not chosen:
        log('[!] no fresh news for', categories, '; no post')
        save_state(state)
        return
    log('[*] news selected:', chosen_category, '|', chosen['source'], '|', chosen['link'])
    final = load_phone_tested_socks()
    iran_ok = bool(final)
    if len(final) < NEWS_NEED:
        log(f'[!] insufficient SOCKS5 ({len(final)}/{NEWS_NEED}); no post')
        save_state(state)
        return
    _send_news_post(state, chosen, chosen_category, final, iran_ok)


def run_breaking():
    """Poll for a very fresh, high-scoring headline. No fixed posting slot:
    the workflow checks every 30 minutes during waking hours only."""
    if not BOT_TOKEN and not DRY_RUN:
        sys.exit('BOT_TOKEN is not set')
    if IRAN_CHECK not in ('on', 'off') or not 10 <= NEWS_BREAKING_MAX_AGE_MINUTES <= 240 \
            or not 1 <= NEWS_BREAKING_MIN_SCORE <= 10:
        sys.exit('Invalid IRAN_CHECK, NEWS_BREAKING_MAX_AGE_MINUTES or NEWS_BREAKING_MIN_SCORE')
    state = _load_news_state()
    today = datetime.now(TEHRAN).date().isoformat()
    if state.get('breaking_date') != today:
        state['breaking_date'], state['breaking_count'] = today, 0
    try:
        breaking_count = int(state.get('breaking_count', 0) or 0)
    except (TypeError, ValueError):
        breaking_count = 0
    if breaking_count >= BREAKING_DAILY_LIMIT:
        log(f'[!] breaking daily limit reached ({breaking_count}/{BREAKING_DAILY_LIMIT}); no post')
        save_state(state)
        return
    iran = IRAN_CHECK == 'on'
    log(f'[*] breaking poll: max age {NEWS_BREAKING_MAX_AGE_MINUTES}min | '
        f'score >= {NEWS_BREAKING_MIN_SCORE} | Iran TCP: {iran} | dry run: {DRY_RUN}')
    chosen = select_breaking(fetch_news(), set(state['news_posted']),
                             NEWS_BREAKING_MAX_AGE_MINUTES, NEWS_BREAKING_MIN_SCORE)
    if not chosen:
        log('[!] no breaking news; no post')
        save_state(state)
        return
    category = next((c for c in ('iran', 'world', 'technology', 'sport')
                     if matches_category(chosen, c)), 'world')
    log('[*] breaking selected:', category, '| score:', importance_score(chosen),
        '|', chosen['source'], '|', chosen['link'])
    final = load_phone_tested_socks()
    iran = bool(final)
    if len(final) < NEWS_NEED:
        log(f'[!] insufficient SOCKS5 ({len(final)}/{NEWS_NEED}); no post')
        save_state(state)
        return
    if _send_news_post(state, chosen, category, final, iran, advance_rotation=False):
        state['breaking_date'], state['breaking_count'] = today, breaking_count + 1
        save_state(state)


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
    # Persian news: RSS + Atom parsing, category keywords, freshness, dedup.
    rss = ('<?xml version="1.0"?><rss version="2.0"><channel>'
           '<item><title>ایران و آمریکا مذاکره می‌کنند</title>'
           '<link>https://example.org/iran-news</link>'
           '<description><p>خلاصه <b>خبر</b> ایران</p></description>'
           '<pubDate>Mon, 23 Dec 2024 08:00:00 GMT</pubDate></item>'
           '<item><title>Football scores</title><link>https://example.org/en</link></item>'
           '<item><title>خبر قدیمی ایران</title><link>https://example.org/old</link>'
           '<pubDate>Mon, 23 Dec 2024 01:00:00 GMT</pubDate></item>'
           '</channel></rss>')
    parsed = parse_feed(rss, 'منبع تست')
    assert len(parsed) == 2 and parsed[0]['summary'] == 'خلاصه خبر ایران'
    assert parsed[0]['published'] == datetime(2024, 12, 23, 8, tzinfo=timezone.utc)
    now = datetime(2024, 12, 23, 10, tzinfo=timezone.utc)
    assert select_news(parsed, 'iran', set(), 4, now)['link'] == 'https://example.org/iran-news'
    assert select_news(parsed, 'iran', {fingerprint('https://example.org/iran-news')}, 4, now) is None
    assert select_news(parsed, 'iran', set(), 1, now) is None  # too old
    assert select_news(parsed, 'sport', set(), 4, now) is None
    atom = ('<feed xmlns="http://www.w3.org/2005/Atom">'
            '<entry><title>فوتبال ایران در لیگ برتر</title>'
            '<link href="https://example.org/sport" rel="alternate"/>'
            '<updated>2024-12-23T09:00:00Z</updated></entry></feed>')
    sport = parse_feed(atom, 'منبع تست')
    assert len(sport) == 1 and select_news(sport, 'sport', set(), 4, now) is not None
    assert not matches_category({'title': 'هوش مصنوعی گوگل', 'summary': ''}, 'sport')
    assert matches_category({'title': 'هوش مصنوعی گوگل', 'summary': ''}, 'technology')
    sock = make('8.8.8.8', 1080)
    news_msg = build_news_message(parsed[0], [sock, sock], True, '2024-12-23 · 10:00', 'iran')
    assert 'https://t.me/socks?server=8.8.8.8&amp;port=1080' in news_msg
    assert 'منبع: منبع تست' in news_msg and text_units(news_msg) <= 4096
    fallback_msg = build_news_message(parsed[0], [sock, sock], False, '2024-12-23 · 10:00', 'iran')
    assert 'منبع تست دستی گوشی در دسترس نیست' in fallback_msg and '🇮🇷' not in fallback_msg
    # Breaking news: only fresh, high-scoring headlines qualify.
    breaking = {'title': 'زلزله ۵ ریشتر در تهران', 'link': 'https://example.org/quake',
                'summary': '', 'source': 'منبع تست',
                'published': datetime(2024, 12, 23, 9, 45, tzinfo=timezone.utc)}
    assert importance_score(breaking, now) >= 3
    assert select_breaking([breaking], set(), 60, 3, now) is breaking
    assert select_breaking([breaking], {fingerprint(breaking['link'])}, 60, 3, now) is None
    old_breaking = dict(breaking, published=datetime(2024, 12, 23, 8, tzinfo=timezone.utc))
    assert select_breaking([old_breaking], set(), 60, 3, now) is None
    routine = {'title': 'ایران و آمریکا مذاکره می‌کنند', 'link': 'https://example.org/routine',
               'summary': '', 'source': 'منبع تست',
               'published': datetime(2024, 12, 23, 9, 50, tzinfo=timezone.utc)}
    assert select_breaking([routine], set(), 60, 3, now) is None
    log('[+] offline self-test passed')


if __name__ == '__main__':
    if sys.argv[1:] == ['--self-test']:
        self_test()
    elif sys.argv[1:] == ['--news']:
        run_news()
    elif sys.argv[1:] == ['--breaking']:
        run_breaking()
    elif sys.argv[1:]:
        sys.exit('Usage: python bot.py [--self-test | --news | --breaking]')
    else:
        main()
