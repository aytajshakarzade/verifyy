"""Local Faktura app with per-device accounts and invoice review endpoints.

Approval and export are enforced on the server:
  /extract  reads the PDF, stores the extracted original in a document session
            and creates a workspace record (history + Duplicate Guard).
  /check    re-validates an edited document independently.
  /approve  records a server-side approval bound to a SHA-256 hash of the exact
            document version. Only VERIFIED documents can be approved; edits and
            duplicate acknowledgements require a written reason.
  /export   only succeeds when the submitted document is VERIFIED and matches
            the approved version byte-for-byte (any later edit voids approval).
"""
import argparse
import base64
import binascii
import copy
import hashlib
import hmac
import json
import re
import secrets
import sqlite3
import sys
import threading
import time
import webbrowser
from collections import OrderedDict
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from engine import ROOT, KEYS, META, SUMMARY, VAT_MODES, ADJUSTMENT_TREATMENTS, VERIFIED, read_pages, local_extract, validate
import exporter
import groq_mode
import records
import agent_bridge

SAMPLES = {'01_yoxlama.pdf', '02_tesdiqli.pdf', '03_20_setir.pdf', '04_edv.pdf'}
DOCUMENT_SESSIONS = OrderedDict()
AUTH_SESSIONS = {}
lock = threading.Lock()
auth_lock = threading.Lock()
DB_PATH = ROOT / 'data' / 'accounts.sqlite3'
SESSION_COOKIE = 'faktura_session'
SESSION_TTL = 12 * 60 * 60
PBKDF2_ROUNDS = 310_000
DOC_TTL = 6 * 60 * 60
DOCS_PER_OWNER = 25
DOCS_GLOBAL = 400
LOGIN_FAILURES = {}
LOGIN_WINDOW, LOGIN_LIMIT, LOGIN_LOCK = 10 * 60, 5, 5 * 60


def db_connect():
    path = globals()['DB_PATH']
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def init_auth_db():
    conn = db_connect()
    try:
        conn.execute('''CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            company TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE COLLATE NOCASE,
            salt BLOB NOT NULL,
            password_hash BLOB NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )''')
        conn.commit()
        records.init(conn)
        conn.execute("DELETE FROM invoice_checks WHERE workspace LIKE 'demo:%' AND created_at < datetime('now', '-1 day')")
        conn.commit()
    finally:
        conn.close()


def public_user(row):
    return {
        'id': str(row['id']),
        'name': row['name'],
        'company': row['company'],
        'email': row['email'],
        'role': 'İş sahəsinin sahibi',
        'demo': False,
    }


def password_digest(password, salt):
    return hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt, PBKDF2_ROUNDS)


def create_user(name, company, email, password):
    name = ' '.join(name.strip().split())
    company = ' '.join(company.strip().split())
    email = email.strip().casefold()
    if not 2 <= len(name) <= 80:
        raise ValueError('Ad və soyad 2–80 simvol olmalıdır.')
    if not 2 <= len(company) <= 80:
        raise ValueError('Şirkət və ya iş sahəsi adı 2–80 simvol olmalıdır.')
    if not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', email) or len(email) > 254:
        raise ValueError('Düzgün e-poçt ünvanı daxil et.')
    if len(password) < 8 or len(password) > 128:
        raise ValueError('Şifrə ən azı 8, ən çoxu 128 simvol olmalıdır.')
    salt = secrets.token_bytes(16)
    digest = password_digest(password, salt)
    conn = db_connect()
    try:
        cur = conn.execute(
            'INSERT INTO users(name, company, email, salt, password_hash) VALUES(?,?,?,?,?)',
            (name, company, email, salt, digest),
        )
        row = conn.execute('SELECT * FROM users WHERE id=?', (cur.lastrowid,)).fetchone()
        conn.commit()
    except sqlite3.IntegrityError:
        conn.rollback()
        raise ValueError('Bu e-poçt ünvanı ilə hesab artıq mövcuddur. Daxil ol.')
    finally:
        conn.close()
    return public_user(row)


