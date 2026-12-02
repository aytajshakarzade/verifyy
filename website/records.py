"""Persistent, workspace-scoped invoice records: history and Duplicate Guard.

Each PDF processed in a workspace creates one row in ``invoice_checks``
(SQLite, same local database as the accounts). The PDF itself is never
stored — only its SHA-256 fingerprint and the extracted header fields.

Duplicate Guard matching criteria (always within the same workspace):
  1. same_file       identical PDF bytes (SHA-256)
  2. same_number     same supplier + same invoice number, after normalising
                     case, spaces, punctuation and legal suffixes (MMC, LLC…)
  3. same_amount     same supplier + same date + same grand total, different
                     invoice number (weaker signal: "possible duplicate")

A match is *blocking* when the earlier record was approved or exported:
approving it again could mean paying the same invoice twice, so the
operator has to acknowledge the duplicate and write a reason. Matches with
earlier records that were only checked are shown as warnings.
"""
import re
import secrets
import unicodedata
from datetime import datetime, timezone

from engine import number, normalized_date, strip_currency, infer_decimal, money

LEGAL_SUFFIXES = {'mmc', 'asc', 'qsc', 'aşc', 'qsc', 'llc', 'ltd', 'limited', 'inc', 'gmbh', 'jsc', 'ojsc', 'cjsc',
                  'plc', 'co', 'company', 'sirketi', 'şirkəti', 'mehdud', 'məhdud', 'mesuliyyetli', 'məsuliyyətli',
                  'cemiyyeti', 'cəmiyyəti', 'fe', 'fərdi', 'sahibkar'}
_LAT = str.maketrans({'ə': 'e', 'ı': 'i', 'ö': 'o', 'ü': 'u', 'ğ': 'g', 'ş': 's', 'ç': 'c'})


def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def supplier_key(name):
    s = unicodedata.normalize('NFC', str(name or '')).casefold().replace('ı', 'i').replace('̇', '')
    words = [w for w in re.split(r'[^\w]+', s) if w]
    words = [w for w in words if w not in LEGAL_SUFFIXES and w.translate(_LAT) not in LEGAL_SUFFIXES]
    return ''.join(words).translate(_LAT)


def number_key(value):
    s = unicodedata.normalize('NFC', str(value or '')).upper()
    s = re.sub(r'^(INVOICE|FAKTURA|HESAB-FAKTURA)?\s*(NO\.?|№|#)\s*', '', s)
    return re.sub(r'[^0-9A-ZƏÖÜĞŞÇİ]', '', s)


def total_cents(doc):
    raw = strip_currency(doc.get('meta', {}).get('total', ''))
    if not raw:
        return None
    try:
        dec = infer_decimal([raw] + [r.get('amount', '') for r in doc.get('rows', [])])
        return int(money(number(raw, dec)) * 100)
    except ValueError:
        return None


def init(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS invoice_checks (
        id TEXT PRIMARY KEY,
        workspace TEXT NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        file_sha256 TEXT NOT NULL,
        filename TEXT NOT NULL DEFAULT '',
        mode TEXT NOT NULL DEFAULT 'local',
        pages INTEGER NOT NULL DEFAULT 0,
        lines INTEGER NOT NULL DEFAULT 0,
        number TEXT NOT NULL DEFAULT '',
        number_key TEXT NOT NULL DEFAULT '',
        supplier TEXT NOT NULL DEFAULT '',
        supplier_key TEXT NOT NULL DEFAULT '',
        invoice_date TEXT NOT NULL DEFAULT '',
        currency TEXT NOT NULL DEFAULT '',
        total TEXT NOT NULL DEFAULT '',
        total_cents INTEGER,
        recalculated TEXT NOT NULL DEFAULT '',
        difference TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT '',
        sample TEXT NOT NULL DEFAULT '',
        approved_at TEXT,
        approved_by TEXT,
        export_count INTEGER NOT NULL DEFAULT 0,
        last_export_at TEXT
    )''')
    conn.execute('CREATE INDEX IF NOT EXISTS ix_checks_ws_file ON invoice_checks(workspace, file_sha256)')
    conn.execute('CREATE INDEX IF NOT EXISTS ix_checks_ws_key ON invoice_checks(workspace, supplier_key, number_key)')
    conn.execute('CREATE INDEX IF NOT EXISTS ix_checks_ws_created ON invoice_checks(workspace, created_at)')
    conn.commit()


def _fields(doc, review):
    m = doc.get('meta', {})
    fin = review.get('financials', {}) if review else {}
    return {
        'lines': len(doc.get('rows', [])),
        'number': m.get('number', ''), 'number_key': number_key(m.get('number', '')),
        'supplier': m.get('supplier', ''), 'supplier_key': supplier_key(m.get('supplier', '')),
        'invoice_date': normalized_date(m.get('date', '')) or '', 'currency': m.get('currency', ''),
        'total': m.get('total', ''), 'total_cents': total_cents(doc),
        'recalculated': fin.get('total_recalculated', ''), 'difference': fin.get('difference', ''),
        'status': review.get('status', '') if review else '',
    }


def create(conn, workspace, sha, filename, mode, pages, doc, review, sample=''):
    rid = secrets.token_hex(12)
    f = _fields(doc, review)
    ts = now()
    conn.execute('''INSERT INTO invoice_checks(id, workspace, created_at, updated_at, file_sha256, filename, mode, pages,
                    lines, number, number_key, supplier, supplier_key, invoice_date, currency, total, total_cents,
                    recalculated, difference, status, sample)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                 (rid, workspace, ts, ts, sha, filename[:200], mode, pages, f['lines'], f['number'], f['number_key'],
                  f['supplier'], f['supplier_key'], f['invoice_date'], f['currency'], f['total'], f['total_cents'],
                  f['recalculated'], f['difference'], f['status'], sample))
    conn.commit()
    return rid


