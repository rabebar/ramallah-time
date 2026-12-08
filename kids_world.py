"""Kids World (عالم الأطفال) — a platform product of RT Studio.

Educational books (PDF) and apps for children, managed by the super admin.
Files (covers + PDFs) live in a private Cloudflare R2 bucket, never on the
Render disk. A customer orders from /kids-world, pays by the platform's
payment methods, and after the admin marks the order as paid, the customer
gets a download link by WhatsApp. Each link works for a limited time and a
limited number of downloads.

Required environment variables (Render -> Environment):
    R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY, R2_ENDPOINT, R2_BUCKET
"""

import io
import logging
import os
import re
import secrets
import urllib.parse
import uuid
from decimal import Decimal, InvalidOperation

from flask import (Blueprint, Response, abort, flash, jsonify, redirect,
                   render_template, render_template_string, request, session)

from database import get_app_setting, get_db_connection

LINK_VALID_HOURS = 48
LINK_MAX_DOWNLOADS = 5
MAX_PDF_BYTES = 100 * 1024 * 1024   # 100 MB
MAX_COVER_BYTES = 15 * 1024 * 1024  # 15 MB before compression
PRESIGNED_SECONDS = 300             # the real R2 URL lives only 5 minutes
DEFAULT_WHATSAPP = '970592776784'   # same number as the RT Studio homepage
APP_PLATFORMS = {
    'android': 'Android',
    'ios': 'iPhone',
    'web': 'متصفح',
}

logger = logging.getLogger(__name__)
kids_bp = Blueprint('kids_world', __name__)
_r2_client = None


# ---------------------------------------------------------------------------
# Cloudflare R2
# ---------------------------------------------------------------------------
def r2_enabled():
    return all(os.environ.get(k) for k in (
        'R2_ACCESS_KEY_ID', 'R2_SECRET_ACCESS_KEY', 'R2_ENDPOINT', 'R2_BUCKET'))


def _bucket():
    return os.environ.get('R2_BUCKET')


def _client():
    global _r2_client
    if _r2_client is None:
        import boto3
        from botocore.config import Config
        _r2_client = boto3.client(
            's3',
            endpoint_url=os.environ['R2_ENDPOINT'].strip().rstrip('/'),
            aws_access_key_id=os.environ['R2_ACCESS_KEY_ID'].strip(),
            aws_secret_access_key=os.environ['R2_SECRET_ACCESS_KEY'].strip(),
            region_name='auto',
            config=Config(signature_version='s3v4', retries={'max_attempts': 3}),
        )
    return _r2_client


def _require_r2():
    if not r2_enabled():
        raise ValueError("تخزين الملفات (Cloudflare R2) غير مفعّل على الخادم.")


def _stream_size(stream):
    stream.seek(0, os.SEEK_END)
    size = stream.tell()
    stream.seek(0)
    return size


def upload_pdf(file_storage, item_id):
    """Validate and upload a PDF. Returns (key, original_name, size)."""
    _require_r2()
    original_name = os.path.basename(file_storage.filename or 'book.pdf')
    if not original_name.lower().endswith('.pdf'):
        raise ValueError("ملف الكتاب يجب أن يكون بصيغة PDF.")
    stream = file_storage.stream
    size = _stream_size(stream)
    if size == 0:
        raise ValueError("ملف PDF فارغ.")
    if size > MAX_PDF_BYTES:
        raise ValueError("حجم ملف PDF أكبر من 100 ميجابايت.")
    if stream.read(5) != b'%PDF-':
        raise ValueError("الملف المرفوع ليس ملف PDF صالحاً.")
    stream.seek(0)
    key = f"kids/books/{item_id}/{uuid.uuid4().hex}.pdf"
    _client().upload_fileobj(stream, _bucket(), key,
                             ExtraArgs={'ContentType': 'application/pdf'})
    return key, original_name, size


def upload_cover(file_storage, item_id):
    """Compress a cover image to WebP and upload it. Returns the key."""
    _require_r2()
    from PIL import Image, ImageOps
    stream = file_storage.stream
    if _stream_size(stream) > MAX_COVER_BYTES:
        raise ValueError("صورة الغلاف كبيرة جداً (الحد 15 ميجابايت).")
    try:
        with Image.open(stream) as source:
            image = ImageOps.exif_transpose(source).convert('RGB')
            image.thumbnail((900, 1200), Image.LANCZOS)
            output = io.BytesIO()
            image.save(output, 'WEBP', quality=85, method=4)
    except Exception:
        raise ValueError("صورة الغلاف غير صالحة. استخدم JPG أو PNG أو WebP.")
    output.seek(0)
    key = f"kids/covers/{item_id}/{uuid.uuid4().hex}.webp"
    _client().upload_fileobj(output, _bucket(), key,
                             ExtraArgs={'ContentType': 'image/webp'})
    return key


def delete_object(key):
    if not key or not r2_enabled():
        return
    try:
        _client().delete_object(Bucket=_bucket(), Key=key)
    except Exception as e:  # best effort; an orphan file costs nothing
        logging.warning(f"R2 delete failed for {key}: {e}")


def _presigned_download_url(key, filename):
    quoted = urllib.parse.quote(filename or 'book.pdf')
    return _client().generate_presigned_url(
        'get_object',
        Params={
            'Bucket': _bucket(),
            'Key': key,
            'ResponseContentType': 'application/pdf',
            'ResponseContentDisposition':
                f"attachment; filename=\"book.pdf\"; filename*=UTF-8''{quoted}",
        },
        ExpiresIn=PRESIGNED_SECONDS,
    )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _public_base_url():
    base = request.host_url.rstrip('/')
    host = request.host.split(':')[0]
    if base.startswith('http://') and host not in ('localhost', '127.0.0.1'):
        base = 'https://' + base[len('http://'):]
    return base


