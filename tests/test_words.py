"""Every text on the screens must have a Hinglish and a Hindi version, and every
file a page asks for must exist."""
import glob
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAME = {'UPI', 'UPI ID', 'GST', 'GSTIN', 'GST %', 'OK', 'PDF', 'WhatsApp', 'OTP', 'Kirana Konnect', '- Kirana Konnect',
        'Hinglish', 'English', 'kg', 'DELETE',
        # answers only a wrong program can get, never the app itself
        'Request body is required', 'Unknown payment mode', 'Unknown export', 'Customer ID and amount are required',
        # parts of the WhatsApp messages, which are always Hinglish
        'Aaj ka udhar:', 'Aapse'}
CALLS = re.compile(r"\b(?:KK\.t|t|KK\.need|need|KK\.toast|toast|KK\.ask|ask|line|text|passwordBox|KK\.notFound|KKUdhar\.pick|pick)\(")


def _read(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


def _words():
    js = re.sub(r'^\s*//.*$', '', _read(os.path.join(ROOT, 'static/js/lang.js')), flags=re.M)
    out = {}
    for q1, q2, hinglish, hindi in re.findall(
            r"""(?:'((?:[^'\\]|\\.)*)'|"((?:[^"\\]|\\.)*)"): \[('(?:[^'\\]|\\.)*'), ('(?:[^'\\]|\\.)*')\]""", js):
        out[(q1 or q2).replace("\\'", "'").replace('\\"', '"')] = (hinglish[1:-1], hindi[1:-1])
    return out


def _call_text(js, start):
    """The source of the arguments of a call that begins at `start`."""
    depth, i, quote = 1, start, None
    while i < len(js) and depth:
        c = js[i]
        if quote:
            if c == '\\':
                i += 1
            elif c == quote:
                quote = None
        elif c in '\'"`':
            quote = c
        elif c == '(':
            depth += 1
        elif c == ')':
            depth -= 1
        i += 1
    return js[start:i - 1]


def _wanted():
    want = {}

    def add(text, where):
        text = re.sub(r'\s+', ' ', text).strip()
        if re.search(r'[A-Za-z]{2}', text):
            want.setdefault(text, where)

    pages = [p for p in glob.glob(ROOT + '/templates/*.html') if not p.endswith(('offline.html', 'public_page.html'))]
    for path in pages + glob.glob(ROOT + '/static/js/*.js'):
        name, src = os.path.basename(path), _read(path)
        if name in ('lang.js', 'sw.js'):
            continue
        js = src
        if path.endswith('.html'):
            js = '\n'.join(re.findall(r'<script>(.*?)</script>', src, flags=re.S))
            page = src[src.index('<body'):] if '<body' in src else src
            page = re.sub(r'<(script|style)\b.*?</\1>|<!--.*?-->|\{#.*?#\}', '', page, flags=re.S)
            page = re.sub(r'\{\{.*?\}\}|\{%.*?%\}', '\x00', page, flags=re.S)
            for x in re.findall(r'(?:placeholder|aria-label|title)="([^"\x00]+)"', page) + re.findall(r'>([^<>]+)<', page):
                for part in x.split('\x00'):
                    add(part, name)
        for call in CALLS.finditer(js):
            for lit in re.findall(r"'((?:[^'\\\n]|\\.)*)'", _call_text(js, call.end())):
                lit = lit.replace("\\'", "'")
                if re.search(r'[<>=/]', lit) or not re.search(r'[a-z]{2}', lit):
                    continue
                if re.match(r'[A-Z(]', lit) or (' ' in lit and re.match(r"[a-z{][A-Za-z .(){}?',:]+$", lit)):
                    add(lit, name)
    py = _read(ROOT + '/app.py')
    for x in re.findall(r"'error'\]? ?[:=] '((?:[^'\\]|\\.)*)'", py) + re.findall(r"BadInput\('([^']+)'\)", py):
        add(x.replace("\\'", "'"), 'app.py')
    for label in ('Buying price', 'Selling price', 'Low-stock number'):
        add(label + ' must be a number', 'app.py')
        add(label + ' is not valid', 'app.py')
    return want


def test_every_text_has_hinglish_and_hindi():
    words = _words()
    assert len(words) > 600
    missing = {k: v for k, v in _wanted().items() if k not in words and k not in SAME}
    assert not missing, missing


def test_translations_keep_the_blanks_to_fill():
    for english, both in _words().items():
        blanks = sorted(re.findall(r'\{\w+\}', english))
        for text in both:
            assert text.strip() and sorted(re.findall(r'\{\w+\}', text)) == blanks, (english, text)


def test_every_file_a_page_asks_for_exists():
    for path in glob.glob(ROOT + '/templates/*.html') + glob.glob(ROOT + '/static/js/*.js'):
        src = _read(path)
        used = re.findall(r"""asset\('([^']+)'\)""", src)
        used += [x.split('?')[0] for x in re.findall(r"""['"]/static/([^'"{}$ ]+\.\w+(?:\?[^'"]*)?)['"]""", src)]
        for f in used:
            assert os.path.exists(os.path.join(ROOT, 'static', f)), (os.path.basename(path), f)
        for f in re.findall(r"""\{% include '([^']+)'""", src):
            assert os.path.exists(os.path.join(ROOT, 'templates', f)), (os.path.basename(path), f)
    icons = set(re.findall(r'id="([\w-]+)"', _read(ROOT + '/static/img/icons.svg')))
    for path in glob.glob(ROOT + '/templates/*.html'):
        for name in re.findall(r"""icon\('([\w-]+)'\)""", _read(path)):
            assert name in icons or 'i-' + name in icons, (os.path.basename(path), name)


def test_policy_says_the_same_in_every_language(client):
    """Same cards, points and links; nothing left in the wrong script."""
    for page in ('privacy', 'terms'):
        html = client.get('/' + page).get_data(as_text=True)
        blocks = dict(re.findall(r'<div class="law" lang="([\w-]+)">(.*?)\n</div>', html, re.S))
        assert list(blocks) == ['en', 'hi-Latn', 'hi'], page
        shape = {k: re.findall(r'<(?:h2|li|p|a href="[^"]+")\b', v) for k, v in blocks.items()}
        assert shape['en'] == shape['hi-Latn'] == shape['hi'] and len(shape['en']) > 12, page
        text = {k: re.sub(r'<[^>]+>', ' ', v) for k, v in blocks.items()}
        assert not re.search('[\u0900-\u097f]', text['en'] + text['hi-Latn'])
        latin = set(re.findall(r'[A-Za-z]{2,}', text['hi']))
        assert latin <= {'UPI', 'ID', 'GSTIN', 'GST', 'PDF', 'SMS', 'HTTPS', 'Android', 'Kirana', 'Konnect', 'rarr'}, latin