def update(conn, workspace, rid, doc, review):
    f = _fields(doc, review)
    conn.execute('''UPDATE invoice_checks SET updated_at=?, lines=?, number=?, number_key=?, supplier=?, supplier_key=?,
                    invoice_date=?, currency=?, total=?, total_cents=?, recalculated=?, difference=?, status=?
                    WHERE id=? AND workspace=?''',
                 (now(), f['lines'], f['number'], f['number_key'], f['supplier'], f['supplier_key'], f['invoice_date'],
                  f['currency'], f['total'], f['total_cents'], f['recalculated'], f['difference'], f['status'],
                  rid, workspace))
    conn.commit()


def mark_approved(conn, workspace, rid, by, approved=True):
    conn.execute('UPDATE invoice_checks SET approved_at=?, approved_by=?, updated_at=? WHERE id=? AND workspace=?',
                 (now() if approved else None, by if approved else None, now(), rid, workspace))
    conn.commit()


def mark_exported(conn, workspace, rid):
    conn.execute('''UPDATE invoice_checks SET export_count=export_count+1, last_export_at=?, updated_at=?
                    WHERE id=? AND workspace=?''', (now(), now(), rid, workspace))
    conn.commit()


def find_duplicates(conn, workspace, rid, sha, doc):
    """Return duplicate matches for the current document (excluding its own record)."""
    m = doc.get('meta', {})
    s_key, n_key = supplier_key(m.get('supplier', '')), number_key(m.get('number', ''))
    date = normalized_date(m.get('date', '')) or ''
    cents = total_cents(doc)
    rows = conn.execute('''SELECT * FROM invoice_checks WHERE workspace=? AND id<>? AND (
                             file_sha256=? OR (supplier_key<>'' AND supplier_key=? AND number_key<>'' AND number_key=?)
                             OR (supplier_key<>'' AND supplier_key=? AND invoice_date<>'' AND invoice_date=?
                                 AND total_cents IS NOT NULL AND total_cents=?))
                           ORDER BY created_at DESC LIMIT 20''',
                        (workspace, rid or '', sha, s_key, n_key, s_key, date, cents)).fetchall()
    matches = []
    for r in rows:
        if r['file_sha256'] == sha:
            kind, reason = 'same_file', 'eyni PDF faylı (SHA-256) bu iş sahəsində artıq yoxlanılıb'
        elif s_key and r['supplier_key'] == s_key and n_key and r['number_key'] == n_key:
            kind, reason = 'same_number', f'eyni təchizatçı və faktura nömrəsi ({r["number"]})'
        else:
            kind, reason = 'same_amount', f'eyni təchizatçı, tarix və yekun məbləğ, fərqli nömrə ({r["number"] or "—"})'
        used = bool(r['approved_at']) or r['export_count'] > 0
        matches.append({
            'record_id': r['id'], 'kind': kind, 'reason': reason, 'blocking': used and kind != 'same_amount',
            'number': r['number'], 'supplier': r['supplier'], 'total': r['total'], 'currency': r['currency'],
            'checked_at': r['created_at'], 'approved_at': r['approved_at'], 'exports': r['export_count'],
            'invoice_date': r['invoice_date'],
            'status': r['status'], 'filename': r['filename'],
        })
    return matches


def history(conn, workspace, limit=200):
    rows = conn.execute('SELECT * FROM invoice_checks WHERE workspace=? ORDER BY created_at DESC, rowid DESC LIMIT ?',
                        (workspace, limit)).fetchall()
    return [{
        'id': r['id'], 'number': r['number'], 'supplier': r['supplier'], 'filename': r['filename'], 'pages': r['pages'],
        'lines': r['lines'], 'total': r['total'], 'expected': r['recalculated'], 'difference': r['difference'],
        'currency': r['currency'], 'status': r['status'], 'approved': bool(r['approved_at']),
        'approvedAt': r['approved_at'], 'approvedBy': r['approved_by'], 'exports': r['export_count'],
        'mode': r['mode'], 'checkedAt': r['created_at'], 'sample': r['sample'],
        'invoiceDate': r['invoice_date'], 'updatedAt': r['updated_at'], 'lastExportAt': r['last_export_at'],
    } for r in rows]


def clear(conn, workspace):
    n = conn.execute('DELETE FROM invoice_checks WHERE workspace=?', (workspace,)).rowcount
    conn.commit()
    return n