def whatsapp_number():
    raw = get_app_setting('kids_whatsapp_number', '') or DEFAULT_WHATSAPP
    return re.sub(r'\D', '', raw) or DEFAULT_WHATSAPP


def _payment_info():
    keys = ['payment_account_name', 'payment_wallet_name', 'payment_wallet_number',
            'payment_bank_name', 'payment_iban']
    info = {k: (get_app_setting(k, '') or '').strip() for k in keys}
    if not info['payment_account_name']:
        info['payment_account_name'] = 'RT Studio'
    return info


def _payment_methods(info):
    methods = []
    if info['payment_wallet_number']:
        methods.append(('wallet', f"محفظة إلكترونية ({info['payment_wallet_name'] or 'محفظة'})"))
    if info['payment_iban']:
        methods.append(('bank', f"تحويل بنكي ({info['payment_bank_name'] or 'IBAN'})"))
    methods.append(('whatsapp', "أتفق على طريقة الدفع عبر واتساب"))
    return methods


def _money(value, default=None):
    value = (value or '').strip()
    if not value:
        return default
    try:
        amount = Decimal(value)
    except InvalidOperation:
        raise ValueError("السعر غير صحيح.")
    if amount < 0 or amount > 100000:
        raise ValueError("السعر غير صحيح.")
    return amount.quantize(Decimal('0.01'))


def _is_superadmin():
    return bool(session.get('is_superadmin'))


def _back_to_panel():
    return redirect('/superadmin#kids-world')


def _platforms_label(raw):
    return [APP_PLATFORMS[p] for p in (raw or '').split(',') if p in APP_PLATFORMS]


# ---------------------------------------------------------------------------
# Data for the super admin page
# ---------------------------------------------------------------------------
def superadmin_context():
    """Extra template data for superadmin.html (never raises)."""
    data = {'kids_items': [], 'kids_orders': [], 'kids_stats': {}, 'app_stats': {},
            'apk_github': github_apk_downloads(),
            'kids_whatsapp': DEFAULT_WHATSAPP, 'kids_r2_ready': r2_enabled(),
            'kids_platforms': APP_PLATFORMS}
    conn = None
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("""
            SELECT i.*,
                   COUNT(o.id) FILTER (WHERE o.status = 'paid') AS paid_count
            FROM kids_items i
            LEFT JOIN kids_orders o ON o.item_id = i.id
            GROUP BY i.id
            ORDER BY i.kind, i.sort_order, i.id DESC
        """)
        data['kids_items'] = cur.fetchall()
        cur.execute("""
            SELECT o.*,
                   (SELECT COUNT(*) FROM kids_downloads d WHERE d.order_id = o.id) AS links_sent,
                   (SELECT COALESCE(SUM(d.download_count), 0) FROM kids_downloads d
                     WHERE d.order_id = o.id) AS downloads
            FROM kids_orders o
            ORDER BY o.created_at DESC
            LIMIT 200
        """)
        data['kids_orders'] = cur.fetchall()
        cur.execute("""
            SELECT COUNT(*) FILTER (WHERE status = 'pending') AS pending,
                   COUNT(*) FILTER (WHERE status = 'paid') AS paid,
                   COALESCE(SUM(amount) FILTER (WHERE status = 'paid'), 0) AS revenue
            FROM kids_orders
        """)
        data['kids_stats'] = cur.fetchone() or {}
        cur.execute("""
            SELECT event,
                   COALESCE(SUM(n), 0) AS total,
                   COALESCE(SUM(n) FILTER (WHERE day = CURRENT_DATE), 0) AS today,
                   COALESCE(SUM(n) FILTER (WHERE day > CURRENT_DATE - 7), 0) AS week
            FROM kids_app_stats GROUP BY event
        """)
        data['app_stats'] = {r['event']: r for r in cur.fetchall()}
        data['kids_whatsapp'] = whatsapp_number()
    except Exception as e:
        logging.error(f"kids superadmin context error: {e}")
    finally:
        if conn:
            conn.close()
    return data