def _throttle(email, failed=False):
    t = time.time()
    with auth_lock:
        recent = [x for x in LOGIN_FAILURES.get(email, []) if t - x < LOGIN_WINDOW]
        if failed:
            recent.append(t)
        LOGIN_FAILURES[email] = recent
        if len(recent) >= LOGIN_LIMIT and t - recent[-1] < LOGIN_LOCK and not failed:
            raise ValueError('Çox sayda uğursuz giriş cəhdi. Bir neçə dəqiqə sonra yenidən yoxla.')


def authenticate_user(email, password):
    email = email.strip().casefold()
    _throttle(email)
    try:
        return _authenticate(email, password)
    except ValueError:
        _throttle(email, failed=True)
        raise


def _authenticate(email, password):
    conn = db_connect()
    try:
        row = conn.execute('SELECT * FROM users WHERE email=?', (email,)).fetchone()
    finally:
        conn.close()
    if not row:
        # Keep a similar verification cost for unknown addresses.
        password_digest(password or 'invalid', b'faktura-local-salt')
        raise ValueError('E-poçt və ya şifrə yanlışdır.')
    candidate = password_digest(password, row['salt'])
    if not hmac.compare_digest(candidate, row['password_hash']):
        raise ValueError('E-poçt və ya şifrə yanlışdır.')
    return public_user(row)


def start_session(user):
    token = secrets.token_urlsafe(36)
    with auth_lock:
        AUTH_SESSIONS[token] = {'user': user, 'expires': time.time() + SESSION_TTL}
    return token


def workspace_of(user):
    """Data-isolation key per persistent account (the demo login was removed)."""
    return user.get('workspace') or ('user:' + str(user['id']))


def editable(doc):
    """The part of a document a reviewer can change (what approval is bound to)."""
    return {
        'meta': {k: doc['meta'].get(k, '') for k in META},
        'rows': [{k: r.get(k, '') for k in KEYS} for r in doc['rows']],
        'summary': {k: (doc.get('summary') or {}).get(k, '') for k in SUMMARY},
        'adjustments': [a.get('treat_as', '') for a in doc.get('adjustments') or []],
    }


