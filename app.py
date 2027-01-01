import os
import logging
from dotenv import load_dotenv
from flask import Flask, render_template, request, jsonify, send_file, redirect, url_for
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, UserMixin, login_user, logout_user, current_user
from werkzeug.security import generate_password_hash, check_password_hash
from sqlalchemy.orm import DeclarativeBase, selectinload

# Load environment variables from a local .env file (e.g. DATABASE_URL)
load_dotenv()
from datetime import datetime, timedelta
from reportlab.lib.pagesizes import A4
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
from reportlab.lib.units import inch
from io import BytesIO

# --- India time helpers -------------------------------------------------------
# The database stores naive UTC timestamps (datetime.utcnow). Shop owners live
# in IST (UTC+5:30), so "today", report ranges and printed dates must be
# computed in IST - otherwise sales between 12:00 AM and 5:30 AM IST land on
# the previous day.
IST_OFFSET = timedelta(hours=5, minutes=30)

def ist_now():
    """Current India time as a naive datetime."""
    return datetime.utcnow() + IST_OFFSET

def ist_today():
    return ist_now().date()

def to_ist(dt_utc):
    return dt_utc + IST_OFFSET if dt_utc else None

def ist_day_start_utc(day):
    """Naive-UTC instant at which the given IST calendar day begins."""
    return datetime(day.year, day.month, day.day) - IST_OFFSET

def utc_iso(dt_utc):
    """ISO string marked as UTC so browsers convert it to local (IST) time."""
    return dt_utc.isoformat() + 'Z' if dt_utc else None

def ist_str(dt_utc, fmt='%d/%m/%Y %I:%M %p'):
    return to_ist(dt_utc).strftime(fmt) if dt_utc else ''

def inr(amount, decimals=2):
    """Format rupees with Indian digit grouping: 125000 -> '₹1,25,000.00'."""
    amount = float(amount or 0)
    sign = '-' if amount < 0 else ''
    whole, _, frac = f"{abs(amount):.{decimals}f}".partition('.')
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ','.join(groups + [tail])
    return f"{sign}₹{whole}" + (f".{frac}" if decimals else '')

import re as _re
_DEVANAGARI = _re.compile('[\u0900-\u097F\uA8E0-\uA8FF]')

def pdf_text(value, bold=False):
    """Escape user text for ReportLab markup and put Hindi words in the bundled
    Noto Sans Devanagari font (DejaVu has no Hindi letters, so names like
    'अरहर दाल' printed as empty boxes).

    ReportLab joins the letters of one word with one font. A word of two fonts,
    like 'दाल(1kg)', came out with boxes in place of '(1kg)'. So figures and
    signs use the font of the letters before them, and a small gap goes
    between Hindi and Latin letters: 'दाल(1 kg)'."""
    from xml.sax.saxutils import escape
    text = str(value or '')
    if not _PDF_FONTS.get('deva') or not _DEVANAGARI.search(text):
        return escape(text)
    out = []
    for word in text.split():
        if _DEVANAGARI.search(word):
            kinds = [True if _DEVANAGARI.match(ch) else None if ord(ch) in _PDF_FONTS['deva'] else False for ch in word]
            parts, now = [], next(k for k in kinds if k is not None)
            for ch, kind in zip(word, kinds):
                if not parts or kind not in (None, now):
                    now = now if kind is None else kind
                    parts.append([now, ''])
                parts[-1][1] += ch
            word = ' '.join(f'<font name="NotoDeva{"-Bold" if bold else ""}">{escape(p)}</font>' if hindi else escape(p) for hindi, p in parts)
        else:
            word = escape(word)
        out.append(word)
    return ' '.join(out)

_PDF_FONTS = {}

def register_pdf_fonts():
    """Register DejaVu (has the ₹ glyph; Helvetica prints ₹ as a black box)
    and Noto Sans Devanagari for Hindi. If the 'uharfbuzz' package is
    installed, text is shaped so Hindi conjuncts (क्ष, श्री) join correctly."""
    if _PDF_FONTS.get('done'):
        return
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfbase.pdfmetrics import registerFontFamily
    from reportlab.lib.styles import ParagraphStyle
    try:
        import uharfbuzz  # noqa: F401
        shaping = True
    except ImportError:
        shaping = False
    kw = {'shapable': True} if shaping else {}
    if shaping:
        try:  # older ReportLab without shaping support
            TTFont('DejaVuProbe', os.path.join(app.root_path, 'static', 'vendor', 'fonts', 'DejaVuSans.ttf'), shapable=True)
        except TypeError:
            shaping, kw = False, {}
    font_dir = os.path.join(app.root_path, 'static', 'vendor', 'fonts')
    pdfmetrics.registerFont(TTFont('DejaVu', os.path.join(font_dir, 'DejaVuSans.ttf'), **kw))
    pdfmetrics.registerFont(TTFont('DejaVu-Bold', os.path.join(font_dir, 'DejaVuSans-Bold.ttf'), **kw))
    registerFontFamily('DejaVu', normal='DejaVu', bold='DejaVu-Bold',
                       italic='DejaVu', boldItalic='DejaVu-Bold')
    try:
        pdfmetrics.registerFont(TTFont('NotoDeva', os.path.join(font_dir, 'NotoSansDevanagari-Regular.ttf'), **kw))
        pdfmetrics.registerFont(TTFont('NotoDeva-Bold', os.path.join(font_dir, 'NotoSansDevanagari-Bold.ttf'), **kw))
        registerFontFamily('NotoDeva', normal='NotoDeva', bold='NotoDeva-Bold',
                           italic='NotoDeva', boldItalic='NotoDeva-Bold')
        _PDF_FONTS['deva'] = frozenset(pdfmetrics.getFont('NotoDeva').face.charToGlyph)
    except Exception as font_error:
        app.logger.warning(f"Devanagari PDF font unavailable: {font_error}")
    if shaping:
        ParagraphStyle.defaults['shaping'] = 1
        try:  # English stays letter by letter: joined "st" and "ff" look wrong and cannot be searched
            from reportlab.pdfbase.ttfonts import shapeFragWord
            shapeFragWord.__defaults__[0].update(liga=False, dlig=False)
        except (AttributeError, IndexError, TypeError):
            pass
    _PDF_FONTS['done'] = True

def sold_quantity(item):
    """Quantity in stock units (kg for weight items, pieces otherwise)."""
    return item.weight if item.weight else item.quantity

# INFO in production; set LOG_LEVEL=DEBUG locally when needed. DEBUG logs can
# leak customer names, phone numbers and amounts into the host's log store.
logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO").upper())

class Base(DeclarativeBase):
    pass

# Create the Flask app
app = Flask(__name__)
def sign_in_key(env):
    """The secret that signs the login cookie, and where it comes from.

    Every worker must have the same one. With a random key each, the worker that
    checked the password was the only one that knew the shop: sign-in went
    straight back to the sign-in page, without a word. So without SESSION_SECRET
    the key is made from the database address, which holds a password and is the
    same for all workers and after every restart. (Never a well-known fallback:
    with that anyone could make a signed-in cookie.)"""
    if (env.get('SESSION_SECRET') or '').strip():
        return env['SESSION_SECRET'].strip(), 'set'
    address = env.get('DATABASE_URL') or ''
    if _re.match(r'postgres[\w+]*://[^:/@]+:[^@]+@', address):
        import hmac
        return hmac.new(address.encode(), b'kirana-konnect sign-in', 'sha256').hexdigest(), 'from database address'
    import secrets
    logging.warning("SESSION_SECRET is not set - using a random key: run one worker only; "
                    "everyone will be signed out on every restart.")
    return secrets.token_hex(32), 'random'

app.secret_key, SIGN_IN_KEY = sign_in_key(os.environ)
# Cookie hardening: not readable by JS, not sent on cross-site POSTs, and
# HTTPS-only when the app is served over HTTPS (Render). Locally over plain
# HTTP set COOKIE_SECURE=0.
_cookie_secure = os.environ.get("COOKIE_SECURE", "1" if os.environ.get("RENDER") else "0") == "1"
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=_cookie_secure,
    REMEMBER_COOKIE_HTTPONLY=True,
    REMEMBER_COOKIE_SAMESITE="Lax",
    REMEMBER_COOKIE_SECURE=_cookie_secure,
)

# Render (and most hosts) terminate TLS at a reverse proxy; trust its headers
# so Flask sees the real scheme/host for cookies and redirects.
from werkzeug.middleware.proxy_fix import ProxyFix
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

# Database configuration
# SQLAlchemy 2.x requires the "postgresql://" scheme; some providers still hand
# out legacy "postgres://" URLs, so database_address() makes them equal.
# SQLAlchemy 2.1 switched the default PostgreSQL driver from psycopg2 to
# psycopg (v3). We ship psycopg2-binary, so it names the driver explicitly -
# otherwise the app crashes at start-up ("No module named 'psycopg'") and
# every Render deploy fails (this is what kept the July build live).
from move_database import database_address
database_url = database_address(os.environ.get("DATABASE_URL") or os.environ.get("OLD_DATABASE_URL"))
# Which setting the address came from (for /healthz): without DATABASE_URL the old database is used.
DATABASE_SETTING = next((k for k in ("DATABASE_URL", "OLD_DATABASE_URL") if os.environ.get(k)), "none")

def about_to_move(env):
    """The first step of a move (DEPLOY.md): OLD_DATABASE_URL already has the address that is still in DATABASE_URL."""
    now, old = (database_address(env.get(k)) for k in ("DATABASE_URL", "OLD_DATABASE_URL"))
    return bool(now) and now == old
MOVING = about_to_move(os.environ)

app.config["SQLALCHEMY_DATABASE_URI"] = database_url
_engine_options = {
    "pool_recycle": 300,
    "pool_pre_ping": True,
    "hide_parameters": True,  # names, phones and amounts never go into the log
}
# A backup of a busy shop is a few MB; anything far bigger is not from this app.
app.config["MAX_CONTENT_LENGTH"] = 40 * 1024 * 1024
# Fail fast (10s) instead of hanging the whole boot when the Postgres host is
# unreachable/expired - a hung boot makes the Render deploy time out and keeps
# the previous (old) build serving.
if database_url and database_url.startswith("postgresql"):
    _engine_options["connect_args"] = {"connect_timeout": 10}
    # The changed rows of a bill (8 items = 16 rows) go in one message, not one
    # by one: the database is far away and every message costs 0.2 seconds.
    _engine_options["executemany_mode"] = "values_plus_batch"
app.config["SQLALCHEMY_ENGINE_OPTIONS"] = _engine_options

db = SQLAlchemy(model_class=Base)
db.init_app(app)

# --- Many shops on one server ------------------------------------------------
# Every shop-owned table carries shop_id (= the owner's User.id). While a shop
# owner is signed in, EVERY ORM query is automatically limited to that shop
# (SELECT, UPDATE and DELETE) and every new row is stamped with it, so one
# shop can never see or change another shop's stock, bills or udhar.
from flask import g
from sqlalchemy import event as _sa_event
from sqlalchemy.orm import Session as _SASession, with_loader_criteria

class ShopScoped:
    shop_id = db.Column(db.Integer, index=True)

def current_shop_id():
    try:
        return g.get('shop_id')
    except RuntimeError:  # outside a request (start-up jobs, scripts)
        return None

@_sa_event.listens_for(_SASession, 'do_orm_execute')
def _limit_to_shop(state):
    sid = current_shop_id()
    if sid is None or state.is_column_load:
        return
    if state.is_select or state.is_update or state.is_delete or state.is_relationship_load:
        state.statement = state.statement.options(
            with_loader_criteria(ShopScoped, lambda cls: cls.shop_id == sid, include_aliases=True))
        # One who was joined to another customer is in no list, count or search (join_customers).
        if not state.execution_options.get('joined'):
            state.statement = state.statement.options(with_loader_criteria(Customer, Customer.joined_into.is_(None), include_aliases=True))

@_sa_event.listens_for(_SASession, 'before_flush')
def _stamp_shop(session, flush_context, instances):
    sid = current_shop_id()
    if sid is None:
        return
    for obj in session.new:
        if isinstance(obj, ShopScoped) and getattr(obj, 'shop_id', None) is None:
            obj.shop_id = sid

def enter_shop(user):
    """Scope the rest of this request to `user`'s shop."""
    g.shop_id = user.id if user is not None else None

class SavedOnce(ShopScoped, db.Model):
    """The key of a new entry (header X-Once) and the answer it got. A table of its own: no other table changes."""
    __tablename__ = 'saved_once'
    __table_args__ = (db.UniqueConstraint('shop_id', 'key', name='uq_saved_once_shop_key'),)
    id = db.Column(db.Integer, primary_key=True)
    key = db.Column(db.String(40), nullable=False)
    answer = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

def once(view):
    """For everything that ADDS something. A bad internet can lose our answer after the entry was
    saved; the shopkeeper presses Save again. The phone then sends the same key, and gets the first
    answer once more instead of a second entry. The key is saved together with the entry: both or none."""
    from functools import wraps
    from sqlalchemy.exc import IntegrityError
    @wraps(view)
    def run(*args, **kwargs):
        key = (request.headers.get('X-Once') or '').strip()[:40]
        if request.method != 'POST' or not key:
            return view(*args, **kwargs)
        db.session.add(SavedOnce(key=key))
        try:
            db.session.flush()  # the same key from a request that still runs: waits here until that one is done
        except IntegrityError:
            db.session.rollback()
            return _saved_before(key)
        answer = app.make_response(view(*args, **kwargs))
        if answer.status_code >= 400:
            db.session.rollback()  # refused: the key is free again
            return answer
        SavedOnce.query.filter_by(key=key).update({'answer': answer.get_data(as_text=True)})
        SavedOnce.query.filter(SavedOnce.created_at < datetime.utcnow() - timedelta(days=60)).delete()  # an entry can wait on a phone for weeks
        db.session.commit()
        return answer
    return run

def _saved_before(key):
    import json, time
    for _ in range(10):
        row = SavedOnce.query.filter_by(key=key).first()
        if row is None or row.answer:
            break
        db.session.rollback()
        time.sleep(0.2)  # the first request is writing its answer just now
    if row is None or not row.answer:
        return jsonify({'success': False, 'already': True, 'error': 'This was already saved. It was not added twice.'}), 409
    return jsonify(dict(json.loads(row.answer), already=utc_iso(row.created_at)))

# Authentication setup (single-shop instance: one owner account)
from datetime import timedelta as _timedelta
app.permanent_session_lifetime = _timedelta(days=30)
login_manager = LoginManager()
login_manager.init_app(app, add_context_processor=False)  # the screens hold nothing of a shop (sw.js keeps them)
login_manager.login_view = 'signin'

class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    owner_name = db.Column(db.String(100), nullable=False)
    phone = db.Column(db.String(15), unique=True, nullable=False, index=True)
    email = db.Column(db.String(120), unique=True, nullable=True)
    password_hash = db.Column(db.String(256), nullable=False)
    shop_name = db.Column(db.String(150), nullable=False)
    gst_number = db.Column(db.String(20))
    udyam_number = db.Column(db.String(30))
    # Added Nov 2026; created on existing databases by _ensure_schema_columns.
    shop_address = db.Column(db.Text)
    owner_pin_hash = db.Column(db.String(256))  # staff-mode unlock PIN
    upi_id = db.Column(db.String(100))  # shop's UPI ID for "Scan to pay" QR
    bill_seq = db.Column(db.Integer, default=0)  # this shop's last bill number
    gst_inclusive = db.Column(db.Boolean, default=True)  # prices already contain GST (like MRP)
    gst_default = db.Column(db.Float)  # GST % that is already filled in on every new bill
    demo_at = db.Column(db.DateTime)  # sample data was added at this moment
    recovery_hash = db.Column(db.String(256))    # this shop's own "forgot password" code
    login_round = db.Column(db.Integer)  # goes up with every new password, see get_id
    staff_discount = db.Column(db.Float)  # % off that staff may give in staff mode; None = STAFF_DISCOUNT
    channel_url = db.Column(db.String(120))  # the shop's own WhatsApp channel, for offers
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)
        if self.id is not None:
            self.login_round = (self.login_round or 0) + 1

    def get_id(self):
        """What the sign-in cookies hold. A new password starts a new round, so
        every phone that signed in with the old password is out at once. The time
        the shop was opened is in it, because a new, empty database starts again
        with shop 1: a phone of the old shop 1 must not get into the new one."""
        opened = f'{self.created_at:%Y%m%d%H%M%S}' if self.created_at else '0'
        return f'{self.id}.{self.login_round or 0}.{opened}'

    def check_password(self, password):
        """A phone keyboard may add a space at the end or write the first letter
        big (when the password is shown), today or when it was chosen."""
        typed = str(password or '')
        word = typed.strip()
        tries = dict.fromkeys([typed, word, word[:1].swapcase() + word[1:], word + ' '])
        return bool(typed) and any(check_password_hash(self.password_hash, x) for x in tries)

@login_manager.user_loader
def load_user(user_id):
    from sqlalchemy.exc import OperationalError
    try:
        number = int(str(user_id).partition('.')[0])
    except ValueError:
        return None
    try:
        user = db.session.get(User, number)
    except OperationalError:
        # The first question of a request. A free database that slept can drop it
        # while waking up: ask once more before the shopkeeper sees an error.
        db.session.rollback()
        user = db.session.get(User, number)
    return user if user and user.get_id() == str(user_id) else None

# Endpoints reachable without a session. Everything else requires login:
# pages redirect to /signin, API calls get a 401 JSON response.
PUBLIC_ENDPOINTS = {
    'static', 'index', 'pricing', 'splash', 'signin', 'signup',
    'auth_login', 'auth_signup', 'auth_status', 'logout',
    'form_login', 'form_signup', 'healthz', 'auth_reset_password',
    'privacy', 'terms', 'contact', 'account_deletion',
    'otp_send', 'otp_verify', 'service_worker', 'offline_page', 'client_error'
}

TEXT_FIELDS = {'name', 'phone', 'category', 'note', 'notes', 'address', 'email', 'owner_name', 'shop_name', 'password', 'gst_number', 'udyam_number',
               'upi_id', 'shop_address', 'barcode', 'hsn_code', 'role', 'client_key', 'reference_number', 'customer_name', 'generated_by',
               'by_role', 'offer_code', 'identifier', 'unit'}

def _tidy(value):
    """Texts are texts (a number is fine), without the NUL character that no database takes."""
    if isinstance(value, dict):
        for k, v in value.items():
            if k in TEXT_FIELDS and v is not None and not isinstance(v, (str, bool)):
                if isinstance(v, (dict, list)):
                    raise ValueError(k)
                v = f'{v:.0f}' if isinstance(v, float) and v.is_integer() else str(v)
            value[k] = _tidy(v)
    elif isinstance(value, list):
        value[:] = [_tidy(v) for v in value]
    elif isinstance(value, str) and '\x00' in value:
        return value.replace('\x00', '')
    return value

@app.before_request
def write_nothing_before_a_move():
    """The running server goes on until the new one has copied everything. A bill saved in those minutes would
    stay behind in the old database. A phone takes 503 as "the server is away": it keeps the bill, udhar or
    payment and sends it, once, when the new database answers. Reading and signing in go on."""
    if not MOVING or request.method in ('GET', 'HEAD', 'OPTIONS') or request.endpoint in ('form_login', 'auth_login'):
        return None
    if request.path.startswith('/api/'):
        return jsonify({'success': False, 'error': 'The server is not answering yet.'}), 503
    return render_template('offline.html', trouble=True), 503

@app.before_request
def check_input():
    """Nonsense gets a clear 'no' here, not a server error somewhere deep inside."""
    if not request.path.startswith('/api/') or request.endpoint == 'client_error':  # a broken screen never gets an error back
        return None
    if any('\x00' in v for v in request.args.values()):
        return jsonify({'success': False, 'error': 'The entered data is not valid'}), 400
    if request.method in ('POST', 'PUT', 'PATCH') and request.is_json and request.get_data(cache=True):
        data = request.get_json(silent=True)
        try:
            if not isinstance(data, dict):
                raise ValueError
            _tidy(data)
        except ValueError:
            return jsonify({'success': False, 'error': 'The entered data is not valid'}), 400
    return None

@app.before_request
def require_login():
    if request.endpoint in ('static', 'service_worker', 'offline_page'):
        return None  # the same for everybody: no question to the database
    if current_user.is_authenticated:
        enter_shop(current_user)  # public pages too (e.g. account deletion, status)
    if request.endpoint is None or request.endpoint in PUBLIC_ENDPOINTS:
        return None
    if current_user.is_authenticated:
        enter_shop(current_user)
        return _enforce_staff_mode()
    if request.path.startswith('/api/'):
        return jsonify({'success': False, 'error': 'Authentication required'}), 401
    if _re.search(r'//[^/]+/(signin|signup|login)\b', request.referrer or ''):
        # Signed in a moment ago, and already unknown. Never send people round in silence.
        record_error('sign-in forgotten, cookie ' + ('not readable' if 'session' in request.cookies else 'not sent'), '', request.path)
        return redirect(url_for('signin', error='forgotten'))
    return redirect(url_for('signin'))

# --- Staff mode ---------------------------------------------------------------
# Owner and staff share one login on the shop phone. In staff mode (turned on
# by the owner, unlocked only with the owner PIN) the server refuses
# owner-only screens and actions: profit and reports, profile/password,
# account deletion, data export, team changes, deleting products and editing
# prices. Billing, stock refill and collecting udhar keep working.
STAFF_BLOCKED_PAGES = {'profile', 'sales_report', 'staff', 'offers_page', 'settings', 'export_business_data', 'khata_page',
                       'expenses_api', 'expense_delete', 'suppliers_api', 'supplier_detail', 'supplier_entry', 'supplier_entry_delete',
                       'daybook_api', 'daybook_close',
                       'account_deletion'}
STAFF_BLOCKED_API = {
    ('api_sales_data', 'GET'), ('auth_update_profile', 'PUT'), ('auth_change_password', 'POST'),
    ('staff_api', 'POST'), ('staff_change', 'PUT'), ('staff_delete', 'DELETE'), ('delete_product', 'DELETE'),
    ('update_product', 'PUT'), ('update_product', 'PATCH'), ('seed_demo_data', 'POST'),
    ('seed_demo_data', 'DELETE'), ('restore_backup', 'POST'), ('undo_payment', 'POST'),
    ('add_old_udhar', 'POST'), ('undo_old_udhar', 'DELETE'), ('edit_customer', 'DELETE'), ('join_customers', 'POST'), ('separate_customer', 'POST'), ('auth_recovery_code', 'POST'),
    ('admin_recovery', 'POST'), ('update_notification_settings_api', 'POST'),
    ('cancel_bill', 'POST'), ('export_csv', 'GET'), ('offers_expiring', 'POST'), ('offers_expiring', 'DELETE'), ('export_gst', 'GET'), ('return_bill_items', 'POST'), ('export_backup', 'GET'),
    ('save_gst_default', 'POST'), ('save_staff_discount', 'POST'), ('server_copies', 'GET'),
    ('offer_people', 'GET'), ('customer_offers', 'POST'), ('save_channel', 'POST'),
    ('offer_codes', 'POST'), ('stop_offer_code', 'DELETE'),
}

STAFF_DISCOUNT = 10.0  # % off a bill in staff mode, until the owner chooses another limit

def staff_discount_limit():
    given = current_user.staff_discount
    return STAFF_DISCOUNT if given is None else given

def staff_mode_on():
    from flask import session
    return bool(session.get('staff_mode'))

def _enforce_staff_mode():
    if not staff_mode_on():
        return None
    if (request.endpoint, request.method) in STAFF_BLOCKED_API:
        return jsonify({'success': False, 'staff_mode': True,
                        'error': 'Owner PIN needed. Ask the shop owner to unlock.'}), 403
    if request.endpoint in STAFF_BLOCKED_PAGES:
        if request.path.startswith('/api/'):
            return jsonify({'success': False, 'staff_mode': True, 'error': 'Owner PIN needed.'}), 403
        return redirect(url_for('dashboard', locked=1))
    return None

APP_VERSION = "2027-01-01-password-udhar"

NAV_TABS = {
    'dashboard': 'home', 'notifications': 'home', 'sales_report': 'home', 'profile': 'home', 'staff': 'home',
    'inventory': 'stock', 'add_item': 'stock', 'ready_items': 'stock', 'product_details': 'stock', 'product_details_weight': 'stock',
    'refill_stock': 'stock', 'refill_stock_weight': 'stock', 'low_stock': 'stock', 'expiry_alert': 'stock', 'offers_page': 'stock',
    'cart': 'bill', 'receipt': 'bill', 'bills_page': 'bill',
    'pending_credits': 'udhar', 'customer_ledger': 'udhar', 'khata_page': 'home', 'bills_page': 'bill',
}

def _asset_version():
    """Fingerprint of our own CSS, scripts, icons and screens (phones keep all of
    them until it changes). It changes by itself with every edit, so nobody has
    to remember to raise a number."""
    import hashlib
    h = hashlib.sha1(APP_VERSION.encode())
    for folder in ('static/css', 'static/js', 'static/img', 'templates'):
        base = os.path.join(app.root_path, folder)
        for name in sorted(os.listdir(base)):
            if os.path.isfile(os.path.join(base, name)):
                with open(os.path.join(base, name), 'rb') as f:
                    h.update(name.encode() + f.read())
    return h.hexdigest()[:10]

ASSET_VERSION = _asset_version()

def asset(path):
    """/static address with the fingerprint, so an update is never mixed with
    old files from the phone's cache."""
    return f'/static/{path}?v={ASSET_VERSION}'

@app.context_processor
def inject_nav():
    """Which bottom-bar tab is highlighted, and helpers for the templates."""
    from markupsafe import Markup
    icons = asset('img/icons.svg')
    return {'nav_active': NAV_TABS.get(request.endpoint, ''), 'asset': asset, 'version': ASSET_VERSION,
            'icon': lambda name: Markup(f'<svg class="i" aria-hidden="true"><use href="{icons}#{name}"/></svg>')}

@app.route('/sw.js')
def service_worker():
    """Served from the site root so it covers every screen; carries the app
    version, so each release starts with a clean cache."""
    with open(os.path.join(app.root_path, 'static', 'js', 'sw.js'), encoding='utf-8') as f:
        resp = app.response_class(f.read().replace('__VERSION__', ASSET_VERSION), mimetype='application/javascript')
    resp.headers['Service-Worker-Allowed'] = '/'
    return resp

@app.route('/offline')
def offline_page():
    return render_template('offline.html')

# What a database says when it does not let us in -> what the owner of the server can do.
_DATABASE_TROUBLE = [
    (r'quota|exceeded the', 'the free limit of the database is used up'),
    (r'password authentication failed|no password supplied', 'the user name or password of the database is wrong'),
    (r'endpoint.*(disabled|not be found|not found)|project.*(not found|deleted)', 'this Neon project does not exist any more or is switched off'),
    (r'translate host name|name or service|nodename', 'the database server does not exist (deleted, switched off or a wrong address)'),
    (r'does not exist', 'the database or its user does not exist'),
    (r'too many connections|connection slots|queuepool', 'too many connections'),
    (r'timeout|timed out', 'no answer in time'), (r'refused', 'connection refused'), (r'ssl', 'secure connection failed')]

def database_trouble(error):
    """Safe to show on /healthz: never an address, a name or a number."""
    text = str(getattr(error, 'orig', None) or error)
    known = next((what for pattern, what in _DATABASE_TROUBLE if _re.search(pattern, text, _re.I)), None)
    return known or 'other: ' + type(getattr(error, 'orig', None) or error).__name__ + ' ' + clean_error(
        _re.sub(r'"[^"]*"|\'[^\']*\'|\S*[.@/=]\S*', '#', text), 160)

@app.route('/healthz')
def healthz():
    """Public diagnostic: which build is live and whether the DB works.

    Visit /healthz to confirm the latest code is deployed and the database is
    reachable - both without needing to log in.
    """
    info = {'version': APP_VERSION, 'login_type': 'form-post', 'sign_in_key': SIGN_IN_KEY,
            'started': STARTED, 'commit': os.environ.get('RENDER_GIT_COMMIT', '')[:7]}
    if MOVING:
        info['moving'] = 'Nothing is written until DATABASE_URL gets the new address'
    try:
        from sqlalchemy import text
        info['database_on'] = 'neon' if '.neon.' in (database_url or '') else 'render' if '-postgres.render.com' in (database_url or '') or '@dpg-' in (database_url or '') else 'other'
        info['database_setting'] = DATABASE_SETTING
        db.session.execute(text('SELECT 1'))
        info['database'] = 'connected'
        info['products'] = Product.query.count()
        info['account_exists'] = db.session.query(User.id).first() is not None
        info['daily_backup'] = backup_state()
        save_errors()
        week = AppError.query.filter(AppError.last_at >= datetime.utcnow() - timedelta(days=7))
        info['errors_7_days'] = [f'{e.place} x{e.times}' for e in week.order_by(AppError.last_at.desc()).limit(10)]
    except Exception as e:
        # Don't echo raw DB errors (they can include host names) publicly.
        app.logger.error(f"healthz DB check failed: {e}")
        info['database'] = 'ERROR'
        info['database_trouble'] = database_trouble(e)

    return jsonify(info)

@app.route('/api/auth/status')
def auth_status():
    """Whether the shop account exists and whether this session is signed in."""
    payload = {
        'account_exists': db.session.query(User.id).first() is not None,
        'authenticated': current_user.is_authenticated,
        'otp_enabled': otp_enabled(),
        'staff_mode': current_user.is_authenticated and staff_mode_on(),
        'owner_pin_set': bool(current_user.is_authenticated and current_user.owner_pin_hash),
        'recovery_set': bool(current_user.is_authenticated and current_user.recovery_hash),
        'shop_name': current_user.shop_name if current_user.is_authenticated else None,
        'owner_name': current_user.owner_name if current_user.is_authenticated else None
    }
    if current_user.is_authenticated:
        payload['phone'] = current_user.phone
        payload['gst_number'] = current_user.gst_number
        payload['email'] = current_user.email
        payload['udyam_number'] = current_user.udyam_number
        payload['shop_address'] = current_user.shop_address
        payload['upi_id'] = current_user.upi_id
        payload['channel_url'] = current_user.channel_url or ''
        payload['gst_inclusive'] = current_user.gst_inclusive is not False
        payload['gst_default'] = current_user.gst_default
        payload['staff_discount'] = staff_discount_limit()
        payload['shop_id'] = current_user.id
        payload['demo'] = bool(current_user.demo_at)
        payload['is_admin'] = _is_server_owner(current_user) and not staff_mode_on()
    return jsonify(payload)

@app.route('/api/auth/signup', methods=['POST'])
def auth_signup():
    """Create a new shop (owner account). Any number of shops can sign up."""
    try:
        data = request.get_json() or {}
        owner_name = (data.get('owner_name') or '').strip()
        phone = ''.join(ch for ch in (data.get('phone') or '') if ch.isdigit())[-10:]
        email = (data.get('email') or '').strip().lower() or None
        password = data.get('password') or ''
        shop_name = (data.get('shop_name') or '').strip()

        if not owner_name or not shop_name:
            return jsonify({'success': False, 'error': 'Name and shop name are required'}), 400
        if not _clean_mobile(phone):
            return jsonify({'success': False, 'error': 'A valid 10-digit phone number is required'}), 400
        if len(owner_name) > 100 or len(shop_name) > 100:
            return jsonify({'success': False, 'error': 'This name is too long'}), 400
        if len(password) < 6 or not password.strip():
            return jsonify({'success': False, 'error': 'Password must be at least 6 characters'}), 400
        taken = _account_taken(phone, email)
        if taken:
            return jsonify({'success': False, 'error': taken}), 409
        if _too_many_new_shops():
            return jsonify({'success': False, 'error': 'Many new shops were opened from this internet just now. Please try again in an hour.'}), 429

        user = User(owner_name=owner_name, phone=phone, email=email,
                    shop_name=shop_name,
                    gst_number=(data.get('gst_number') or '').strip() or None,
                    udyam_number=(data.get('udyam_number') or '').strip() or None)
        user.set_password(password)
        db.session.add(user)
        db.session.commit()
        _after_new_shop(user)
        sign_in(user)
        return jsonify({'success': True, 'shop_name': user.shop_name}), 201
    except Exception as e:
        db.session.rollback()
        app.logger.error(f"Signup error: {e}")
        return jsonify({'success': False, 'error': 'Could not create the account'}), 500

# --- Simple brute-force protection -------------------------------------------
# Counts failed attempts per (action, key) in memory. Per worker process, so
# with 2 gunicorn workers the effective limit is up to 2x; good enough to stop
# password guessing without adding Redis or a new table.
import time as _time
_RATE_BUCKETS = {}

def _rate_hit(action, key):
    now = _time.time()
    _RATE_BUCKETS.setdefault((action, key), []).append(now)

def _rate_limited(action, key, limit, window):
    now = _time.time()
    hits = [t for t in _RATE_BUCKETS.get((action, key), []) if now - t < window]
    _RATE_BUCKETS[(action, key)] = hits
    if len(_RATE_BUCKETS) > 10000:  # bound memory
        _RATE_BUCKETS.clear()
    return len(hits) >= limit

# --- SMS OTP (login + forgot password) ---------------------------------------
# Off until SMS_PROVIDER is set. Supported: 'msg91' (needs MSG91_AUTHKEY and a
# TRAI-DLT-approved MSG91_OTP_TEMPLATE_ID) and 'console' (TESTING ONLY: writes
# the code to the server log). Codes: 6 digits, valid 5 minutes, 5 tries,
# stored hashed; sends are rate limited per number and per IP so nobody can
# run up the SMS bill ("SMS pumping").
OTP_TTL = timedelta(minutes=5)
OTP_RESEND_SECONDS = 30