# ---------------------------------------------------------------------------
# Super admin actions (CSRF is enforced for every POST under /superadmin)
# ---------------------------------------------------------------------------
@kids_bp.post('/superadmin/kids/items/save')
def save_item():
    if not _is_superadmin():
        return redirect('/superadmin/login')

    form = request.form
    item_id = form.get('item_id', type=int)
    kind = form.get('kind') if form.get('kind') in ('book', 'app') else 'book'
    title = (form.get('title') or '').strip()[:150]
    if not title:
        flash("اكتب اسم الكتاب أو التطبيق.", "error")
        return _back_to_panel()

    new_keys, old_keys = [], []
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        price = _money(form.get('price'), Decimal('0'))
        original_price = _money(form.get('original_price'))
        if original_price is not None and original_price <= price:
            original_price = None
        platforms = ','.join(p for p in form.getlist('app_platforms') if p in APP_PLATFORMS)
        app_link = (form.get('app_link') or '').strip()[:500]
        if app_link and not app_link.startswith(('https://', 'http://')):
            raise ValueError("رابط التطبيق يجب أن يبدأ بـ https://")
        fields = {
            'kind': kind,
            'title': title,
            'description': (form.get('description') or '').strip()[:1000] or None,
            'age_range': (form.get('age_range') or '').strip()[:40] or None,
            'price': price,
            'original_price': original_price,
            'app_status': 'available' if form.get('app_status') == 'available' else 'coming_soon',
            'app_platforms': platforms or None,
            'app_link': app_link or None,
            'active': form.get('active') == 'on',
            'sort_order': form.get('sort_order', type=int) or 0,
        }

        if item_id:
            cur.execute("SELECT * FROM kids_items WHERE id = %s FOR UPDATE", (item_id,))
            existing = cur.fetchone()
            if not existing:
                raise ValueError("العنصر غير موجود.")
            sets = ', '.join(f"{k} = %s" for k in fields)
            cur.execute(f"UPDATE kids_items SET {sets}, updated_at = NOW() WHERE id = %s",
                        (*fields.values(), item_id))
        else:
            cols = ', '.join(fields)
            marks = ', '.join(['%s'] * len(fields))
            cur.execute(f"INSERT INTO kids_items ({cols}) VALUES ({marks}) RETURNING *",
                        tuple(fields.values()))
            existing = cur.fetchone()
            item_id = existing['id']

        cover = request.files.get('cover')
        if cover and cover.filename:
            key = upload_cover(cover, item_id)
            new_keys.append(key)
            cur.execute("UPDATE kids_items SET cover_key = %s WHERE id = %s", (key, item_id))
            old_keys.append(existing.get('cover_key'))

        pdf = request.files.get('pdf')
        if kind == 'book' and pdf and pdf.filename:
            key, name, size = upload_pdf(pdf, item_id)
            new_keys.append(key)
            cur.execute("UPDATE kids_items SET pdf_key=%s, pdf_name=%s, pdf_size=%s WHERE id=%s",
                        (key, name, size, item_id))
            old_keys.append(existing.get('pdf_key'))

        conn.commit()
        for key in old_keys:
            delete_object(key)
        flash("تم حفظ «%s»." % title, "success")
    except ValueError as e:
        conn.rollback()
        for key in new_keys:
            delete_object(key)
        flash(str(e), "error")
    except Exception as e:
        conn.rollback()
        for key in new_keys:
            delete_object(key)
        logging.error(f"kids save item error: {e}")
        flash("تعذر الحفظ، حاول مرة أخرى.", "error")
    finally:
        conn.close()
    return _back_to_panel()


@kids_bp.post('/superadmin/kids/items/<int:item_id>/toggle')
def toggle_item(item_id):
    if not _is_superadmin():
        return redirect('/superadmin/login')
    conn = get_db_connection()
    try:
        conn.cursor().execute(
            "UPDATE kids_items SET active = NOT active, updated_at = NOW() WHERE id = %s", (item_id,))
        conn.commit()
    finally:
        conn.close()
    return _back_to_panel()


@kids_bp.post('/superadmin/kids/settings')
def save_settings():
    if not _is_superadmin():
        return redirect('/superadmin/login')
    from database import set_app_setting
    number = re.sub(r'\D', '', request.form.get('kids_whatsapp_number', ''))
    if number.startswith('00'):
        number = number[2:]
    if not 8 <= len(number) <= 15:
        flash("رقم واتساب غير صحيح. اكتبه مع مفتاح الدولة، مثل 970599123456.", "error")
    else:
        set_app_setting('kids_whatsapp_number', number)
        flash("تم حفظ رقم واتساب عالم الأطفال.", "success")
    return _back_to_panel()


@kids_bp.post('/superadmin/kids/orders/<int:order_id>/cancel')
def cancel_order(order_id):
    if not _is_superadmin():
        return redirect('/superadmin/login')
    conn = get_db_connection()
    try:
        conn.cursor().execute(
            "UPDATE kids_orders SET status = 'canceled' WHERE id = %s AND status = 'pending'",
            (order_id,))
        conn.commit()
    finally:
        conn.close()
    return _back_to_panel()