def doc_hash(doc):
    return hashlib.sha256(json.dumps(editable(doc), sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def prune_sessions():
    """Expire old document sessions; cap per owner so one user cannot evict another's work."""
    t = time.time()
    for sid in [k for k, v in DOCUMENT_SESSIONS.items() if t - v['created'] > DOC_TTL]:
        DOCUMENT_SESSIONS.pop(sid, None)
    owners = {}
    for sid, v in list(DOCUMENT_SESSIONS.items()):
        owners.setdefault(v['owner'], []).append(sid)
    for sids in owners.values():
        for sid in sids[:-DOCS_PER_OWNER]:
            DOCUMENT_SESSIONS.pop(sid, None)
    while len(DOCUMENT_SESSIONS) > DOCS_GLOBAL:
        DOCUMENT_SESSIONS.popitem(last=False)


def get_session(payload, user):
    with lock:
        stored = DOCUMENT_SESSIONS.get(str(payload.get('id', '')))
        if not stored or stored.get('owner') != workspace_of(user) or time.time() - stored['created'] > DOC_TTL:
            raise ValueError('Sessiya bitib. PDF-ni yenidən aç.')
        return stored


def load_doc(payload, user):
    stored = get_session(payload, user)
    original = stored['doc']
    updated = copy.deepcopy(original)
    updated.setdefault('summary', {k: '' for k in SUMMARY})
    updated.setdefault('adjustments', [])
    edit = payload.get('doc')
    if not isinstance(edit, dict) or not isinstance(edit.get('meta'), dict) or not isinstance(edit.get('rows'), list) \
            or len(edit['rows']) != len(updated['rows']):
        raise ValueError('Cədvəlin quruluşu dəyişib. Sənədi yenidən aç.')

    def apply(fields, target, source, required=True):
        for key in fields:
            if not isinstance(source, dict) or key not in source:
                if required:
                    raise ValueError('Sahənin mətnini yoxla.')
                continue
            val = source.get(key)
            if not isinstance(val, str) or len(val) > 600:
                raise ValueError('Sahənin mətnini yoxla.')
            target[key] = val.strip()

    apply(META, updated['meta'], edit['meta'])
    for target, source in zip(updated['rows'], edit['rows']):
        apply(KEYS, target, source)
    if isinstance(edit.get('summary'), dict):
        apply(SUMMARY, updated['summary'], edit['summary'], required=False)
    if updated['summary'].get('vat_mode', '') not in VAT_MODES:
        raise ValueError('ƏDV rejimi yanlışdır.')
    adj = edit.get('adjustments')
    if isinstance(adj, list):
        if len(adj) != len(updated['adjustments']):
            raise ValueError('Cədvəlin quruluşu dəyişib. Sənədi yenidən aç.')
        for target, source in zip(updated['adjustments'], adj):
            treat = source.get('treat_as', '') if isinstance(source, dict) else ''
            if treat not in ADJUSTMENT_TREATMENTS:
                raise ValueError('Əlavə sətrin növü yanlışdır.')
            target['treat_as'] = treat
    return stored, original, updated


def review_doc(stored, doc, ack=False):
    conn = db_connect()
    try:
        matches = records.find_duplicates(conn, stored['workspace'], stored['record_id'], stored['sha'], doc)
    finally:
        conn.close()

    # All extraction and financial verification are performed by the agent.
    # The website remains responsible for workspace-scoped duplicate checks,
    # human review, approval and session management.
    job_id = stored.get('agent_job_id')
    original_invoice = stored.get('agent_invoice')
    if not job_id or not isinstance(original_invoice, dict):
        raise agent_bridge.AgentBridgeError('Bu sənəd AI agentinə bağlanmayıb. PDF-i yenidən yükləyin.')
    updated_invoice = agent_bridge.site_doc_to_invoice(original_invoice, doc)
    detail = agent_bridge.revalidate(job_id, updated_invoice)
    stored['agent_invoice'] = detail.get('invoice', updated_invoice)
    stored['agent_result'] = detail.get('result')
    stored['agent_view'] = detail.get('view')
    summary = doc.get('summary') or {}
    extra_notes = []
    if str(summary.get('charges') or '').strip():
        extra_notes.append('Əlavə xərclər sahəsi bu agent versiyasında maliyyə yoxlamasına daxil deyil; ayrıca yoxlanmalıdır.')
    if str(summary.get('vat_mode') or '').strip():
        extra_notes.append('ƏDV rejimi sahəsi bu agent versiyasında ayrıca yoxlanmır; ilkin sənədlə tutuşdurulmalıdır.')
    return agent_bridge.result_to_site_check(
        stored['agent_invoice'], detail.get('result') or {}, detail.get('view') or {},
        duplicate_matches=matches, duplicate_ack=ack, extra_review_notes=extra_notes)


def with_record(fn, *args):
    conn = db_connect()
    try:
        return fn(conn, *args)
    finally:
        conn.close()


class Handler(BaseHTTPRequestHandler):
    server_version = 'Faktura/2'

    def log_message(self, *args):
        pass

    def answer(self, status, data, mime, extra=None):
        self.send_response(status)
        headers = {
            'Content-Type': mime,
            'Content-Length': str(len(data)),
            'Cache-Control': 'no-store',
            'X-Content-Type-Options': 'nosniff',
            'Referrer-Policy': 'same-origin',
            'X-Frame-Options': 'DENY',
        }
        headers.update(extra or {})
        for key, value in headers.items():
            self.send_header(key, value)
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def json(self, value, status=200, extra=None):
        self.answer(status, json.dumps(value, ensure_ascii=False).encode(), 'application/json; charset=utf-8', extra)

    def local(self):
        host = self.headers.get('Host', '')
        allowed = {f'127.0.0.1:{self.server.server_port}', f'localhost:{self.server.server_port}'}
        return host in allowed and self.headers.get('Origin', 'http://' + host) == 'http://' + host

    def current_user(self):
        cookie = SimpleCookie()
        try:
            cookie.load(self.headers.get('Cookie', ''))
            morsel = cookie.get(SESSION_COOKIE)
            token = morsel.value if morsel else ''
        except Exception:
            token = ''
        if not token:
            return None
        with auth_lock:
            session = AUTH_SESSIONS.get(token)
            if not session:
                return None
            if session['expires'] < time.time():
                AUTH_SESSIONS.pop(token, None)
                return None
            return session['user']

    def require_user(self):
        user = self.current_user()
        if not user:
            self.json({'error': 'Davam etmək üçün hesabına daxil ol.'}, 401)
            return None
        return user

    @staticmethod
    def cookie_header(token, max_age=SESSION_TTL):
        return { 'Set-Cookie': f'{SESSION_COOKIE}={token}; HttpOnly; SameSite=Strict; Path=/; Max-Age={max_age}' }

    def do_GET(self):
        if not self.local():
            return self.json({'error': 'Yalnız lokal giriş.'}, 403)
        path = urlsplit(self.path).path
        paths = {
            '/': ('index.html', 'text/html; charset=utf-8'),
            '/style.css': ('style.css', 'text/css; charset=utf-8'),
            '/app.js': ('app.js', 'text/javascript; charset=utf-8'),
            '/app.css': ('app.css', 'text/css; charset=utf-8'),
            '/fonts/inter-latin.woff2': ('fonts/inter-latin-wght-normal.woff2', 'font/woff2'),
            '/fonts/inter-latin-ext.woff2': ('fonts/inter-latin-ext-wght-normal.woff2', 'font/woff2'),
        }
        if path in paths:
            filename, mime = paths[path]
            return self.answer(200, (ROOT / 'web' / filename).read_bytes(), mime)
        if path == '/auth/session':
            user = self.current_user()
            return self.json({'authenticated': bool(user), 'user': user})
        if path == '/status':
            return self.json({'groq': False, 'agent': agent_bridge.health(), 'version': '4.0-agent-integrated'})
        if path == '/history':
            user = self.require_user()
            if not user:
                return
            return self.json({'items': with_record(records.history, workspace_of(user))})
        if path.startswith('/samples/') and path[9:] in SAMPLES:
            if not self.require_user():
                return
            return self.answer(200, (ROOT / 'samples' / path[9:]).read_bytes(), 'application/pdf', {'Content-Disposition': 'inline'})
        return self.json({'error': 'Tapılmadı.'}, 404)

    def do_POST(self):
        if not self.local():
            return self.json({'error': 'Yalnız lokal giriş.'}, 403)
        try:
            if self.headers.get_content_type() != 'application/json':
                raise ValueError('JSON formatı tələb olunur.')
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= 9 * 1024 * 1024:
                raise ValueError('Sorğu çox böyükdür və ya boşdur.')
            payload = json.loads(self.rfile.read(size))
            if not isinstance(payload, dict):
                raise ValueError('Sorğunun formatı yanlışdır.')
            path = urlsplit(self.path).path

            if path == '/auth/register':
                user = create_user(
                    str(payload.get('name', '')),
                    str(payload.get('company', '')),
                    str(payload.get('email', '')),
                    str(payload.get('password', '')),
                )
                token = start_session(user)
                return self.json({'authenticated': True, 'user': user}, 201, self.cookie_header(token))

            if path == '/history/clear':
                user = self.require_user()
                if not user:
                    return
                return self.json({'deleted': with_record(records.clear, workspace_of(user))})

            if path == '/auth/login':
                user = authenticate_user(str(payload.get('email', '')), str(payload.get('password', '')))
                token = start_session(user)
                return self.json({'authenticated': True, 'user': user}, 200, self.cookie_header(token))

            if path == '/auth/logout':
                cookie = SimpleCookie()
                cookie.load(self.headers.get('Cookie', ''))
                morsel = cookie.get(SESSION_COOKIE)
                if morsel:
                    with auth_lock:
                        AUTH_SESSIONS.pop(morsel.value, None)
                return self.json({'ok': True}, 200, self.cookie_header('', 0))

            user = self.require_user()
            if not user:
                return

            if path == '/extract':
                raw = base64.b64decode(payload.get('data', ''), validate=True)
                if len(raw) > 6 * 1024 * 1024:
                    raise ValueError('PDF 6 MB-dan böyükdür.')
                if not raw.startswith(b'%PDF-'):
                    raise ValueError('Yüklənən fayl PDF formatında deyil.')
                filename = str(payload.get('filename', '') or 'faktura.pdf')[:200]
                # Browser mode is retained for UI compatibility; processing is always local via agent.
                mode = 'local'
                detail = agent_bridge.submit_pdf_and_wait(raw, filename)
                agent_invoice = detail['invoice']
                original = agent_bridge.invoice_to_site_doc(agent_invoice)
                original.setdefault('summary', {k: '' for k in SUMMARY})
                original.setdefault('adjustments', [])
                original.setdefault('notes', [])
                pages = detail.get('pages') or []
                sha = hashlib.sha256(raw).hexdigest()
                sample = filename if filename in SAMPLES and (ROOT / 'samples' / filename).read_bytes() == raw else ''
                ws = workspace_of(user)
                conn = db_connect()
                try:
                    rid = records.create(conn, ws, sha, filename, 'agent', len(pages), original, None, sample)
                    matches = records.find_duplicates(conn, ws, rid, sha, original)
                    review = agent_bridge.result_to_site_check(agent_invoice, detail.get('result') or {},
                                detail.get('view') or {}, duplicate_matches=matches)
                    records.update(conn, ws, rid, original, review)
                finally:
                    conn.close()
                sid = secrets.token_hex(16)
                with lock:
                    DOCUMENT_SESSIONS[sid] = {'owner': ws, 'workspace': ws, 'doc': original, 'sha': sha,
                                              'record_id': rid, 'created': time.time(), 'approval': None,
                                              'pages': pages, 'mode': mode, 'filename': filename,
                                              'agent_job_id': detail['id'], 'agent_invoice': agent_invoice,
                                              'agent_result': detail.get('result'), 'agent_view': detail.get('view'),
                                              'agent_extraction': detail.get('extraction')}
                    prune_sessions()
                return self.json({'id': sid, 'doc': original, 'check': review, 'pages': pages, 'mode': mode,
                                  'record_id': rid, 'approved': False})

            if path == '/reopen':
                # Re-open a document that is still held in this server process (PDFs are never stored on disk).
                rid = str(payload.get('record_id', ''))
                ws = workspace_of(user)
                with lock:
                    found = [(sid, v) for sid, v in DOCUMENT_SESSIONS.items()
                             if v['owner'] == ws and v['record_id'] == rid and time.time() - v['created'] <= DOC_TTL]
                if not found:
                    raise ValueError('Bu sənəd artıq yaddaşda deyil. PDF saxlanmadığı üçün faylı yenidən seç.')
                sid, stored = found[-1]
                review = review_doc(stored, stored['doc'])
                approval = stored.get('approval')
                is_approved = bool(approval and approval['hash'] == doc_hash(stored['doc']))
                review['approved'] = is_approved
                return self.json({'id': sid, 'doc': stored['doc'], 'check': review, 'pages': stored.get('pages', []),
                                  'mode': stored.get('mode', 'local'), 'record_id': rid, 'approved': is_approved,
                                  'approval': {k: approval[k] for k in ('at', 'by')} if is_approved else None,
                                  'filename': stored.get('filename', '')})

            if path not in ('/check', '/approve', '/export'):
                return self.json({'error': 'Tapılmadı.'}, 404)

            stored, original, doc = load_doc(payload, user)
            current = doc_hash(doc)
            edited = editable(doc) != editable(original)

            if path == '/check':
                ack = payload.get('acknowledge_duplicate') is True
                review = review_doc(stored, doc, ack)
                stored['reviewed_doc'] = copy.deepcopy(doc)
                with lock:
                    approval = stored.get('approval')
                    if approval and approval['hash'] != current:
                        stored['approval'] = approval = None
                        with_record(records.mark_approved, stored['workspace'], stored['record_id'], None, False)
                with_record(records.update, stored['workspace'], stored['record_id'], doc, review)
                return self.json({**review, 'approved': bool(approval), 'edited': edited})

            reason = payload.get('reason', '')
            if not isinstance(reason, str) or len(reason) > 600:
                raise ValueError('Qeyd ən çox 600 simvol ola bilər.')
            reason = reason.strip()

            if path == '/approve':
                if payload.get('revoke') is True:
                    with lock:
                        stored['approval'] = None
                    with_record(records.mark_approved, stored['workspace'], stored['record_id'], None, False)
                    return self.json({'approved': False})
                ack = payload.get('acknowledge_duplicate') is True
                review = review_doc(stored, doc, ack)
                stored['reviewed_doc'] = copy.deepcopy(doc)
                if review['status'] != VERIFIED:
                    raise ValueError('Sənəd təsdiq üçün hazır deyil: ' + review['status_label'].lower() + '. '
                                     + (review['alerts'][0] if review['alerts'] else ''))
                if edited and not reason:
                    raise ValueError('Sənəddə düzəliş edilib. Təsdiqdən əvvəl düzəlişin əsasını yaz.')
                if review['duplicates']['blocking'] and not reason:
                    raise ValueError('Təkrar faktura xəbərdarlığını təsdiqləmək üçün səbəb yaz.')
                approval = {'hash': current, 'reason': reason, 'at': records.now(), 'by': user.get('name') or user.get('email'),
                            'email': user.get('email', ''), 'ack': ack, 'status': review['status']}
                with lock:
                    stored['approval'] = approval
                with_record(records.update, stored['workspace'], stored['record_id'], doc, review)
                with_record(records.mark_approved, stored['workspace'], stored['record_id'], approval['by'], True)
                return self.json({'approved': True, 'approval': {k: approval[k] for k in ('at', 'by', 'reason')},
                                  'check': review})

            # /export
            with lock:
                approval = dict(stored['approval']) if stored.get('approval') else None
            if not approval:
                raise ValueError('İxracdan əvvəl sənədi yoxla və təsdiqlə.')
            if approval['hash'] != current:
                raise ValueError('Təsdiqdən sonra sənəd dəyişib. Yenidən yoxla və təsdiqlə.')
            review = review_doc(stored, doc, approval['ack'])
            if review['status'] != VERIFIED:
                raise ValueError('Sənəd artıq təsdiq şərtlərinə cavab vermir. Yenidən yoxla.')
            fmt = payload.get('format')
            if fmt not in ('csv', 'xlsx'):
                raise ValueError('Fayl formatı dəstəklənmir.')
            data, mime = agent_bridge.export_file(stored['agent_job_id'], fmt)
            with_record(records.mark_exported, stored['workspace'], stored['record_id'])
            return self.answer(200, data, mime)
        except (ValueError, TypeError, binascii.Error, json.JSONDecodeError) as exc:
            self.json({'error': str(exc) or 'Sənəd oxunmadı.'}, 400)
        except Exception:
            self.json({'error': 'Əməliyyat tamamlanmadı. Sənədi yenidən aç.'}, 500)


def main():
    init_auth_db()
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, default=0)
    parser.add_argument('--no-browser', action='store_true')
    args = parser.parse_args()
    server = ThreadingHTTPServer(('127.0.0.1', args.port), Handler)
    url = f'http://127.0.0.1:{server.server_port}'
    print('FAKTURA VERIFY | ' + url + '  (Ctrl+C to stop)', flush=True)
    if not args.no_browser:
        threading.Timer(.35, webbrowser.open, args=(url,)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == '__main__':
    main()