class OtpCode(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    phone = db.Column(db.String(15), nullable=False, index=True)
    purpose = db.Column(db.String(10), nullable=False)  # login | reset
    code_hash = db.Column(db.String(256), nullable=False)
    attempts = db.Column(db.Integer, default=0)
    used = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    expires_at = db.Column(db.DateTime, nullable=False)

def otp_enabled():
    provider = os.environ.get('SMS_PROVIDER', '').strip().lower()
    if provider == 'msg91':
        return bool(os.environ.get('MSG91_AUTHKEY') and os.environ.get('MSG91_OTP_TEMPLATE_ID'))
    return provider == 'console'

def _send_sms_otp(phone, code):
    """Send the code; returns True when the provider accepted it."""
    provider = os.environ.get('SMS_PROVIDER', '').strip().lower()
    if provider == 'console':
        app.logger.warning(f"[SMS_PROVIDER=console - testing only] OTP for ...{phone[-4:]}: {code}")
        return True
    if provider == 'msg91':
        import json, urllib.request, urllib.parse
        query = urllib.parse.urlencode({'template_id': os.environ['MSG91_OTP_TEMPLATE_ID'],
                                        'mobile': '91' + phone, 'otp': code,
                                        'otp_expiry': int(OTP_TTL.total_seconds() // 60)})
        req = urllib.request.Request('https://control.msg91.com/api/v5/otp?' + query, method='POST',
                                     headers={'authkey': os.environ['MSG91_AUTHKEY'],
                                              'Content-Type': 'application/json'}, data=b'{}')
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                body = json.loads(resp.read().decode() or '{}')
            ok = body.get('type') == 'success'
            if not ok:
                app.logger.error(f"MSG91 OTP rejected: {str(body)[:200]}")
            return ok
        except Exception as e:
            app.logger.error(f"MSG91 OTP send failed: {e}")
            return False
    return False

def _clean_mobile(value):
    digits = ''.join(ch for ch in str(value or '') if ch.isdigit())
    if len(digits) == 12 and digits.startswith('91'):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith('0'):
        digits = digits[1:]
    return digits if len(digits) == 10 and digits[0] in '6789' else None

@app.route('/api/auth/otp/send', methods=['POST'])
def otp_send():
    if not otp_enabled():
        return jsonify({'success': False, 'error': 'OTP by SMS is not set up yet.'}), 503
    data = request.get_json() or {}
    purpose = 'reset' if data.get('purpose') == 'reset' else 'login'
    phone = _clean_mobile(data.get('phone'))
    if not phone:
        return jsonify({'success': False, 'error': 'Enter a valid 10-digit mobile number'}), 400
    if (_rate_limited('otp_ip', request.remote_addr, limit=10, window=3600)
            or _rate_limited('otp_phone', phone, limit=4, window=900)):
        return jsonify({'success': False, 'error': 'Too many OTP requests. Please wait 15 minutes.'}), 429
    user = User.query.filter_by(phone=phone).first()
    if user is None:
        _rate_hit('otp_ip', request.remote_addr)
        return jsonify({'success': False, 'error': 'This number is not registered. Check the number or create an account.'}), 404
    last = OtpCode.query.filter_by(phone=phone, purpose=purpose).order_by(OtpCode.id.desc()).first()
    if last and (datetime.utcnow() - last.created_at).total_seconds() < OTP_RESEND_SECONDS:
        wait = OTP_RESEND_SECONDS - int((datetime.utcnow() - last.created_at).total_seconds())
        return jsonify({'success': False, 'error': f'Please wait {wait} seconds before asking again.', 'wait': wait}), 429
    import secrets as _s
    code = f"{_s.randbelow(1000000):06d}"
    OtpCode.query.filter_by(phone=phone, purpose=purpose, used=False).update({'used': True})
    db.session.add(OtpCode(phone=phone, purpose=purpose, code_hash=generate_password_hash(code),
                           expires_at=datetime.utcnow() + OTP_TTL))
    db.session.commit()
    _rate_hit('otp_ip', request.remote_addr)
    _rate_hit('otp_phone', phone)
    if not _send_sms_otp(phone, code):
        return jsonify({'success': False, 'error': 'Could not send the SMS right now. Please try again.'}), 502
    return jsonify({'success': True, 'resend_after': OTP_RESEND_SECONDS,
                    'message': f'OTP sent to +91 {phone[:2]}XXXXXX{phone[-2:]}'})

def _check_otp(phone, purpose, code):
    """Returns (ok, error_message)."""
    rec = OtpCode.query.filter_by(phone=phone, purpose=purpose, used=False).order_by(OtpCode.id.desc()).first()
    if rec is None or rec.expires_at < datetime.utcnow():
        return False, 'OTP has expired. Please ask for a new one.'
    if rec.attempts >= 5:
        rec.used = True
        db.session.commit()
        return False, 'Too many wrong tries. Please ask for a new OTP.'
    if not check_password_hash(rec.code_hash, str(code or '').strip()):
        rec.attempts += 1
        db.session.commit()
        left = 5 - rec.attempts
        return False, f'Wrong OTP. {left} tries left.' if left else 'Too many wrong tries. Please ask for a new OTP.'
    rec.used = True
    db.session.commit()
    return True, None

@app.route('/api/auth/otp/verify', methods=['POST'])
def otp_verify():
    if not otp_enabled():
        return jsonify({'success': False, 'error': 'OTP by SMS is not set up yet.'}), 503
    data = request.get_json() or {}
    purpose = 'reset' if data.get('purpose') == 'reset' else 'login'
    phone = _clean_mobile(data.get('phone'))
    user = User.query.filter_by(phone=phone).first() if phone else None
    if user is None:
        return jsonify({'success': False, 'error': 'This number is not registered.'}), 404
    if purpose == 'reset' and len(data.get('new_password') or '') < 6:
        return jsonify({'success': False, 'error': 'New password must be at least 6 characters'}), 400
    ok, err = _check_otp(phone, purpose, data.get('code'))
    if not ok:
        return jsonify({'success': False, 'error': err}), 400
    if purpose == 'reset':
        user.set_password(data['new_password'])
        db.session.commit()
    sign_in(user)
    return jsonify({'success': True, 'shop_name': user.shop_name})

def sign_in(user, remember=True):
    """Signing in with the password (or OTP) always starts in owner mode."""
    from flask import session
    session.pop('staff_mode', None)
    session.permanent = False
    login_user(user, remember=remember)

RECOVERY_ALPHABET = '23456789ABCDEFGHJKMNPQRSTUVWXYZ'  # no 0/O, 1/I/L

def _clean_code(value):
    return ''.join(ch for ch in str(value or '').upper() if ch.isalnum())

def new_recovery_code(user):
    """Give this shop its own 'forgot password' code (stored only as a hash)."""
    import secrets as _s
    raw = ''.join(_s.choice(RECOVERY_ALPHABET) for _ in range(12))
    user.recovery_hash = generate_password_hash(raw)
    db.session.commit()
    return '-'.join((raw[:4], raw[4:8], raw[8:]))

def _login_blocked(identifier):
    """Wrong tries are counted per account. The limit per network is high,
    because many shops can share one mobile-network address."""
    return (_rate_limited('login', _login_key(identifier), limit=10, window=900)
            or _rate_limited('login_ip', request.remote_addr, limit=100, window=900))

def _login_failed(identifier):
    _rate_hit('login', _login_key(identifier))
    _rate_hit('login_ip', request.remote_addr)

def _login_key(identifier):
    value = str(identifier or '').strip().lower()
    return value if '@' in value else ''.join(ch for ch in value if ch.isdigit())[-10:]

def _find_user(identifier):
    """Look up a user by email or 10-digit phone from a free-form identifier."""
    identifier = (identifier or '').strip().lower()
    if not identifier:
        return None
    if '@' in identifier:
        u = User.query.filter(User.email == identifier).first()
        if u:
            return u
    digits = ''.join(ch for ch in identifier if ch.isdigit())[-10:]
    if len(digits) == 10:
        return User.query.filter(User.phone == digits).first()
    return None

@app.route('/api/auth/login', methods=['POST'])
def auth_login():
    """Sign in with phone number or email + password (JSON API)."""
    data = request.get_json() or {}
    identifier = (data.get('identifier') or '').strip()
    password = data.get('password') or ''
    if not identifier or not password:
        return jsonify({'success': False, 'error': 'Phone/email and password are required'}), 400
    if _login_blocked(identifier):
        return jsonify({'success': False,
                        'error': 'Too many wrong attempts. Please wait 15 minutes.'}), 429
    user = _find_user(identifier)
    if user is None or not user.check_password(password):
        _login_failed(identifier)
        return jsonify({'success': False, 'error': 'Incorrect phone/email or password'}), 401
    sign_in(user, remember=bool(data.get('remember', True)))
    return jsonify({'success': True, 'shop_name': user.shop_name})

@app.route('/login', methods=['POST'])
@app.route('/signin', methods=['POST'])
def form_login():
    """Sign in via a standard HTML form POST that redirects.

    Unlike the fetch/XHR path, a form POST + 302 reliably persists the session
    cookie in every browser and in Android WebViews, so the dashboard opens
    instead of bouncing back to sign-in.
    """
    identifier = request.form.get('identifier')
    if _login_blocked(identifier):
        return redirect(url_for('signin', error='locked'))
    user = _find_user(identifier)
    password = request.form.get('password') or ''
    if user is None or not user.check_password(password):
        _login_failed(identifier)
        # Opening a new shop also says whether a number has one, so this tells nobody more.
        return redirect(url_for('signin', error='1' if user else 'nobody'))
    sign_in(user)
    return redirect(url_for('dashboard'))

def _account_taken(phone, email):
    """Message if this mobile number / email already has a shop, else None."""
    if User.query.filter(User.phone == phone).first():
        return 'This mobile number already has a shop account. Please sign in.'
    if email and User.query.filter(User.email == email).first():
        return 'This email already has a shop account. Please sign in.'
    return None

# One network address (many phones can share the address of a mobile network).
NEW_SHOPS_PER_HOUR = int(os.environ.get('NEW_SHOPS_PER_HOUR') or 20)

def _too_many_new_shops():
    return _rate_limited('signup_ip', request.remote_addr, limit=NEW_SHOPS_PER_HOUR, window=3600)

def _after_new_shop(user):
    """The very first shop on a server keeps the data that was there before
    shops were separated (rows with no shop_id)."""
    _rate_hit('signup_ip', request.remote_addr)
    enter_shop(user)
    if User.query.count() == 1:
        claim_unowned_rows(user.id)

@app.route('/signup', methods=['POST'])
def form_signup():
    """Create a new shop via an HTML form POST that redirects."""
    owner_name = (request.form.get('owner_name') or '').strip()
    phone = ''.join(ch for ch in (request.form.get('phone') or '') if ch.isdigit())[-10:]
    password = request.form.get('password') or ''
    shop_name = (request.form.get('shop_name') or '').strip()
    if not owner_name or not shop_name or max(len(owner_name), len(shop_name)) > 100 or not _clean_mobile(phone) \
            or len(password) < 6 or not password.strip():
        return redirect(url_for('signup', error='1'))
    email = (request.form.get('email') or '').strip().lower() or None
    if _account_taken(phone, email):
        # This number already has a shop: send them to sign in with a clear message.
        return redirect(url_for('signin', error='exists', phone=phone))
    if _too_many_new_shops():
        return redirect(url_for('signup', error='busy'))
    try:
        user = User(owner_name=owner_name, phone=phone,
                    email=email,
                    shop_name=shop_name,
                    gst_number=(request.form.get('gst_number') or '').strip() or None,
                    udyam_number=(request.form.get('udyam_number') or '').strip() or None)
        user.set_password(password)
        db.session.add(user)
        db.session.commit()
        _after_new_shop(user)
        sign_in(user)
        return redirect(url_for('dashboard'))
    except Exception as e:
        db.session.rollback()
        app.logger.error(f"Form signup error: {e}")
        return redirect(url_for('signup', error='server'))

@app.route('/api/auth/reset-password', methods=['POST'])
def auth_reset_password():
    """Reset the owner's password with this shop's recovery code, then sign in.

    Knowing the shop's phone number is NOT enough: phone numbers are printed
    on every bill. Every shop has its own code (shown once after sign-up and
    renewable in Profile), so a code that leaks opens one shop at most.
    The server-wide OWNER_RESET_CODE works only for the first shop on the
    server - the person who also owns the hosting account.
    """
    import hmac
    data = request.get_json() or {}
    phone_key = _login_key(data.get('identifier'))
    if (_rate_limited('reset', phone_key, limit=5, window=900)
            or _rate_limited('reset_ip', request.remote_addr, limit=30, window=900)):
        return jsonify({'success': False,
                        'error': 'Too many attempts. Please wait 15 minutes and try again.'}), 429
    code = str(data.get('recovery_code') or '').strip()
    user = _find_user(data.get('identifier'))
    good = bool(user and user.recovery_hash and len(_clean_code(code)) == 12
                and check_password_hash(user.recovery_hash, _clean_code(code)))
    if user and not good:
        expected = os.environ.get('OWNER_RESET_CODE', '').strip()
        good = _is_server_owner(user) and len(expected) >= 6 and hmac.compare_digest(code.encode(), expected.encode())
    new_password = data.get('new_password') or ''
    if not good:
        _rate_hit('reset', phone_key)
        _rate_hit('reset_ip', request.remote_addr)
        return jsonify({'success': False,
                        'error': 'Phone number or recovery code is wrong'}), 401
    if len(new_password) < 6:
        return jsonify({'success': False,
                        'error': 'New password must be at least 6 characters'}), 400
    try:
        user.set_password(new_password)
        db.session.commit()
        sign_in(user)
        return jsonify({'success': True, 'shop_name': user.shop_name})
    except Exception as e:
        db.session.rollback()
        app.logger.error(f"Password reset error: {e}")
        return jsonify({'success': False, 'error': 'Could not reset the password'}), 500

@app.route('/api/auth/recovery-code', methods=['POST'])
def auth_recovery_code():
    """Make a new recovery code. The old one stops working. The first code
    needs no password (the owner has just signed up); a new one does."""
    fresh = current_user.created_at and datetime.utcnow() - current_user.created_at < timedelta(hours=1)
    if current_user.recovery_hash or not fresh:
        if _rate_limited('chpw', current_user.id, limit=5, window=900):
            return jsonify({'success': False, 'error': 'Too many attempts. Please wait 15 minutes.'}), 429
        if not current_user.check_password((request.get_json(silent=True) or {}).get('password') or ''):
            _rate_hit('chpw', current_user.id)
            return jsonify({'success': False, 'error': 'Password is wrong'}), 400
    return jsonify({'success': True, 'code': new_recovery_code(current_user)})

def _is_server_owner(user):
    """The first shop on the server belongs to the person who runs it."""
    return db.session.query(db.func.min(User.id)).scalar() == user.id

@app.route('/api/admin/recovery', methods=['POST'])
def admin_recovery():
    """Help a shopkeeper who lost both password and recovery code: the server
    owner makes a fresh code for that ONE shop and reads it out on the phone.
    The master OWNER_RESET_CODE itself never has to be told to anybody."""
    import hmac
    data = request.get_json(silent=True) or {}
    if not _is_server_owner(current_user):
        return jsonify({'success': False, 'error': 'Not found'}), 404
    if _rate_limited('admin', current_user.id, limit=5, window=900):
        return jsonify({'success': False, 'error': 'Too many attempts. Please wait 15 minutes.'}), 429
    expected = os.environ.get('OWNER_RESET_CODE', '').strip()
    if len(expected) < 6 or not hmac.compare_digest(str(data.get('admin_code') or '').strip().encode(), expected.encode()):
        _rate_hit('admin', current_user.id)
        return jsonify({'success': False, 'error': 'Admin code is wrong'}), 400
    shop = _find_user(data.get('phone'))
    if shop is None:
        return jsonify({'success': False, 'error': 'No shop uses this mobile number'}), 404
    app.logger.info(f"New recovery code issued for shop {shop.id} by the server owner")
    return jsonify({'success': True, 'code': new_recovery_code(shop), 'shop_name': shop.shop_name})

@app.route('/api/auth/profile', methods=['PUT'])
def auth_update_profile():
    """Save the owner's profile (name, phone, email, shop name, GSTIN, Udyam)."""
    data = request.get_json() or {}
    user = current_user
    owner_name = (data.get('owner_name') or '').strip()
    shop_name = (data.get('shop_name') or '').strip()
    phone = ''.join(ch for ch in (data.get('phone') or '') if ch.isdigit())[-10:]
    email = (data.get('email') or '').strip().lower() or None
    gst = (data.get('gst_number') or '').strip().upper() or None
    if not owner_name or not shop_name:
        return jsonify({'success': False, 'error': 'Name and shop name are required'}), 400
    if len(phone) != 10 or phone[0] not in '6789':
        return jsonify({'success': False, 'error': 'Enter a valid 10-digit mobile number'}), 400
    if gst and len(gst) != 15:
        return jsonify({'success': False, 'error': 'GSTIN must be 15 characters'}), 400
    other = User.query.filter(User.id != user.id,
                              db.or_(User.phone == phone, User.email == email if email else False)).first()
    if other:
        return jsonify({'success': False, 'error': 'This phone or email is already used by another account'}), 409
    try:
        user.owner_name, user.shop_name, user.phone, user.email = owner_name, shop_name, phone, email
        user.gst_number = gst
        user.udyam_number = (data.get('udyam_number') or '').strip() or None
        if 'upi_id' in data:
            upi = (data.get('upi_id') or '').strip().lower()
            if upi and not _re.match(r'^[a-z0-9.\-_]{2,256}@[a-z][a-z0-9.\-]{1,64}$', upi):
                return jsonify({'success': False, 'error': 'UPI ID looks wrong (example: 9876543210@ybl)'}), 400
            user.upi_id = upi or None
        if 'gst_inclusive' in data:
            user.gst_inclusive = bool(data['gst_inclusive'])
        if 'shop_address' in data:
            user.shop_address = (data.get('shop_address') or '').strip()[:300] or None
        db.session.commit()
        return jsonify({'success': True})
    except Exception as e:
        db.session.rollback()
        app.logger.error(f"Profile update error: {e}")
        return jsonify({'success': False, 'error': 'Could not save the profile'}), 500

@app.route('/api/gst-default', methods=['POST'])
def save_gst_default():
    """GST % that every new bill starts with; empty = no fixed %."""
    raw = (request.get_json(silent=True) or {}).get('rate')
    rate = _bill_gst_rate(raw)
    if rate is None and raw not in (None, ''):
        return jsonify({'success': False, 'error': 'GST % must be between 0 and 100'}), 400
    current_user.gst_default = rate
    db.session.commit()
    return jsonify({'success': True, 'rate': rate})

@app.route('/api/staff-discount', methods=['POST'])
def save_staff_discount():
    """How many % below the normal price a bill may go in staff mode."""
    limit = _bill_gst_rate((request.get_json(silent=True) or {}).get('percent'))  # any number from 0 to 100
    if limit is None:
        return jsonify({'success': False, 'error': 'Enter a number from 0 to 100.'}), 400
    current_user.staff_discount = limit
    db.session.commit()
    return jsonify({'success': True, 'percent': limit})

@app.route('/api/auth/change-password', methods=['POST'])
def auth_change_password():
    """Change password; the current password must be entered first."""
    data = request.get_json() or {}
    if _rate_limited('chpw', current_user.id, limit=5, window=900):
        return jsonify({'success': False, 'error': 'Too many attempts. Please wait 15 minutes.'}), 429
    if not current_user.check_password(data.get('current_password') or ''):
        _rate_hit('chpw', current_user.id)
        return jsonify({'success': False, 'error': 'Current password is wrong'}), 400
    new_password = data.get('new_password') or ''
    if len(new_password) < 6:
        return jsonify({'success': False, 'error': 'New password must be at least 6 characters'}), 400
    current_user.set_password(new_password)
    db.session.commit()
    # This phone stays signed in; all others have to use the new password.
    login_user(current_user._get_current_object(), remember='remember_token' in request.cookies)
    return jsonify({'success': True})

# --- Public policy, help and account-deletion pages ----------------------------
# Google Play needs a public privacy policy URL and an account-deletion page
# that works without installing the app. Support contacts come from env vars
# so the owner can fill them in on Render without a code change.
POLICY_UPDATED = '23/12/2026'

def _support():
    digits = lambda v: ''.join(ch for ch in (v or '') if ch.isdigit())[-10:]
    return {'name': os.environ.get('SUPPORT_NAME', '').strip(),
            'phone': digits(os.environ.get('SUPPORT_PHONE')),
            'whatsapp': digits(os.environ.get('SUPPORT_WHATSAPP')),
            'email': os.environ.get('SUPPORT_EMAIL', '').strip()}

@app.route('/privacy')
def privacy():
    return render_template('public_page.html', page='privacy', title='Privacy Policy',
                           updated=POLICY_UPDATED, support=_support())

@app.route('/terms')
def terms():
    return render_template('public_page.html', page='terms', title='Terms of Use',
                           updated=POLICY_UPDATED, support=_support())

@app.route('/contact')
def contact():
    return render_template('public_page.html', page='contact', title='Help',
                           support=_support())

def _erase_shop_rows(uid):
    """Remove every row of ONE shop (children before parents: PostgreSQL checks
    foreign keys). The account itself stays. The caller commits."""
    for model in (Notification, Payment, UdharEntry, BillReturn, BillItem, Bill, Customer, ProductPhoto, StockIn, Offer, Product,
                  Staff, NotificationSettings, Expense, SupplierEntry, Supplier, DayClose, SavedOnce):
        model.query.execution_options(joined=True).filter(model.shop_id == uid).delete(synchronize_session=False)

def delete_all_shop_data(user):
    """Erase ONE shop: its account and every row it owns. Other shops on the
    server are untouched (explicit shop_id filter, not only the auto-scope)."""
    uid = user.id
    if BACKUP:
        try:
            BACKUP.forget(shop_key(user))
        except Exception as e:  # BACKUP.tidy removes them later
            app.logger.error(f"Daily copies not deleted yet: {type(e).__name__}")
    enter_shop(user)
    _erase_shop_rows(uid)
    OtpCode.query.filter(OtpCode.phone == user.phone).delete(synchronize_session=False)
    User.query.filter(User.id == uid).delete(synchronize_session=False)
    db.session.commit()

@app.route('/account-deletion', methods=['GET', 'POST'])
def account_deletion():
    """Delete the account and all shop data after password + 'DELETE'."""
    ctx = dict(page='deletion', title='Delete my shop account', support=_support(),
               signed_in=current_user.is_authenticated)
    if request.method == 'GET':
        if current_user.is_authenticated:
            ctx['identifier'] = current_user.phone
        return render_template('public_page.html', **ctx)
    identifier = request.form.get('identifier', '')
    ctx['identifier'] = identifier
    if _rate_limited('delete', request.remote_addr, limit=5, window=900):
        ctx['error'] = 'Too many attempts. Please wait 15 minutes and try again.'
        return render_template('public_page.html', **ctx), 429
    user = _find_user(identifier)
    if user is None or not user.check_password(request.form.get('password') or ''):
        _rate_hit('delete', request.remote_addr)
        ctx['error'] = 'Mobile number or password is wrong.'
        return render_template('public_page.html', **ctx), 401
    if (request.form.get('confirm') or '').strip().upper() != 'DELETE':
        ctx['error'] = 'Please type DELETE in the last box to confirm.'
        return render_template('public_page.html', **ctx), 400
    try:
        logout_user()
        delete_all_shop_data(user)
        app.logger.info("Shop account and data deleted on owner request")
    except Exception as e:
        db.session.rollback()
        app.logger.error(f"Account deletion failed: {e}")
        ctx['error'] = 'Could not delete right now. Please try again or contact us.'
        return render_template('public_page.html', **ctx), 500
    return render_template('public_page.html', **dict(ctx, done=True, signed_in=False))

@app.route('/api/staff-mode/lock', methods=['POST'])
def staff_mode_lock():
    """Turn staff mode on. First time, the owner chooses a 4-6 digit PIN."""
    from flask import session
    data = request.get_json() or {}
    pin = str(data.get('pin') or '').strip()
    user = current_user
    if not user.owner_pin_hash:
        if not (pin.isdigit() and 4 <= len(pin) <= 6):
            return jsonify({'success': False, 'need_pin': True,
                            'error': 'Choose a 4 to 6 digit owner PIN first.'}), 400
        user.owner_pin_hash = generate_password_hash(pin)
        db.session.commit()
    session['staff_mode'] = True
    # The "remember me" cookie would sign the phone back in WITHOUT staff mode
    # as soon as the session cookie is lost (app closed). So it is removed and
    # the session itself is kept for 30 days: losing it now means signed out.
    session.permanent = True
    session['_remember'] = 'clear'
    return jsonify({'success': True})

@app.route('/api/staff-mode/unlock', methods=['POST'])
def staff_mode_unlock():
    from flask import session
    if _rate_limited('pin', current_user.id, limit=5, window=900):
        return jsonify({'success': False, 'error': 'Too many wrong PINs. Please wait 15 minutes.'}), 429
    pin = str((request.get_json() or {}).get('pin') or '').strip()
    if not current_user.owner_pin_hash or not check_password_hash(current_user.owner_pin_hash, pin):
        _rate_hit('pin', current_user.id)
        return jsonify({'success': False, 'error': 'Wrong PIN'}), 400
    sign_in(current_user._get_current_object())
    return jsonify({'success': True})

@app.route('/api/staff-mode/reset-pin', methods=['POST'])
def staff_mode_reset_pin():
    """Forgot the PIN: the account password sets a new one (owner only)."""
    data = request.get_json() or {}
    if staff_mode_on():
        return jsonify({'success': False, 'error': 'Unlock first, or sign out and sign in again.'}), 403
    if _rate_limited('chpw', current_user.id, limit=5, window=900):
        return jsonify({'success': False, 'error': 'Too many attempts. Please wait 15 minutes.'}), 429
    if not current_user.check_password(data.get('password') or ''):
        _rate_hit('chpw', current_user.id)
        return jsonify({'success': False, 'error': 'Password is wrong'}), 400
    pin = str(data.get('pin') or '').strip()
    if not (pin.isdigit() and 4 <= len(pin) <= 6):
        return jsonify({'success': False, 'error': 'PIN must be 4 to 6 digits'}), 400
    current_user.owner_pin_hash = generate_password_hash(pin)
    db.session.commit()
    return jsonify({'success': True})

@app.route('/logout')
def logout():
    from flask import session
    logout_user()
    session.pop('staff_mode', None)
    return redirect(url_for('signin', error='again') if request.args.get('again') else url_for('signin'))

# Database Models
class Customer(ShopScoped, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    phone = db.Column(db.String(15), nullable=False)
    address = db.Column(db.Text)
    email = db.Column(db.String(120))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    client_key = db.Column(db.String(40))  # customer added without internet: sent twice, still one customer
    offers_at = db.Column(db.DateTime)      # said yes to offers on WhatsApp on this day; None = did not
    offer_sent_at = db.Column(db.DateTime)  # WhatsApp was last opened with an offer for this customer
    # Written down twice, now one account (join_customers). This row stays as it was, only out of sight.
    joined_into = db.Column(db.Integer, index=True)  # the customer who has the bills and the udhar now
    joined_at = db.Column(db.DateTime)
    joined_was = db.Column(db.Text)  # on the one who has the account: the own name, number ... from before, JSON
    
    # Relationships
    bills = db.relationship('Bill', backref='customer', lazy=True)
    payments = db.relationship('Payment', backref='customer', lazy=True)
    
    @property
    def balance(self):
        """Udhar still due. Negative = the customer has paid in advance."""
        return udhar_balances([self.id]).get(self.id, 0.0)

    @property
    def outstanding_balance(self):
        return max(self.balance, 0)

class Bill(ShopScoped, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    # Unique inside one shop (a restored backup may carry another shop's numbers).
    __table_args__ = (db.UniqueConstraint('shop_id', 'bill_number', name='uq_bill_shop_number'),)
    bill_number = db.Column(db.String(20), nullable=False, index=True)
    customer_id = db.Column(db.Integer, db.ForeignKey('customer.id'), nullable=True, index=True)
    customer_name = db.Column(db.String(100))  # For cash customers without account
    
    # Bill details
    subtotal = db.Column(db.Float, nullable=False)
    tax_amount = db.Column(db.Float, default=0)
    discount_amount = db.Column(db.Float, default=0)
    total_amount = db.Column(db.Float, nullable=False)
    round_off = db.Column(db.Float)  # paise added or taken to reach whole rupees; None = not rounded
    
    # Payment details
    payment_mode = db.Column(db.String(20), nullable=False)  # cash, online, split, credit
    payment_status = db.Column(db.String(20), default='pending')  # paid, pending, partial, cancelled
    # How the money of this bill was split when it was made. No default on
    # purpose: NULL marks a bill from before Dec 2026 (see _upgrade_old_bills).
    cash_amount = db.Column(db.Float)      # received in cash at the counter
    online_amount = db.Column(db.Float)    # received by UPI / card at the counter
    credit_amount = db.Column(db.Float)    # given on udhar
    credit_paid = db.Column(db.Float)      # part of the udhar paid back since (see settle_udhar)
    joined_from = db.Column(db.Integer)    # came from this customer when two were joined (join_customers)
    tax_inclusive = db.Column(db.Boolean, default=False)  # GST already inside the prices (MRP)
    client_key = db.Column(db.String(40))  # one key per sale: a retry never makes a second bill
    
    # Staff and metadata
    generated_by = db.Column(db.String(100))  # 'Owner', a name of the team, or 'Staff' (staff mode without names)
    by_role = db.Column(db.String(50))  # what that person was on that day (Cashier ...); None for the owner
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    include_dates = db.Column(db.Boolean, default=True)  # Whether to show dates on the receipt
    staff_cut = db.Column(db.Float)  # rupees below the normal price, given in staff mode
    offer_code = db.Column(db.String(12))  # the offer code this customer used (see Offer)
    offer_off = db.Column(db.Float)  # rupees off by a code for the whole bill; a code for one item is in its line
    replaces = db.Column(db.String(20))  # number of the wrong bill that this one was made in place of

    # Relationships
    items = db.relationship('BillItem', backref='bill', lazy=True, cascade='all, delete-orphan', order_by='BillItem.id')

class BillItem(ShopScoped, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    bill_id = db.Column(db.Integer, db.ForeignKey('bill.id'), nullable=False, index=True)
    product_id = db.Column(db.Integer, index=True)  # plain number: the product may be deleted later

    item_name = db.Column(db.String(100), nullable=False)
    quantity = db.Column(db.Float, nullable=False)
    unit_price = db.Column(db.Float, nullable=False)
    total_price = db.Column(db.Float, nullable=False)
    
    # For weight-based items
    weight = db.Column(db.Float)
    price_per_kg = db.Column(db.Float)
    gst_rate = db.Column(db.Float)       # % charged on this line (None = no GST)
    hsn_code = db.Column(db.String(12))
    unit = db.Column(db.String(8))       # 'kg', 'ltr' or 'pcs' (how this line was sold)
    cost_price = db.Column(db.Float)     # buying price per unit ON THE DAY OF SALE (None = not known)
    stock_taken = db.Column(db.Float)    # what really left the stock (less than sold when stock was short)
    mfg_date = db.Column(db.Date)        # printed under the item when the shopkeeper wants dates on the bill
    exp_date = db.Column(db.Date)
    offer_off = db.Column(db.Float)        # rupees off on this line by an offer (part of the bill's discount)
    offer_code = db.Column(db.String(12))  # by this code; None = the offer that everybody gets

class Payment(ShopScoped, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    customer_id = db.Column(db.Integer, db.ForeignKey('customer.id'), nullable=False, index=True)
    bill_id = db.Column(db.Integer, db.ForeignKey('bill.id'), nullable=True)
    is_sale = db.Column(db.Boolean, default=False)  # paid at the counter with a bill, not udhar coming back
    voided_at = db.Column(db.DateTime)              # wrong entry, taken back by the owner (row is kept)
    client_key = db.Column(db.String(40))
    joined_from = db.Column(db.Integer)             # as on Bill

    amount = db.Column(db.Float, nullable=False)
    payment_mode = db.Column(db.String(20), nullable=False)  # cash, online, upi, card
    reference_number = db.Column(db.String(50))  # For online payments
    
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    notes = db.Column(db.Text)

class UdharEntry(ShopScoped, db.Model):
    """Old udhar carried over from the paper copy (not a sale made in the app)."""
    id = db.Column(db.Integer, primary_key=True)
    customer_id = db.Column(db.Integer, db.ForeignKey('customer.id'), nullable=False, index=True)
    amount = db.Column(db.Float, nullable=False)
    note = db.Column(db.String(200))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    voided_at = db.Column(db.DateTime)
    client_key = db.Column(db.String(40))
    joined_from = db.Column(db.Integer)  # as on Bill

class Product(ShopScoped, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False, index=True)
    barcode = db.Column(db.String(50), index=True)
    category = db.Column(db.String(50), index=True)
    
    # Pricing
    price = db.Column(db.Float, nullable=False)
    cost_price = db.Column(db.Float, default=0)  # Purchase/cost price
    price_per_kg = db.Column(db.Float)  # For weight-based items
    is_weight_based = db.Column(db.Boolean, default=False)
    
    # Inventory. Stock is a float because weight-based products (rice, oil,
    # etc.) are stocked and sold in fractional kg/litre quantities.
    stock_quantity = db.Column(db.Float, default=0)
    reorder_level = db.Column(db.Float, default=10)
    expiry_date = db.Column(db.Date)
    gst_rate = db.Column(db.Float)       # % (see GST_RATES); None = use the bill's rate
    hsn_code = db.Column(db.String(12))
    offer_percent = db.Column(db.Float)  # % off for near-expiry stock; None = no offer
    measure = db.Column(db.String(5))    # loose items: 'kg' (default) or 'ltr' (oil, milk...)
    photo = db.Column(db.String(16))     # mark of its picture (table product_photo); None = no picture
    
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow)

class Offer(ShopScoped, db.Model):
    """An offer only for those who have the code (sent on WhatsApp). An offer for
    everybody is Product.offer_percent and needs no code."""
    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(12), nullable=False)
    product_id = db.Column(db.Integer, index=True)  # on this item; None = on the whole bill
    percent = db.Column(db.Float)      # either % off ...
    rupees = db.Column(db.Float)       # ... or rupees off, once per bill
    min_total = db.Column(db.Float)    # only when the item (or the bill) comes to this much; None = always
    ends_on = db.Column(db.Date)       # last day; None = until it is stopped
    stopped_at = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class StockIn(ShopScoped, db.Model):
    """Goods that came in one day ("Stock came"): how many, at which buying
    price, with which date. The shopkeeper sees ONE stock; this remembers what
    came when. An item has rows from its first refill on. Before that its own
    cost_price and expiry_date say everything.

    While an item has goods here, `remaining` adds up to its stock and its
    expiry_date is the first date among them (see the functions below _taken)."""
    id = db.Column(db.Integer, primary_key=True)
    product_id = db.Column(db.Integer, nullable=False, index=True)
    quantity = db.Column(db.Float, nullable=False)
    remaining = db.Column(db.Float, nullable=False)   # still in the shop
    cost_price = db.Column(db.Float)                  # of 1 piece / kg / litre; None = not known
    cost_assumed = db.Column(db.Boolean, default=False)  # no rate was typed: the last one was taken
    opening = db.Column(db.Boolean, default=False)    # already in the shop when the first refill was typed
    expiry_date = db.Column(db.Date)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class ProductPhoto(ShopScoped, db.Model):
    """Small picture of an item, made on the phone (static/js/photo.js). Kept
    apart from Product so that the item lists stay light."""
    id = db.Column(db.Integer, primary_key=True)
    product_id = db.Column(db.Integer, db.ForeignKey('product.id', ondelete='CASCADE'), nullable=False, index=True)
    data = db.Column(db.LargeBinary, nullable=False)

class Staff(ShopScoped, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    role = db.Column(db.String(50), default='Cashier')  # Manager, Cashier, Helper
    phone = db.Column(db.String(15))
    is_active = db.Column(db.Boolean, default=True)
    absent_on = db.Column(db.Date)  # the day this person did not come: not offered on the bills of that day
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class Notification(ShopScoped, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    message = db.Column(db.Text, nullable=False)
    type = db.Column(db.String(50), nullable=False)  # subscription, backup, inventory, payment, system
    priority = db.Column(db.String(20), default='medium')  # low, medium, high, urgent
    is_read = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    
    # Optional references
    customer_id = db.Column(db.Integer, db.ForeignKey('customer.id'), nullable=True)
    bill_id = db.Column(db.Integer, db.ForeignKey('bill.id'), nullable=True)
    product_id = db.Column(db.Integer, db.ForeignKey('product.id'), nullable=True, index=True)

class NotificationSettings(ShopScoped, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    
    # Business alerts settings
    low_stock_alerts = db.Column(db.Boolean, default=True)
    expiry_alerts = db.Column(db.Boolean, default=True)
    daily_summary = db.Column(db.Boolean, default=True)
    udhar_alerts = db.Column(db.Boolean, default=True)
    
    # Customer SMS settings
    credit_purchase_sms = db.Column(db.Boolean, default=True)
    bill_payment_sms = db.Column(db.Boolean, default=True)
    credit_payment_sms = db.Column(db.Boolean, default=True)
    credit_balance_sms = db.Column(db.Boolean, default=True)
    payment_reminder_sms = db.Column(db.Boolean, default=False)
    
    # System notifications
    system_alerts = db.Column(db.Boolean, default=True)
    backup_alerts = db.Column(db.Boolean, default=True)
    subscription_alerts = db.Column(db.Boolean, default=True)
    
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow)

class AppError(db.Model):
    """Something in the app broke, on a phone or on the server. One row per
    place, counted. No names, numbers or amounts: see clean_error."""
    id = db.Column(db.Integer, primary_key=True)
    place = db.Column(db.String(120), nullable=False, unique=True)  # "cart.html:120" or "app.py:900"
    text = db.Column(db.String(160))
    screen = db.Column(db.String(60))
    times = db.Column(db.Integer, default=1)
    first_at = db.Column(db.DateTime, default=datetime.utcnow)
    last_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)

_new_errors = []

def clean_error(value, length):
    """Only what helps to find the fault: no quoted text, no numbers, no names in
    other letters."""
    value = _re.sub(r'"[^"]*"|\'[^\']*\'|“[^”]*”|`[^`]*`', "'..'", str(value or '').split('\n')[0])
    value = _re.sub(r'\S+@\S+|\d+', '#', value)
    return _re.sub(r'[^\x20-\x7e]+', '?', value)[:length]

def record_error(place, text, screen):
    if len(_new_errors) < 50:
        _new_errors.append((place[:120], clean_error(text, 160), clean_error(screen, 60)))

def save_errors():
    """Write down what record_error collected. Never fails itself."""
    if _new_errors:
        db.session.rollback()  # nothing half-done of the request that failed may be saved with it
    while _new_errors:
        place, text, screen = _new_errors.pop(0)
        try:
            row = AppError.query.filter_by(place=place).first()
            if row is None and AppError.query.count() < 500:
                row = AppError(place=place, times=0)
                db.session.add(row)
            if row is not None:
                row.text, row.screen, row.times, row.last_at = text, screen, (row.times or 0) + 1, datetime.utcnow()
            db.session.commit()
        except Exception:
            db.session.rollback()

class _ErrorRecorder(logging.Handler):
    """Everything the server logs as an error is counted too."""
    def emit(self, record):
        place, what = f'{record.filename}:{record.lineno}', record.getMessage()
        if record.exc_info and record.exc_info[0]:  # the place inside the app, not inside Flask
            import traceback
            own = [f for f in traceback.extract_tb(record.exc_info[2]) if f.filename.startswith(app.root_path) and 'site-packages' not in f.filename]
            if own:
                place = f'{os.path.basename(own[-1].filename)}:{own[-1].lineno}'
            what = record.exc_info[0].__name__
        try:
            screen = request.endpoint
        except RuntimeError:
            screen = 'background'
        record_error(place, what, screen)

app.logger.addHandler(_ErrorRecorder(level=logging.ERROR))

@app.route('/api/client-error', methods=['POST'])
def client_error():
    """A screen broke on a phone (static/js/errors.js)."""
    if _rate_limited('err', request.remote_addr, limit=30, window=600) or _rate_limited('err', 'all', limit=300, window=3600):
        return '', 204
    _rate_hit('err', request.remote_addr)
    _rate_hit('err', 'all')
    data = request.get_json(silent=True)
    if isinstance(data, dict):
        name, line = _re.sub(r'[^\w.-]', '', str(data.get('file') or '').split('?')[0].split('/')[-1])[-40:], str(data.get('line') or '')
        screen = _re.sub(r'\d+', '#', str(data.get('screen') or ''))[:60]
        # An error in the page itself has the page's address as its file name.
        place = f"{name if '.js' in name else 'screen ' + (screen or '?')}:{line if line.isdigit() and len(line) < 7 else '?'}"
        record_error(place, data.get('text'), screen)
        app.logger.warning(f"SCREEN ERROR at {place}: {clean_error(data.get('text'), 160)}")
    return '', 204

# --- Khata: expenses, suppliers, day book (galla closing) ----------------------
# Added Nov 2026. New tables only (created automatically by db.create_all()).
class BillReturn(ShopScoped, db.Model):
    """One return against a bill: what was refunded and how (for the galla)."""
    id = db.Column(db.Integer, primary_key=True)
    bill_id = db.Column(db.Integer, db.ForeignKey('bill.id'), nullable=False)
    amount = db.Column(db.Float, nullable=False)          # value of goods returned (incl. GST)
    refund_mode = db.Column(db.String(20))  # cash | upi | udhar (reduces due) | udhar-cash, udhar-upi (paid-back udhar, returned as money: see Payment < 0)
    note = db.Column(db.String(300))
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)

class Expense(ShopScoped, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    category = db.Column(db.String(40), nullable=False, default='Other')
    amount = db.Column(db.Float, nullable=False)
    note = db.Column(db.String(200))
    payment_mode = db.Column(db.String(20), default='cash')  # cash | upi
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)

class Supplier(ShopScoped, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    phone = db.Column(db.String(15))
    is_active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    entries = db.relationship('SupplierEntry', backref='supplier', lazy=True, cascade='all, delete-orphan')

    @property
    def balance(self):
        """What the shop still owes this supplier (purchases - payments)."""
        total = 0.0
        for e in self.entries:
            total += e.amount if e.kind == 'purchase' else -e.amount
        return round(total, 2)

class SupplierEntry(ShopScoped, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    supplier_id = db.Column(db.Integer, db.ForeignKey('supplier.id'), nullable=False)
    kind = db.Column(db.String(10), nullable=False)  # purchase | payment
    amount = db.Column(db.Float, nullable=False)
    note = db.Column(db.String(200))
    payment_mode = db.Column(db.String(20))  # for payments: cash | upi
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)

class DayClose(ShopScoped, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    __table_args__ = (db.UniqueConstraint('shop_id', 'day', name='uq_day_close_shop_day'),)
    day = db.Column(db.Date, nullable=False)
    opening_cash = db.Column(db.Float, default=0)
    counted_cash = db.Column(db.Float)
    note = db.Column(db.String(200))
    closed_at = db.Column(db.DateTime)

# --- Udhar: one place that knows how much each customer owes --------------------
def _live_udhar_payment():
    """Filter: money that came back against udhar (not counter sales, not voided)."""
    return db.and_(Payment.voided_at.is_(None), db.or_(Payment.is_sale.is_(None), Payment.is_sale.is_(False)))

def udhar_balances(customer_ids=None):
    """{customer_id: balance}. udhar on bills + old udhar - money paid back.
    Three grouped queries for the whole shop, however many customers there are."""
    out = {}
    def add(rows, sign):
        for cid, amount in rows:
            out[cid] = out.get(cid, 0.0) + sign * float(amount or 0)
    def scoped(q, col):
        return q.filter(col.in_(customer_ids)) if customer_ids is not None else q
    total = db.func.sum
    add(scoped(db.session.query(Bill.customer_id, total(Bill.credit_amount)).filter(
        Bill.customer_id.isnot(None), Bill.payment_status != 'cancelled'), Bill.customer_id).group_by(Bill.customer_id), 1)
    add(scoped(db.session.query(UdharEntry.customer_id, total(UdharEntry.amount)).filter(
        UdharEntry.voided_at.is_(None)), UdharEntry.customer_id).group_by(UdharEntry.customer_id), 1)
    add(scoped(db.session.query(Payment.customer_id, total(Payment.amount)).filter(
        _live_udhar_payment()), Payment.customer_id).group_by(Payment.customer_id), -1)
    return {cid: round(v, 2) + 0.0 for cid, v in out.items()}

def old_udhar(days=30):
    """{customer_id: what is still owed from more than `days` days ago}. Money that comes
    back always clears the oldest udhar first, so it is taken off the old part."""
    before, total, out = datetime.utcnow() - timedelta(days=days), db.func.sum, {}
    for col, amount, live in ((Bill.customer_id, Bill.credit_amount, (Bill.payment_status != 'cancelled', Bill.created_at < before)),
                              (UdharEntry.customer_id, UdharEntry.amount, (UdharEntry.voided_at.is_(None), UdharEntry.created_at < before)),
                              (Payment.customer_id, -Payment.amount, (_live_udhar_payment(),))):
        for cid, v in db.session.query(col, total(amount)).filter(col.isnot(None), *live).group_by(col):
            out[cid] = out.get(cid, 0.0) + float(v or 0)
    return {cid: round(v, 2) for cid, v in out.items() if v > 0.004}

def hold_udhar(*customer_ids):
    """The udhar of one customer is worked out by one counter at a time: the second one waits
    here and then sees what the first one saved. Always taken before bills and goods, and in
    the same order, so that two counters never wait for each other. Returns the ids it holds."""
    ids = sorted({int(i) for i in customer_ids if str(i or '').isdigit() and len(str(i)) < 10})
    if not ids:
        return set()
    # FOR NO KEY UPDATE: new rows of this customer may still point at it
    return {i for (i,) in db.session.query(Customer.id).filter(Customer.id.in_(ids)).order_by(Customer.id).with_for_update(key_share=True)}

def _customer(customer_id):
    """The customer with this number, also for the old number of one who was joined to
    another: a phone that had no internet, or an open bill, may still send it."""
    if not str(customer_id or '').isdecimal() or len(str(customer_id)) > 9:
        return None
    for _ in range(9):
        row = Customer.query.execution_options(joined=True).filter(Customer.id == int(customer_id)).populate_existing().first()
        if row is None or not row.joined_into:
            return row
        customer_id = row.joined_into

def _try_hold(ids, still=lambda: True):
    """hold_udhar for all of them - or none: joined to another customer while we waited, then
    everything is let go at once. Who keeps one and waits for the next can block two counters."""
    if db.engine.dialect.name != 'postgresql':  # one writer at a time
        return hold_udhar(*ids) >= ids and still()
    spot = db.session.begin_nested()
    if hold_udhar(*ids) >= ids and still():
        spot.commit()
        return True
    spot.rollback()
    return False

def _held(customer):
    """The customer, held until we are done. Joined to another one while we waited: that one."""
    for _ in range(9):
        if customer is None or _try_hold({customer.id}):
            return customer
        customer = _customer(customer.id)

def settle_udhar(customer_id):
    """Match the money paid back with the oldest udhar first, so every bill
    shows honestly whether it is still due, part paid or cleared."""
    db.session.flush()
    hold_udhar(customer_id)
    paid = db.session.query(db.func.sum(Payment.amount)).filter(
        Payment.customer_id == customer_id, _live_udhar_payment()).scalar() or 0
    old = db.session.query(db.func.sum(UdharEntry.amount)).filter(
        UdharEntry.customer_id == customer_id, UdharEntry.voided_at.is_(None)).scalar() or 0
    pool = max(paid - old, 0)
    for bill in Bill.query.filter(Bill.customer_id == customer_id, Bill.payment_status != 'cancelled', db.or_(
            Bill.credit_amount > 0, Bill.payment_status.in_(('pending', 'partial')))).order_by(Bill.created_at, Bill.id).populate_existing():
        take = min(pool, bill.credit_amount or 0)
        pool -= take
        bill.credit_paid = round(take, 2)
        if (bill.credit_amount or 0) - take < 0.01:
            bill.payment_status = 'paid'
        elif take > 0 or (bill.cash_amount or 0) + (bill.online_amount or 0) > 0:
            bill.payment_status = 'partial'
        else:
            bill.payment_status = 'pending'

def bill_due(bill):
    """What is still to be collected on this bill."""
    if bill.payment_status == 'cancelled':
        return 0.0
    return round(max((bill.credit_amount or 0) - (bill.credit_paid or 0), 0), 2)

# --- Profit: buying price of the day of sale, after discount ---------------------
def left_after_offers(subtotal, discount, by_offer):
    """An offer on one item is off that item alone. The rest of the discount (a code for the whole
    bill, the shopkeeper's own) is shared by all lines: this part of each line stays."""
    base = (subtotal or 0) - by_offer
    return (subtotal - (discount or 0)) / base if base > 0.004 else 0

def sale_lines(start, end):
    """Every sold line between two UTC instants with what profit needs (one query),
    each with the part of it that stays after the bill's discount."""
    rows = db.session.query(
        Bill.id, Bill.created_at, Bill.subtotal, Bill.discount_amount, Bill.tax_inclusive,
        BillItem.item_name, BillItem.product_id, BillItem.quantity, BillItem.weight,
        BillItem.total_price, BillItem.cost_price, BillItem.gst_rate, BillItem.unit, BillItem.offer_off
    ).join(BillItem, BillItem.bill_id == Bill.id).filter(
        Bill.created_at >= start, Bill.created_at < end, Bill.payment_status != 'cancelled').all()
    by_offer = {}
    for r in rows:
        by_offer[r.id] = by_offer.get(r.id, 0) + (r.offer_off or 0)
    return [(r, left_after_offers(r.subtotal, r.discount_amount, by_offer[r.id])) for r in rows]

def line_money(row, keep):
    """(sale after offer and discount, profit or None when the buying price is not known)."""
    sale = (row.total_price - (row.offer_off or 0)) * keep
    if not row.cost_price or row.cost_price <= 0:
        return sale, None
    profit = sale - row.cost_price * (row.weight or row.quantity or 0)
    if row.tax_inclusive and row.gst_rate:  # the GST part of the margin is not ours
        profit /= 1 + row.gst_rate / 100
    return sale, profit

EXPENSE_CATEGORIES = ['Rent', 'Electricity', 'Salary', 'Transport', 'Tea / Snacks', 'Packing', 'Repair', 'Other']

def _amount(value, limit=1e8):
    try:
        v = round(float(value), 2)
    except (TypeError, ValueError):
        return None
    return v if 0 < v <= limit else None

def _made_at(data):
    """When this entry was really made. Entries written without internet reach
    us later with their age in seconds, so a wrong clock on the phone does not
    matter. Anything not believable counts as made now."""
    try:
        age = float(data.get('age_seconds') or 0)
    except (TypeError, ValueError):
        age = 0
    return datetime.utcnow() - timedelta(seconds=age if 0 < age <= 60 * 86400 else 0)

def _day_arg():
    raw = (request.args.get('day') or '').strip()
    return (_parse_date(raw) if raw and raw != 'today' else None) or ist_today()

def _day_range(day):
    start = ist_day_start_utc(day)
    return start, start + timedelta(days=1)

@app.route('/khata')
def khata_page():
    return render_template('khata.html', expense_categories=EXPENSE_CATEGORIES)

@app.route('/api/expenses', methods=['GET', 'POST'])
@once
def expenses_api():
    if request.method == 'POST':
        data = request.get_json() or {}
        amount = _amount(data.get('amount'))
        if amount is None:
            return jsonify({'success': False, 'error': 'Enter the amount spent'}), 400
        category = (data.get('category') or 'Other').strip()[:40] or 'Other'
        mode = data.get('payment_mode') if data.get('payment_mode') in ('cash', 'upi') else 'cash'
        e = Expense(category=category, amount=amount, note=(data.get('note') or '').strip()[:200] or None,
                    payment_mode=mode, created_at=_made_at(data))
        db.session.add(e)
        db.session.commit()
        return jsonify({'success': True, 'id': e.id}), 201
    day = _day_arg()
    month = request.args.get('month') == '1'
    if month:
        start = ist_day_start_utc(day.replace(day=1))
        end = ist_day_start_utc(day) + timedelta(days=1)
    else:
        start, end = _day_range(day)
    rows = Expense.query.filter(Expense.created_at >= start, Expense.created_at < end) \
        .order_by(Expense.created_at.desc()).all()
    by_cat = {}
    for e in rows:
        by_cat[e.category] = round(by_cat.get(e.category, 0) + e.amount, 2)
    return jsonify({'expenses': [{'id': e.id, 'category': e.category, 'amount': e.amount, 'note': e.note,
                                  'payment_mode': e.payment_mode, 'created_at': utc_iso(e.created_at)} for e in rows],
                    'total': round(sum(e.amount for e in rows), 2), 'by_category': by_cat})

@app.route('/api/expenses/<int:expense_id>', methods=['DELETE'])
def expense_delete(expense_id):
    e = db.session.get(Expense, expense_id)
    if not e:
        return jsonify({'success': False, 'error': 'Not found'}), 404
    db.session.delete(e)
    db.session.commit()
    return jsonify({'success': True})

@app.route('/api/suppliers', methods=['GET', 'POST'])
@once
def suppliers_api():
    if request.method == 'POST':
        data = request.get_json() or {}
        name = (data.get('name') or '').strip()[:100]
        if not name:
            return jsonify({'success': False, 'error': 'Supplier name is required'}), 400
        phone = None
        if (data.get('phone') or '').strip():
            phone = _clean_mobile(data.get('phone'))
            if not phone:
                return jsonify({'success': False, 'error': 'Enter a valid 10-digit mobile number'}), 400
        if Supplier.query.filter(db.func.lower(Supplier.name) == name.lower(), Supplier.is_active.is_(True)).first():
            return jsonify({'success': False, 'error': 'A supplier with this name already exists'}), 409
        s = Supplier(name=name, phone=phone)
        db.session.add(s)
        db.session.commit()
        return jsonify({'success': True, 'id': s.id}), 201
    rows = Supplier.query.filter_by(is_active=True).order_by(Supplier.name).all()
    out = [{'id': s.id, 'name': s.name, 'phone': s.phone, 'balance': s.balance} for s in rows]
    return jsonify({'suppliers': out, 'total_due': round(sum(max(x['balance'], 0) for x in out), 2)})

@app.route('/api/suppliers/<int:supplier_id>', methods=['GET', 'DELETE'])
def supplier_detail(supplier_id):
    s = db.session.get(Supplier, supplier_id)
    if not s or not s.is_active:
        return jsonify({'success': False, 'error': 'Supplier not found'}), 404
    if request.method == 'DELETE':
        if abs(s.balance) > 0.5:
            return jsonify({'success': False, 'error': 'Clear the balance before removing this supplier'}), 400
        s.is_active = False
        db.session.commit()
        return jsonify({'success': True})
    entries = sorted(s.entries, key=lambda e: e.created_at, reverse=True)
    return jsonify({'id': s.id, 'name': s.name, 'phone': s.phone, 'balance': s.balance,
                    'entries': [{'id': e.id, 'kind': e.kind, 'amount': e.amount, 'note': e.note,
                                 'payment_mode': e.payment_mode, 'created_at': utc_iso(e.created_at)} for e in entries]})

@app.route('/api/suppliers/<int:supplier_id>/entries', methods=['POST'])
@once
def supplier_entry(supplier_id):
    s = db.session.get(Supplier, supplier_id)
    if not s or not s.is_active:
        return jsonify({'success': False, 'error': 'Supplier not found'}), 404
    data = request.get_json() or {}
    kind = data.get('kind')
    if kind not in ('purchase', 'payment'):
        return jsonify({'success': False, 'error': 'Choose purchase or payment'}), 400
    amount = _amount(data.get('amount'))
    if amount is None:
        return jsonify({'success': False, 'error': 'Enter the amount'}), 400
    mode = (data.get('payment_mode') if data.get('payment_mode') in ('cash', 'upi') else 'cash') if kind == 'payment' else None
    db.session.add(SupplierEntry(supplier_id=s.id, kind=kind, amount=amount, payment_mode=mode,
                                 note=(data.get('note') or '').strip()[:200] or None))
    db.session.commit()
    return jsonify({'success': True, 'balance': s.balance}), 201

@app.route('/api/suppliers/<int:supplier_id>/entries/<int:entry_id>', methods=['DELETE'])
def supplier_entry_delete(supplier_id, entry_id):
    """A wrong entry is taken away, the same as a wrong expense."""
    e = SupplierEntry.query.filter_by(id=entry_id, supplier_id=supplier_id).first()
    if not e:
        return jsonify({'success': False, 'error': 'Not found'}), 404
    db.session.delete(e)
    db.session.commit()
    s = db.session.get(Supplier, supplier_id)
    db.session.refresh(s)
    return jsonify({'success': True, 'balance': s.balance})

def _daybook(day):
    """Money in / out for one IST day and the cash that should be in the galla."""
    start, end = _day_range(day)
    bills = Bill.query.filter(Bill.created_at >= start, Bill.created_at < end).all()
    live = [b for b in bills if b.payment_status != 'cancelled']
    cash_sales = sum(b.cash_amount or 0 for b in bills)
    online_sales = sum(b.online_amount or 0 for b in bills)
    udhar_given = sum(b.credit_amount or 0 for b in live)
    # Udhar collections = payments not tied to a paid cash/online sale
    pays = Payment.query.filter(Payment.created_at >= start, Payment.created_at < end, _live_udhar_payment()).all()
    udhar_cash = sum(p.amount for p in pays if p.payment_mode == 'cash')
    udhar_online = sum(p.amount for p in pays if p.payment_mode != 'cash')
    exps = Expense.query.filter(Expense.created_at >= start, Expense.created_at < end).all()
    exp_cash = sum(e.amount for e in exps if e.payment_mode == 'cash')
    exp_online = sum(e.amount for e in exps if e.payment_mode != 'cash')
    sups = SupplierEntry.query.filter(SupplierEntry.created_at >= start, SupplierEntry.created_at < end,
                                      SupplierEntry.kind == 'payment').all()
    sup_cash = sum(e.amount for e in sups if e.payment_mode == 'cash')
    sup_online = sum(e.amount for e in sups if e.payment_mode != 'cash')
    close = DayClose.query.filter_by(day=day).first()
    opening = close.opening_cash if close and close.opening_cash is not None else 0
    if not close:  # carry yesterday's counted cash forward as today's opening
        prev = DayClose.query.filter(DayClose.day < day, DayClose.counted_cash.isnot(None)) \
            .order_by(DayClose.day.desc()).first()
        if prev:
            opening = prev.counted_cash
    rets = BillReturn.query.filter(BillReturn.created_at >= start, BillReturn.created_at < end).all()
    refund_cash = sum(x.amount for x in rets if x.refund_mode == 'cash')
    refund_online = sum(x.amount for x in rets if x.refund_mode == 'upi')
    # Money given back for a bill of the SAME day just makes that day's sale
    # smaller; for an older bill it is shown as its own line (cash going out).
    todays = {b.id for b in bills}
    old_refund_cash = sum(x.amount for x in rets if x.refund_mode == 'cash' and x.bill_id not in todays)
    old_refund_online = sum(x.amount for x in rets if x.refund_mode == 'upi' and x.bill_id not in todays)
    cash_sales -= refund_cash - old_refund_cash
    online_sales -= refund_online - old_refund_online
    expected = opening + cash_sales + udhar_cash - exp_cash - sup_cash - old_refund_cash
    r = lambda v: round(v or 0, 2)
    return {
        'day': day.strftime('%Y-%m-%d'), 'day_label': day.strftime('%d/%m/%Y'), 'bill_count': len(live),
        'opening_cash': r(opening), 'cash_sales': r(cash_sales), 'online_sales': r(online_sales),
        'udhar_given': r(udhar_given), 'udhar_collected_cash': r(udhar_cash), 'udhar_collected_online': r(udhar_online),
        'expenses_cash': r(exp_cash), 'expenses_online': r(exp_online),
        'supplier_paid_cash': r(sup_cash), 'supplier_paid_online': r(sup_online),
        'refunds_cash': r(refund_cash), 'refunds_online': r(refund_online), 'old_bill_refunds_cash': r(old_refund_cash),
        'total_sales': r(cash_sales + online_sales + udhar_given),
        'online_received': r(online_sales + udhar_online - old_refund_online),
        'expected_cash': r(expected),
        'counted_cash': close.counted_cash if close else None,
        'difference': r(close.counted_cash - expected) if close and close.counted_cash is not None else None,
        'note': close.note if close else None,
        'closed_at': utc_iso(close.closed_at) if close and close.closed_at else None,
    }

@app.route('/api/daybook', methods=['GET'])
def daybook_api():
    return jsonify(_daybook(_day_arg()))

@app.route('/api/daybook/close', methods=['POST'])
def daybook_close():
    """Save opening cash and/or the cash counted at closing for a day."""
    data = request.get_json() or {}
    day = _parse_date(data.get('day')) or ist_today()
    if day > ist_today():
        return jsonify({'success': False, 'error': 'Cannot close a future day'}), 400
    close = DayClose.query.filter_by(day=day).first()
    if not close:
        close = DayClose(day=day, opening_cash=_daybook(day)['opening_cash'])
        db.session.add(close)
    try:
        if data.get('opening_cash') is not None:
            v = float(data['opening_cash'])
            if not (0 <= v <= 1e8):
                raise ValueError
            close.opening_cash = round(v, 2)
        if data.get('counted_cash') is not None:
            v = float(data['counted_cash'])
            if not (0 <= v <= 1e8):
                raise ValueError
            close.counted_cash = round(v, 2)
            close.closed_at = datetime.utcnow()
    except (TypeError, ValueError):
        db.session.rollback()
        return jsonify({'success': False, 'error': 'Enter a valid amount'}), 400
    if 'note' in data:
        close.note = (data.get('note') or '').strip()[:200] or None
    db.session.commit()
    return jsonify(dict(_daybook(day), success=True))

# Notification helper functions
# --- Alerts (bell) --------------------------------------------------------------
def get_notification_settings():
    """This shop's alert switches (created on first use)."""
    settings = NotificationSettings.query.first()
    if not settings:
        settings = NotificationSettings()
        db.session.add(settings)
        db.session.commit()
    return settings

def _qty_text(product):
    return f"{product.stock_quantity or 0:g} {product_unit(product)}"

def check_low_stock(product_ids=None):
    """One alert per product that is running out. It is not repeated after the
    owner has read it; it goes away by itself when the product is refilled."""
    if not get_notification_settings().low_stock_alerts:
        return
    low = Product.stock_quantity <= Product.reorder_level
    alerts = Notification.query.filter(Notification.type == 'inventory', Notification.product_id.isnot(None))
    if product_ids is not None:
        if not product_ids:
            return
        low = db.and_(low, Product.id.in_(product_ids))
        alerts = alerts.filter(Notification.product_id.in_(product_ids))
    products = {p.id: p for p in Product.query.filter(low)}
    known, changed = set(), False
    for alert in alerts.all():
        if alert.product_id in products and alert.product_id not in known:
            known.add(alert.product_id)
        else:  # refilled (or a repeated alert from an older version)
            db.session.delete(alert)
            changed = True
    for pid, p in products.items():
        if pid not in known:
            db.session.add(Notification(title=p.name, message=_qty_text(p), type='inventory', product_id=pid,
                                        priority='urgent' if (p.stock_quantity or 0) <= 0 else 'high'))
            changed = True
    if changed:
        db.session.commit()

def check_expiring_products():
    """One summary per day while something is expired or about to expire."""
    if not get_notification_settings().expiry_alerts:
        return
    today = ist_today()
    expired = Product.query.filter(Product.expiry_date < today, Product.stock_quantity > 0).count()
    soon = Product.query.filter(Product.expiry_date.between(today, today + timedelta(days=7)), Product.stock_quantity > 0).count()
    old = Notification.query.filter(Notification.type == 'expiry').all()
    todays = [n for n in old if n.created_at and n.created_at >= ist_day_start_utc(today)]
    keep = todays[0] if todays and (expired or soon) else None
    stale = [n for n in old if n is not keep]
    for n in stale:
        db.session.delete(n)
    title = f"{expired} expired, {soon} expiring within 7 days"
    if keep is None and (expired or soon):
        db.session.add(Notification(title=title, message='', type='expiry', priority='urgent' if expired else 'high'))
    elif keep is None and not stale:
        return
    db.session.commit()

SHOP_MODELS = (Customer, Bill, BillItem, Payment, UdharEntry, Product, StockIn, Offer, Staff, Notification, NotificationSettings,
               BillReturn, Expense, Supplier, SupplierEntry, DayClose)

def _ensure_schema_columns():
    """Add any model columns that are missing from already-existing tables.

    db.create_all() only creates missing *tables*; it never alters an existing
    table. A database made by an older release therefore keeps its old shape
    and every query on a new column fails. This only ever ADDS columns:
    nothing is changed or removed.
    """
    from sqlalchemy import inspect as sa_inspect, text
    inspector = sa_inspect(db.engine)
    dialect = db.engine.dialect
    for table_name, table in db.metadata.tables.items():
        if not inspector.has_table(table_name):
            continue
        existing = {c['name'] for c in inspector.get_columns(table_name)}
        for col in table.columns:
            if col.name in existing:
                continue
            try:
                coltype = col.type.compile(dialect=dialect)
                clause = ""
                default = getattr(col, 'default', None)
                if default is not None and getattr(default, 'arg', None) is not None and not callable(default.arg):
                    d = default.arg
                    if isinstance(d, bool):
                        clause = f" DEFAULT {'true' if d else 'false'}" if dialect.name == 'postgresql' else f" DEFAULT {int(d)}"
                    elif isinstance(d, (int, float)):
                        clause = f" DEFAULT {d}"
                    elif isinstance(d, str):
                        clause = " DEFAULT '" + d.replace("'", "''") + "'"
                db.session.execute(text(
                    f'ALTER TABLE "{table_name}" ADD COLUMN {col.name} {coltype}{clause}'
                ))
                db.session.commit()
                app.logger.info(f"Schema migration: added {table_name}.{col.name}")
            except Exception as col_error:
                db.session.rollback()
                app.logger.warning(f"Schema migration skipped {table_name}.{col.name}: {col_error}")


def claim_unowned_rows(shop_id):
    """Give rows that have no shop yet (data from the single-shop days) to shop_id."""
    from sqlalchemy import text as _text
    for model in SHOP_MODELS:
        db.session.execute(_text(f'UPDATE "{model.__tablename__}" SET shop_id = :s WHERE shop_id IS NULL'), {'s': shop_id})
    db.session.commit()

def _shop_migrations():
    """Indexes older databases do not have yet, and rules that were once per
    server but are now per shop (bill number, one day-closing per day)."""
    from sqlalchemy import text as _text
    def run(*statements):
        try:
            for st in statements:
                db.session.execute(_text(st))
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            app.logger.warning(f"Index migration skipped: {type(e).__name__}: {e}")
    for table in db.metadata.sorted_tables:
        for idx in table.indexes:
            run(f'CREATE {"UNIQUE " if idx.unique else ""}INDEX IF NOT EXISTS {idx.name} '
                f'ON "{table.name}" ({", ".join(c.name for c in idx.columns)})')
    if db.engine.dialect.name == 'postgresql':
        run('ALTER TABLE day_close DROP CONSTRAINT IF EXISTS day_close_day_key',
            'CREATE UNIQUE INDEX IF NOT EXISTS uq_day_close_shop_day ON day_close (shop_id, day)')
        run('CREATE UNIQUE INDEX IF NOT EXISTS uq_bill_shop_number ON bill (shop_id, bill_number)',
            'ALTER TABLE bill DROP CONSTRAINT IF EXISTS bill_bill_number_key')
    for table in ('bill', 'payment', 'udhar_entry', 'customer'):
        run(f'CREATE UNIQUE INDEX IF NOT EXISTS uq_{table}_client_key ON "{table}" (shop_id, client_key)')

def _upgrade_old_bills():
    """Fill in the money columns on bills made before Dec 2026.

    Only touches bills whose credit_amount is still empty, so it is safe to
    run any number of times. No old number is changed: received and udhar
    amounts are worked out from the bill's own mode, status and returns.
    Used at start-up and after restoring an old backup."""
    todo = [i for (i,) in db.session.query(Bill.id).filter(Bill.credit_amount.is_(None)).order_by(Bill.id)]
    if not todo:
        return 0
    by_name = {(p.shop_id, p.name.strip().lower()): p for p in db.session.query(
        Product.id, Product.shop_id, Product.name, Product.cost_price).order_by(Product.id.desc())}
    customers = set()
    for n in range(0, len(todo), 500):
        ids = todo[n:n + 500]
        refunded = {}
        for ret in BillReturn.query.filter(BillReturn.bill_id.in_(ids), BillReturn.refund_mode != 'udhar'):
            refunded[ret.bill_id] = refunded.get(ret.bill_id, 0) + ret.amount
        due = set()
        for bill in Bill.query.options(selectinload(Bill.items)).filter(Bill.id.in_(ids)):
            unpaid = bill.payment_status in ('pending', 'partial')
            received = round((bill.total_amount if bill.payment_status == 'paid' else 0) + refunded.get(bill.id, 0), 2)
            in_cash = bill.payment_mode == 'cash'
            bill.cash_amount, bill.online_amount = (received, 0) if in_cash else (0, received)
            bill.credit_amount, bill.credit_paid = (bill.total_amount if unpaid else 0), 0
            if unpaid:
                due.add(bill.id)
            if bill.customer_id:
                customers.add(bill.customer_id)
            for item in bill.items:
                p = by_name.get((bill.shop_id, (item.item_name or '').strip().lower()))
                if p is not None and item.product_id is None:
                    item.product_id = p.id
                    item.cost_price = p.cost_price or None
        for pay in Payment.query.filter(Payment.bill_id.in_(ids)):
            pay.is_sale = pay.bill_id not in due
        db.session.commit()
    for cid in sorted(customers):
        settle_udhar(cid)
    db.session.commit()
    app.logger.info(f"Upgraded {len(todo)} older bills")
    return len(todo)

# Initialize database tables once at startup.
# Gunicorn starts 2 workers at the same time; on PostgreSQL an advisory lock
# makes them run this set-up one after the other (otherwise both try to create
# the same tables and one fails with "duplicate key ... pg_type").
_init_lock = None
try:
    if database_url and database_url.startswith("postgresql"):
        from sqlalchemy import create_engine as _ce, text as _lt
        _init_lock = _ce(database_url, connect_args={"connect_timeout": 10}).connect()
        _init_lock.execute(_lt("SELECT pg_advisory_lock(727274)"))
except Exception as lock_error:
    _init_lock = None
    app.logger.warning(f"Start-up lock not taken: {lock_error}")
try:
    with app.app_context():
        db.create_all()
        _ensure_schema_columns()
        _shop_migrations()

        # Clear the fake alarms older releases created (see get_notifications).
        try:
            Notification.query.filter(
                Notification.is_read.is_(False),
                Notification.title.in_(['Subscription Expiring Soon', 'Enable Data Backup'])
            ).delete(synchronize_session=False)
            db.session.commit()
        except Exception as cleanup_error:
            db.session.rollback()
            app.logger.warning(f"Fake-notification cleanup skipped: {cleanup_error}")

        # Shops are separate now: rows from before that change belong to the
        # first shop. No automatic demo data any more - a new shop starts
        # empty (Home offers "Try with sample data").
        try:
            first = User.query.order_by(User.id).first()
            if first:
                claim_unowned_rows(first.id)
        except Exception as claim_error:
            db.session.rollback()
            app.logger.warning(f"Assigning old rows to the first shop skipped: {claim_error}")
        _upgrade_old_bills()
        app.logger.info("Database initialized successfully")
except Exception as e:
    app.logger.error(f"Database initialization failed: {e}")
finally:
    if _init_lock is not None:
        try:
            from sqlalchemy import text as _lt
            _init_lock.execute(_lt("SELECT pg_advisory_unlock(727274)"))
            _init_lock.close()
        except Exception:
            pass

@app.route('/')
def index():
    """App start: signed-in shops go straight to Home (like a native app);
    everyone else sees the welcome screen with Create account / Sign in."""
    if current_user.is_authenticated:
        return redirect(url_for('dashboard'))
    return render_template('splash.html')

@app.route('/pricing')
def pricing():
    """Pricing page is switched off until real prices and a Play-compliant
    payment route are decided (audit D3); templates/index.html is kept."""
    return redirect(url_for('signin'))

@app.route('/splash')
def splash():
    """Serve the splash screen page"""
    return render_template('splash.html')

@app.route('/signup')
def signup():
    """Serve the signup page"""
    return render_template('signup.html')

@app.route('/signin')
@app.route('/login')
def signin():
    """Serve the signin page"""
    return render_template('signin.html')

@app.route('/dashboard')
def dashboard():
    """Serve the main dashboard page"""
    return render_template('dashboard.html')

@app.route('/cart')
def cart():
    """Serve the cart/billing page"""
    return render_template('cart.html')

@app.route('/inventory')
def inventory():
    """Serve the inventory management page"""
    return render_template('inventory.html')

@app.route('/ready-items')
def ready_items():
    """Common kirana items to pick from (static/js/ready-list.js)."""
    return render_template('ready_items.html')

@app.route('/add-item')
def add_item():
    """Serve the add new item page"""
    return render_template('add_item.html')

@app.route('/profile')
def profile():
    """Serve the user profile page"""
    return render_template('profile.html')

@app.route('/product-details')
def product_details():
    """Serve the product details page"""
    return render_template('product.html')

@app.route('/product-details-weight')
def product_details_weight():
    """Serve the weight-based product details page"""
    return render_template('product.html')

@app.route('/customer-ledger')
def customer_ledger():
    """Serve the customer ledger page"""
    return render_template('udhar.html')

@app.route('/notifications')
def notifications():
    """Serve the notifications page"""
    return render_template('notifications.html')

@app.route('/receipt')
def receipt():
    """Serve the receipt page"""
    return render_template('receipt.html')

@app.route('/bill-generate')
def bill_generate():
    """Old duplicate checkout page with hard-coded demo items, a fake shop
    name and GSTIN that could be billed for real. The cart (/cart) is the
    real checkout, so send people there."""
    return redirect(url_for('cart'))

@app.route('/low-stock')
def low_stock():
    """Serve the low stock alert page"""
    return render_template('low_stock.html')

@app.route('/expiry-alert')
def expiry_alert():
    """Serve the expiry alert page"""
    return render_template('expiry_alert.html')

@app.route('/offers')
def offers_page():
    """Offers: what, and to whom on WhatsApp"""
    return render_template('offers.html')

@app.route('/pending-credits')
def pending_credits():
    """Serve the pending credits page"""
    return render_template('udhar.html')

@app.route('/sales-report')
def sales_report():
    """Serve the sales report page"""
    return render_template('sales_report.html')

@app.route('/settings')
def settings():
    """The old Settings page was not linked from anywhere and almost every
    control on it was fake (buttons only logged to the console). Profile is
    the real settings screen (notifications, language, password, account)."""
    return redirect(url_for('profile'))

@app.route('/refill-stock')
def refill_stock():
    """Serve the refill stock page"""
    return render_template('refill.html')

@app.route('/refill-stock-weight')
def refill_stock_weight():
    """Serve the weight-based refill stock page"""
    return render_template('refill.html')

@app.route('/staff')
def staff():
    """Serve the staff management page"""
    return render_template('staff.html')

# API Endpoints for Customer Management and Billing

@app.route('/api/products')
def get_products():
    """Get all products for inventory display"""
    query = Product.query

    # Exact barcode lookup (used by the scanner flows). Returns at most one product.
    barcode = request.args.get('barcode', '').strip()
    if barcode:
        product = query.filter(Product.barcode == barcode).first()
        return jsonify({'products': [_product_to_dict(product)] if product else []})

    # Optional name/category search and pagination. Without parameters the
    # response is the full list, exactly as before, so existing pages keep working.
    q = request.args.get('q', '').strip()
    if q:
        query = query.filter(db.or_(
            Product.name.ilike(f'%{q}%'),
            Product.category.ilike(f'%{q}%'),
            Product.barcode == q
        ))
    query = query.order_by(Product.name)

    page = request.args.get('page', type=int)
    if page:
        per_page = min(request.args.get('per_page', 50, type=int), 200)
        pagination = query.paginate(page=page, per_page=per_page, error_out=False)
        return jsonify({
            'products': [_product_to_dict(p) for p in pagination.items],
            'total': pagination.total,
            'page': pagination.page,
            'pages': pagination.pages
        })

    # On how many bills of the last 60 days: the bill screen offers these first.
    sold = dict(db.session.query(BillItem.product_id, db.func.count(db.distinct(BillItem.bill_id)))
                .join(Bill, Bill.id == BillItem.bill_id)
                .filter(Bill.created_at >= datetime.utcnow() - timedelta(days=60), Bill.payment_status != 'cancelled',
                        BillItem.product_id.isnot(None)).group_by(BillItem.product_id).all())
    first = db.select(db.func.sum(StockIn.remaining)).where(
        StockIn.product_id == Product.id, StockIn.remaining > 0,
        db.or_(StockIn.expiry_date == Product.expiry_date, StockIn.expiry_date < ist_today())).correlate(Product).scalar_subquery()
    return jsonify({'products': [dict(_product_to_dict(p, n), sold=sold.get(p.id, 0)) for p, n in query.add_columns(first).all()],
                    'worth': None if q or staff_mode_on() else goods_worth()})

def _parse_date(value):
    """Parse a date string in ISO (YYYY-MM-DD) or DD/MM/YYYY format."""
    if not value:
        return None
    for fmt in ('%Y-%m-%d', '%d/%m/%Y'):
        try:
            day = datetime.strptime(str(value), fmt).date()
            return day if 2000 <= day.year <= 2099 else None
        except ValueError:
            continue
    return None

def _measure(value):
    """'ltr' for liquids sold loose, else 'kg'. Accepts ltr/litre/l/ml and kg/g."""
    v = str(value or '').strip().lower()
    return 'ltr' if v in ('ltr', 'litre', 'liter', 'l', 'ml', 'ltr_ml') else 'kg'

def product_unit(p):
    """Display unit: 'Ltr' / 'kg' for loose items, 'Piece' otherwise."""
    if not p.is_weight_based:
        return 'Piece'
    return 'Ltr' if p.measure == 'ltr' else 'kg'

# Slabs since 22 Sep 2025: 0, 5, 18, 40 (3 for gold). 12 and 28 stay valid for
# products and bills saved before that day.
GST_RATES = (0, 3, 5, 12, 18, 28, 40)

def _gst_rate(value):
    """GST % for a product: one of the legal slabs, or None when not set."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v if v in GST_RATES else None

def _bill_gst_rate(value):
    """GST % of a bill line. Typed by the shopkeeper, so a new government rate
    works at once: any number from 0 to 100, or None."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return round(v, 2) if 0 <= v <= 100 else None

def _product_to_dict(product, expiry_quantity=None):
    is_low_stock = (product.stock_quantity or 0) <= (product.reorder_level or 0)
    is_expired = bool(product.expiry_date and product.expiry_date < ist_today())
    sell = (product.price_per_kg or product.price) if product.is_weight_based else product.price
    return {
        'id': str(product.id),
        'name': product.name,
        'barcode': product.barcode,
        'category': product.category or 'general',
        'price': product.price,
        'cost_price': None if staff_mode_on() else product.cost_price,
        'price_per_kg': product.price_per_kg,
        'sell_price': sell,
        'loss': bool(product.cost_price and sell and product.cost_price > sell and not staff_mode_on()),
        'is_weight_based': product.is_weight_based,
        'stock_quantity': product.stock_quantity,
        'reorder_level': product.reorder_level,
        'expiry_date': product.expiry_date.strftime('%d/%m/%Y') if product.expiry_date else None,
        # How many of the stock have this date; None = all of them.
        'expiry_quantity': round(expiry_quantity, 3) if expiry_quantity and expiry_quantity < (product.stock_quantity or 0) - 1e-6 else None,
        'is_low_stock': is_low_stock,
        'is_expired': is_expired,
        'gst_rate': product.gst_rate,
        'hsn_code': product.hsn_code,
        'offer_percent': None if is_expired else product.offer_percent,
        'measure': (product.measure or 'kg') if product.is_weight_based else None,
        'unit': product_unit(product),
        'photo': f'/api/products/{product.id}/photo?v={product.photo}' if product.photo else None
    }

class BadInput(ValueError):
    """Something the shopkeeper typed is not usable; the text is shown to them."""

def _number(data, field, label, limit=1e7):
    """A typed number that is 0 or more, or None when the box is empty."""
    raw = data.get(field)
    if raw is None or str(raw).strip() == '':
        return None
    try:
        v = float(raw)
    except (TypeError, ValueError):
        raise BadInput(f'{label} must be a number')
    if v != v or v < 0 or v > limit:
        raise BadInput(f'{label} is not valid')
    return v

def _clean_barcode(value):
    return ''.join(str(value or '').split())[:50] or None

def _same_product(name=None, barcode=None, skip_id=None):
    """Another product of this shop with the same barcode or the same name."""
    for kind, rule in (('barcode', Product.barcode == barcode if barcode else None),
                       ('name', db.func.lower(Product.name) == name.lower() if name else None)):
        if rule is not None:
            q = Product.query.filter(rule)
            other = (q.filter(Product.id != skip_id) if skip_id else q).order_by(Product.id).first()
            if other:
                return jsonify({'success': False, 'duplicate': kind, 'existing': _product_to_dict(other),
                                'error': f'{other.name} already has this barcode' if kind == 'barcode'
                                         else f'{other.name} is already in your stock'}), 409
    return None

def _set_sell_price(product, price):
    """Loose goods keep the same rate in both price columns."""
    product.price = price
    product.price_per_kg = price if product.is_weight_based else None

@app.route('/api/products', methods=['POST'])
@once
def create_product():
    """Create a new product (used by the Add Item page)."""
    data = request.get_json(silent=True) or {}
    try:
        name = (data.get('name') or '').strip()[:100]
        if not name:
            raise BadInput('Product name is required')
        price = _number(data, 'price', 'Selling price')
        if not price:
            raise BadInput('Selling price must be greater than 0')
        cost = _number(data, 'cost_price', 'Buying price')
        stock = _number(data, 'stock_quantity', 'Stock')
        reorder = _number(data, 'reorder_level', 'Low-stock number')
    except BadInput as e:
        return jsonify({'success': False, 'error': str(e)}), 400
    barcode = _clean_barcode(data.get('barcode'))
    clash = _same_product(None if data.get('allow_duplicate') else name, barcode)
    if clash:
        return clash
    try:
        loose = bool(data.get('is_weight_based'))
        product = Product(
            name=name, barcode=barcode, category=(data.get('category') or 'general').strip().lower()[:50],
            is_weight_based=loose, cost_price=cost or 0, stock_quantity=stock or 0,
            reorder_level=10 if reorder is None else reorder, expiry_date=_parse_date(data.get('expiry_date')),
            measure=_measure(data.get('measure') or data.get('unit')) if loose else None,
            gst_rate=_gst_rate(data.get('gst_rate')), hsn_code=(str(data.get('hsn_code') or '').strip()[:12] or None))
        _set_sell_price(product, price)
        db.session.add(product)
        db.session.commit()
        return jsonify({'success': True, 'product': _product_to_dict(product)}), 201
    except Exception as e:
        db.session.rollback()
        app.logger.error(f"Error creating product: {type(e).__name__}: {e}")
        return jsonify({'success': False, 'error': 'Failed to create product'}), 500

@app.route('/api/products/bulk', methods=['POST'])
@once
def create_products_from_list():
    """Items picked from the ready list: all are saved, or none. Names already
    in the stock are left alone (nothing of an existing item changes)."""
    items = (request.get_json(silent=True) or {}).get('items')
    if not isinstance(items, list) or not 0 < len(items) <= 300:
        return jsonify({'success': False, 'error': 'Choose at least one item'}), 400
    have = {n.strip().lower() for (n,) in db.session.query(Product.name)}
    added = 0
    try:
        for it in items:
            name = str(it.get('name') or '').strip()[:100]
            price = _number(it, 'price', 'Selling price')
            if not name or not price:
                raise BadInput('Selling price must be greater than 0')
            if name.lower() in have:
                continue
            have.add(name.lower())
            loose = bool(it.get('is_weight_based'))
            product = Product(name=name, category=str(it.get('category') or 'general').strip().lower()[:50], is_weight_based=loose,
                              cost_price=0, stock_quantity=_number(it, 'stock_quantity', 'Stock') or 0, reorder_level=5,
                              measure=_measure(it.get('measure')) if loose else None)
            _set_sell_price(product, price)
            db.session.add(product)
            added += 1
        db.session.commit()
        return jsonify({'success': True, 'added': added, 'skipped': len(items) - added}), 201
    except (BadInput, AttributeError) as e:
        db.session.rollback()
        return jsonify({'success': False, 'error': str(e) if isinstance(e, BadInput) else 'Choose at least one item'}), 400
    except Exception as e:
        db.session.rollback()
        app.logger.error(f"Error adding the ready list: {type(e).__name__}")
        return jsonify({'success': False, 'error': 'Failed to create product'}), 500

@app.route('/api/products/<int:product_id>', methods=['GET'])
def get_product(product_id):
    """One product, with what came when and at which rate (not for staff)."""
    product = db.session.get(Product, product_id)
    if not product:
        return jsonify({'success': False, 'error': 'Product not found'}), 404
    lots = StockIn.query.filter_by(product_id=product_id).order_by(StockIn.id.desc()).limit(60).all()
    return jsonify({'success': True, 'product': _product_to_dict(product, _expiry_quantity(product, [x for x in lots if x.remaining > 0])),
                    'arrivals': [] if staff_mode_on() else [{
                        'at': None if x.opening else utc_iso(x.created_at), 'quantity': x.quantity, 'remaining': x.remaining,
                        'cost_price': x.cost_price, 'cost_assumed': bool(x.cost_assumed),
                        'expiry_date': x.expiry_date.strftime('%d/%m/%Y') if x.expiry_date else None} for x in lots[:10]]})

@app.route('/api/products/<int:product_id>', methods=['PUT', 'PATCH'])
def update_product(product_id):
    """Update product fields (name, pricing, stock, reorder level, expiry).
    remove_expired: the goods past their date were thrown away; fresh ones stay."""
    product = Product.query.filter(Product.id == product_id).with_for_update().first()
    if not product:
        return jsonify({'success': False, 'error': 'Product not found'}), 404
    data = request.get_json(silent=True) or {}
    name = (data.get('name') or '').strip()[:100] or product.name
    barcode = _clean_barcode(data.get('barcode')) if 'barcode' in data else product.barcode
    clash = _same_product(name if name.lower() != product.name.lower() and not data.get('allow_duplicate') else None,
                          barcode if barcode != product.barcode else None, product.id)
    if clash:
        return clash
    try:
        price = _number(data, 'price', 'Selling price')
        if price is None:
            price = _number(data, 'price_per_kg', 'Selling price')
        if price is not None and price <= 0:
            raise BadInput('Selling price must be greater than 0')
        numbers = {'cost_price': _number(data, 'cost_price', 'Buying price'),
                   'stock_quantity': _number(data, 'stock_quantity', 'Stock'),
                   'reorder_level': _number(data, 'reorder_level', 'Low-stock number')}
    except BadInput as e:
        db.session.rollback()
        return jsonify({'success': False, 'error': str(e)}), 400
    try:
        product.name, product.barcode = name, barcode
        if data.get('category'):
            product.category = data['category'].strip().lower()[:50]
        lots = goods_here([product.id]).get(product.id, [])
        if 'expiry_date' in data:
            date = _parse_date(data['expiry_date'])
            if date != product.expiry_date:  # the date typed here is the first one from now on
                for lot in lots:
                    if date is None or lot.expiry_date and (lot.expiry_date == product.expiry_date or lot.expiry_date < date):
                        lot.expiry_date = date
            product.expiry_date = date
        for field, value in numbers.items():
            if value is not None:
                setattr(product, field, value)
        if lots and numbers['cost_price'] is not None:  # corrects the rate of the last delivery
            last = max(lots, key=lambda x: x.id)
            last.cost_price, last.cost_assumed = numbers['cost_price'] or None, False
        if data.get('remove_expired'):
            for lot in lots:
                if lot.expiry_date and lot.expiry_date < ist_today():
                    lot.remaining = 0
            product.stock_quantity = round(sum(x.remaining for x in lots), 3)
            if not product.stock_quantity:
                product.expiry_date = None
            _first_date(product, lots)
        elif lots and numbers['stock_quantity'] is not None:
            _add_up(product, lots)
            _first_date(product, lots)
        if 'is_weight_based' in data:
            product.is_weight_based = bool(data['is_weight_based'])
        if price is not None or 'is_weight_based' in data:
            _set_sell_price(product, price if price is not None else product.price)
        if 'measure' in data:
            product.measure = _measure(data.get('measure'))
        if 'offer_percent' in data:
            product.offer_percent = _offer_pct(data.get('offer_percent'))
        if 'gst_rate' in data:
            product.gst_rate = _gst_rate(data.get('gst_rate'))
        if 'hsn_code' in data:
            product.hsn_code = str(data.get('hsn_code') or '').strip()[:12] or None
        dated = _expiry_quantity(product, lots)
        product.updated_at = datetime.utcnow()
        db.session.commit()
        return jsonify({'success': True, 'product': _product_to_dict(product, dated)})
    except Exception as e:
        db.session.rollback()
        app.logger.error(f"Error updating product {product_id}: {type(e).__name__}: {e}")
        return jsonify({'success': False, 'error': 'Failed to update product'}), 500

@app.route('/api/products/<int:product_id>', methods=['DELETE'])
def delete_product(product_id):
    """Delete a product from the stock list. Old bills keep their own copy of
    the name, price and buying price, so reports do not change."""
    product = db.session.get(Product, product_id)
    if not product:
        return jsonify({'success': False, 'error': 'Product not found'}), 404
    try:
        name = product.name
        Notification.query.filter_by(product_id=product_id).delete()
        ProductPhoto.query.filter_by(product_id=product_id).delete()
        StockIn.query.filter_by(product_id=product_id).delete()
        Offer.query.filter_by(product_id=product_id).delete()
        db.session.delete(product)
        db.session.commit()
        return jsonify({'success': True, 'message': f'{name} deleted'})
    except Exception as e:
        db.session.rollback()
        app.logger.error(f"Error deleting product {product_id}: {type(e).__name__}: {e}")
        return jsonify({'success': False, 'error': 'Failed to delete product'}), 500

PHOTO_KINDS = ((b'\xff\xd8\xff', 'image/jpeg'), (b'\x89PNG\r\n\x1a\n', 'image/png'), (b'RIFF', 'image/webp'))

def _photo_kind(data):
    return next((kind for start, kind in PHOTO_KINDS if data.startswith(start)), None)

def _photo_mark(data):
    import hashlib
    return hashlib.sha256(data).hexdigest()[:12]

@app.route('/api/products/<int:product_id>/photo', methods=['GET', 'POST', 'DELETE'])
def product_photo(product_id):
    """The picture of one item. Its address changes with the picture, so the
    phone may keep it and never has to load it twice."""
    import base64
    from flask import Response
    find = Product.query.filter(Product.id == product_id)
    product = (find if request.method == 'GET' else find.with_for_update()).first()
    photo = ProductPhoto.query.filter_by(product_id=product_id).first() if product else None
    if request.method == 'GET':
        if not photo:
            return jsonify({'success': False, 'error': 'Not found'}), 404
        return Response(photo.data, mimetype=_photo_kind(photo.data) or 'application/octet-stream')
    if not product:
        return jsonify({'success': False, 'error': 'Product not found'}), 404
    if photo and staff_mode_on():  # staff may give a new item its photo, not change one
        return jsonify({'success': False, 'staff_mode': True, 'error': 'Owner PIN needed. Ask the shop owner to unlock.'}), 403
    if request.method == 'DELETE':
        ProductPhoto.query.filter_by(product_id=product_id).delete()
        product.photo = None
    else:
        try:
            text = str((request.get_json(silent=True) or {}).get('photo') or '')
            data = base64.b64decode(text.split(',', 1)[-1], validate=True)
        except ValueError:
            data = b''
        if not _photo_kind(data) or len(data) > 64 * 1024:
            return jsonify({'success': False, 'error': 'This file is not a photo.'}), 400
        if photo:
            photo.data = data
        else:
            db.session.add(ProductPhoto(product_id=product_id, data=data))
        product.photo = _photo_mark(data)
    db.session.commit()
    return jsonify({'success': True, 'product': _product_to_dict(product)})

def _goods_from(data, product, quantity, amount, late, made):
    """Goods that came, in the account of the wholesaler they came from."""
    try:
        s = db.session.get(Supplier, int(data.get('supplier_id')))
    except (TypeError, ValueError, OverflowError):
        s = None
    if s is None or not (s.is_active or late):
        raise BadInput('Supplier not found')
    amount = _amount(amount)
    if amount is None:
        raise BadInput('Type how much this stock cost: it goes into the account of the wholesaler')
    paid = data.get('paid') or 'udhar'
    if paid not in ('cash', 'upi', 'udhar'):
        raise BadInput('Choose purchase or payment')
    s.is_active = True  # removed on another phone meanwhile: what is owed must not get lost
    unit = product_unit(product)
    note = f"{product.name} · {quantity:g}{'' if unit == 'Piece' else ' ' + unit}"[:200]
    db.session.add(SupplierEntry(supplier_id=s.id, kind='purchase', amount=amount, note=note, created_at=made))
    if paid != 'udhar':
        db.session.add(SupplierEntry(supplier_id=s.id, kind='payment', amount=amount, payment_mode=paid, note=note, created_at=made))

@app.route('/api/products/<int:product_id>/refill', methods=['POST'])
@once
def refill_product(product_id):
    """New goods arrived. The bill amount can be given as total_cost (what the
    shopkeeper reads on the wholesaler's bill) or per unit as cost_price.
    With age_seconds: typed without internet some time ago. The goods did come, so they
    are counted in; but what was changed on another phone since then stays.
    With supplier_id: the same money also goes into the account of this wholesaler, together
    with the goods or not at all. paid = cash | upi (paid at once) | udhar (still to pay)."""
    data = request.get_json(silent=True) or {}
    late, made = data.get('age_seconds') is not None, _made_at(data)
    product = Product.query.filter(Product.id == product_id).with_for_update().first()
    if not product:
        return jsonify({'success': False, 'error': 'Product not found'}), 404
    try:
        quantity = _number(data, 'quantity', 'Quantity')
        if not quantity:
            raise BadInput('Quantity must be greater than 0')
        total_cost = _number(data, 'total_cost', 'Buying price', 1e9)
        cost = round(total_cost / quantity, 4) if total_cost else _number(data, 'cost_price', 'Buying price')
        price = _number(data, 'price', 'Selling price')
        reorder = _number(data, 'reorder_level', 'Low-stock number')
        owner = not staff_mode_on()
        if not owner:  # staff may count goods in; prices are the owner's
            if late and (cost or price or reorder is not None or data.get('supplier_id')):  # typed by the owner: waits on the phone for the owner
                db.session.rollback()
                return jsonify({'success': False, 'staff_mode': True, 'error': 'Owner PIN needed. Ask the shop owner to unlock.'}), 403
            cost = price = reorder = None
        if late and price and data.get('price_was') is not None and \
                abs(_number(data, 'price_was', 'Selling price') - ((product.price_per_kg or product.price) if product.is_weight_based else product.price)) > 0.004:
            price = None
        barcode = _clean_barcode(data.get('barcode'))
        if barcode and barcode != product.barcode:
            clash = _same_product(None, barcode, product.id)
            if clash and not late:
                db.session.rollback()
                return clash
            if not clash:
                product.barcode = barcode
        # What is here already keeps its own buying price and date.
        here = max(product.stock_quantity or 0, 0)
        lots = goods_here([product.id]).get(product.id, [])
        if lots:
            _add_up(product, lots)
        elif here > 0:
            lots = [StockIn(product_id=product.id, quantity=here, remaining=here, opening=True, cost_assumed=False,
                            cost_price=product.cost_price or None, expiry_date=product.expiry_date)]
        newer = any(x.created_at and x.created_at > made and not x.opening for x in lots)
        date = _parse_date(data.get('expiry_date'))
        if date is None and product.expiry_date and product.expiry_date >= to_ist(made).date():
            date = product.expiry_date  # no date typed: the same as before
        elif date and here <= 0:
            product.offer_percent = None  # only fresh goods now: the near-expiry offer ends
        lots.append(StockIn(product_id=product.id, quantity=quantity, remaining=quantity, opening=False,
                            cost_price=cost or product.cost_price or None, cost_assumed=not cost, expiry_date=date, created_at=made))
        db.session.add_all(lots)
        product.stock_quantity = round(here + quantity, 3)
        if owner and data.get('supplier_id'):
            _goods_from(data, product, quantity, total_cost or (cost or 0) * quantity, late, made)
        if cost and not newer:
            product.cost_price = cost
        if price:
            _set_sell_price(product, price)
        if reorder is not None:
            product.reorder_level = reorder
        _first_date(product, lots)
        dated = _expiry_quantity(product, lots)
        product.updated_at = datetime.utcnow()
        db.session.commit()
        check_low_stock([product.id])
        return jsonify({'success': True, 'product': _product_to_dict(product, dated),
                        'message': f'Added {quantity:g} to {product.name}'})
    except BadInput as e:
        db.session.rollback()
        return jsonify({'success': False, 'error': str(e)}), 400
    except Exception as e:
        db.session.rollback()
        app.logger.error(f"Error refilling product {product_id}: {type(e).__name__}: {e}")
        return jsonify({'success': False, 'error': 'Failed to refill stock'}), 500

@app.route('/api/seed-demo', methods=['POST', 'DELETE'])
def seed_demo_data():
    """Sample products, customers and bills to try the app with - only in an
    empty shop, so real books can never get mixed with sample ones.
    DELETE takes everything that came with the sample away again."""
    shop = current_user
    try:
        if request.method == 'DELETE':
            if not shop.demo_at:
                return jsonify({'success': False, 'error': 'There is no sample data in this shop'}), 400
            return jsonify({'success': True, 'removed': _remove_demo(shop)})
        if any(db.session.query(m.id).first() for m in (Product, Bill, Customer)):
            return jsonify({'success': False, 'error': 'Sample data can only be added to an empty shop'}), 409
        from seed_data import seed_demo
        added = seed_demo(db, Product, Customer, Bill, BillItem, Payment, bill_prefix=f"KK{current_shop_id()}-DEMO-")
        for (cid,) in db.session.query(Customer.id).all():
            settle_udhar(cid)
        shop.demo_at = datetime.utcnow()
        db.session.commit()
        return jsonify({'success': True, 'added': added}), 201
    except Exception as e:
        db.session.rollback()
        app.logger.error(f"Sample data error: {type(e).__name__}: {e}")
        return jsonify({'success': False, 'error': 'Could not change the sample data'}), 500

def _remove_demo(shop):
    """Everything saved up to demo_at came from the sample (the shop was empty
    before). Sample products or customers used on a real bill are kept."""
    demo_bills = db.session.query(Bill.id).filter(Bill.bill_number.like('KK%-DEMO-%'))
    real = lambda col: db.session.query(col).filter(Bill.id == BillItem.bill_id, Bill.bill_number.notlike('KK%-DEMO-%'))
    removed = {}
    for model in (Payment, BillReturn, BillItem):
        model.query.filter(model.bill_id.in_(demo_bills)).delete(synchronize_session=False)
    Payment.query.filter(Payment.created_at <= shop.demo_at, Payment.bill_id.is_(None)).delete(synchronize_session=False)
    removed['bills'] = Bill.query.filter(Bill.bill_number.like('KK%-DEMO-%')).delete(synchronize_session=False)
    old = lambda m: db.or_(m.created_at.is_(None), m.created_at <= shop.demo_at)
    used = {i for (i,) in real(BillItem.product_id) if i}
    gone = [i for (i,) in db.session.query(Product.id).filter(old(Product)) if i not in used]
    Notification.query.delete(synchronize_session=False)
    ProductPhoto.query.filter(ProductPhoto.product_id.in_(gone)).delete(synchronize_session=False)
    StockIn.query.filter(StockIn.product_id.in_(gone)).delete(synchronize_session=False)
    Offer.query.filter(Offer.product_id.in_(gone)).delete(synchronize_session=False)
    removed['products'] = Product.query.filter(Product.id.in_(gone)).delete(synchronize_session=False) if gone else 0
    busy = {i for m in (Bill, Payment, UdharEntry) for row in db.session.query(m.customer_id, m.joined_from) for i in row if i}
    gone = [i for (i,) in db.session.query(Customer.id).execution_options(joined=True).filter(old(Customer)) if i not in busy]
    removed['customers'] = Customer.query.execution_options(joined=True).filter(Customer.id.in_(gone)).delete(synchronize_session=False) if gone else 0
    shop.demo_at = None
    db.session.commit()
    return removed

@app.route('/api/customer/<int:customer_id>')
def get_customer(customer_id):
    """Get a single customer (used by the cart's customer picker)."""
    customer = _customer(customer_id)
    if not customer:
        return jsonify({'success': False, 'error': 'Customer not found'}), 404
    return jsonify(_customer_dict(customer))

@app.route('/api/search-customers')
def search_customers_wrapped():
    """Customer search returning {customers: [...]} (shape the cart expects)."""
    query = request.args.get('q', '').strip()
    if len(query) < 1:
        return jsonify({'customers': []})
    found = Customer.query.filter(db.or_(Customer.name.ilike(f'%{query}%'), Customer.phone.ilike(f'%{query}%'))) \
        .order_by(Customer.name).limit(20).all()
    balances = udhar_balances([c.id for c in found])
    return jsonify({'customers': [_customer_dict(c, balances.get(c.id, 0.0)) for c in found]})

def _profit_between(start, end):
    """(profit, sales of lines whose buying price is not known)."""
    profit = unknown = 0.0
    for row, keep in sale_lines(start, end):
        sale, gain = line_money(row, keep)
        if gain is None:
            unknown += sale
        else:
            profit += gain
    return round(profit, 2), round(unknown, 2)

def _expenses_between(start, end):
    """What the shop itself cost. Profit left = profit from goods - this, on every screen,
    in the PDF and in the message of the evening."""
    return round(float(db.session.query(db.func.sum(Expense.amount)).filter(
        Expense.created_at >= start, Expense.created_at < end).scalar() or 0), 2)

def _given_back(start, end):
    """Money given back at the counter for bills of this time that still count, by way of paying."""
    rows = dict(db.session.query(BillReturn.refund_mode, db.func.sum(BillReturn.amount)).join(Bill, Bill.id == BillReturn.bill_id).filter(
        BillReturn.refund_mode.in_(('cash', 'upi')), Bill.payment_status != 'cancelled',
        Bill.created_at >= start, Bill.created_at < end).group_by(BillReturn.refund_mode).all())
    return {k: float(rows.get(k) or 0) for k in ('cash', 'upi')}

@app.route('/api/dashboard/stats')
def get_dashboard_stats():
    """Today's numbers for the Home screen."""
    _upgrade_old_bills()  # a bill saved by the previous version during a deploy
    today = ist_today()
    start = ist_day_start_utc(today)
    end = start + timedelta(days=1)
    total = db.func.sum
    sales, cash, online, udhar, count = db.session.query(
        total(Bill.total_amount), total(Bill.cash_amount), total(Bill.online_amount), total(Bill.credit_amount),
        db.func.count(Bill.id)).filter(Bill.created_at >= start, Bill.created_at < end, Bill.payment_status != 'cancelled').one()
    given_back = _given_back(start, end)
    cash, online = (cash or 0) - given_back['cash'], (online or 0) - given_back['upi']
    owner = not staff_mode_on()
    profit, unknown = _profit_between(start, end) if owner else (None, None)
    before, _ = _profit_between(start - timedelta(days=1), start) if owner else (None, None)
    spent = _expenses_between(start, end) if owner else None
    # The rent of a month is no loss of one day: then Home also says how the month stands.
    month = None
    if owner and spent and profit < spent:
        first = ist_day_start_utc(today.replace(day=1))
        month = _profit_between(first, end)[0] - _expenses_between(first, end)
    balances = [v for v in udhar_balances().values() if v > 0.004]
    back = db.session.query(total(Payment.amount)).filter(
        Payment.created_at >= start, Payment.created_at < end, _live_udhar_payment()).scalar()
    r = lambda v: round(float(v or 0), 2)
    return jsonify({
        'today_profit': profit,  # from goods
        'today_expenses': spent,
        'today_net': r(profit - spent) if owner else None,
        'month_net': None if month is None else r(month),
        'sales_without_cost': unknown,
        'profit_growth': None if not owner else round((profit - before) / before * 100, 1) if before > 0 else 0,
        'actual_cost': None if not owner else r(r(sales) - profit - unknown),
        'staff_mode': not owner,
        'total_sales': r(sales), 'today_cash': r(cash), 'today_online': r(online), 'today_udhar': r(udhar),
        'udhar_received_today': r(back),
        'transaction_count': count,
        'outstanding_amount': r(sum(balances)),
        'customers_with_credit': len(balances),
        'total_products': Product.query.count(),
        'total_customers': Customer.query.count(),
        'expired_products': Product.query.filter(Product.expiry_date < today, Product.stock_quantity > 0).count(),
        'low_stock_products': Product.query.filter(Product.stock_quantity <= Product.reorder_level).count(),
        'expiring_products': Product.query.filter(Product.expiry_date.between(today, today + timedelta(days=30)), Product.stock_quantity > 0).count(),
        'demo': bool(current_user.demo_at)
    })

def _customer_input(data, customer=None):
    """Clean name / phone / address; returns (values, error response or None).
    The phone is optional: many udhar customers are known only by name."""
    name = ' '.join(str(data.get('name') or '').split())[:100]
    if not name:
        return None, (jsonify({'error': 'Enter the customer name'}), 400)
    phone, known = '', lambda same, **more: (None, (jsonify(dict(
        {'existing_id': same.id, 'existing_name': same.name, 'existing': _customer_dict(same)}, **more)), 409))
    if str(data.get('phone') or '').strip():
        phone = _clean_mobile(data.get('phone'))
        if not phone:
            return None, (jsonify({'error': 'Enter a valid 10-digit mobile number'}), 400)
        # Also the second number of one who was joined: it leads to the account of today.
        same = next((c for c in map(lambda x: _customer(x.id), Customer.query.execution_options(joined=True).filter(
            Customer.phone.in_([phone, '+91 ' + phone, '+91' + phone])).order_by(Customer.id).all()) if c and c is not customer), None)
        if same:
            return known(same, error=f'{same.name} already uses this number')
    # The same name once more splits one person's udhar in two, so it is asked first. Two numbers
    # are two people: with a number typed, only somebody who has none yet can be the same person.
    if not data.get('allow_same_name') and (not phone or customer is None) and (
            customer is None or name.lower() != customer.name.lower()):
        same = Customer.query.filter(db.func.lower(Customer.name) == name.lower())
        same = same.filter(Customer.id != customer.id) if customer else same
        same = (same.filter(Customer.phone == '') if phone else same).order_by(Customer.id).first()
        if same:
            return known(same, error=f'{same.name} is already in your list', same_name=True)
    return {'name': name, 'phone': phone, 'address': (data.get('address') or '').strip()[:300]}, None

def _customer_dict(c, balance=None):
    balance = c.balance if balance is None else balance
    return {'id': c.id, 'name': c.name, 'phone': c.phone or '', 'address': c.address or '',
            'balance': balance, 'outstanding_balance': max(balance, 0), 'advance': max(-balance, 0),
            'offers': bool(c.offers_at), 'offer_sent_at': utc_iso(c.offer_sent_at)}

def _say_offers(customer, yes):
    """Offers on WhatsApp only go to customers who said yes; the day they did is kept."""
    if not yes:
        customer.offers_at = None
    elif not customer.offers_at:
        customer.offers_at = datetime.utcnow()

@app.route('/api/customers', methods=['POST'])
def create_customer():
    """Create a new customer (name is enough)."""
    data = request.get_json(silent=True) or {}
    key = str(data.get('client_key') or '')[:40] or None
    known = Customer.query.execution_options(joined=True).filter_by(client_key=key).first() if key else None
    known = known and _customer(known.id)
    if known:
        return jsonify(dict(_customer_dict(known), message='Customer already saved'))
    values, error = _customer_input(data)
    if error:
        return error
    try:
        customer = Customer(client_key=key, **values)
        _say_offers(customer, data.get('offers') is True)
        db.session.add(customer)
        db.session.commit()
        return jsonify(dict(_customer_dict(customer, 0.0), message='Customer created successfully'))
    except Exception as e:
        db.session.rollback()
        app.logger.error(f"Error creating customer: {type(e).__name__}")
        return jsonify({'error': 'Failed to create customer'}), 500

@app.route('/api/customers/<int:customer_id>', methods=['PUT', 'DELETE'])
def edit_customer(customer_id):
    """Correct a name or number; delete only a customer without any record."""
    customer = _customer(customer_id)
    if not customer:
        return jsonify({'error': 'Customer not found'}), 404
    customer_id = customer.id
    if request.method == 'DELETE':
        for model in (Bill, Payment, UdharEntry):
            if model.query.filter(model.customer_id == customer_id).first():
                return jsonify({'error': 'This customer has bills or udhar entries, so it cannot be deleted. You can change the name.'}), 409
        Notification.query.filter_by(customer_id=customer_id).delete()
        Customer.query.execution_options(joined=True).filter(Customer.joined_into == customer_id).delete(synchronize_session=False)
        db.session.delete(customer)
        db.session.commit()
        return jsonify({'success': True})
    data = request.get_json(silent=True) or {}
    values, error = _customer_input(data, customer)
    if error:
        return error
    for field, value in values.items():
        setattr(customer, field, value)
    if 'offers' in data:
        _say_offers(customer, data['offers'] is True)
    db.session.commit()
    return jsonify(dict(_customer_dict(customer), success=True))

JOINED_ROWS = (Bill, Payment, UdharEntry)

JOINED_FIELDS = ('name', 'phone', 'address', 'offers_at', 'offer_sent_at')

def _own_again(keep, leaving, others):
    """`leaving` goes his own way: a name, number or address that `keep` had from him gives
    way to the own one of `keep`, as noted in joined_was. What was typed since stays."""
    import json
    own = json.loads(keep.joined_was or '{}')
    if own and leaving.phone and keep.phone == leaving.phone != own['phone']:
        # What the customer said about offers belongs to the number and goes with it.
        leaving.offers_at, leaving.offer_sent_at = keep.offers_at, keep.offer_sent_at
        used = own['phone'] and Customer.query.filter(Customer.phone == own['phone'], Customer.id != keep.id).first()
        keep.phone = '' if used else own['phone']
        for field in ('offers_at', 'offer_sent_at'):
            setattr(keep, field, datetime.fromisoformat(own[field]) if own[field] and not used else None)
    for field in ('name', 'address'):
        if own and getattr(keep, field) == getattr(leaving, field) != own[field]:
            setattr(keep, field, own[field])
    if not others:
        keep.joined_was = None

@app.route('/api/customers/<int:customer_id>/join', methods=['POST'])
def join_customers(customer_id):
    """Somebody who was written down twice: `other_id` becomes a part of this customer.
    Bills, udhar and payments of both are one account from now on. name_of / phone_of =
    'other': that name / number is kept. Nothing is deleted, see separate_customer."""
    import json
    data = request.get_json(silent=True) or {}
    if not str(data.get('other_id') or '').isdigit() or int(data['other_id']) == customer_id:
        return jsonify({'error': 'Choose the other customer'}), 400
    for _ in range(3):
        keep, other = _customer(customer_id), _customer(data['other_id'])
        if not keep or not other:
            return jsonify({'error': 'Customer not found'}), 404
        if keep.id == other.id:  # tapped twice, or the answer got lost
            return jsonify(dict(_customer_dict(keep), success=True))
        if _try_hold({keep.id, other.id}):
            break  # else another phone was faster: look again
    else:
        return jsonify({'error': 'Please try again.'}), 409
    keep, other = _customer(keep.id), _customer(other.id)
    if not keep.joined_was:
        keep.joined_was = json.dumps({f: v.isoformat() if isinstance(v, datetime) else v for f, v in (
            (f, getattr(keep, f)) for f in JOINED_FIELDS)}, ensure_ascii=False)
    if data.get('name_of') == 'other':
        keep.name = other.name
    if other.phone and (not keep.phone or data.get('phone_of') == 'other'):
        keep.phone, keep.offers_at, keep.offer_sent_at = other.phone, other.offers_at, other.offer_sent_at
    keep.address = keep.address or other.address
    # Those who were joined to `other` before come along; he himself is noted down as he was.
    came = Customer.query.execution_options(joined=True).filter(Customer.joined_into == other.id).all()
    for n, one in enumerate(came):
        _own_again(other, one, came[n + 1:])
        one.joined_into = keep.id
    for model in JOINED_ROWS:  # what came with an earlier joining keeps its first name
        model.query.filter(model.customer_id == other.id).update(
            {'customer_id': keep.id, 'joined_from': db.func.coalesce(model.joined_from, other.id)}, synchronize_session=False)
    Notification.query.filter_by(customer_id=other.id).delete(synchronize_session=False)
    other.joined_into, other.joined_at = keep.id, datetime.utcnow()
    settle_udhar(keep.id)
    db.session.commit()
    return jsonify(dict(_customer_dict(keep), success=True))

@app.route('/api/customers/<int:customer_id>/separate', methods=['POST'])
def separate_customer(customer_id):
    """They were two people after all. This one comes back with the name, number, bills,
    udhar and payments from before; what was written since stays with the other one."""
    find = Customer.query.execution_options(joined=True).filter(Customer.id == customer_id).populate_existing()
    for _ in range(9):
        row = find.first()
        if not row:
            return jsonify({'error': 'Customer not found'}), 404
        if not row.joined_into:  # done already
            return jsonify(dict(_customer_dict(row), success=True, phone_of=None))
        with_him = row.joined_into
        if _try_hold({with_him}, lambda: find.first().joined_into == with_him):
            break
    else:
        return jsonify({'error': 'Please try again.'}), 409
    keep = _customer(with_him)
    _own_again(keep, row, Customer.query.execution_options(joined=True).filter(Customer.joined_into == keep.id, Customer.id != row.id).first())
    holder = row.phone and Customer.query.filter(Customer.phone == row.phone).first()
    if holder:  # somebody has got this number since: it cannot be on two customers
        row.phone, row.offers_at = '', None
    row.joined_into = row.joined_at = None
    db.session.flush()
    bills = [i for (i,) in db.session.query(Bill.id).filter(Bill.joined_from == row.id)]
    Payment.query.filter(Payment.customer_id == keep.id, db.or_(Payment.joined_from == row.id, Payment.bill_id.in_(bills))).update(
        {'customer_id': row.id, 'joined_from': None}, synchronize_session=False)
    for model in (Bill, UdharEntry):
        model.query.filter(model.joined_from == row.id, model.customer_id == keep.id).update({'customer_id': row.id, 'joined_from': None}, synchronize_session=False)
    Notification.query.filter_by(customer_id=keep.id).delete(synchronize_session=False)
    for one in sorted((keep.id, row.id)):
        settle_udhar(one)
    db.session.commit()
    return jsonify(dict(_customer_dict(row), success=True, phone_of=holder.name if holder else None))

@app.route('/api/udhar', methods=['POST'])
def add_udhar():
    """'Write udhar' like in the paper copy: customer + amount, no item list.
    It is a normal udhar bill with one typed-in line, so it shows in sales,
    reports and WhatsApp, and can be cancelled like any other bill."""
    data = request.get_json(silent=True) or {}
    amount = _amount(data.get('amount'))
    if amount is None:
        return jsonify({'error': 'Enter the udhar amount'}), 400
    if not data.get('customer_id'):
        return jsonify({'error': 'Choose the customer who is taking udhar'}), 400
    note = (data.get('note') or '').strip()[:100] or 'Saaman'
    payload, status = save_bill({
        'customer_id': data['customer_id'], 'payment_mode': 'credit', 'subtotal': amount, 'total_amount': amount,
        'client_key': data.get('client_key'), 'generated_by': data.get('generated_by'), 'by_role': data.get('by_role'), 'age_seconds': data.get('age_seconds'),
        'items': [{'name': note, 'quantity': 1, 'unit_price': amount, 'total_price': amount, 'custom': True}]})
    if status in (200, 201):
        payload['balance'] = _customer(data['customer_id']).balance
    return jsonify(payload), status

@app.route('/api/udhar/old', methods=['POST'])
def add_old_udhar():
    """Old udhar from the paper copy. It is owed, but it is not today's sale."""
    data = request.get_json(silent=True) or {}
    amount = _amount(data.get('amount'))
    if amount is None:
        return jsonify({'error': 'Enter the udhar amount'}), 400
    customer = _held(_customer(data.get('customer_id') or 0))
    if not customer:
        return jsonify({'error': 'Customer not found'}), 404
    key = str(data.get('client_key') or '')[:40] or None
    if not (key and UdharEntry.query.filter_by(client_key=key).first()):
        db.session.add(UdharEntry(customer_id=customer.id, amount=amount, client_key=key, created_at=_made_at(data),
                                  note=(data.get('note') or '').strip()[:200] or None))
        settle_udhar(customer.id)
        db.session.commit()
    return jsonify({'success': True, 'balance': customer.balance}), 201

@app.route('/api/udhar/old/<int:entry_id>', methods=['DELETE'])
def undo_old_udhar(entry_id):
    entry = db.session.get(UdharEntry, entry_id)
    if not entry or entry.voided_at:
        return jsonify({'error': 'Entry not found'}), 404
    _held(_customer(entry.customer_id))
    db.session.refresh(entry)
    entry.voided_at = entry.voided_at or datetime.utcnow()
    settle_udhar(entry.customer_id)
    db.session.commit()
    return jsonify({'success': True, 'balance': udhar_balances([entry.customer_id]).get(entry.customer_id, 0.0)})

@app.route('/api/bills', methods=['POST'])
def create_bill():
    """Save a sale. See save_bill()."""
    payload, status = save_bill(request.get_json(silent=True))
    return jsonify(payload), status

def _money(v):
    v = float(v)
    if v != v or v < 0 or v > 1e9:  # NaN / negative / absurd
        raise ValueError
    return round(v, 2)

def _unit_code(item):
    unit = str(item.get('unit') or '').strip().lower()
    if unit in ('ltr', 'litre', 'liter', 'l', 'ml'):
        return 'ltr'
    return 'kg' if unit in ('kg', 'gm', 'g', 'gram') or item.get('weight') else 'pcs'

def _split_parts(data, mode, total):
    """(cash, online, udhar) for this bill, or an error text."""
    if mode != 'split':
        return ((total, 0.0, 0.0) if mode == 'cash' else (0.0, 0.0, total) if mode == 'credit' else (0.0, total, 0.0)), None
    try:
        given = data.get('split') or {}
        parts = tuple(_money(given.get(k) or 0) for k in ('cash', 'online', 'credit'))
    except (TypeError, ValueError, AttributeError):
        return None, 'Split amounts are not valid'
    if not any(parts) or abs(sum(parts) - total) > 1:
        return None, 'Split amounts must add up to the bill total'
    # Put a rounding difference (at most Re 1) on the biggest part.
    parts = list(parts)
    parts[parts.index(max(parts))] += total - sum(parts)
    return tuple(round(p, 2) for p in parts), None

def _bill_to_change(number, customer=None):
    """(the bill, customer), held until we are done: two phones never cancel or correct it at the
    same moment. The customers (of the bill, and the given one) are held before it, see hold_udhar."""
    which = Bill.query.filter_by(bill_number=str(number)[:20])
    owner = lambda: {i for (i,) in which.with_entities(Bill.customer_id) if i}
    for _ in range(9):
        ids = owner()
        if _try_hold(ids | ({customer.id} if customer else set()), lambda: owner() == ids):
            break
        customer = customer and _customer(customer.id)
    return which.with_for_update().populate_existing().first(), customer

def _bill_to_correct(data, customer):
    """(the wrong bill, None, customer) or (None, why it can not be corrected, customer)."""
    old, customer = _bill_to_change(data['replaces'], customer)
    if old is None:
        return None, 'Bill not found', customer
    if old.payment_status == 'cancelled':
        return None, 'This bill was already corrected or cancelled.', customer
    try:  # goods came back on another phone since it was opened
        same = abs(float(data['replaces_total']) - old.total_amount) < 0.01
    except (KeyError, TypeError, ValueError):
        same = False
    return (old, None, customer) if same else (None, 'This bill has changed. Open it again.', customer)

def _lock_goods(product_ids):
    """The goods of two bills together, in the order of _products_for: no deadlock with another counter."""
    ids = {int(i) for i in product_ids if str(i or '').isdigit() and len(str(i)) < 10}
    if ids:
        Product.query.filter(Product.id.in_(ids)).order_by(Product.id).with_for_update().all()

def _products_for(items):
    """Lock and return the product of every bill line (None for a typed-in line)."""
    wanted = {}
    asked = {int(it['product_id']) for it in items if str(it.get('product_id') or '').isdigit() and len(str(it['product_id'])) < 10}
    known = {i for (i,) in db.session.query(Product.id).filter(Product.id.in_(asked))} if asked else set()
    for i, it in enumerate(items):
        if it.get('custom'):
            continue
        pid = int(it['product_id']) if str(it.get('product_id') or '').isdigit() else None
        if pid not in known:
            pid = db.session.query(Product.id).filter(
                db.func.lower(Product.name) == it['name'].strip().lower()).order_by(Product.id).limit(1).scalar()
        if pid is not None:
            wanted[i] = pid
    # Same order every time, so two counters selling together never deadlock.
    rows = {p.id: p for p in Product.query.filter(Product.id.in_(set(wanted.values())))
            .order_by(Product.id).with_for_update()} if wanted else {}
    return [rows.get(wanted.get(i)) for i in range(len(items))]

def _sold_units(item, product):
    """Quantity that leaves the stock: kg / litre for loose items, else pieces."""
    if product is not None and product.is_weight_based and item.get('weight'):
        return float(item['weight'])
    qty = float(item['quantity'])
    if product is not None and product.is_weight_based and str(item.get('unit') or '').strip().lower() in ('gm', 'g', 'gram', 'ml'):
        return qty / 1000
    return qty

def _shelf_offer(product):
    """% off that everybody gets on this item today."""
    return 0 if product.expiry_date and product.expiry_date < ist_today() else product.offer_percent or 0

def _check_code(code, day, items, products, offs, whole):
    """The rupees a code takes off this bill, worked out again from the lines.
    offs = rupees off per line, whole = rupees off the whole bill, as the phone says.
    Returns (rupees below the offers that everybody gets, problem)."""
    offer = Offer.query.filter(Offer.code == code, Offer.stopped_at.is_(None)).order_by(Offer.id.desc()).first()
    if offer is None:
        return 0.0, 'This offer code does not exist or was stopped'
    if offer.ends_on and offer.ends_on < day:
        return 0.0, 'This offer code is over'
    mine = [i for i, p in enumerate(products) if p is not None and p.id == offer.product_id]
    if offer.product_id:
        base = sum(float(items[i]['total_price']) for i in mine)
        given = sum(offs[i] for i in mine)
        if whole > 0.004 or any(it.get('offer_code') and i not in mine for i, it in enumerate(items)):
            return 0.0, 'This offer code does not fit this bill'
    else:
        base, given = sum(float(it['total_price']) for it in items) - sum(offs), whole
    if not base > 0:
        return 0.0, 'The item of this offer code is not in the bill'
    if offer.min_total and base < offer.min_total - 0.01:
        return 0.0, 'The bill is too small for this offer code'
    if given > (base * offer.percent / 100 if offer.percent else min(offer.rupees or 0, base)) + 1 \
            and not (offer.product_id and given <= base * _shelf_offer(products[mine[0]]) / 100 + 1):
        return 0.0, 'This offer code does not fit this bill'
    shelf = base * _shelf_offer(products[mine[0]]) / 100 if offer.product_id else 0
    return max(given - shelf, 0.0), None

def _staff_cut(items, products, subtotal, discount):
    """(rupees below the shop's own prices, rupees that staff may give). The
    owner's offers count as the normal price; lines without an item cannot be compared."""
    normal = own = 0.0
    for it, p in zip(items, products):
        if p is None:
            own += float(it['total_price'])
            continue
        rate = ((p.price_per_kg or p.price) if p.is_weight_based else p.price) or 0
        normal += _sold_units(it, p) * rate * (100 - _shelf_offer(p)) / 100
    return round(normal + own - (subtotal - discount), 2), round((normal + own) * staff_discount_limit() / 100 + 1, 2)

def tell_owner_about_staff(made):
    """One alert a day: how much was given below the normal price in staff mode. made = when the
    bill was made: one that waited on a phone over midnight belongs to the day before."""
    start = ist_day_start_utc(to_ist(made).date())
    end = start + timedelta(days=1)
    bills, rupees = db.session.query(db.func.count(Bill.id), db.func.sum(Bill.staff_cut)).filter(
        Bill.created_at >= start, Bill.created_at < end, Bill.staff_cut.isnot(None), Bill.payment_status != 'cancelled').one()
    note = Notification.query.filter(Notification.type == 'staff', Notification.created_at >= start, Notification.created_at < end).first()
    if note is None:
        note = Notification(type='staff', priority='high', title='', message='', created_at=made)
        db.session.add(note)
    note.title, note.message, note.is_read = f'{bills} bills, {rupees or 0:g} rupees', '', False
    db.session.commit()

def _saved_bill(client_key):
    """The bill a lost reply belongs to (same key = same tap on 'Make bill')."""
    bill = Bill.query.filter_by(client_key=client_key).first() if client_key else None
    return ({'bill_id': bill.id, 'bill_number': bill.bill_number, 'already_saved': True,
             'message': 'This bill was already saved'}, 200) if bill else None

def save_bill(data):
    """Check and save one sale; returns (payload, http status).

    Never trusts the client's sums, never saves the same tap twice
    (client_key), and asks before selling expired goods or more than the
    stock (409 with needs_confirm; the client repeats with confirmed=true)."""
    try:
        if not isinstance(data, dict) or not data:
            return {'error': 'Request body is required'}, 400
        client_key = str(data.get('client_key') or '')[:40] or None
        done = _saved_bill(client_key)
        if done:
            return done
        mode = data.get('payment_mode')
        missing = [f for f in ('subtotal', 'total_amount') if data.get(f) is None] + ([] if mode else ['payment_mode'])
        if missing:
            return {'error': f"Missing required field(s): {', '.join(missing)}"}, 400
        inclusive = bool(data.get('tax_inclusive'))
        try:
            subtotal = _money(data['subtotal'])
            tax = _money(data.get('tax_amount') or 0)
            discount = _money(data.get('discount_amount') or 0)
            total = _money(data['total_amount'])
            round_off = data.get('round_off')
            if round_off is not None:
                round_off = float(round_off)
                if not abs(round_off) < 0.51:
                    raise ValueError
            items = data.get('items') or []
            if not isinstance(items, list):
                raise ValueError
            items_sum, offs = 0.0, []
            for it in items:
                if not (it.get('name') or '').strip() or not float(it['quantity']) > 0 or float(it['quantity']) > 1e6:
                    raise ValueError
                if it.get('weight') is not None and not 0 < float(it['weight']) <= 1e6:
                    raise ValueError
                # Price x quantity must be the sum of the line. Allowed: 1 rupee, paise lost when a price is rounded, and
                # "for 100 rupees" of loose goods, where the phone rounds the quantity to a gram.
                # A sale made without internet has already happened: it is saved as it is.
                if it.get('weight') is None and not data.get('age_seconds') and \
                        abs(_money(it['unit_price']) * float(it['quantity']) - float(it['total_price'])) > 1 + 0.006 * float(it['quantity']) + 0.0006 * float(it['unit_price']):
                    raise ValueError
                _money(it['unit_price'])
                items_sum += _money(it['total_price'])
                offs.append(min(_money(it.get('offer_off') or 0), float(it['total_price'])))
            whole_off = _money(data.get('offer_off') or 0)
            if sum(offs) + whole_off > discount + 1:
                raise ValueError
        except (TypeError, ValueError, KeyError, AttributeError):
            return {'error': 'Bill amounts or items are not valid'}, 400
        if not items:
            return {'error': 'Add at least one item to the bill'}, 400
        # Totals must add up (1 rupee tolerance for rounding).
        before = subtotal + (0 if inclusive else tax) - discount
        if abs(items_sum - subtotal) > 1 or abs(before + (round_off or 0) - total) > 1:
            return {'error': 'Bill totals do not add up. Please refresh the cart and try again.'}, 400
        if round_off is not None:
            round_off = round(total - before, 2)
        if inclusive:  # GST hidden in the prices: worked out here, not taken from the phone
            by_offer = sum(offs)  # belongs to its own item; the rest of the discount to all of them
            keep = (subtotal - discount) / (subtotal - by_offer) if subtotal - by_offer > 0.004 else 0
            rates = [_bill_gst_rate(it.get('gst_rate')) or 0 for it in items]
            tax = round(sum((float(it['total_price']) - off) * keep * r / (100 + r) for it, off, r in zip(items, offs, rates)), 2)
        if mode not in ('cash', 'online', 'upi', 'card', 'split', 'credit'):
            return {'error': 'Unknown payment mode'}, 400
        parts, problem = _split_parts(data, mode, total)
        if problem:
            return {'error': problem}, 400
        cash, online, credit = parts
        customer = None
        if data.get('customer_id'):
            customer = _customer(data['customer_id'])
            if not customer:
                return {'error': 'Customer not found'}, 400
        if credit > 0 and customer is None:
            return {'error': 'Choose the customer who is taking udhar'}, 400

        old = None
        if data.get('replaces'):  # a wrong bill is corrected: it is cancelled and this one made, both or none
            if staff_mode_on():
                return {'error': 'Owner PIN needed. Ask the shop owner to unlock.', 'staff_mode': True}, 403
            old, problem, customer = _bill_to_correct(data, customer)
            if problem:
                db.session.rollback()
                return _saved_bill(client_key) or ({'error': problem}, 409)
            _lock_goods([i.product_id for i in old.items] + [it.get('product_id') for it in items])
            _undo_bill(old, 'Bill corrected')
        elif customer is not None:
            customer = _held(customer)
        if data.get('customer_id') and customer is None:  # deleted on another phone just now
            db.session.rollback()
            return {'error': 'Customer not found'}, 400

        products = _products_for(items)
        need = {}
        for it, p in zip(items, products):
            if p is not None:
                need[p.id] = need.get(p.id, 0) + _sold_units(it, p)
        if not data.get('confirmed'):
            problems, seen = [], set()
            for p in products:
                if p is None or p.id in seen:
                    continue
                seen.add(p.id)
                if p.expiry_date and p.expiry_date < ist_today():
                    problems.append({'kind': 'expired', 'name': p.name, 'date': p.expiry_date.strftime('%d/%m/%Y')})
                if (p.stock_quantity or 0) > 0 and need[p.id] > p.stock_quantity + 1e-6:
                    problems.append({'kind': 'stock', 'name': p.name, 'stock': round(p.stock_quantity, 3),
                                     'wanted': round(need[p.id], 3), 'unit': product_unit(p)})
            if problems:
                db.session.rollback()
                return {'error': 'Please check these items first', 'needs_confirm': True, 'problems': problems}, 409

        made_at = _made_at(data)
        code, by_code = _re.sub(r'[^A-Z0-9]', '', str(data.get('offer_code') or '').upper())[:12] or None, 0.0
        if code:
            by_code, problem = _check_code(code, to_ist(made_at).date() if made_at else ist_today(), items, products, offs, whole_off)
            # A sale made without internet has already happened: it is saved as it is.
            if problem and not data.get('age_seconds'):
                db.session.rollback()
                return {'error': problem, 'offer_code': code}, 400
        cut = _staff_cut(items, products, subtotal, discount - by_code) if staff_mode_on() else None
        # A sale made without internet has already happened: it is saved, and the owner sees it.
        if cut and cut[0] > cut[1] and not data.get('age_seconds'):
            db.session.rollback()
            return {'error': f'Staff can give at most {staff_discount_limit():g}% off. Ask the owner to unlock.', 'staff_mode': True}, 403

        import uuid
        bill = Bill(
            bill_number='TMP-' + uuid.uuid4().hex[:12],  # replaced below
            customer_id=customer.id if customer else None,
            customer_name=customer.name if customer else ((data.get('customer_name') or '').strip()[:100] or 'Walk-in Customer'),
            subtotal=subtotal, tax_amount=tax, discount_amount=discount, total_amount=total, tax_inclusive=inclusive,
            round_off=round_off,
            payment_mode=mode, payment_status='paid' if credit <= 0 else ('partial' if cash + online > 0 else 'pending'),
            cash_amount=cash, online_amount=online, credit_amount=credit, credit_paid=0,
            generated_by=str(data.get('generated_by') or 'Owner')[:100], by_role=str(data.get('by_role') or '')[:50] or None,
            include_dates=bool(data.get('include_dates', True)),
            client_key=client_key, created_at=made_at, staff_cut=cut[0] if cut and cut[0] >= 1 else None,
            offer_code=code, offer_off=whole_off if code and whole_off else None, replaces=old.bill_number if old else None,
            joined_from=old.joined_from if old and customer and old.customer_id == customer.id else None)
        db.session.add(bill)
        db.session.flush()
        # Each shop gets its own running number (KK<shop>-<year>-00001, 00002 ...).
        # Atomic UPDATE ... RETURNING so two bills at once never share a number.
        sid = current_shop_id()
        if sid:
            from sqlalchemy import text as _text
            seq = db.session.execute(_text('UPDATE "user" SET bill_seq = COALESCE(bill_seq, 0) + 1 '
                                           'WHERE id = :i RETURNING bill_seq'), {'i': sid}).scalar()
            bill.bill_number = f"KK{sid}-{ist_now().year}-{seq:05d}"
        else:
            bill.bill_number = f"KK-{ist_now().year}-{bill.id:06d}"

        goods = goods_here({p.id for p in products if p is not None})
        for it, p, off in zip(items, products, offs):
            taken, cost = 0.0, None
            if p is not None:
                taken, cost = min(_sold_units(it, p), max(p.stock_quantity or 0, 0)), p.cost_price or None
                lots = goods.get(p.id)
                if lots:
                    _add_up(p, lots)
                    cost = _sell(p, lots, taken) or cost
                    _first_date(p, lots)
                p.stock_quantity = round((p.stock_quantity or 0) - taken, 3)
                p.updated_at = datetime.utcnow()
            db.session.add(BillItem(
                bill_id=bill.id, product_id=p.id if p is not None else None, item_name=it['name'].strip()[:100],
                quantity=float(it['quantity']), unit_price=_money(it['unit_price']), total_price=_money(it['total_price']),
                weight=float(it['weight']) if it.get('weight') else None, price_per_kg=it.get('price_per_kg'),
                unit=_unit_code(it), cost_price=cost, stock_taken=round(taken, 3),
                gst_rate=_bill_gst_rate(it.get('gst_rate')) if tax else None,
                mfg_date=_parse_date(it.get('mfg_date')), exp_date=_parse_date(it.get('exp_date')),
                hsn_code=(str(it.get('hsn_code') or '').strip()[:12] or None),
                offer_off=off or None, offer_code=code if off and it.get('offer_code') else None))

        if customer is not None:
            if cash + online > 0:
                db.session.add(Payment(customer_id=customer.id, bill_id=bill.id, amount=round(cash + online, 2), is_sale=True, created_at=made_at,
                                       payment_mode='cash' if cash >= online else 'online',
                                       reference_number=(str(data.get('reference_number') or '')[:50] or None)))
            settle_udhar(customer.id)
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        done = _saved_bill(client_key) if isinstance(data, dict) and data.get('client_key') else None
        if done:  # the same tap arrived twice at the same moment
            return done
        app.logger.error(f"Error creating bill: {type(e).__name__}: {e}")
        return {'error': 'Failed to generate bill'}, 500

    # Selling stock may have pushed products under their reorder level.
    try:
        if cut and cut[0] >= 1:
            tell_owner_about_staff(bill.created_at)
        check_low_stock([p.id for p in products if p is not None])
    except Exception as check_error:
        db.session.rollback()
        app.logger.warning(f"Low-stock check after billing failed: {check_error}")
    return {'bill_id': bill.id, 'bill_number': bill.bill_number, 'message': 'Bill generated successfully'}, 201

# --- Old and new goods of one item: old ones are sold first ----------------------
def _by_date(lots):
    """The goods whose date ends first come first. Goods without a date keep the
    place in which they came."""
    so_far, place = datetime.min.date(), {}
    for lot in sorted(lots, key=lambda x: (not x.opening, x.id or 1 << 62)):
        if lot.expiry_date:
            so_far = max(so_far, lot.expiry_date)
        place[lot] = (lot.expiry_date or so_far, len(place))
    return sorted(lots, key=place.get)

def goods_here(product_ids):
    """{product id: its goods still in the shop}, only for items with rows."""
    out = {}
    if product_ids:
        for lot in StockIn.query.filter(StockIn.product_id.in_(product_ids), StockIn.remaining > 0).order_by(StockIn.id):
            out.setdefault(lot.product_id, []).append(lot)
    return out

def _take(product, lots, units):
    """`units` leave, from the first of `lots` on. Returns the average buying
    price of one of them, or None when it is not known."""
    left, paid = units, 0.0
    for lot in lots:
        part = min(lot.remaining, left)
        if part > 0:
            lot.remaining = round(lot.remaining - part, 3)
            left = round(left - part, 6)
            paid += part * (lot.cost_price or product.cost_price or 0)
    return round(paid / (units - left), 4) or None if units - left > 0 else None

def _sell(product, lots, units):
    """Goods of a bill leave. Goods past their date stay to the end: they are
    thrown away, not sold."""
    today = ist_today()
    order = _by_date(lots)
    return _take(product, [x for x in order if not (x.expiry_date and x.expiry_date < today)]
                 + [x for x in order if x.expiry_date and x.expiry_date < today], units)

def _add_up(product, lots):
    """The stock was typed in by hand (or changed elsewhere): make the goods add
    up to it. More = the last delivery was bigger. Less = the old goods are gone,
    but if they cannot explain it, the last delivery was smaller than typed."""
    more = round((product.stock_quantity or 0) - sum(x.remaining for x in lots), 3)
    last = max(lots, key=lambda x: (not x.opening, x.id or 1 << 62))
    if more > 0:
        last.remaining = round(last.remaining + more, 3)
        last.quantity = max(last.quantity, last.remaining)
    elif more < 0:
        order = _by_date(lots)
        old = sum(x.remaining for x in lots if x is not last)
        _take(product, order if -more <= old + 1e-6 else [last] + [x for x in reversed(order) if x is not last], -more)

def _first_date(product, lots):
    """The item shows the date that ends first. When those goods are gone the
    next date takes over by itself, and the offer that was made for them ends."""
    here = [x for x in lots if x.remaining > 0]
    if not here:
        return
    first = min((x.expiry_date for x in here if x.expiry_date), default=None)
    if product.expiry_date and (first is None or first > product.expiry_date):
        product.offer_percent = None
    product.expiry_date = first

def _come_back(product, units, cost):
    """Goods of a bill come back: to the goods with the same buying price, else
    to those sold last. Called before the stock itself is changed."""
    lots = StockIn.query.filter_by(product_id=product.id).order_by(StockIn.id).all()
    if not lots or ((product.stock_quantity or 0) > 0 and not any(x.remaining > 0 for x in lots)):
        return
    same = lambda x: abs((x.cost_price or product.cost_price or 0) - (cost or 0)) < 0.005
    order = list(reversed(_by_date(lots)))
    left = units
    for lot in [x for x in order if same(x)] + [x for x in order if not same(x)]:
        part = min(round(lot.quantity - lot.remaining, 3), left)
        if part > 0:
            lot.remaining = round(lot.remaining + part, 3)
            left = round(left - part, 6)
    if left > 0:  # sold before the first refill was typed: there is no place for them yet
        lot = next((x for x in order if same(x) and x.remaining > 0), None) or max(lots, key=lambda x: x.id)
        lot.remaining = round(lot.remaining + left, 3)
        lot.quantity = max(lot.quantity, lot.remaining)
    _first_date(product, lots)

def _expiry_quantity(product, lots):
    """How many of the stock have the date the item shows (or are past their
    date). None = all of them."""
    if not product.expiry_date or not lots:
        return None
    today = ist_today()
    return sum(x.remaining for x in lots if x.expiry_date and (x.expiry_date == product.expiry_date or x.expiry_date < today))

def goods_worth():
    """Everything in the shop at its buying price, old goods at their old one."""
    own = db.session.query(db.func.sum(Product.cost_price * Product.stock_quantity)).filter(Product.stock_quantity > 0).scalar()
    other = db.session.query(db.func.sum((StockIn.cost_price - db.func.coalesce(Product.cost_price, 0)) * StockIn.remaining)).join(
        Product, Product.id == StockIn.product_id).filter(StockIn.remaining > 0, StockIn.cost_price > 0).scalar()
    return round(float(own or 0) + float(other or 0), 2)

def _put_back(item, units):
    """Goods of a bill line go back into the stock of the SAME product."""
    product = db.session.get(Product, item.product_id) if item.product_id else None
    if product is None and item.stock_taken is None:  # bills from before Dec 2026 had no product id
        product = Product.query.filter(db.func.lower(Product.name) == item.item_name.strip().lower()).first()
    if product is not None and units > 0:
        _come_back(product, units, item.cost_price)
        product.stock_quantity = round((product.stock_quantity or 0) + units, 3)
        product.updated_at = datetime.utcnow()

def _taken(item):
    return item.stock_taken if item.stock_taken is not None else float(sold_quantity(item) or 0)

@app.route('/api/customers/<int:customer_id>/ledger')
def api_customer_ledger(customer_id):
    """The customer's udhar page: every entry, newest first, with the balance
    after it. Wrong entries stay visible but count as zero."""
    customer = _customer(customer_id)
    if not customer:
        return jsonify({'success': False, 'error': 'Customer not found'}), 404
    customer_id = customer.id
    rows = []
    for e in UdharEntry.query.filter_by(customer_id=customer_id):
        rows.append({'type': 'old', 'id': e.id, 'at': e.created_at, 'amount': e.amount, 'note': e.note,
                     'void': bool(e.voided_at), 'effect': 0 if e.voided_at else e.amount})
    for b in Bill.query.options(selectinload(Bill.items)).filter(
            Bill.customer_id == customer_id, db.or_(Bill.credit_amount > 0, Bill.payment_mode.in_(('credit', 'split')))):
        void = b.payment_status == 'cancelled'
        names = ', '.join(i.item_name for i in b.items[:3]) + (' ...' if len(b.items) > 3 else '')
        rows.append({'type': 'bill', 'id': b.id, 'bill_number': b.bill_number, 'at': b.created_at, 'note': names,
                     'amount': b.total_amount if void else (b.credit_amount or 0), 'total': b.total_amount, 'status': b.payment_status,
                     'due': bill_due(b), 'void': void, 'effect': 0 if void else (b.credit_amount or 0)})
    for p in Payment.query.filter(Payment.customer_id == customer_id, db.or_(Payment.is_sale.is_(None), Payment.is_sale.is_(False))):
        if p.amount < 0:  # goods came back after the udhar was paid: this money went back to the customer
            bill = db.session.get(Bill, p.bill_id) if p.bill_id else None
            rows.append({'type': 'back', 'id': p.id, 'at': p.created_at, 'amount': -p.amount, 'mode': p.payment_mode, 'note': p.notes or '',
                         'bill_number': bill.bill_number if bill else None, 'void': False, 'effect': -p.amount})
            continue
        rows.append({'type': 'payment', 'id': p.id, 'at': p.created_at, 'amount': p.amount, 'mode': p.payment_mode,
                     'note': p.notes or p.reference_number or '', 'void': bool(p.voided_at), 'effect': 0 if p.voided_at else -p.amount})
    # Old udhar comes first whatever day it was typed in: it is the oldest debt.
    rows.sort(key=lambda r: (r['type'] != 'old', r['at'] or datetime.min, r['id']))
    balance = 0.0
    for r in rows:
        balance = round(balance + r.pop('effect'), 2)
        r['balance'] = balance
        r['at'] = utc_iso(r['at'])
    rows.reverse()
    joined = Customer.query.execution_options(joined=True).filter(Customer.joined_into == customer_id).order_by(Customer.joined_at).all()
    return jsonify({'success': True, 'customer': _customer_dict(customer, balance), 'entries': rows,
                    'joined': [{'id': c.id, 'name': c.name, 'phone': c.phone, 'at': utc_iso(c.joined_at)} for c in joined]})

def _bill_dict(b):
    """Money side of one bill, the same everywhere in the app."""
    return {
        'id': b.id,
        'bill_number': b.bill_number,
        'customer_id': b.customer_id,
        'customer_name': b.customer.name if b.customer else (b.customer_name or 'Walk-in Customer'),
        'customer_phone': (b.customer.phone or None) if b.customer else None,
        'total_amount': b.total_amount,
        'payment_mode': b.payment_mode,
        'payment_status': b.payment_status,
        'cash_amount': b.cash_amount or 0, 'online_amount': b.online_amount or 0,
        'credit_amount': b.credit_amount or 0, 'due': bill_due(b),
        'staff_cut': None if staff_mode_on() else b.staff_cut,
        'generated_by': b.generated_by, 'by_role': b.by_role,
        'created_at': utc_iso(b.created_at)
    }

@app.route('/api/bills/<bill_number>')
def api_get_bill(bill_number):
    """Get bill details by bill number"""
    bill = Bill.query.filter_by(bill_number=bill_number).first()
    if not bill:
        return jsonify({'success': False, 'error': 'Bill not found'}), 404
    returns = BillReturn.query.filter_by(bill_id=bill.id).order_by(BillReturn.created_at).all()
    number_total = lambda which: next(({'number': n, 'total': v} for n, v in db.session.query(Bill.bill_number, Bill.total_amount).filter(which)), None)
    return jsonify(dict(
        _bill_dict(bill), success=True, subtotal=bill.subtotal, tax_amount=bill.tax_amount,
        discount_amount=bill.discount_amount, tax_inclusive=bool(bill.tax_inclusive), round_off=bill.round_off,
        include_dates=bill.include_dates,
        offer_code=bill.offer_code, offer_off=bill.offer_off,
        replaces=number_total(Bill.bill_number == bill.replaces) if bill.replaces else None,
        replaced_by=number_total(Bill.replaces == bill.bill_number) if bill.payment_status == 'cancelled' else None,
        returns=[{'amount': r.amount, 'mode': (r.refund_mode or '').replace('udhar-', ''), 'note': r.note, 'at': utc_iso(r.created_at)} for r in returns],
        items=[{
            'id': item.id,
            'product_id': item.product_id,
            'item_name': item.item_name,
            'quantity': item.quantity,
            'unit_price': item.unit_price,
            'total_price': item.total_price,
            'weight': item.weight,
            'price_per_kg': item.price_per_kg,
            'unit': item.unit,
            'gst_rate': item.gst_rate,
            'hsn_code': item.hsn_code,
            'mfg_date': item.mfg_date.strftime('%d/%m/%Y') if item.mfg_date else None,
            'exp_date': item.exp_date.strftime('%d/%m/%Y') if item.exp_date else None,
            'offer_off': item.offer_off, 'offer_code': item.offer_code
        } for item in bill.items]))

@app.route('/api/bills', methods=['GET'])
def list_bills():
    """Bills, newest first. Filters: status (paid | pending | cancelled |
    udhar), mode (cash | online: bills on which money came this way), q (bill number,
    customer name or phone, name of an item), day=today|yesterday|YYYY-MM-DD,
    page/per_page (or limit for the old callers)."""
    query = Bill.query.outerjoin(Customer, Bill.customer_id == Customer.id).options(
        selectinload(Bill.items), selectinload(Bill.customer))
    status = request.args.get('status', '').strip()
    if status == 'udhar':
        query = query.filter(Bill.payment_status.in_(('pending', 'partial')))
    elif status:
        query = query.filter(Bill.payment_status == status)
    way = {'cash': Bill.cash_amount, 'online': Bill.online_amount}.get(request.args.get('mode', ''))
    if way is not None:
        query = query.filter(way > 0, Bill.payment_status != 'cancelled')
    q = request.args.get('q', '').strip()
    if q:
        like = f'%{q}%'
        query = query.filter(db.or_(Bill.bill_number.ilike(like), Bill.customer_name.ilike(like),
                                    Customer.name.ilike(like), Customer.phone.ilike(like),
                                    Bill.items.any(BillItem.item_name.ilike(like))))
    day = request.args.get('day', '').strip()
    if day:
        d = ist_today() if day == 'today' else ist_today() - timedelta(days=1) if day == 'yesterday' else _parse_date(day)
        if d:
            start = ist_day_start_utc(d)
            query = query.filter(Bill.created_at >= start, Bill.created_at < start + timedelta(days=1))
    query = query.order_by(Bill.created_at.desc(), Bill.id.desc())
    page = min(max(request.args.get('page', 0, type=int), 0), 100000)
    if page:
        per_page = min(max(request.args.get('per_page', 30, type=int), 1), 100)
        pg = query.paginate(page=page, per_page=per_page, error_out=False)
        rows, extra = pg.items, {'page': pg.page, 'pages': pg.pages, 'total': pg.total}
        if not staff_mode_on():  # of all pages; a cancelled bill is no sale
            extra['sum'] = round(float(query.filter(Bill.payment_status != 'cancelled').order_by(None).with_entities(
                db.func.sum(Bill.total_amount)).scalar() or 0), 2)
    else:
        rows, extra = query.limit(min(max(request.args.get('limit', 20, type=int), 1), 100)).all(), {}
    return jsonify(dict(extra, bills=[dict(_bill_dict(b), item_count=len(b.items), goods=[i.item_name for i in b.items[:2]]) for b in rows]))

def _undo_bill(bill, note):
    """Stock goes back, the bill leaves sales and udhar, and the money received for it
    is booked as given back today. Returns that money. The caller commits."""
    _lock_goods(i.product_id for i in bill.items)  # another counter may be selling them right now
    for item in bill.items:
        _put_back(item, _taken(item))
        item.stock_taken = 0
    back = {'cash': bill.cash_amount or 0, 'upi': bill.online_amount or 0}
    for ret in BillReturn.query.filter_by(bill_id=bill.id):
        if ret.refund_mode in back:
            back[ret.refund_mode] -= ret.amount
    # A cash bill refunded by UPI (or the other way round): net the two.
    for a, b in (('cash', 'upi'), ('upi', 'cash')):
        if back[a] < 0:
            back[b] += back[a]
            back[a] = 0
    for refund_mode, amount in back.items():
        if amount > 0.004:
            db.session.add(BillReturn(bill_id=bill.id, amount=round(amount, 2), refund_mode=refund_mode, note=note))
    bill.payment_status = 'cancelled'
    bill.credit_amount = bill.credit_paid = 0
    if bill.customer_id:
        settle_udhar(bill.customer_id)
    return back

@app.route('/api/bills/<bill_number>/cancel', methods=['POST'])
def cancel_bill(bill_number):
    """Cancel a wrong bill: stock goes back, it leaves sales and udhar, and
    money already received is booked as given back today.
    The bill is kept (marked CANCELLED) so the record stays honest."""
    bill, _ = _bill_to_change(bill_number)
    if not bill:
        return jsonify({'success': False, 'error': 'Bill not found'}), 404
    if bill.payment_status == 'cancelled':
        return jsonify({'success': False, 'error': 'This bill is already cancelled'}), 400
    try:
        back = _undo_bill(bill, 'Bill cancelled')
        db.session.commit()
        return jsonify({'success': True, 'bill_number': bill.bill_number,
                        'cash_back': round(max(back['cash'], 0), 2), 'online_back': round(max(back['upi'], 0), 2)})
    except Exception as e:
        db.session.rollback()
        app.logger.error(f"Cancel bill failed: {e}")
        return jsonify({'success': False, 'error': 'Could not cancel the bill'}), 500

@app.route('/api/bills/<bill_number>/return', methods=['POST'])
@once
def return_bill_items(bill_number):
    """Customer brings back part of a bill. Stock goes back, the bill shrinks
    (GST and discount in proportion). Udhar still due on the bill is reduced
    first; only what was really paid is given back as cash/UPI."""
    bill, _ = _bill_to_change(bill_number)
    if not bill:
        return jsonify({'success': False, 'error': 'Bill not found'}), 404
    if bill.payment_status == 'cancelled':
        return jsonify({'success': False, 'error': 'This bill is cancelled'}), 400
    data = request.get_json() or {}
    wanted = data.get('items') or []
    by_id = {it.id: it for it in bill.items}
    plan, lines = [], []
    try:
        for w in wanted:
            item = by_id.get(int(w.get('id')))
            qty = float(w.get('quantity'))
            if item is None or not (0 < qty <= item.quantity + 1e-9):
                raise ValueError
            plan.append((item, qty))
    except (TypeError, ValueError):
        return jsonify({'success': False, 'error': 'Return quantity is not valid'}), 400
    if not plan or len({it.id for it, _ in plan}) != len(plan):
        return jsonify({'success': False, 'error': 'Choose at least one item to return'}), 400
    _lock_goods(i.product_id for i in bill.items)  # another counter may be selling them right now
    old_total, old_sub, due = bill.total_amount, bill.subtotal or 0, bill_due(bill)
    # What an offer took off one item goes back with that item; the rest of the discount in proportion.
    old_off, old_net = sum(i.offer_off or 0 for i in bill.items), old_sub - (bill.discount_amount or 0)
    try:
        for item, qty in plan:
            share = qty / item.quantity
            back = _taken(item) * share
            _put_back(item, round(back, 3))
            if item.stock_taken is not None:
                item.stock_taken = round(item.stock_taken - back, 3)
            lines.append(f"{item.item_name} x {qty:g}")
            item.total_price = round(item.total_price * (1 - share), 2)
            if item.offer_off:
                item.offer_off = round(item.offer_off * (1 - share), 2)
            if item.weight:
                item.weight = round(item.weight * (1 - share), 3)
            item.quantity = round(item.quantity - qty, 3)
            if item.quantity <= 1e-9:
                db.session.delete(item)
        db.session.flush()
        rest_of_it = BillItem.query.filter_by(bill_id=bill.id).all()
        new_sub, new_off = round(sum(i.total_price for i in rest_of_it), 2), sum(i.offer_off or 0 for i in rest_of_it)
        ratio = (new_sub - new_off) / (old_sub - old_off) if old_sub - old_off > 0.004 else 0
        bill.subtotal = new_sub
        bill.discount_amount = round(new_off + max((bill.discount_amount or 0) - old_off, 0) * ratio, 2)
        if bill.offer_off:
            bill.offer_off = round(bill.offer_off * ratio, 2)
        bill.tax_amount = round((bill.tax_amount or 0) * ((new_sub - bill.discount_amount) / old_net if old_net > 0.004 else 0), 2)
        bill.total_amount = round(new_sub + (0 if bill.tax_inclusive else bill.tax_amount) - bill.discount_amount, 2)
        if bill.round_off is not None:  # a bill in whole rupees stays one, so no paise are given back
            whole = float(int(bill.total_amount + 0.5)) or bill.total_amount
            bill.round_off, bill.total_amount = round(whole - bill.total_amount, 2), whole
        refund = round(old_total - bill.total_amount, 2)
        note = '; '.join(lines)[:300]
        less_udhar = min(refund, due)
        rest = round(refund - less_udhar, 2)
        wants = data.get('refund_mode')
        if wants == 'udhar':  # keep the rest as an advance for this customer
            extra = min(rest, max((bill.credit_amount or 0) - less_udhar, 0))
            less_udhar, rest = less_udhar + extra, round(rest - extra, 2)
        mode = wants if wants in ('cash', 'upi') else 'cash'
        if less_udhar > 0.004:
            bill.credit_amount = round((bill.credit_amount or 0) - less_udhar, 2)
            db.session.add(BillReturn(bill_id=bill.id, amount=round(less_udhar, 2), refund_mode='udhar', note=note))
        if rest > 0.004:
            # First the money paid at the counter for this bill. What is more than that was udhar the
            # customer has paid since: then that udhar AND that payment get smaller, else the
            # customer keeps an advance for money that is already back in their hand.
            given = db.session.query(db.func.sum(BillReturn.amount)).filter(
                BillReturn.bill_id == bill.id, BillReturn.refund_mode.in_(('cash', 'upi'))).scalar() or 0
            counter = min(rest, max(round((bill.cash_amount or 0) + (bill.online_amount or 0) - given, 2), 0))
            of_udhar = round(rest - counter, 2)
            if counter > 0.004:
                db.session.add(BillReturn(bill_id=bill.id, amount=counter, refund_mode=mode, note=note))
            if of_udhar > 0.004:
                db.session.add(BillReturn(bill_id=bill.id, amount=of_udhar, refund_mode='udhar-' + mode, note=note))
                bill.credit_amount = round(max((bill.credit_amount or 0) - of_udhar, 0), 2)
                db.session.add(Payment(customer_id=bill.customer_id, bill_id=bill.id, amount=-of_udhar, payment_mode=mode,
                                       is_sale=False, reference_number='', notes=note))
        else:
            rest = 0
        if new_sub <= 0:
            bill.payment_status = 'cancelled'
        if bill.customer_id:
            settle_udhar(bill.customer_id)
        db.session.commit()
        return jsonify({'success': True, 'refund_amount': refund, 'refund_mode': mode if rest else 'udhar', 'cash_back': rest,
                        'udhar_less': round(less_udhar, 2), 'new_total': bill.total_amount, 'payment_status': bill.payment_status})
    except Exception as e:
        db.session.rollback()
        app.logger.error(f"Return failed: {e}")
        return jsonify({'success': False, 'error': 'Could not save the return'}), 500

def _offer_pct(value):
    """Offer % for a product (1-90), or None to remove the offer."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return round(v, 1) if 0 < v <= 90 else None

@app.route('/api/offers/expiring', methods=['POST', 'DELETE'])
def offers_expiring():
    """Put the same offer on every product expiring within `days` (default 7,
    not yet expired, in stock) - or remove all expiry offers with DELETE."""
    if request.method == 'DELETE':
        n = Product.query.filter(Product.offer_percent.isnot(None)).update({'offer_percent': None})
        db.session.commit()
        return jsonify({'success': True, 'cleared': n})
    data = request.get_json() or {}
    pct = _offer_pct(data.get('percent'))
    if pct is None:
        return jsonify({'success': False, 'error': 'Choose an offer between 1% and 90%'}), 400
    try:
        days = min(max(int(data.get('days', 7)), 1), 60)
    except (TypeError, ValueError):
        days = 7
    today = ist_today()
    rows = Product.query.filter(Product.expiry_date.isnot(None), Product.expiry_date >= today,
                                Product.expiry_date <= today + timedelta(days=days),
                                Product.stock_quantity > 0).all()
    for p in rows:
        p.offer_percent = pct
    db.session.commit()
    return jsonify({'success': True, 'count': len(rows), 'percent': pct})

@app.route('/api/offer-codes', methods=['GET', 'POST'])
@once
def offer_codes():
    """Offers that need a code. GET: those that run now. The bill screen keeps
    them on the phone, so a code works without internet too."""
    if request.method == 'POST':
        data = request.get_json(silent=True) or {}
        code = str(data.get('code') or '').strip().upper()
        percent, rupees = _offer_pct(data.get('percent')), _amount(data.get('rupees'))
        least = _amount(data.get('min_total'))
        ends = _parse_date(data.get('ends_on'))
        item = str(data.get('product_id') or '')
        product = db.session.get(Product, int(item)) if item.isdigit() and len(item) < 10 else None
        problem = None
        if not _re.fullmatch(r'[A-Z0-9]{3,12}', code):
            problem = 'The code needs 3 to 12 letters or numbers, without spaces'
        elif bool(percent) == bool(rupees):
            problem = 'Enter the discount: from 1% to 90%, or in rupees'
        elif data.get('product_id') and product is None:
            problem = 'Product not found'
        elif ends and ends < ist_today():
            problem = 'The last day of the offer is already over'
        elif rupees and least and rupees >= least:
            problem = 'The discount must be less than what the customer has to buy for'
        elif Offer.query.filter(Offer.code == code, Offer.stopped_at.is_(None),
                                db.or_(Offer.ends_on.is_(None), Offer.ends_on >= ist_today())).first():
            problem = 'An offer with this code is already running'
        if problem:
            return jsonify({'success': False, 'error': problem}), 400
        # An old offer with the same code is over: only the new one counts from now on.
        Offer.query.filter(Offer.code == code, Offer.stopped_at.is_(None)).update({'stopped_at': datetime.utcnow()})
        offer = Offer(code=code, product_id=product.id if product else None, percent=percent, rupees=rupees, min_total=least, ends_on=ends)
        db.session.add(offer)
        db.session.commit()
        return jsonify({'success': True, 'offer': _offer_dict(offer, {})}), 201
    running = Offer.query.filter(Offer.stopped_at.is_(None), db.or_(Offer.ends_on.is_(None), Offer.ends_on >= ist_today())).order_by(Offer.id.desc()).all()
    used = {}
    if running and not staff_mode_on():
        first, codes = min(o.created_at for o in running), [o.code for o in running]
        for code, at, whole, lines in db.session.query(
                Bill.offer_code, Bill.created_at, Bill.offer_off,
                db.select(db.func.sum(BillItem.offer_off)).where(BillItem.bill_id == Bill.id, BillItem.offer_code == Bill.offer_code).correlate(Bill).scalar_subquery()).filter(
                Bill.offer_code.in_(codes), Bill.created_at >= first, Bill.payment_status != 'cancelled'):
            used.setdefault(code, []).append((at, (whole or 0) + (lines or 0)))
    return jsonify({'success': True, 'codes': [_offer_dict(o, used) for o in running]})

def _offer_dict(o, used):
    mine = [off for at, off in used.get(o.code, ()) if at >= o.created_at]
    return {'id': o.id, 'code': o.code, 'product_id': o.product_id, 'percent': o.percent, 'rupees': o.rupees, 'min_total': o.min_total,
            'ends_on': o.ends_on.isoformat() if o.ends_on else None, 'used': len(mine), 'given': round(sum(mine), 2)}

@app.route('/api/offer-codes/<int:offer_id>', methods=['DELETE'])
def stop_offer_code(offer_id):
    """Stop an offer: the code does not work from now on. Old bills stay as they are."""
    offer = db.session.get(Offer, offer_id)
    if not offer:
        return jsonify({'success': False, 'error': 'Not found'}), 404
    offer.stopped_at = offer.stopped_at or datetime.utcnow()
    db.session.commit()
    return jsonify({'success': True})

OFFER_DAYS = 90  # "bought it before" looks back this far

@app.route('/api/offers/people')
def offer_people():
    """To whom an offer can go on WhatsApp: customers with a mobile number who said
    yes, and those who bought one of the items (?items=1,2) in the last months -
    these can be asked. Only bills with the customer's name on them count."""
    ids = [int(x) for x in request.args.get('items', '').split(',') if x.isdigit() and len(x) < 10][:200]
    bought = {}
    if ids:
        since = datetime.utcnow() - timedelta(days=OFFER_DAYS)
        for who, item, times, last in db.session.query(
                Bill.customer_id, BillItem.product_id, db.func.count(db.distinct(Bill.id)), db.func.max(Bill.created_at)).join(
                BillItem, BillItem.bill_id == Bill.id).filter(
                Bill.customer_id.isnot(None), Bill.payment_status != 'cancelled', Bill.created_at >= since,
                BillItem.product_id.in_(ids)).group_by(Bill.customer_id, BillItem.product_id):
            bought.setdefault(who, []).append({'id': item, 'times': times, 'last': utc_iso(last)})
    out, no_phone = [], 0
    for c in Customer.query.filter(db.or_(Customer.offers_at.isnot(None), Customer.id.in_(list(bought)))):
        if not _clean_mobile(c.phone):
            no_phone += 1
            continue
        out.append({'id': c.id, 'name': c.name, 'phone': c.phone, 'address': c.address or '', 'offers': bool(c.offers_at),
                    'offer_sent_at': utc_iso(c.offer_sent_at), 'bought': sorted(bought.get(c.id, []), key=lambda x: -x['times'])})
    out.sort(key=lambda x: (not x['offers'], -sum(b['times'] for b in x['bought']), x['name'].lower()))
    return jsonify({'success': True, 'people': out, 'no_phone': no_phone, 'days': OFFER_DAYS})

@app.route('/api/customers/<int:customer_id>/offers', methods=['POST'])
def customer_offers(customer_id):
    """{yes: true/false} what the customer said about offers; {sent: true} WhatsApp was opened."""
    customer = _customer(customer_id)
    if not customer:
        return jsonify({'error': 'Customer not found'}), 404
    data = request.get_json(silent=True) or {}
    if 'yes' in data:
        _say_offers(customer, data['yes'] is True)
    if data.get('sent') is True:
        if not customer.offers_at:
            return jsonify({'error': 'Ask the customer first'}), 409
        customer.offer_sent_at = datetime.utcnow()
    db.session.commit()
    return jsonify(dict(_customer_dict(customer), success=True))

@app.route('/api/auth/channel', methods=['POST'])
def save_channel():
    """The shop's WhatsApp channel (the link WhatsApp itself gives); empty removes it."""
    url = str((request.get_json(silent=True) or {}).get('url') or '').strip()
    found = _re.search(r'https://(?:www\.)?whatsapp\.com/channel/([A-Za-z0-9]{10,40})(?![A-Za-z0-9])', url)
    if url and not found:
        return jsonify({'success': False, 'error': 'This is not the link of a WhatsApp channel'}), 400
    current_user.channel_url = f'https://whatsapp.com/channel/{found.group(1)}' if found else None
    db.session.commit()
    return jsonify({'success': True, 'channel_url': current_user.channel_url or ''})

@app.route('/export/gst.csv')
def export_gst():
    """GST summary for a month, grouped by HSN and rate (for the accountant)."""
    raw = (request.args.get('month') or '').strip()          # YYYY-MM, default this month
    today = ist_today()
    try:
        y, m = (int(x) for x in raw.split('-')) if raw else (today.year, today.month)
        first = today.replace(year=y, month=m, day=1)
    except (ValueError, TypeError):
        first = today.replace(day=1)
    nxt = (first.replace(day=28) + timedelta(days=4)).replace(day=1)
    start, end = ist_day_start_utc(first), ist_day_start_utc(nxt)
    groups = {}
    bills = Bill.query.options(selectinload(Bill.items)).filter(
        Bill.created_at >= start, Bill.created_at < end, Bill.payment_status != 'cancelled').all()
    for b in bills:
        keep = left_after_offers(b.subtotal, b.discount_amount, sum(it.offer_off or 0 for it in b.items))
        for it in b.items:
            rate = it.gst_rate if (b.tax_amount and it.gst_rate is not None) else 0
            key = (it.hsn_code or '', rate)
            g = groups.setdefault(key, [0.0, 0.0])
            taxable = (it.total_price - (it.offer_off or 0)) * keep
            if b.tax_inclusive:  # the price already contains the GST
                taxable /= 1 + rate / 100
            g[0] += taxable
            g[1] += taxable * rate / 100
    rows = [[hsn or '(no HSN)', f'{rate:g}%', round(t, 2), round(g / 2, 2), round(g / 2, 2), round(g, 2), round(t + g, 2)]
            for (hsn, rate), (t, g) in sorted(groups.items())]
    rows.append(['TOTAL', '', round(sum(r[2] for r in rows), 2), round(sum(r[3] for r in rows), 2),
                 round(sum(r[4] for r in rows), 2), round(sum(r[5] for r in rows), 2), round(sum(r[6] for r in rows), 2)])
    return _csv_response(f"GST_Summary_{first.strftime('%b-%Y')}.csv",
                         ['HSN', 'GST rate', 'Taxable value (Rs)', 'CGST (Rs)', 'SGST (Rs)', 'Total GST (Rs)', 'Total (Rs)'], rows)

# --- Backup and restore ---------------------------------------------------------
# (name in the file, table, columns pointing at another table of the file).
# Parents first: a restored row gets a new id and its children follow it.
BACKUP_TABLES = (
    ('products', Product, {}), ('product_photos', ProductPhoto, {'product_id': 'products'}), ('stock_in', StockIn, {'product_id': 'products'}),
    ('offers', Offer, {'product_id': 'products'}),
    ('customers', Customer, {}), ('suppliers', Supplier, {}), ('staff', Staff, {}),
    ('bills', Bill, {'customer_id': 'customers', 'joined_from': 'customers'}),
    ('bill_items', BillItem, {'bill_id': 'bills', 'product_id': 'products'}),
    ('payments', Payment, {'customer_id': 'customers', 'joined_from': 'customers', 'bill_id': 'bills'}),
    ('udhar_entries', UdharEntry, {'customer_id': 'customers', 'joined_from': 'customers'}),
    ('bill_returns', BillReturn, {'bill_id': 'bills'}),
    ('expenses', Expense, {}), ('supplier_entries', SupplierEntry, {'supplier_id': 'suppliers'}),
    ('day_closings', DayClose, {}))
SHOP_SECRETS = ('password_hash', 'owner_pin_hash', 'recovery_hash')

def shop_dump(user, photos=True, secrets=False):
    """Everything of ONE shop as plain values. photos=False leaves them out."""
    def rows(table, where, skip=()):
        cols = [c for c in table.columns if c.name not in skip]
        return [{c.name: v.isoformat() if hasattr(v, 'isoformat') else v for c, v in zip(cols, r)}
                for r in db.session.execute(db.select(*cols).where(where).order_by(table.c.id))]
    shop = User.__table__
    dump = {'app': 'Kirana Konnect', 'version': APP_VERSION, 'exported_at_ist': ist_now().strftime('%d/%m/%Y %I:%M %p'),
            'shop': rows(shop, shop.c.id == user.id, () if secrets else SHOP_SECRETS)}
    for name, model, _ in BACKUP_TABLES:
        if photos or name != 'product_photos':
            dump[name] = rows(model.__table__, model.__table__.c.shop_id == user.id)
    return dump

@app.route('/export/backup.json')
def export_backup():
    """Full copy of the shop's data in one file (kept on the phone / Drive).
    /api/restore reads the same file back."""
    import base64
    import json
    from flask import Response
    # The daily copy on the phone goes without photos, to save mobile data.
    dump = shop_dump(current_user, photos=request.args.get('photos') != '0')
    for p in dump.get('product_photos', ()):
        p['data'] = base64.b64encode(p['data']).decode()
    name = f"KiranaKonnect_Backup_{ist_now().strftime('%d-%b-%Y')}.json"
    return Response(json.dumps(dump, ensure_ascii=False), mimetype='application/json',
                    headers={'Content-Disposition': f'attachment; filename="{name}"'})

def _from_backup(col, value):
    """One value of the file in the type its column needs."""
    if value is None:
        return None
    kind = col.type.python_type
    if kind is datetime:
        return datetime.fromisoformat(str(value))
    if kind.__name__ == 'date':
        return datetime.fromisoformat(str(value)[:10]).date()
    if kind is bool:
        return bool(value)
    if kind is bytes:
        import base64
        data = base64.b64decode(value, validate=True)
        if not _photo_kind(data):
            raise ValueError('not a photo')
        return data
    if kind in (int, float):
        v = kind(value)
        if v != v or abs(v) > 1e12:
            raise ValueError('number out of range')
        return v
    return str(value)[:getattr(col.type, 'length', None)]

def put_back(dump, user):
    """Replace everything in the shop of `user` by a backup file. Returns the
    number of rows per table. The caller commits, or rolls all of it back."""
    uid = user.id
    # A copy without photos: the photos that are here now stay with the items of the same name.
    here = {} if 'product_photos' in dump else {
        n.strip().lower(): d for n, d in db.session.query(Product.name, ProductPhoto.data).join(ProductPhoto, ProductPhoto.product_id == Product.id)}
    _erase_shop_rows(uid)
    ids, counts = {}, {}
    for name, model, links in BACKUP_TABLES:
        cols = [c for c in model.__table__.columns if c.name not in ('id', 'shop_id')]
        made = []
        for row in dump.get(name) or []:
            values, lost = {}, False
            for c in cols:
                if c.name not in row:
                    continue
                v = _from_backup(c, row[c.name])
                if v is not None and c.name in links:
                    v = ids[links[c.name]].get(v)
                    lost = lost or (v is None and not c.nullable)
                if v is not None:
                    values[c.name] = v
            if not lost:
                made.append((row.get('id'), model(shop_id=uid, **values)))
        db.session.add_all([m for _, m in made])
        db.session.flush()
        ids[name] = {old: m.id for old, m in made}
        counts[name] = len(made)
        if name == 'customers':
            for _, c in made:
                c.joined_into = ids[name].get(c.joined_into)
        elif name == 'products':
            for _, p in made:
                data = here.pop(p.name.strip().lower(), None)
                p.photo = _photo_mark(data) if data else None
                if data:
                    db.session.add(ProductPhoto(shop_id=uid, product_id=p.id, data=data))
        elif name == 'product_photos':
            items = {m.product_id: _photo_mark(m.data) for _, m in made}
            for p in Product.query.filter(Product.shop_id == uid, Product.id.in_(items)) if items else ():
                p.photo = items[p.id]
    # Never give out a bill number that is already used in the file.
    own = _re.compile(rf'^KK{uid}-\d{{4}}-(\d+)$')
    used = [int(m.group(1)) for m in (own.match(str(b.get('bill_number'))) for b in dump['bills']) if m]
    user.bill_seq = max([user.bill_seq or 0] + used)
    user.demo_at = None
    old_shop = (dump.get('shop') or [{}])[0]
    for field in ('shop_address', 'gst_number', 'upi_id', 'gst_default', 'channel_url'):  # only fill what is still empty here
        if not getattr(user, field) and old_shop.get(field):
            setattr(user, field, _from_backup(User.__table__.columns[field], old_shop[field]))
    return counts

@app.route('/api/restore', methods=['POST'])
def restore_backup():
    """Put a backup file back. It REPLACES this shop's data (the app saves a
    fresh copy on the phone first). Everything happens in one transaction: if
    any part of the file is damaged, nothing at all is changed."""
    data = request.get_json(silent=True) or {}
    if _rate_limited('restore', current_user.id, limit=5, window=900):
        return jsonify({'success': False, 'error': 'Too many attempts. Please wait 15 minutes.'}), 429
    if not current_user.check_password(data.get('password') or ''):
        _rate_hit('restore', current_user.id)
        return jsonify({'success': False, 'error': 'Password is wrong'}), 400
    dump = data.get('backup')
    if data.get('server_copy'):
        try:
            dump = BACKUP and BACKUP.read(int(data['server_copy']), shop_key(current_user))
        except Exception as e:
            app.logger.error(f"Server copy not readable: {type(e).__name__}")
            return jsonify({'success': False, 'error': 'Could not read that copy right now. Please try again.'}), 503
    if not isinstance(dump, dict) or dump.get('app') != 'Kirana Konnect' or not isinstance(dump.get('bills'), list) \
            or not isinstance(dump.get('products'), list):
        return jsonify({'success': False, 'error': 'This is not a Kirana Konnect backup file'}), 400
    try:
        counts = put_back(dump, current_user)
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        app.logger.warning(f"Restore refused: {type(e).__name__}")
        return jsonify({'success': False, 'error': 'The backup file is damaged. Nothing was changed.'}), 400
    _upgrade_old_bills()  # a file from before Dec 2026
    return jsonify({'success': True, 'counts': counts})

@app.route('/bills')
def bills_page():
    return render_template('bills.html')

# --- The daily copy in a second database (daily_backup.py) ----------------------
from daily_backup import Backup
try:
    BACKUP = Backup(os.environ.get('BACKUP_DATABASE_URL'), database_url)
except Exception as backup_error:  # a wrong address must not keep the shops closed
    BACKUP = None
    app.logger.error(f"BACKUP_DATABASE_URL is not usable, NO daily backup: {type(backup_error).__name__}")
def backup_off(env):
    """Why there is no daily copy, for /healthz: never a name or a value from the settings."""
    name, address = 'BACKUP_DATABASE_URL', _re.compile(r'postgres(ql)?://|neon\.tech', _re.I)
    if name in env:
        return 'wrong address' if env[name].strip() else f'off: {name} is empty'
    if any(address.search(k) for k in env):
        return f'off: the address is in the name box. Name: {name}, value: the address'
    if any('BACKUP' in k.upper() or address.search(v) for k, v in env.items() if k not in ('DATABASE_URL', 'OLD_DATABASE_URL')):
        return f'off: found under another name, it must be exactly {name}'
    return f'off: this server got no {name}'
_backup = {'next': 0.0, 'state': None if BACKUP else backup_off(os.environ)}
STARTED = ist_now().strftime('%d/%m/%Y %I:%M %p')  # /healthz: did the last deploy really start?

def shop_key(user):
    """Name of a shop in the second database. Not only the id: a new, empty first
    database starts again with shop 1."""
    return f"{user.id}-{user.created_at:%Y%m%d%H%M%S}" if user.created_at else str(user.id)

@app.before_request
def daily_backup_if_due():
    """The first visit of the day starts the copy, a little later and in the
    background, so nobody waits for it."""
    if BACKUP and _time.time() >= _backup['next']:
        import threading
        _backup['next'] = _time.time() + 3600  # also: try again in an hour when it fails
        job = threading.Timer(60, run_daily_backup)
        job.daemon = True
        job.start()

def run_daily_backup():
    """Copy every shop that has no copy of today yet. Returns how many were made."""
    made = failed = 0
    try:
        with app.app_context(), BACKUP.only_one() as mine:
            if not mine:
                return 0
            today = ist_today()
            done, shops = BACKUP.done(today), {shop_key(u): u.id for u in User.query.all()}
            for key, uid in shops.items():
                if key in done:
                    continue
                try:
                    dump = shop_dump(db.session.get(User, uid), secrets=True)
                    photos = {}
                    for p in dump['product_photos']:
                        mark = _photo_mark(p['data'])
                        photos[mark], p['data'] = p['data'], mark
                    BACKUP.save(key, today, dump, photos)
                    made += 1
                except Exception as e:  # the other shops still get theirs
                    failed += 1
                    app.logger.error(f"Daily backup of a shop failed: {type(e).__name__}")
                finally:
                    db.session.remove()
            BACKUP.tidy(set(shops), today)
            _backup['state'] = f'{failed} failed' if failed else str(today)
            if not failed:  # next one after midnight in India
                _backup['next'] = _time.time() + (datetime.combine(today + timedelta(days=1), datetime.min.time()) - ist_now()).total_seconds() + 60
            app.logger.info(f"Daily backup: {made} shops copied, {failed} failed")
    except Exception as e:
        _backup['state'] = 'failed'
        app.logger.error(f"Daily backup failed: {type(e).__name__}")
    return made

def backup_state():
    """'off', 'failed', or the day of the newest copy (for /healthz)."""
    if _backup['state'] is None:
        try:
            _backup['state'] = str(BACKUP.last_day() or 'not yet')
        except Exception:
            _backup['state'] = 'failed'
    return _backup['state']

@app.route('/api/server-copies')
def server_copies():
    """The copies of this shop in the second database, newest first."""
    try:
        rows = BACKUP.list(shop_key(current_user)) if BACKUP else []
    except Exception as e:
        app.logger.error(f"Server copies not readable: {type(e).__name__}")
        rows = []
    return jsonify({'on': bool(BACKUP), 'copies': [dict(r, made_at=utc_iso(r['made_at'])) for r in rows]})

def bring_all_shops_back():
    """The first database is lost and a new, empty one is set. With
    RESTORE_ALL_SHOPS=yes the start fills it from the newest copy of every shop,
    with the same sign-ins - all shops, or nothing and an error."""
    from sqlalchemy import text as _text
    if User.query.first() is not None:
        return 0
    if not BACKUP:
        raise RuntimeError('RESTORE_ALL_SHOPS needs BACKUP_DATABASE_URL')
    copies = BACKUP.newest_of_every_shop()
    try:
        for copy_id in copies:
            dump = BACKUP.read(copy_id)
            user = User(**{c.name: _from_backup(c, dump['shop'][0].get(c.name)) for c in User.__table__.columns if c.name in dump['shop'][0]})
            db.session.add(user)
            db.session.flush()
            demo = user.demo_at
            enter_shop(user)
            counts = put_back(dump, user)
            user.demo_at = demo
            missing = [n for n, *_ in BACKUP_TABLES if counts[n] != len(dump.get(n) or [])]
            if missing:
                raise RuntimeError('not complete: ' + ', '.join(missing))
        if copies and db.engine.dialect.name == 'postgresql':
            db.session.execute(_text("SELECT setval(pg_get_serial_sequence('\"user\"', 'id'), (SELECT max(id) FROM \"user\"))"))
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    finally:
        enter_shop(None)
    app.logger.info(f"All shops brought back from the daily backup: {len(copies)}")
    return len(copies)

if os.environ.get('RESTORE_ALL_SHOPS', '').strip().lower() == 'yes':
    # Two workers start together: the second waits and then finds the shops there.
    from sqlalchemy import text as _lt2
    with app.app_context(), db.engine.connect() as _turn:
        _lock = db.engine.dialect.name == 'postgresql'
        if _lock:
            _turn.execute(_lt2('SELECT pg_advisory_lock(727276)'))
        try:
            bring_all_shops_back()
        finally:
            if _lock:
                _turn.execute(_lt2('SELECT pg_advisory_unlock(727276)'))

# --- Excel-friendly CSV exports (open in Excel / Google Sheets) -----------------
def _csv_response(filename, header, rows):
    import csv, io
    from flask import Response
    # A name like "=1+1" must stay text in Excel, never become a formula.
    safe = lambda v: "'" + v if isinstance(v, str) and v[:1] in ('=', '+', '-', '@', '\t') else v
    buf = io.StringIO()
    buf.write('\ufeff')  # BOM so Excel shows ₹ and Hindi correctly
    w = csv.writer(buf)
    w.writerow(header)
    w.writerows([safe(v) for v in row] for row in rows)
    return Response(buf.getvalue(), mimetype='text/csv; charset=utf-8',
                    headers={'Content-Disposition': f'attachment; filename="{filename}"'})

@app.route('/export/<kind>.csv')
def export_csv(kind):
    stamp = ist_now().strftime('%d-%b-%Y')
    if kind == 'products':
        rows = [[p.name, p.category or '', p.barcode or '', product_unit(p),
                 round(p.cost_price or 0, 2), (p.price_per_kg or p.price) if p.is_weight_based else p.price,
                 p.stock_quantity, p.reorder_level, p.expiry_date.strftime('%d/%m/%Y') if p.expiry_date else '']
                for p in Product.query.order_by(Product.name).all()]
        return _csv_response(f'Stock_{stamp}.csv', ['Product', 'Category', 'Barcode', 'Unit', 'Buy price (Rs)',
                             'Sell price (Rs)', 'Stock', 'Reorder level', 'Expiry (DD/MM/YYYY)'], rows)
    if kind == 'bills':
        rows = [[b.bill_number, ist_str(b.created_at, '%d/%m/%Y'), ist_str(b.created_at, '%I:%M %p'),
                 b.customer.name if b.customer else (b.customer_name or 'Walk-in Customer'),
                 b.customer.phone if b.customer else '', b.payment_mode, b.payment_status,
                 b.subtotal, b.tax_amount or 0, b.discount_amount or 0, b.round_off or 0, b.total_amount, len(b.items),
                 b.cash_amount or 0, b.online_amount or 0, b.credit_amount or 0, bill_due(b)]
                for b in Bill.query.options(selectinload(Bill.items), selectinload(Bill.customer))
                .order_by(Bill.created_at.desc()).all()]
        return _csv_response(f'Bills_{stamp}.csv', ['Bill No', 'Date', 'Time', 'Customer', 'Phone', 'Payment mode',
                             'Status', 'Subtotal (Rs)', 'GST (Rs)', 'Discount (Rs)', 'Round off (Rs)', 'Total (Rs)', 'Items',
                             'Cash (Rs)', 'Online (Rs)', 'Udhar (Rs)', 'Still due (Rs)'], rows)
    if kind == 'udhar':
        balances = udhar_balances()
        rows = [[c.name, c.phone, c.address or '', balances[c.id]]
                for c in Customer.query.order_by(Customer.name).all() if balances.get(c.id, 0) > 0]
        rows.sort(key=lambda r: -r[3])
        return _csv_response(f'Udhar_{stamp}.csv', ['Customer', 'Phone', 'Address', 'Udhar due (Rs)'], rows)
    return jsonify({'success': False, 'error': 'Unknown export'}), 404

def _staff_dict(s):
    return {'id': s.id, 'name': s.name, 'role': s.role, 'phone': s.phone, 'absent_on': s.absent_on.isoformat() if s.absent_on else None}

def _staff_input(data, member=None):
    """(name, role, phone) as typed, or (None, answer). Two of one name could not be told
    apart on a bill, and 'Owner' / 'Staff' have a meaning of their own there."""
    name = ' '.join(str(data.get('name') or '').split())[:100]
    if not name or name.lower() in ('owner', 'staff'):
        return None, (jsonify({'success': False, 'error': 'Enter the name.'}), 400)
    same = Staff.query.filter(Staff.is_active.is_(True), db.func.lower(Staff.name) == name.lower())
    same = same.filter(Staff.id != member.id).first() if member else same.first()
    if same:
        return None, (jsonify({'success': False, 'error': f'{same.name} is already in your list'}), 409)
    return (name, str(data.get('role') or '').strip()[:50] or 'Cashier', str(data.get('phone') or '').strip()[:15] or None), None

@app.route('/api/staff', methods=['GET', 'POST'])
@once
def staff_api():
    """List active staff or add a new staff member."""
    if request.method == 'POST':
        given, problem = _staff_input(request.get_json(silent=True) or {})
        if problem:
            return problem
        member = Staff(name=given[0], role=given[1], phone=given[2])
        db.session.add(member)
        db.session.commit()
        return jsonify({'success': True, 'staff': _staff_dict(member)}), 201
    return jsonify({'staff': [_staff_dict(s) for s in Staff.query.filter_by(is_active=True).order_by(Staff.name)]})

@app.route('/api/staff/<int:staff_id>', methods=['PUT'])
def staff_change(staff_id):
    """Another name, number or post - or {absent: true}: did not come today. That
    counts for today only; tomorrow the name can be chosen again by itself.
    Bills keep the name and the post they were made with."""
    member = db.session.get(Staff, staff_id)
    if not member or not member.is_active:
        return jsonify({'success': False, 'error': 'Staff member not found'}), 404
    data = request.get_json(silent=True) or {}
    if 'absent' in data:
        member.absent_on = ist_today() if data['absent'] is True else None
    else:
        given, problem = _staff_input(data, member)
        if problem:
            return problem
        member.name, member.role, member.phone = given
    db.session.commit()
    return jsonify({'success': True, 'staff': _staff_dict(member)})

@app.route('/api/staff/<int:staff_id>', methods=['DELETE'])
def staff_delete(staff_id):
    """Deactivate a staff member (kept in history, hidden from lists)."""
    member = db.session.get(Staff, staff_id)
    if not member:
        return jsonify({'success': False, 'error': 'Staff member not found'}), 404
    member.is_active = False
    db.session.commit()
    return jsonify({'success': True})

@app.route('/api/customers/with-balance')
def customers_with_balance():
    """Udhar list: who owes money, most first (?all=1 also lists customers who
    are clear or have paid in advance)."""
    everyone = request.args.get('all') == '1'
    balances, old = udhar_balances(), old_udhar()
    last_udhar = dict(db.session.query(Bill.customer_id, db.func.max(Bill.created_at)).filter(
        Bill.credit_amount > 0, Bill.payment_status != 'cancelled').group_by(Bill.customer_id).all())
    oldest_due = dict(db.session.query(Bill.customer_id, db.func.min(Bill.created_at)).filter(
        Bill.payment_status.in_(('pending', 'partial'))).group_by(Bill.customer_id).all())
    last_paid = dict(db.session.query(Payment.customer_id, db.func.max(Payment.created_at)).filter(
        _live_udhar_payment(), Payment.amount > 0).group_by(Payment.customer_id).all())
    result = []
    for c in Customer.query.all():
        balance = balances.get(c.id, 0.0)
        if everyone or balance > 0.004:
            result.append(dict(_customer_dict(c, balance), last_credit_at=utc_iso(last_udhar.get(c.id)),
                               due_since=utc_iso(oldest_due.get(c.id)) if balance > 0 else None,
                               old_due=round(max(min(old.get(c.id, 0.0), balance), 0), 2),
                               last_payment_at=utc_iso(last_paid.get(c.id))))
    result.sort(key=lambda x: (-x['balance'], x['name'].lower()))
    return jsonify({'customers': result, 'total_due': round(sum(x['outstanding_balance'] for x in result), 2)})

# Words on the printed bill: English, Hinglish, Hindi (/pdf?lang=en|hinglish|hi).
BILL_WORDS = {
    'BILL': ('BILL', 'BILL', 'बिल'), 'TAX INVOICE': ('TAX INVOICE', 'TAX INVOICE', 'टैक्स इनवॉइस'), 'phone': ('Ph', 'Phone', 'फ़ोन'),
    'customer': ('CUSTOMER', 'GRAHAK', 'ग्राहक'), 'date': ('DATE', 'TAREEKH', 'तारीख'), 'payment': ('PAYMENT', 'PAISA', 'भुगतान'),
    'item': ('ITEM', 'SAAMAN', 'सामान'), 'qty': ('QTY', 'KITNA', 'कितना'), 'rate': ('RATE', 'DAAM', 'दाम'), 'amount': ('AMOUNT', 'RUPAYE', 'रुपये'),
    'subtotal': ('Items total', 'Saaman ka total', 'सामान का कुल'), 'discount': ('Discount', 'Chhoot', 'छूट'), 'offer': ('Offer', 'Offer', 'ऑफ़र'), 'inside': ('(in the price)', '(daam me shamil)', '(दाम में शामिल)'),
    'round': ('Round off', 'Round off (paise)', 'राउंड ऑफ़ (पैसे)'), 'total': ('TOTAL', 'TOTAL', 'कुल'),
    'got_cash': ('Paid in cash', 'Cash mila', 'नकद मिला'), 'got_online': ('Paid by UPI / online', 'UPI se mila', 'UPI से मिला'),
    'got_later': ('Udhar paid back', 'Udhar wapas mila', 'उधार वापस मिला'), 'due': ('Still to pay', 'Abhi baaki', 'अभी बाकी'),
    'by': ('Bill made by', 'Bill banaya', 'बिल बनाया'), 'thanks': ('Thank you for shopping with us!', 'Dhanyavaad, phir aaiyega!', 'धन्यवाद, फिर आइएगा!'),
    'Walk-in Customer': ('Walk-in Customer', 'Aam grahak', 'आम ग्राहक'), 'Saaman': ('Items', 'Saaman', 'सामान'), 'Owner': ('Owner', 'Malik', 'मालिक'), 'Staff': ('Staff', 'Staff', 'स्टाफ़'),
    'Cashier': ('Cashier', 'Cashier', 'कैशियर'), 'Helper': ('Helper', 'Helper', 'हेल्पर'), 'Manager': ('Manager', 'Manager', 'मैनेजर'),
    'cash': ('Cash', 'Cash', 'नकद'), 'credit': ('Udhar', 'Udhar', 'उधार'), 'online': ('UPI / online', 'UPI / online', 'UPI / ऑनलाइन'), 'upi': ('UPI', 'UPI', 'UPI'),
    'card': ('Card', 'Card', 'कार्ड'), 'split': ('Part payment', 'Cash + UPI', 'नकद + UPI'),
    'paid': ('PAID', 'PAISA MILA', 'पैसा मिला'), 'pending': ('UDHAR', 'UDHAR', 'उधार'), 'partial': ('PART PAID', 'KUCH BAAKI', 'कुछ बाकी'), 'cancelled': ('CANCELLED', 'CANCEL', 'रद्द')}

@app.route('/api/bills/<bill_number>/pdf')
def bill_pdf(bill_number):
    """Generate a printable A4 invoice PDF for a bill."""
    bill = Bill.query.filter_by(bill_number=bill_number).first()
    if not bill:
        return jsonify({'success': False, 'error': 'Bill not found'}), 404

    column = {'hinglish': 1, 'hi': 2}.get(request.args.get('lang'), 0)
    w = lambda key, bold=False, end='': pdf_text((BILL_WORDS[key][column] if key in BILL_WORDS else key) + end, bold)
    shop = current_user if current_user.is_authenticated else None
    shop_name = shop.shop_name if shop else 'Kirana Konnect'
    owner_phone = shop.phone if shop else ''
    # GSTIN and "TAX INVOICE" only when this bill has GST, as on the screen.
    gst = shop.gst_number if shop and bill.tax_amount else None

    # Bundled Unicode font so the rupee sign renders on any host.
    register_pdf_fonts()

    GREEN = colors.HexColor('#2E7D32')
    DARK = colors.HexColor('#333333')
    LIGHT_ROW = colors.HexColor('#F3F9F3')
    GREY = colors.HexColor('#777777')

    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4,
                            leftMargin=0.7 * inch, rightMargin=0.7 * inch,
                            topMargin=0.6 * inch, bottomMargin=0.6 * inch,
                            title=f"Bill {bill.bill_number}")
    styles = getSampleStyleSheet()
    story = []

    shop_style = ParagraphStyle('Shop', parent=styles['Title'], fontSize=22, fontName='DejaVu-Bold',
                                textColor=colors.white, alignment=0, leading=26)
    sub_style = ParagraphStyle('Sub', parent=styles['Normal'], fontSize=9, fontName='DejaVu',
                               textColor=colors.white, alignment=0)
    inv_style = ParagraphStyle('Inv', parent=styles['Normal'], fontSize=12, fontName='DejaVu',
                               textColor=colors.white, alignment=2)
    header_inner = Table([
        [Paragraph(f"<b>{pdf_text(shop_name, True)}</b>", shop_style),
         Paragraph(f"<b>{w('TAX INVOICE' if gst else 'BILL', True)}</b>", inv_style)],
        [Paragraph((f"{pdf_text(shop.shop_address)}<br/>" if shop and shop.shop_address else "")
                   + (f"GSTIN: {pdf_text(gst)} &nbsp;&nbsp; " if gst else "") + (f"{w('phone', end=':')} +91 {owner_phone}" if owner_phone else ""), sub_style),
         Paragraph(f"# {bill.bill_number}", inv_style)],
    ], colWidths=[4.5 * inch, 2.6 * inch])
    header_inner.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), GREEN),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('TOPPADDING', (0, 0), (-1, 0), 12),
        ('BOTTOMPADDING', (0, 1), (-1, 1), 12),
        ('LEFTPADDING', (0, 0), (-1, -1), 14),
        ('RIGHTPADDING', (0, 0), (-1, -1), 14),
    ]))
    story.append(header_inner)
    story.append(Spacer(1, 14))

    label = ParagraphStyle('Lbl', parent=styles['Normal'], fontSize=8, textColor=GREY, fontName='DejaVu')
    value = ParagraphStyle('Val', parent=styles['Normal'], fontSize=11, textColor=DARK, fontName='DejaVu')
    customer_name = bill.customer.name if bill.customer else (bill.customer_name or 'Walk-in Customer')
    customer_name = w(customer_name, True) if customer_name == 'Walk-in Customer' else pdf_text(customer_name, True)
    customer_phone = f"+91 {bill.customer.phone}" if bill.customer and bill.customer.phone else ''
    # Paid in more than one way: say which ones, "Cash + Udhar".
    ways = [BILL_WORDS[k][column] for k, amount in (('cash', bill.cash_amount), ('upi', bill.online_amount), ('credit', bill.credit_amount)) if amount]
    paid_by = pdf_text(' + '.join(ways)) if bill.payment_mode == 'split' and ways else w(bill.payment_mode)
    meta = Table([
        [Paragraph(w(k), label) for k in ('customer', 'date', 'payment')],
        [Paragraph(f"<b>{customer_name}</b><br/>{pdf_text(customer_phone)}", value),
         Paragraph(ist_str(bill.created_at, '%d/%m/%Y, %I:%M %p'), value),
         Paragraph(f"{paid_by} &bull; "
                   f"<font color='{'#2E7D32' if bill.payment_status == 'paid' else '#C62828'}'>"
                   f"<b>{w(bill.payment_status, True)}</b></font>", value)],
    ], colWidths=[3.0 * inch, 2.05 * inch, 2.05 * inch])
    meta.setStyle(TableStyle([
        ('BOTTOMPADDING', (0, 0), (-1, 0), 2),
        ('LEFTPADDING', (0, 0), (-1, -1), 0),
    ]))
    story.append(meta)
    story.append(Spacer(1, 14))

    head = ParagraphStyle('TH', parent=styles['Normal'], fontSize=9,
                          textColor=colors.white, fontName='DejaVu-Bold')
    cell = ParagraphStyle('TD', parent=styles['Normal'], fontSize=10, textColor=DARK, fontName='DejaVu')
    cell_r = ParagraphStyle('TDR', parent=cell, alignment=2)
    head_r = ParagraphStyle('THR', parent=head, alignment=2)
    rows = [[Paragraph('#', head), Paragraph(w('item', True), head)] + [Paragraph(w(k, True), head_r) for k in ('qty', 'rate', 'amount')]]
    for i, item in enumerate(bill.items, 1):
        if item.weight:
            qty = f"{item.weight:g} {'L' if item.unit == 'ltr' else 'kg'}"
        else:
            qty = f"{item.quantity:g}"
        extra = []
        if item.hsn_code:
            extra.append(f"HSN {pdf_text(item.hsn_code)}")
        if bill.tax_amount and item.gst_rate is not None:
            extra.append(f"GST {item.gst_rate:g}%")
        if item.offer_off:
            extra.append(w('offer') + (f' {pdf_text(item.offer_code)}' if item.offer_code else '') + f' - {inr(item.offer_off)}')
        extra += [f"{word} {day.strftime('%d/%m/%Y')}" for word, day in (('MFG', item.mfg_date), ('EXP', item.exp_date)) if day]
        name_html = (w('Saaman') if item.item_name == 'Saaman' else pdf_text(item.item_name)) + (f"<br/><font size='7.5' color='#777777'>{' · '.join(extra)}</font>" if extra else '')
        rows.append([Paragraph(str(i), cell), Paragraph(name_html, cell),
                     Paragraph(qty, cell_r), Paragraph(inr(item.unit_price), cell_r),
                     Paragraph(inr(item.total_price), cell_r)])
    items_table = Table(rows, colWidths=[0.4 * inch, 3.5 * inch, 0.9 * inch, 1.15 * inch, 1.15 * inch],
                        repeatRows=1)
    items_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), DARK),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, LIGHT_ROW]),
        ('LINEBELOW', (0, -1), (-1, -1), 0.75, GREEN),
        ('TOPPADDING', (0, 0), (-1, -1), 7),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 7),
        ('LEFTPADDING', (0, 0), (-1, -1), 8),
        ('RIGHTPADDING', (0, 0), (-1, -1), 8),
    ]))
    story.append(items_table)
    story.append(Spacer(1, 10))

    tot_lbl = ParagraphStyle('TotL', parent=styles['Normal'], fontSize=10, textColor=GREY, alignment=2, fontName='DejaVu')
    tot_val = ParagraphStyle('TotV', parent=styles['Normal'], fontSize=10, textColor=DARK, alignment=2, fontName='DejaVu')
    grand_l = ParagraphStyle('GrL', parent=styles['Normal'], fontSize=13, alignment=2,
                             textColor=colors.white, fontName='DejaVu-Bold')
    totals_rows = [[Paragraph(w('subtotal'), tot_lbl), Paragraph(inr(bill.subtotal), tot_val)]]
    by_offer = sum(i.offer_off or 0 for i in bill.items)
    for word, off in ((w('offer'), by_offer), (f"{w('offer')} {pdf_text(bill.offer_code or '')}", bill.offer_off or 0),
                      (w('discount'), (bill.discount_amount or 0) - by_offer - (bill.offer_off or 0))):
        if off > 0.004:
            totals_rows.append([Paragraph(word, tot_lbl), Paragraph(f"- {inr(off)}", tot_val)])
    if bill.tax_amount:
        inside = ' ' + w('inside') if bill.tax_inclusive else ''
        for part in ('CGST', 'SGST'):
            totals_rows.append([Paragraph(part + inside, tot_lbl), Paragraph(inr(bill.tax_amount / 2), tot_val)])
    if bill.round_off:
        totals_rows.append([Paragraph(w('round'), tot_lbl),
                            Paragraph(('+ ' if bill.round_off > 0 else '- ') + inr(abs(bill.round_off)), tot_val)])
    totals_rows.append([Paragraph(w('total', True), grand_l), Paragraph(inr(bill.total_amount), grand_l)])
    grand_row = len(totals_rows) - 1
    due = bill_due(bill)
    if bill.payment_status != 'cancelled' and (due or bill.payment_mode == 'split'):
        for name, amount in (('got_cash', bill.cash_amount), ('got_online', bill.online_amount), ('got_later', bill.credit_paid)):
            if amount:
                totals_rows.append([Paragraph(w(name), tot_lbl), Paragraph(inr(amount), tot_val)])
        if due:
            totals_rows.append([Paragraph(f"<b>{w('due', True)}</b>", tot_lbl), Paragraph(f'<b>{inr(due)}</b>', tot_val)])
    totals = Table(totals_rows, colWidths=[1.8 * inch, 1.7 * inch], hAlign='RIGHT')
    totals.setStyle(TableStyle([
        ('BACKGROUND', (0, grand_row), (-1, grand_row), GREEN),
        ('TOPPADDING', (0, 0), (-1, -1), 5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
        ('TOPPADDING', (0, grand_row), (-1, grand_row), 9),
        ('BOTTOMPADDING', (0, grand_row), (-1, grand_row), 9),
        ('RIGHTPADDING', (0, 0), (-1, -1), 10),
    ]))
    story.append(totals)
    story.append(Spacer(1, 24))

    foot = ParagraphStyle('Foot', parent=styles['Normal'], fontSize=9,
                          textColor=GREY, alignment=1, fontName='DejaVu')
    if bill.generated_by:
        # The same words as on the screen (KK.maker.label): Anil (Cashier), Ramesh (Owner)
        who, role = bill.generated_by, bill.by_role
        if who == 'Owner' and shop and shop.owner_name:
            who, role = shop.owner_name, 'Owner'
        word = lambda key: BILL_WORDS[key][column] if key in ('Owner', 'Staff', 'Cashier', 'Helper', 'Manager') else key
        # In one piece: brackets around a Hindi word need the font of that word.
        story.append(Paragraph(f"{w('by', end=':')} " + pdf_text(word(who) + (f' ({word(role)})' if role else '')), foot))
    story.append(Spacer(1, 4))
    story.append(Paragraph(w('thanks'), foot))

    doc.build(story)
    buffer.seek(0)
    return send_file(buffer, mimetype='application/pdf', as_attachment=False,
                     download_name=f"Bill_{bill.bill_number}_{ist_str(bill.created_at, '%d-%b-%Y')}.pdf")

@app.route('/api/payments', methods=['POST'])
def create_payment():
    """Udhar money received from a customer. More than the udhar is saved as an
    advance only after the shopkeeper says so (allow_advance)."""
    data = request.get_json(silent=True) or {}
    amount = _amount(data.get('amount'), 1e9)
    if not data.get('customer_id') or data.get('amount') in (None, '', 0):
        return jsonify({'error': 'Customer ID and amount are required'}), 400
    if amount is None:
        return jsonify({'error': 'Amount must be more than ₹0'}), 400
    mode = data.get('payment_mode')
    if mode not in ('cash', 'online', 'upi', 'card'):
        mode = 'cash'
    try:
        customer = _held(_customer(data['customer_id']))
        if not customer:
            return jsonify({'error': 'Customer not found'}), 404
        key = str(data.get('client_key') or '')[:40] or None
        payment = Payment.query.filter_by(client_key=key).first() if key else None
        if payment is None:
            balance = customer.balance
            if amount > balance + 0.01 and not data.get('allow_advance'):
                return jsonify({'error': 'This is more than the udhar', 'needs_confirm': True, 'balance': balance,
                                'advance': round(amount - max(balance, 0), 2)}), 409
            payment = Payment(customer_id=customer.id, amount=amount, payment_mode=mode, client_key=key, is_sale=False,
                              reference_number=str(data.get('reference_number') or '')[:50],
                              notes=str(data.get('notes') or '')[:300], created_at=_made_at(data))
            db.session.add(payment)
            settle_udhar(customer.id)
            db.session.commit()
        return jsonify({'message': 'Payment recorded successfully', 'payment_id': payment.id, 'balance': customer.balance}), 201
    except Exception as e:
        db.session.rollback()
        app.logger.error(f"Error creating payment: {type(e).__name__}: {e}")
        return jsonify({'error': 'Failed to record payment'}), 500

@app.route('/api/payments/<int:payment_id>/undo', methods=['POST'])
def undo_payment(payment_id):
    """Take back a wrong 'money received' entry. The row stays in the history,
    crossed out, but no longer counts."""
    payment = db.session.get(Payment, payment_id)
    if not payment or payment.is_sale or payment.amount < 0:  # < 0 belongs to a return
        return jsonify({'success': False, 'error': 'Payment not found'}), 404
    _held(_customer(payment.customer_id))
    db.session.refresh(payment)
    if not payment.voided_at:
        payment.voided_at = datetime.utcnow()
        settle_udhar(payment.customer_id)
        db.session.commit()
    return jsonify({'success': True, 'balance': udhar_balances([payment.customer_id]).get(payment.customer_id, 0.0)})

def _alerts_for_me():
    """In staff mode without the alerts that are about the staff."""
    return Notification.query.filter(Notification.type != 'staff') if staff_mode_on() else Notification.query

@app.route('/api/notifications')
def get_notifications():
    """Unread alerts, most urgent first."""
    try:
        check_low_stock()
        check_expiring_products()
    except Exception as check_error:
        db.session.rollback()
        app.logger.warning(f"Alert checks failed: {type(check_error).__name__}: {check_error}")
    rows = _alerts_for_me().filter_by(is_read=False).all()
    products = {p.id: p for p in Product.query.filter(Product.id.in_([n.product_id for n in rows if n.product_id]))}
    rank = {'urgent': 0, 'high': 1}
    rows.sort(key=lambda n: (rank.get(n.priority, 2), -(n.created_at or datetime.min).timestamp() if n.created_at else 0))
    out = []
    for n in rows:
        p = products.get(n.product_id)
        out.append({
            'id': n.id, 'title': n.title, 'message': _qty_text(p) if p else n.message, 'type': n.type,
            'priority': n.priority, 'created_at': utc_iso(n.created_at), 'time_ago': get_time_ago(n.created_at),
            'product': {'id': p.id, 'name': p.name, 'stock': p.stock_quantity or 0, 'unit': product_unit(p)} if p else None})
    return jsonify({'notifications': out, 'count': len(out), 'unread_count': len(out)})

@app.route('/api/notifications/<int:notification_id>/mark-read', methods=['POST'])
def mark_notification_read(notification_id):
    """Mark a notification as read"""
    notification = _alerts_for_me().filter_by(id=notification_id).first()
    if not notification:
        return jsonify({'success': False, 'error': 'Alert not found'}), 404
    notification.is_read = True
    db.session.commit()
    return jsonify({'success': True, 'message': 'Notification marked as read'})

@app.route('/api/notifications/mark-all-read', methods=['POST'])
def mark_all_notifications_read():
    """Mark all notifications as read"""
    n = _alerts_for_me().filter_by(is_read=False).update({'is_read': True}, synchronize_session=False)
    db.session.commit()
    return jsonify({'success': True, 'message': f'Marked {n} notifications as read', 'count': n})

# Alert switches the owner can change in Profile. (The SMS columns of older
# versions stay in the table, but no SMS was ever sent, so they are not shown.)
# The last three are only for messages in the phone's notification bar.
ALERT_SWITCHES = ('low_stock_alerts', 'expiry_alerts', 'udhar_alerts', 'daily_summary', 'backup_alerts')

@app.route('/api/notification-settings', methods=['GET'])
def get_notification_settings_api():
    """Get current notification settings"""
    settings = get_notification_settings()
    return jsonify({k: bool(getattr(settings, k)) for k in ALERT_SWITCHES})

@app.route('/api/notification-settings', methods=['POST'])
def update_notification_settings_api():
    """Update notification settings"""
    data = request.get_json(silent=True) or {}
    settings = get_notification_settings()
    for k in ALERT_SWITCHES:
        if k in data:
            setattr(settings, k, bool(data[k]))
    settings.updated_at = datetime.utcnow()
    for kind, on in (('inventory', settings.low_stock_alerts), ('expiry', settings.expiry_alerts)):
        if not on:
            Notification.query.filter_by(type=kind).delete()
    db.session.commit()
    return jsonify({'message': 'Settings updated successfully'})

# --- Messages in the phone's notification bar (words and times: phone_alerts.py) --
def _sales_between(first, last):
    """What a report message says about the days first..last (India time)."""
    start, end = ist_day_start_utc(first), ist_day_start_utc(last) + timedelta(days=1)
    total = db.func.sum
    sales, given, bills = db.session.query(total(Bill.total_amount), total(Bill.credit_amount), db.func.count(Bill.id)).filter(
        Bill.created_at >= start, Bill.created_at < end, Bill.payment_status != 'cancelled').one()
    got = db.session.query(total(Payment.amount)).filter(
        Payment.created_at >= start, Payment.created_at < end, _live_udhar_payment()).scalar()
    spent = _expenses_between(start, end) if bills else 0
    return {'sales': float(sales or 0), 'given': float(given or 0), 'bills': bills, 'got': float(got or 0),
            'profit': round(_profit_between(start, end)[0] - spent, 2) if bills else 0, 'spent': spent}

def _owing_since():
    """[{id, name, amount, since}]: who owes money, and the day (India) of the last
    payment - or of the oldest udhar that is not paid, when nothing came since."""
    balances = {i: v for i, v in udhar_balances().items() if v > 0.004}
    if not balances:
        return []
    unpaid = dict(db.session.query(Bill.customer_id, db.func.min(Bill.created_at)).filter(
        Bill.payment_status.in_(('pending', 'partial'))).group_by(Bill.customer_id).all())
    old = {i: (day, float(v or 0)) for i, day, v in db.session.query(
        UdharEntry.customer_id, db.func.min(UdharEntry.created_at), db.func.sum(UdharEntry.amount)).filter(
        UdharEntry.voided_at.is_(None)).group_by(UdharEntry.customer_id)}
    paid = {i: (day, float(v or 0)) for i, day, v in db.session.query(
        Payment.customer_id, db.func.coalesce(db.func.max(db.case((Payment.amount > 0, Payment.created_at))), db.func.max(Payment.created_at)),
        db.func.sum(Payment.amount)).filter(
        _live_udhar_payment()).group_by(Payment.customer_id)}
    out = []
    for c in Customer.query.filter(Customer.id.in_(balances)):
        first = [unpaid[c.id]] if c.id in unpaid else []
        if c.id in old and old[c.id][1] > paid.get(c.id, (None, 0))[1] + 0.004:  # money that comes back pays old udhar first
            first.append(old[c.id][0])
        first = [min(first)] if first else []
        since = max(first + [paid[c.id][0]]) if c.id in paid else first[0] if first else None
        out.append({'id': c.id, 'name': c.name, 'amount': balances[c.id], 'since': to_ist(since).date() if since else None})
    return out

@app.route('/api/phone-alerts')
def phone_alerts_api():
    """The messages of the next days for the Android app, which shows them at
    their time. In staff mode only those about goods."""
    import phone_alerts as pa
    lang = request.args.get('lang') if request.args.get('lang') in pa.LANGS else 'hinglish'
    now, today, owner = ist_now(), ist_today(), not staff_mode_on()
    settings = get_notification_settings()
    on = {k: getattr(settings, k) is not False for k in ALERT_SWITCHES}
    off = {kind for switch, kinds in (('low_stock_alerts', ('stock',)), ('expiry_alerts', ('expiry',)), ('udhar_alerts', ('udhar', 'late')),
                                      ('daily_summary', ('day', 'week', 'month')), ('backup_alerts', ('net', 'backup'))) if not on[switch] for kind in kinds}
    check_low_stock()
    new = dict(db.session.query(Notification.product_id, Notification.created_at).filter(
        Notification.type == 'inventory', Notification.is_read.is_(False), Notification.product_id.isnot(None)))
    left = lambda p, q=None: pa.quantity(p.stock_quantity if q is None else q, product_unit(p), lang)
    low = [{'id': p.id, 'name': p.name, 'left': left(p), 'out': (p.stock_quantity or 0) <= 0, 'since': to_ist(new.get(p.id))}
           for p in Product.query.filter(Product.stock_quantity <= Product.reorder_level)]
    dated = Product.query.filter(Product.stock_quantity > 0, Product.expiry_date.between(
        today - timedelta(days=1), today + timedelta(days=pa.DAYS + max(pa.EXPIRY_AT)))).all()
    lots = {}
    for x in StockIn.query.filter(StockIn.product_id.in_([p.id for p in dated]), StockIn.remaining > 0) if dated else ():
        lots.setdefault(x.product_id, []).append(x)
    goods = [{'id': p.id, 'name': p.name, 'left': left(p, _expiry_quantity(p, lots.get(p.id))), 'date': p.expiry_date} for p in dated]
    facts = {'now': now, 'off': off, 'low': low, 'goods': goods, 'owing': _owing_since() if owner else [], 'day': None, 'week': None, 'month': None}
    if owner and on['daily_summary']:
        facts['day'] = _sales_between(today, today)
        soon = (now + timedelta(days=1)).date()  # the report of a week or a month that is over, or ends tonight
        for on_day in {today, soon}:
            if on_day.weekday() == 0:
                facts['week'] = dict(_sales_between(on_day - timedelta(days=7), on_day - timedelta(days=1)), on=on_day,
                                     before=_sales_between(on_day - timedelta(days=14), on_day - timedelta(days=8))['sales'])
            if on_day.day == 1:
                last = on_day - timedelta(days=1)
                before = last.replace(day=1) - timedelta(days=1)
                facts['month'] = dict(_sales_between(last.replace(day=1), last), on=on_day,
                                      before=_sales_between(before.replace(day=1), before)['sales'])
    plan = pa.make_plan(facts, lang)
    for x in plan:
        x['at'] = int((x['at'] - IST_OFFSET - datetime(1970, 1, 1)).total_seconds() * 1000)
    groups, as_of = pa.names(lang)
    return jsonify({'success': True, 'plan': plan, 'groups': groups, 'as_of': as_of, 'off': sorted(off)})

def get_time_ago(datetime_obj):
    """Calculate human-readable time difference"""
    now = datetime.utcnow()
    diff = now - datetime_obj
    
    if diff.days > 0:
        return f"{diff.days} day{'s' if diff.days != 1 else ''} ago"
    elif diff.seconds > 3600:
        hours = diff.seconds // 3600
        return f"{hours} hour{'s' if hours != 1 else ''} ago"
    elif diff.seconds > 60:
        minutes = diff.seconds // 60
        return f"{minutes} minute{'s' if minutes != 1 else ''} ago"
    else:
        return "Just now"

def _report_period(period):
    """(first IST day, last IST day) of a report choice. custom: the days from= and to= of the request."""
    today = ist_today()
    if period == 'custom':
        a = _parse_date(request.args.get('from')) or today
        b = _parse_date(request.args.get('to')) or a
        a, b = min(a, b, today), min(max(a, b), today)
        return max(a, b - timedelta(days=365)), b
    return {'daily': (today, today), 'yesterday': (today - timedelta(days=1),) * 2,
            'monthly': (today - timedelta(days=29), today),
            'lastweek': (today - timedelta(days=today.weekday() + 7), today - timedelta(days=today.weekday() + 1)),
            'lastmonth': ((today.replace(day=1) - timedelta(days=1)).replace(day=1), today.replace(day=1) - timedelta(days=1)),
            'month': (today.replace(day=1), today)}.get(period, (today - timedelta(days=6), today))

def _sale_before(period, first, last):
    """The sale of the days just before, to compare with. A day (or month) that still runs is
    compared with the same hours: in the morning every day would look bad next to a whole one."""
    now, running = datetime.utcnow(), last == ist_today()
    if period in ('month', 'lastmonth'):
        end = first - timedelta(days=1)
        a = end.replace(day=1)
        b = min(a + (last - first), end) if running else end
    else:
        a, b = first - timedelta(days=(last - first).days + 1), first - timedelta(days=1)
    till = ist_day_start_utc(b) + timedelta(days=1)
    if running:
        till = ist_day_start_utc(b) + (now - ist_day_start_utc(last))
    amount = db.session.query(db.func.sum(Bill.total_amount)).filter(
        Bill.created_at >= ist_day_start_utc(a), Bill.created_at < till, Bill.payment_status != 'cancelled').scalar()
    return {'amount': round(float(amount or 0), 2), 'from': a.strftime('%d/%m/%Y'), 'to': b.strftime('%d/%m/%Y'), 'same_hours': running}

@app.route('/api/sales-data')
def api_sales_data():
    """Sales report: daily | yesterday | weekly (7 days) | monthly (30 days) |
    month (this calendar month) | lastweek (Monday to Sunday) | lastmonth | custom (from, to), in India time. Every sale counts, udhar too;
    money really received is reported separately."""
    period = request.args.get('period', 'weekly')
    first, last = _report_period(period)
    start, end = ist_day_start_utc(first), ist_day_start_utc(last) + timedelta(days=1)
    bills = db.session.query(Bill.id, Bill.created_at, Bill.total_amount, Bill.cash_amount, Bill.online_amount,
                             Bill.credit_amount, Bill.discount_amount).filter(
        Bill.created_at >= start, Bill.created_at < end, Bill.payment_status != 'cancelled').all()
    one_day = first == last
    spot = (lambda at: to_ist(at).hour // 3) if one_day else (lambda at: (to_ist(at).date() - first).days)
    labels = [f'{(h * 3) % 12 or 12} {"AM" if h < 4 else "PM"}' for h in range(8)] if one_day else \
             [(first + timedelta(days=i)).strftime('%d/%m') for i in range((last - first).days + 1)]
    sales, profits = [0.0] * len(labels), [0.0] * len(labels)
    modes = {k: {'amount': 0.0, 'count': 0} for k in ('cash', 'online', 'credit')}
    revenue = 0.0
    for b in bills:
        revenue += b.total_amount
        sales[spot(b.created_at)] += b.total_amount
        for key, got in (('cash', b.cash_amount), ('online', b.online_amount), ('credit', b.credit_amount)):
            if got:
                modes[key]['amount'] += got
                modes[key]['count'] += 1
    given_back = _given_back(start, end)
    modes['cash']['amount'] -= given_back['cash']
    modes['online']['amount'] -= given_back['upi']
    categories = {p.id: (p.category or 'general') for p in db.session.query(Product.id, Product.category)}
    cats, items = {}, {}
    profit = cost = unknown = 0.0
    for row, keep in sale_lines(start, end):
        sale, gain = line_money(row, keep)
        qty = row.weight or row.quantity or 0
        name = categories.get(row.product_id, 'general')
        cats[name] = cats.get(name, 0) + sale
        it = items.setdefault(row.item_name, {'name': row.item_name, 'amount': 0.0, 'quantity': 0.0, 'profit': 0.0,
                                              'unit': row.unit or 'pcs', 'product_id': row.product_id, 'cost_known': True})
        it['amount'] += sale
        it['quantity'] += qty
        if gain is None:
            unknown += sale
            it['cost_known'] = False
        else:
            profit += gain
            cost += row.cost_price * qty
            it['profit'] += gain
            profits[spot(row.created_at)] += gain
    r = lambda v: round(v, 2)
    top = sorted(items.values(), key=lambda x: -x['amount'])[:10]
    for it in top:
        it.update(amount=r(it['amount']), quantity=round(it['quantity'], 3), profit=r(it['profit']))
    expenses = _expenses_between(start, end)
    stock_value = goods_worth()
    return jsonify({'success': True, 'data': {
        'period': period, 'from': first.strftime('%d/%m/%Y'), 'to': last.strftime('%d/%m/%Y'),
        'totalRevenue': r(revenue), 'totalBills': len(bills), 'before': _sale_before(period, first, last),
        'avgBillValue': r(revenue / len(bills)) if bills else 0,
        'totalProfit': r(profit), 'costOfGoods': r(cost), 'salesWithoutCost': r(unknown),
        'expenses': r(expenses), 'netProfit': r(profit - expenses),
        'discounts': r(sum(b.discount_amount or 0 for b in bills)),
        'paymentModes': {k: {'amount': r(v['amount']), 'count': v['count']} for k, v in modes.items()},
        'udharSales': r(modes['credit']['amount']),
        'cashReceived': r(modes['cash']['amount'] + modes['online']['amount']),
        'stockValue': r(stock_value),
        'categories': [{'name': k, 'amount': r(v), 'percentage': round(v / revenue * 100) if revenue else 0}
                       for k, v in sorted(cats.items(), key=lambda x: -x[1])[:6]],
        'topItems': top,
        'chart': {'labels': labels, 'sales': [r(v) for v in sales], 'profit': [r(v) for v in profits]}}})

# Words of the report on paper; English is the key itself (/export-business-data?lang=en|hinglish|hi).
REPORT_WORDS = {
    'Business report': {'hinglish': 'Dukaan ki report', 'hi': 'दुकान की रिपोर्ट'},
    'This month': {'hinglish': 'Is mahine', 'hi': 'इस महीने'},
    'Bills made': {'hinglish': 'Kitne bill bane', 'hi': 'कितने बिल बने'},
    'Total sales': {'hinglish': 'Kul bikri', 'hi': 'कुल बिक्री'},
    'Sold on udhar': {'hinglish': 'Udhar me becha', 'hi': 'उधार में बेचा'},
    'Profit from goods': {'hinglish': 'Saaman se munafa', 'hi': 'सामान से मुनाफ़ा'},
    'Shop expenses': {'hinglish': 'Dukaan ka kharcha', 'hi': 'दुकान का खर्चा'},
    'Loss': {'hinglish': 'Nuksaan', 'hi': 'नुकसान'},
    'Profit left': {'hinglish': 'Bacha munafa', 'hi': 'बचा मुनाफ़ा'},
    'Sales without a buying price (not in profit)': {'hinglish': 'Bina kharid daam ki bikri (munafe me nahi)', 'hi': 'बिना खरीद दाम की बिक्री (मुनाफ़े में नहीं)'},
    'Udhar to collect (all customers)': {'hinglish': 'Lena baaki udhar (sab grahak)', 'hi': 'लेना बाकी उधार (सब ग्राहक)'},
    'Goods in stock (at buying price)': {'hinglish': 'Dukaan me saaman (kharid daam par)', 'hi': 'दुकान में सामान (खरीद दाम पर)'},
    'Amount': {'hinglish': 'Rakam', 'hi': 'रकम'},
    'Udhar to collect': {'hinglish': 'Lena baaki udhar', 'hi': 'लेना बाकी उधार'},
    'Stock to order': {'hinglish': 'Mangwane wala saaman', 'hi': 'मँगवाने वाला सामान'},
    'Latest bills': {'hinglish': 'Naye bill', 'hi': 'नए बिल'},
    'Customer': {'hinglish': 'Grahak', 'hi': 'ग्राहक'},
    'Phone': {'hinglish': 'Phone', 'hi': 'फ़ोन'},
    'Due': {'hinglish': 'Baaki', 'hi': 'बाकी'},
    'Product': {'hinglish': 'Saaman', 'hi': 'सामान'},
    'Left': {'hinglish': 'Bacha', 'hi': 'बचा'},
    'Alert at': {'hinglish': 'Kitna bachne par', 'hi': 'कितना बचने पर'},
    'Bill': {'hinglish': 'Bill', 'hi': 'बिल'},
    'Date': {'hinglish': 'Taareekh', 'hi': 'तारीख'},
    'Nobody owes money.': {'hinglish': 'Kisi par udhar nahi.', 'hi': 'किसी पर उधार नहीं।'},
    'Everything is in stock.': {'hinglish': 'Sab saaman hai.', 'hi': 'सब सामान है।'},
    'No bills yet.': {'hinglish': 'Abhi koi bill nahi.', 'hi': 'अभी कोई बिल नहीं।'},
}

@app.route('/export-business-data')
def export_business_data():
    """This month's business on paper: totals, udhar list, stock to order and
    the latest bills."""
    lang = request.args.get('lang')
    w = lambda key: REPORT_WORDS.get(key, {}).get(lang, key)
    try:
        register_pdf_fonts()
        green, dark, line = colors.HexColor('#2E7D32'), colors.HexColor('#1F2933'), colors.HexColor('#CBD2D9')
        text = ParagraphStyle('t', fontName='DejaVu', fontSize=9.5, leading=13, textColor=dark)
        right = ParagraphStyle('r', parent=text, alignment=2)
        head, head_r = (ParagraphStyle(n, parent=s, fontName='DejaVu-Bold', textColor=colors.white) for n, s in (('h', text), ('hr', right)))
        title = ParagraphStyle('ti', parent=text, fontName='DejaVu-Bold', fontSize=17, leading=22, textColor=green)
        section = ParagraphStyle('se', parent=text, fontName='DejaVu-Bold', fontSize=12.5, leading=17, spaceBefore=16, spaceAfter=6)

        def grid(header, rows, widths, numeric):
            """Table with a green head row; `numeric` = right-aligned columns."""
            pick = lambda i, a, b: b if i in numeric else a
            body = [[Paragraph(pdf_text(h), pick(i, head, head_r)) for i, h in enumerate(header)]]
            body += [[Paragraph(pdf_text(str(v)), pick(i, text, right)) for i, v in enumerate(row)] for row in rows]
            t = Table(body, colWidths=[w * inch for w in widths], repeatRows=1)
            t.setStyle(TableStyle([('BACKGROUND', (0, 0), (-1, 0), green), ('LINEBELOW', (0, 0), (-1, -1), 0.5, line),
                                   ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'), ('TOPPADDING', (0, 0), (-1, -1), 5),
                                   ('BOTTOMPADDING', (0, 0), (-1, -1), 5)]))
            return t

        today = ist_today()
        first = today.replace(day=1)
        start, end = ist_day_start_utc(first), ist_day_start_utc(today) + timedelta(days=1)
        month = db.session.query(db.func.count(Bill.id), db.func.sum(Bill.total_amount), db.func.sum(Bill.credit_amount)).filter(
            Bill.created_at >= start, Bill.created_at < end, Bill.payment_status != 'cancelled').one()
        profit, unknown = _profit_between(start, end)
        spent = _expenses_between(start, end)
        left = round(profit - spent, 2)
        products = Product.query.order_by(Product.name).all()
        balances = udhar_balances()
        owing = sorted(((c, balances[c.id]) for c in Customer.query.all() if balances.get(c.id, 0) > 0.004), key=lambda x: -x[1])
        low = [p for p in products if (p.stock_quantity or 0) <= (p.reorder_level or 0)]

        story = [Paragraph(pdf_text(current_user.shop_name), title),
                 Paragraph(pdf_text(f"{w('Business report')} · {first.strftime('%d/%m/%Y')} - {today.strftime('%d/%m/%Y')}"), text),
                 Paragraph(pdf_text(w('This month')), section)]
        rows = [[w('Bills made'), month[0]], [w('Total sales'), inr(month[1] or 0)], [w('Sold on udhar'), inr(month[2] or 0)],
                [w('Profit from goods'), inr(profit)], [w('Shop expenses'), inr(spent)], [w('Loss' if left < 0 else 'Profit left'), inr(abs(left))]]
        if unknown > 0.5:
            rows.append([w('Sales without a buying price (not in profit)'), inr(unknown)])
        rows += [[w('Udhar to collect (all customers)'), inr(sum(b for _, b in owing))],
                 [w('Goods in stock (at buying price)'), inr(goods_worth())]]
        story.append(grid(['', w('Amount')], rows, (4.6, 2.2), {1}))
        story.append(Paragraph(pdf_text(f"{w('Udhar to collect')} ({len(owing)})"), section))
        story.append(grid([w('Customer'), w('Phone'), w('Due')], [[c.name, c.phone or '-', inr(b)] for c, b in owing], (3.4, 1.7, 1.7), {2})
                     if owing else Paragraph(pdf_text(w('Nobody owes money.')), text))
        story.append(Paragraph(pdf_text(f"{w('Stock to order')} ({len(low)})"), section))
        story.append(grid([w('Product'), w('Left'), w('Alert at')], [[p.name, _qty_text(p), f'{p.reorder_level or 0:g}'] for p in low],
                          (4.2, 1.5, 1.1), {1, 2}) if low else Paragraph(pdf_text(w('Everything is in stock.')), text))
        latest = Bill.query.options(selectinload(Bill.customer)).filter(Bill.payment_status != 'cancelled') \
            .order_by(Bill.created_at.desc()).limit(30).all()
        story.append(Paragraph(pdf_text(f"{w('Latest bills')} ({len(latest)})"), section))
        story.append(grid([w('Bill'), w('Date'), w('Customer'), w('Amount'), w('Due')],
                          [[b.bill_number, ist_str(b.created_at, '%d/%m/%Y'), b.customer.name if b.customer else b.customer_name,
                            inr(b.total_amount), inr(bill_due(b)) if bill_due(b) else '-'] for b in latest],
                          (1.5, 1.0, 2.1, 1.2, 1.0), {3, 4}) if latest else Paragraph(pdf_text(w('No bills yet.')), text))
        buffer = BytesIO()
        SimpleDocTemplate(buffer, pagesize=A4, rightMargin=0.7 * inch, leftMargin=0.7 * inch, topMargin=0.6 * inch,
                          bottomMargin=0.6 * inch, title='Business report').build(story)
        buffer.seek(0)
        return send_file(buffer, as_attachment=True, mimetype='application/pdf',
                         download_name=f'Business_Report_{ist_now().strftime("%d-%b-%Y")}.pdf')
    except Exception as e:
        app.logger.error(f"Error generating business report: {type(e).__name__}: {e}")
        return jsonify({'success': False, 'error': 'Failed to generate export'}), 500

@app.route('/api/low-stock-products')
def api_low_stock_products():
    """Get products that are running low on stock"""
    try:
        # Get products where stock is at or below reorder level
        low_stock_products = Product.query.filter(
            Product.stock_quantity <= Product.reorder_level
        ).order_by(Product.stock_quantity, Product.name).all()
        
        products_data = []
        for product in low_stock_products:
            # Calculate stock level
            if product.stock_quantity <= 0:
                level = 'critical'
                level_text = 'Out of Stock'
                level_color = 'red'
            elif product.stock_quantity <= (product.reorder_level * 0.3):
                level = 'critical'
                level_text = 'Critical'
                level_color = 'red'
            elif product.stock_quantity <= (product.reorder_level * 0.6):
                level = 'low'
                level_text = 'Low Stock'
                level_color = 'orange'
            else:
                level = 'medium'
                level_text = 'Medium Stock'
                level_color = 'yellow'
            
            # Calculate progress percentage
            progress = (product.stock_quantity / product.reorder_level * 100) if product.reorder_level > 0 else 0
            progress = min(progress, 100)
            
            products_data.append({
                'id': product.id,
                'name': product.name,
                'price': product.price,
                'stock_quantity': product.stock_quantity,
                'reorder_level': product.reorder_level,
                'level': level,
                'level_text': level_text,
                'level_color': level_color,
                'progress': progress,
                'unit': ('Ltr' if product.measure == 'ltr' else 'Kg') if product.is_weight_based else 'Pcs',
                'price_display': (f"₹{product.price_per_kg}/{'Ltr' if product.measure == 'ltr' else 'Kg'}") if product.is_weight_based else f"₹{product.price}/Pc",
                'suggested_reorder': product.reorder_level * 3,
                'category': product.category or 'General',
                'photo': _product_to_dict(product)['photo']
            })
        
        return jsonify({
            'success': True,
            'products': products_data,
            'total_count': len(products_data)
        })
    except Exception as e:
        app.logger.error(f"{request.path} failed: {type(e).__name__}: {e}")
        return jsonify({'success': False, 'error': 'Could not load the list'}), 500

@app.route('/api/expired-products')
def api_expired_products():
    """Get products that are expired or expiring soon"""
    try:
        from datetime import timedelta
        
        today = ist_today()
        try:
            window_days = min(max(int(request.args.get('days', 7)), 1), 90)
        except (TypeError, ValueError):
            window_days = 7
        next_week = today + timedelta(days=window_days)
        
        # Get expired products
        expired_products = Product.query.filter(
            Product.expiry_date < today, Product.stock_quantity > 0
        ).order_by(Product.expiry_date).all()
        
        # Get expiring soon products
        expiring_products = Product.query.filter(
            Product.expiry_date.between(today, next_week), Product.stock_quantity > 0
        ).order_by(Product.expiry_date).all()
        
        products_data = []
        
        # Add expired products
        for product in expired_products:
            days_expired = (today - product.expiry_date).days
            products_data.append({
                'id': product.id,
                'name': product.name,
                'price': product.price,
                'expiry_date': product.expiry_date.strftime('%d/%m/%Y'),
                'status': 'expired',
                'days_info': f"Expired {days_expired} days ago",
                'level': 'critical',
                'level_color': 'red',
                'stock_quantity': product.stock_quantity
            })
        
        # Add expiring soon products
        for product in expiring_products:
            days_to_expire = (product.expiry_date - today).days
            products_data.append({
                'id': product.id,
                'name': product.name,
                'price': product.price,
                'expiry_date': product.expiry_date.strftime('%d/%m/%Y'),
                'offer_percent': product.offer_percent,
                'is_weight_based': product.is_weight_based,
                'sell_price': (product.price_per_kg or product.price) if product.is_weight_based else product.price,
                'status': 'expiring',
                'days_info': f"Expires in {days_to_expire} days",
                'level': 'low',
                'level_color': 'orange',
                'stock_quantity': product.stock_quantity
            })
        
        return jsonify({
            'success': True,
            'products': products_data,
            'expired_count': len(expired_products),
            'expiring_count': len(expiring_products)
        })
    except Exception as e:
        app.logger.error(f"{request.path} failed: {type(e).__name__}: {e}")
        return jsonify({'success': False, 'error': 'Could not load the list'}), 500

@app.after_request
def no_cache_html(response):
    """Never let browsers/WebViews cache app screens or API responses.

    A cached pre-login page can fake a successful sign-in loop (the WebView
    shows a stale page whose JS predates the auth flow). Static assets keep
    their normal caching via Flask's static handler.
    """
    if not request.path.startswith('/static/'):
        # 'no-cache' (not 'no-store'): the browser must re-check with the
        # server before reusing a page, so stale pre-login pages never show,
        # but Back/Forward can still restore the previous screen instantly
        # from memory (bfcache) like a native app. app-ui.js re-checks login
        # when a page is restored that way.
        response.headers['Cache-Control'] = 'no-cache, private, max-age=0'
        if request.endpoint == 'product_photo' and request.method == 'GET' and request.args.get('v') and response.status_code == 200:
            response.headers['Cache-Control'] = 'private, max-age=31536000, immutable'
        response.headers['Pragma'] = 'no-cache'
    elif request.args.get('v') == ASSET_VERSION:
        response.headers['Cache-Control'] = 'public, max-age=31536000, immutable'
    # No other site may show this app inside itself (hidden buttons), files are
    # only what they say they are, and links out do not tell which screen was open.
    response.headers['X-Frame-Options'] = 'DENY'
    if response.mimetype == 'text/html':
        response.headers['Content-Security-Policy'] = "frame-ancestors 'none'; object-src 'none'; base-uri 'self'; form-action 'self'"
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['Referrer-Policy'] = 'strict-origin-when-cross-origin'
    if _new_errors:
        save_errors()
    if request.is_secure:
        response.headers['Strict-Transport-Security'] = 'max-age=31536000'
    return _squeeze(response)

SQUEEZABLE = ('text/', 'application/json', 'application/javascript', 'image/svg')

def _squeeze(response):
    """gzip text answers: on a slow phone network a list of 1500 products is
    then 30 KB instead of 500 KB."""
    import gzip
    if (response.status_code != 200 or 'gzip' not in request.headers.get('Accept-Encoding', '')
            or 'Content-Encoding' in response.headers or not (response.mimetype or '').startswith(SQUEEZABLE)):
        return response
    response.direct_passthrough = False
    body = response.get_data()
    if len(body) < 1000:
        return response
    etag, _ = response.get_etag()
    response.set_data(gzip.compress(body, 5))
    response.headers['Content-Encoding'] = 'gzip'
    response.headers['Vary'] = 'Accept-Encoding'
    if etag:
        response.set_etag(etag, weak=True)
    return response

# Global error handlers: JSON for API calls, a redirect to the dashboard for
# unknown pages so mistyped URLs don't dead-end users on a stack trace.
@app.errorhandler(404)
def handle_404(e):
    if request.path.startswith('/api/'):
        return jsonify({'success': False, 'error': 'Not found'}), 404
    return redirect(url_for('dashboard'))

@app.errorhandler(400)
@app.errorhandler(405)
@app.errorhandler(413)
@app.errorhandler(415)
def handle_bad_request(e):
    if request.path.startswith('/api/'):
        return jsonify({'success': False, 'error': 'The entered data is not valid'}), e.code
    return e

@app.errorhandler(500)
def handle_500(e):
    from sqlalchemy import exc
    db.session.rollback()
    # 503 = the database is away: the phone then works from its own copy (offline.js, sw.js).
    status = 503 if isinstance(getattr(e, 'original_exception', None), (exc.OperationalError, exc.InterfaceError, exc.TimeoutError)) else 500
    if request.path.startswith('/api/'):
        return jsonify({'success': False, 'error': 'Internal server error'}), status
    if request.method == 'POST' and request.endpoint in ('form_login', 'form_signup'):
        return redirect(url_for('signin' if request.endpoint == 'form_login' else 'signup', error='server'))
    return render_template('offline.html', trouble=True), status  # never a redirect: Home may fail too

if __name__ == '__main__':
    app.run(host='127.0.0.1', port=5000)  # only this computer; the server uses gunicorn