@kids_bp.post('/superadmin/kids/orders/<int:order_id>/send-link')
def send_link(order_id):
    """Mark the order as paid (if needed), issue a download link and return
    a WhatsApp link with a ready message for the customer."""
    if not _is_superadmin():
        return jsonify({"error": "غير مصرّح"}), 401
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute("""
            SELECT o.*, i.kind, i.pdf_key
            FROM kids_orders o JOIN kids_items i ON i.id = o.item_id
            WHERE o.id = %s FOR UPDATE OF o
        """, (order_id,))
        order = cur.fetchone()
        if not order:
            return jsonify({"error": "الطلب غير موجود"}), 404
        if order['status'] == 'canceled':
            return jsonify({"error": "هذا الطلب ملغي."}), 400
        if order['kind'] != 'book' or not order['pdf_key']:
            return jsonify({"error": "لا يوجد ملف PDF مرفوع لهذا الكتاب بعد."}), 400

        if order['status'] != 'paid':
            cur.execute("UPDATE kids_orders SET status = 'paid', paid_at = NOW() WHERE id = %s",
                        (order_id,))

        cur.execute("""
            SELECT token FROM kids_downloads
            WHERE order_id = %s AND expires_at > NOW() AND download_count < max_downloads
            ORDER BY created_at DESC LIMIT 1
        """, (order_id,))
        row = cur.fetchone()
        if row:
            token = row['token']
        else:
            token = secrets.token_urlsafe(24)
            cur.execute("""
                INSERT INTO kids_downloads (token, order_id, expires_at, max_downloads)
                VALUES (%s, %s, NOW() + make_interval(hours => %s), %s)
            """, (token, order_id, LINK_VALID_HOURS, LINK_MAX_DOWNLOADS))
        conn.commit()

        url = f"{_public_base_url()}/d/{token}"
        message = "\n".join([
            f"مرحباً {order['customer_name']} 🌟",
            f"شكراً لطلبك من عالم الأطفال (طلب #{order_id}).",
            "",
            f"📘 {order['item_title']}",
            url,
            "",
            f"⏳ الرابط صالح لمدة {LINK_VALID_HOURS} ساعة ولـ {LINK_MAX_DOWNLOADS} تحميلات.",
            "نتمنى لطفلك رحلة تعلم ممتعة! 🎈",
        ])
        phone = re.sub(r'\D', '', order['customer_phone'] or '')
        wa_link = f"https://wa.me/{phone}?text={urllib.parse.quote(message)}"
        return jsonify({"ok": True, "url": url, "message": message, "wa_link": wa_link})
    except Exception as e:
        conn.rollback()
        logging.error(f"kids send link error for order {order_id}: {e}")
        return jsonify({"error": "تعذر إنشاء رابط التحميل"}), 500
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Public pages
# ---------------------------------------------------------------------------
@kids_bp.get('/kids-world')
def kids_world_page():
    from database import record_join_visit
    record_join_visit('kids')
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute("""
            SELECT id, kind, title, description, age_range, price, original_price,
                   cover_key, (pdf_key IS NOT NULL) AS has_pdf,
                   app_status, app_platforms, app_link
            FROM kids_items
            WHERE active = TRUE
            ORDER BY sort_order, id DESC
        """)
        items = cur.fetchall()
    finally:
        conn.close()
    books = [i for i in items if i['kind'] == 'book']
    apps = [i for i in items if i['kind'] == 'app']
    for app_item in apps:
        app_item['platform_labels'] = _platforms_label(app_item.get('app_platforms'))
    info = _payment_info()
    return render_template(
        'kids_world.html',
        books=books, apps=apps,
        payment=info, payment_methods=_payment_methods(info),
        whatsapp=whatsapp_number(),
    )


@kids_bp.get('/kids-world/app')
def kids_app():
    """«حروفي» interactive letters web app (installable as a PWA)."""
    import json
    record_app_event('open')
    html = render_template('kids_app.html')
    codes = json.dumps(sorted(_audio_codes()))
    return html.replace('<script>', f'<script>window.__AUDIO_CODES={codes};</script>\n<script>', 1)


# ---------- voice clips: bundled in static/ or uploaded to R2 (kids-audio/<CODE>.mp3) ----------
_AUDIO_RE = re.compile(r'^[A-Z][0-9]{2}$')
_AUDIO_UPLOAD_HASH = '6a33ee88cb1908314bce45cf1d4ea00aba93165a4e418270a3f97579ed0bad83'
_audio_cache = {'codes': None, 'at': 0, 'blobs': {}}


def _static_audio_dir():
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), 'static', 'kids', 'audio')


def _audio_codes(prefixes='LWFBPHR'):
    import time
    d = _static_audio_dir()
    codes = {f[:-4] for f in os.listdir(d) if f.endswith('.mp3')} if os.path.isdir(d) else set()
    if r2_enabled():
        if _audio_cache['codes'] is None or time.time() - _audio_cache['at'] > 300:
            try:
                found, token = set(), None
                while True:
                    kw = {'Bucket': _bucket(), 'Prefix': 'kids-audio/'}
                    if token:
                        kw['ContinuationToken'] = token
                    res = _client().list_objects_v2(**kw)
                    for o in res.get('Contents', []):
                        name = o['Key'].rsplit('/', 1)[-1]
                        if name.endswith('.mp3') and _AUDIO_RE.match(name[:-4]):
                            found.add(name[:-4])
                    if not res.get('IsTruncated'):
                        break
                    token = res.get('NextContinuationToken')
                _audio_cache.update(codes=found, at=time.time())
            except Exception as exc:  # keep the app working with the bundled clips
                logger.warning('kids audio list failed: %s', exc)
                _audio_cache.update(codes=_audio_cache['codes'] or set(), at=time.time())
        codes |= _audio_cache['codes']
    # only the app's own clips (promo voice-over / music live in R2 too, but the app never needs them)
    return {c for c in codes if c[0] in prefixes}


@kids_bp.get('/kids-world/audio/<code>.mp3')
def hurufi_audio(code):
    if not _AUDIO_RE.match(code):
        abort(404)
    # an uploaded (newer) clip wins over the bundled one
    data = _audio_cache['blobs'].get(code)
    if data is None and r2_enabled():
        try:
            data = _client().get_object(Bucket=_bucket(), Key=f'kids-audio/{code}.mp3')['Body'].read()
            _audio_cache['blobs'][code] = data
        except Exception:
            data = None
    if data is None:
        path = os.path.join(_static_audio_dir(), f'{code}.mp3')
        if not os.path.isfile(path):
            abort(404)
        with open(path, 'rb') as fh:
            data = fh.read()
    resp = Response(data, mimetype='audio/mpeg')
    resp.headers['Cache-Control'] = 'public, max-age=3600'
    return resp


def _cors(resp):
    resp.headers['Access-Control-Allow-Origin'] = 'https://elevenlabs.io'
    resp.headers['Access-Control-Allow-Methods'] = 'POST, OPTIONS'
    resp.headers['Access-Control-Allow-Headers'] = 'Content-Type, X-Upload-Token'
    return resp


@kids_bp.route('/kids-world/audio-upload/<code>', methods=['POST', 'OPTIONS'])
def hurufi_audio_upload(code):
    """Token-protected upload of a generated voice clip straight to R2."""
    import hashlib
    if request.method == 'OPTIONS':
        return _cors(Response(status=204))
    token = request.headers.get('X-Upload-Token', '')
    if not _AUDIO_RE.match(code) or not secrets.compare_digest(hashlib.sha256(token.encode()).hexdigest(), _AUDIO_UPLOAD_HASH):
        return _cors(Response('forbidden', status=403))
    data = request.get_data(cache=False)
    is_mp3 = data[:3] == b'ID3' or data[:1] == b'\xff'
    is_m4a = code.startswith('M') and data[4:8] == b'ftyp'   # promo music arrives as AAC/MP4
    if not data or len(data) > 4 * 1024 * 1024 or not (is_mp3 or is_m4a):
        return _cors(Response('bad audio', status=400))
    if not r2_enabled():
        return _cors(Response('storage not configured', status=503))
    _client().put_object(Bucket=_bucket(), Key=f'kids-audio/{code}.mp3', Body=data, ContentType='audio/mpeg')
    _audio_cache['blobs'][code] = data
    if _audio_cache['codes'] is not None:
        _audio_cache['codes'].add(code)
    return _cors(jsonify(ok=True, code=code, size=len(data)))


# ---------- «حروفي» as an installable web app (PWA) ----------
_BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def _hurufi_assets():
    """Static files the app needs offline, plus a version hash that changes on every update."""
    import hashlib
    codes = sorted(_audio_codes())
    assets = ['/kids-world/app', '/static/kids/baloo.ttf', '/static/kids/yamen.webp', '/static/kids/sham.webp',
              '/static/kids/pwa/icon-192.png'] + [f'/kids-world/audio/{c}.mp3' for c in codes] \
        + [f'/static/kids/pics/{n:02d}.webp' for n in range(1, 29)]
    h = hashlib.sha1(','.join(codes).encode())
    for rel in ['templates/kids_app.html', 'static/kids/pics/01.webp'] + [f'static/kids/audio/{c}.mp3' for c in codes]:
        try:
            h.update(str(os.path.getmtime(os.path.join(_BASE_DIR, rel))).encode() + rel.encode())
        except OSError:
            pass
    return assets, h.hexdigest()[:10]


# ---------- «حروفي» usage counters (APK downloads, app opens, installs) ----------
APK_URL = 'https://github.com/rabebar/ramallah-time/releases/download/hurufi-latest/hurufi.apk'
APP_EVENTS = ('apk', 'open', 'install', 'color_apk', 'color_open', 'color_install')
LAWWEN_APK_URL = 'https://github.com/rabebar/ramallah-time/releases/download/lawwen-latest/lawwen.apk'
LAWWEN_CODES = 'KCGR'   # fact voices, colour names, guide lines, character reactions
_BOT_RE = re.compile(r'bot|crawl|spider|preview|whatsapp|facebookexternalhit|telegram|slack|discord|curl|wget|python', re.I)


def record_app_event(event):
    if event not in APP_EVENTS or _BOT_RE.search(request.headers.get('User-Agent', '') or ''):
        return
    conn = None
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("""INSERT INTO kids_app_stats (event, day, n) VALUES (%s, CURRENT_DATE, 1)
                       ON CONFLICT (event, day) DO UPDATE SET n = kids_app_stats.n + 1""", (event,))
        conn.commit()
    except Exception as exc:
        logger.warning('kids app stat failed: %s', exc)
    finally:
        if conn:
            conn.close()


_gh_cache = {'at': 0, 'count': None}


def github_apk_downloads():
    """Download count GitHub shows for the current APK build (resets when a new build replaces it)."""
    import time
    if time.time() - _gh_cache['at'] > 600:
        try:
            import requests
            r = requests.get('https://api.github.com/repos/rabebar/ramallah-time/releases/tags/hurufi-latest', timeout=6)
            assets = r.json().get('assets', []) if r.ok else []
            _gh_cache['count'] = sum(a.get('download_count', 0) for a in assets if a.get('name') == 'hurufi.apk')
        except Exception:
            pass
        _gh_cache['at'] = time.time()
    return _gh_cache['count']


@kids_bp.get('/kids-world/hurufi.apk')
def hurufi_apk():
    record_app_event('apk')
    return redirect(APK_URL, code=302)


@kids_bp.post('/kids-world/stat/<event>')
def hurufi_stat(event):
    if event in ('install', 'color_install'):
        record_app_event(event)
    return ('', 204)


# ---------- «لوّن واكتشف» coloring app ----------
@kids_bp.get('/kids-world/color')
def lawwen_redirect():
    return redirect('/kids-world/color/', code=301)


@kids_bp.get('/kids-world/color/')
def lawwen_app():
    import json
    record_app_event('color_open')
    html = render_template('lawwen_app.html')
    codes = json.dumps(sorted(_audio_codes(LAWWEN_CODES)))
    return html.replace('<script>', f'<script>window.__AUDIO_CODES={codes};</script>\n<script>', 1)


@kids_bp.get('/kids-world/lawwen.apk')
def lawwen_apk():
    record_app_event('color_apk')
    return redirect(LAWWEN_APK_URL, code=302)


@kids_bp.get('/kids-world/color/manifest.webmanifest')
def lawwen_manifest():
    import json
    data = {
        'name': 'لوّن واكتشف — عالم الأطفال', 'short_name': 'لوّن واكتشف', 'lang': 'ar', 'dir': 'rtl',
        'description': 'كتاب تلوين بالإصبع يكشف للطفل معلومة جديدة مع كل صفحة.',
        'id': '/kids-world/color/', 'start_url': '/kids-world/color/?source=pwa', 'scope': '/kids-world/color/',
        'display': 'standalone', 'orientation': 'portrait', 'background_color': '#f5d0fe', 'theme_color': '#a855f7',
        'categories': ['education', 'kids'],
        'icons': [
            {'src': '/static/kids/color/icon-192.png', 'sizes': '192x192', 'type': 'image/png', 'purpose': 'any'},
            {'src': '/static/kids/color/icon-512.png', 'sizes': '512x512', 'type': 'image/png', 'purpose': 'any'},
            {'src': '/static/kids/color/maskable-512.png', 'sizes': '512x512', 'type': 'image/png', 'purpose': 'maskable'},
        ],
    }
    resp = Response(json.dumps(data, ensure_ascii=False), mimetype='application/manifest+json')
    resp.headers['Cache-Control'] = 'no-cache'
    return resp


_LAWWEN_SW = """
const VERSION = 'lawwen-%(ver)s';
const ASSETS = %(assets)s;
self.addEventListener('install', e => {
  e.waitUntil(caches.open(VERSION).then(c => Promise.all(ASSETS.map(u => c.add(u).catch(() => null)))).then(() => self.skipWaiting()));
});
self.addEventListener('activate', e => {
  e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k.startsWith('lawwen-') && k !== VERSION).map(k => caches.delete(k)))).then(() => self.clients.claim()));
});
self.addEventListener('fetch', e => {
  const req = e.request; if (req.method !== 'GET') return;
  const url = new URL(req.url); if (url.origin !== location.origin) return;
  if (req.mode === 'navigate' && url.pathname.startsWith('/kids-world/color/')) {
    e.respondWith(fetch(req).then(r => { const cp = r.clone(); caches.open(VERSION).then(c => c.put('/kids-world/color/', cp)); return r; })
      .catch(() => caches.match('/kids-world/color/')));
    return;
  }
  if (url.pathname.startsWith('/static/kids/') || url.pathname.startsWith('/kids-world/audio/')) {
    e.respondWith(caches.match(url.pathname).then(r => r || fetch(req).then(n => { if (n.ok) { const cp = n.clone(); caches.open(VERSION).then(c => c.put(url.pathname, cp)); } return n; })));
  }
});
"""


@kids_bp.get('/kids-world/color/sw.js')
def lawwen_sw():
    import hashlib, json
    codes = sorted(_audio_codes(LAWWEN_CODES))
    keys = sorted(f[:-4] for f in os.listdir(os.path.join(_BASE_DIR, 'static', 'kids', 'color', 'pages')) if f.endswith('.png'))
    assets = ['/kids-world/color/', '/static/kids/baloo.ttf', '/static/kids/yamen.webp', '/static/kids/sham.webp', '/static/kids/color/icon-192.png'] \
        + [f'/static/kids/color/pages/{k}.png' for k in keys] + [f'/static/kids/color/thumbs/{k}.webp' for k in keys] \
        + [f'/kids-world/audio/{c}.mp3' for c in codes]
    h = hashlib.sha1((','.join(codes) + str(os.path.getmtime(os.path.join(_BASE_DIR, 'templates', 'lawwen_app.html')))).encode()).hexdigest()[:10]
    resp = Response(_LAWWEN_SW % {'ver': h, 'assets': json.dumps(assets)}, mimetype='application/javascript')
    resp.headers['Cache-Control'] = 'no-cache'
    return resp


@kids_bp.get('/kids-world/manifest.webmanifest')
def hurufi_manifest():
    data = {
        'name': 'حروفي — عالم الأطفال', 'short_name': 'حروفي', 'lang': 'ar', 'dir': 'rtl',
        'description': 'تعلّم الحروف العربية بالصوت والكتابة بالإصبع والألعاب.',
        'id': '/kids-world/app', 'start_url': '/kids-world/app?source=pwa', 'scope': '/kids-world/',
        'display': 'standalone', 'orientation': 'portrait',
        'background_color': '#bae6fd', 'theme_color': '#38bdf8',
        'categories': ['education', 'kids'],
        'icons': [
            {'src': '/static/kids/pwa/icon-192.png', 'sizes': '192x192', 'type': 'image/png', 'purpose': 'any'},
            {'src': '/static/kids/pwa/icon-512.png', 'sizes': '512x512', 'type': 'image/png', 'purpose': 'any'},
            {'src': '/static/kids/pwa/maskable-512.png', 'sizes': '512x512', 'type': 'image/png', 'purpose': 'maskable'},
        ],
    }
    import json
    resp = Response(json.dumps(data, ensure_ascii=False), mimetype='application/manifest+json')
    resp.headers['Cache-Control'] = 'no-cache'
    return resp


_SW_JS = """
const VERSION = 'hurufi-%(ver)s';
const ASSETS = %(assets)s;
self.addEventListener('install', e => {
  e.waitUntil(caches.open(VERSION).then(c => Promise.all(ASSETS.map(u => c.add(u).catch(() => null)))).then(() => self.skipWaiting()));
});
self.addEventListener('activate', e => {
  e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k.startsWith('hurufi-') && k !== VERSION).map(k => caches.delete(k)))).then(() => self.clients.claim()));
});
self.addEventListener('fetch', e => {
  const req = e.request; if (req.method !== 'GET') return;
  const url = new URL(req.url); if (url.origin !== location.origin) return;
  if (url.pathname === '/kids-world/app') {
    // network first, so updates arrive; cached copy when offline
    e.respondWith(fetch(req).then(r => { const cp = r.clone(); caches.open(VERSION).then(c => c.put('/kids-world/app', cp)); return r; })
      .catch(() => caches.match('/kids-world/app')));
    return;
  }
  if (url.pathname.startsWith('/static/kids/') || url.pathname.startsWith('/kids-world/audio/')) {
    if (req.headers.has('range')) { e.respondWith(caches.match(url.pathname).then(r => r || fetch(req))); return; }
    e.respondWith(caches.match(url.pathname).then(r => r || fetch(req).then(n => { if (n.ok) { const cp = n.clone(); caches.open(VERSION).then(c => c.put(url.pathname, cp)); } return n; })));
  }
});
"""


@kids_bp.get('/kids-world/sw.js')
def hurufi_sw():
    import json
    assets, ver = _hurufi_assets()
    resp = Response(_SW_JS % {'ver': ver, 'assets': json.dumps(assets)}, mimetype='application/javascript')
    resp.headers['Cache-Control'] = 'no-cache'
    resp.headers['Service-Worker-Allowed'] = '/kids-world/'
    return resp


@kids_bp.get('/kids-world/cover/<int:item_id>')
def cover(item_id):
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute("SELECT cover_key FROM kids_items WHERE id = %s", (item_id,))
        row = cur.fetchone()
    finally:
        conn.close()
    if not row or not row['cover_key'] or not r2_enabled():
        abort(404)
    etag = row['cover_key'].rsplit('/', 1)[-1]
    if request.if_none_match and etag in request.if_none_match:
        return Response(status=304)
    try:
        obj = _client().get_object(Bucket=_bucket(), Key=row['cover_key'])
        data = obj['Body'].read()
    except Exception as e:
        logging.error(f"kids cover fetch failed: {e}")
        abort(404)
    response = Response(data, mimetype='image/webp')
    response.set_etag(etag)
    response.headers['Cache-Control'] = 'public, max-age=86400'
    return response


@kids_bp.post('/kids-world/order')
def place_order():
    payload = request.get_json(silent=True) or {}
    try:
        item_id = int(payload.get('item_id') or 0)
    except (TypeError, ValueError):
        item_id = 0
    name = re.sub(r'\s+', ' ', str(payload.get('name') or '')).strip()[:80]
    digit_map = str.maketrans('٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹', '01234567890123456789')
    phone = re.sub(r'\D', '', str(payload.get('phone') or '').translate(digit_map))
    if phone.startswith('00'):
        phone = phone[2:]
    elif phone.startswith('05') and len(phone) == 10:   # local Palestinian mobile
        phone = '970' + phone[1:]
    method = str(payload.get('payment_method') or '')[:20]

    if len(name) < 2:
        return jsonify({"error": "اكتب اسمك من فضلك."}), 400
    if not 8 <= len(phone) <= 15:
        return jsonify({"error": "اكتب رقم واتساب صحيحاً مع مفتاح الدولة."}), 400

    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute("""
            SELECT id, title, price FROM kids_items
            WHERE id = %s AND kind = 'book' AND active = TRUE
        """, (item_id,))
        item = cur.fetchone()
        if not item:
            return jsonify({"error": "هذا الكتاب غير متاح حالياً."}), 404
        # Light abuse guard: max 5 pending orders per phone per day.
        cur.execute("""
            SELECT COUNT(*) AS n FROM kids_orders
            WHERE customer_phone = %s AND status = 'pending'
              AND created_at > NOW() - INTERVAL '1 day'
        """, (phone,))
        if cur.fetchone()['n'] >= 5:
            return jsonify({"error": "لديك طلبات قيد المراجعة. سنتواصل معك قريباً."}), 429
        cur.execute("""
            INSERT INTO kids_orders (item_id, item_title, amount, customer_name,
                                     customer_phone, payment_method)
            VALUES (%s, %s, %s, %s, %s, %s) RETURNING id
        """, (item['id'], item['title'], item['price'], name, phone, method))
        order_id = cur.fetchone()['id']
        conn.commit()
    except Exception as e:
        conn.rollback()
        logging.error(f"kids order error: {e}")
        return jsonify({"error": "تعذر تسجيل الطلب، حاول مرة أخرى."}), 500
    finally:
        conn.close()

    message = "\n".join([
        f"مرحباً، أرسلت طلباً من عالم الأطفال 🎈 (طلب #{order_id})",
        f"📘 الكتاب: {item['title']}",
        f"💰 المبلغ: ₪ {item['price']}",
        f"👤 الاسم: {name}",
        "سأرسل لكم إيصال الدفع هنا.",
    ])
    wa_link = f"https://wa.me/{whatsapp_number()}?text={urllib.parse.quote(message)}"
    return jsonify({"ok": True, "order_id": order_id, "amount": str(item['price']),
                    "wa_link": wa_link})


# ---------------------------------------------------------------------------
# Download links
# ---------------------------------------------------------------------------
_MESSAGE_PAGE = """<!doctype html>
<html lang="ar" dir="rtl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<title>{{ title }}</title>
<style>
 body{font-family:system-ui,Tahoma,sans-serif;background:#e0f2fe;margin:0;
      display:flex;align-items:center;justify-content:center;min-height:100vh}
 .box{background:#fff;max-width:420px;margin:20px;padding:32px 28px;border-radius:22px;
      box-shadow:0 6px 0 #fbbf24,0 14px 30px rgba(99,102,241,.2);text-align:center;color:#1e1b4b}
 h1{font-size:20px;margin:0 0 12px} p{color:#475569;line-height:1.8;margin:0}
 a{display:inline-block;margin-top:16px;background:#22c55e;color:#fff;padding:9px 22px;
   border-radius:999px;text-decoration:none;font-weight:700}
</style></head>
<body><div class="box"><div style="font-size:42px">{{ icon }}</div><h1>{{ title }}</h1><p>{{ body }}</p>
{% if wa %}<a href="https://wa.me/{{ wa }}">💬 تواصل معنا على واتساب</a>{% endif %}
</div></body></html>"""


def _message(title, body, status, icon='⏳', wa=None):
    html = render_template_string(_MESSAGE_PAGE, title=title, body=body, icon=icon, wa=wa)
    return html, status, {'Cache-Control': 'no-store', 'X-Robots-Tag': 'noindex'}


def _expired():
    return _message(
        "انتهت صلاحية الرابط",
        "هذا الرابط انتهت مدته أو استُخدم الحد الأقصى من التحميلات. "
        "راسلنا على واتساب لنرسل لك رابطاً جديداً.",
        410, wa=whatsapp_number(),
    )


_LANDING_PAGE = """<!doctype html>
<html lang="ar" dir="rtl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<title>تحميل {{ name }}</title>
<style>
 body{font-family:system-ui,Tahoma,sans-serif;margin:0;min-height:100vh;display:flex;
      align-items:center;justify-content:center;
      background:radial-gradient(circle at 20% 20%,rgba(255,255,255,.7) 0 2px,transparent 3px) 0 0/26px 26px,
                 linear-gradient(180deg,#e0f2fe,#fef9c3)}
 .box{background:#fff;max-width:420px;margin:20px;padding:30px 26px;border-radius:24px;
      box-shadow:0 8px 0 #fbbf24,0 16px 34px rgba(99,102,241,.22);text-align:center;color:#1e1b4b}
 img{width:150px;border-radius:6px 12px 12px 6px;box-shadow:8px 10px 20px rgba(30,27,75,.3)}
 h1{font-size:21px;margin:16px 0 4px} .brand{color:#6366f1;font-size:14px;font-weight:700;margin-bottom:20px}
 button{background:#fb7185;color:#fff;border:0;border-radius:999px;padding:14px 28px;
        font-size:17px;font-weight:800;cursor:pointer;width:100%;box-shadow:0 4px 0 #e11d48}
 .note{color:#64748b;font-size:13px;margin-top:16px;line-height:1.8}
</style></head>
<body><div class="box">
 {% if cover %}<img src="{{ cover }}" alt="">{% else %}<div style="font-size:52px">📘</div>{% endif %}
 <h1>{{ name }}</h1>
 <div class="brand">عالم الأطفال 🎈</div>
 <form method="post"><button type="submit">⬇️ تحميل الكتاب</button></form>
 <div class="note">متبقٍ {{ remaining }} من {{ total }} تحميلات · الرابط صالح حتى {{ expires }}</div>
</div></body></html>"""


_VALID_LINK_SQL = """
    FROM kids_downloads d
    JOIN kids_orders o ON o.id = d.order_id AND o.status = 'paid'
    JOIN kids_items i ON i.id = o.item_id AND i.pdf_key IS NOT NULL
    WHERE d.token = %s AND d.expires_at > NOW() AND d.download_count < d.max_downloads
"""


@kids_bp.get('/d/<token>')
def download_page(token):
    """Landing page. Opening it does NOT count as a download, so WhatsApp's
    link preview can't use up the customer's downloads."""
    if len(token) > 64:
        abort(404)
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute("SELECT i.id, i.title, i.cover_key, d.expires_at, d.download_count, d.max_downloads"
                    + _VALID_LINK_SQL, (token,))
        row = cur.fetchone()
    finally:
        conn.close()
    if not row:
        return _expired()
    html = render_template_string(
        _LANDING_PAGE,
        name=row['title'],
        cover=f"/kids-world/cover/{row['id']}" if row['cover_key'] else None,
        remaining=row['max_downloads'] - row['download_count'],
        total=row['max_downloads'],
        expires=row['expires_at'].strftime('%Y-%m-%d %H:%M') + ' UTC',
    )
    return html, 200, {'Cache-Control': 'no-store', 'X-Robots-Tag': 'noindex'}


@kids_bp.post('/d/<token>')
def download(token):
    if len(token) > 64:
        abort(404)
    if not r2_enabled():
        return _message("الخدمة غير متاحة مؤقتاً", "حاول مرة أخرى بعد قليل.", 503)
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        # Count the download atomically, only if the link is still valid.
        cur.execute("""
            UPDATE kids_downloads d
            SET download_count = d.download_count + 1, last_download_at = NOW()
            FROM kids_orders o, kids_items i
            WHERE d.token = %s
              AND o.id = d.order_id AND o.status = 'paid'
              AND i.id = o.item_id AND i.pdf_key IS NOT NULL
              AND d.expires_at > NOW() AND d.download_count < d.max_downloads
            RETURNING i.pdf_key, i.pdf_name
        """, (token,))
        row = cur.fetchone()
        conn.commit()
    except Exception as e:
        conn.rollback()
        logging.error(f"kids download lookup error: {e}")
        return _message("حدث خطأ", "تعذر تجهيز التحميل، حاول مرة أخرى.", 500, icon='⚠️')
    finally:
        conn.close()
    if not row:
        return _expired()
    try:
        url = _presigned_download_url(row['pdf_key'], row['pdf_name'])
    except Exception as e:
        logging.error(f"kids presign error: {e}")
        return _message("حدث خطأ", "تعذر تجهيز التحميل، حاول مرة أخرى.", 500, icon='⚠️')
    response = redirect(url, code=302)
    response.headers['Cache-Control'] = 'no-store'
    response.headers['Referrer-Policy'] = 'no-referrer'
    return response
