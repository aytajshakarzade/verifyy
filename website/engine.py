"""Invoice extraction, field recognition and financial reconciliation.

Pipeline
    read_pages()     PDF bytes  -> layout text per page (pypdf, local)
    local_extract()  page text  -> {'meta', 'rows', 'summary', 'adjustments', 'warnings', 'notes'}
    validate()       document   -> verification result with status
                                   VERIFIED / NEEDS_REVIEW / DISCREPANCY

Design rules
    * All money arithmetic uses Decimal; nothing is computed with floats.
    * Nothing is invented: a value that is not printed stays empty and is
      reported as missing. No tax rate is ever assumed.
    * A confirmed arithmetic mismatch is a DISCREPANCY. Anything missing,
      unreadable or ambiguous is NEEDS_REVIEW. Only a complete, reconciled
      document is VERIFIED.
"""
import io
import math
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'vendor'))
from pypdf import PdfReader  # noqa: E402  (vendored)

KEYS = ('name', 'unit', 'qty', 'price', 'amount')
META = ('number', 'date', 'supplier', 'supplier_tax_id', 'currency', 'total')
SUMMARY = ('subtotal', 'discount', 'vat', 'vat_rate', 'charges', 'vat_mode')
VAT_MODES = ('', 'exclusive', 'inclusive')
ADJUSTMENT_TREATMENTS = ('', 'discount', 'charge', 'ignore')

VERIFIED, NEEDS_REVIEW, DISCREPANCY = 'VERIFIED', 'NEEDS_REVIEW', 'DISCREPANCY'
STATUS_LABELS = {VERIFIED: 'Təsdiqə hazırdır', NEEDS_REVIEW: 'Yoxlama tələb olunur', DISCREPANCY: 'Uyğunsuzluq'}

FIELD_NAMES = {
    'number': 'Faktura nömrəsi', 'date': 'Tarix', 'supplier': 'Təchizatçı', 'supplier_tax_id': 'Təchizatçının VÖEN-i', 'currency': 'Valyuta',
    'total': 'Sənədin yekunu', 'name': 'Məhsul', 'unit': 'Vahid', 'qty': 'Miqdar',
    'price': 'Vahid qiyməti', 'amount': 'Məbləğ', 'subtotal': 'Ara cəm', 'discount': 'Endirim',
    'vat': 'ƏDV', 'vat_rate': 'ƏDV dərəcəsi', 'charges': 'Əlavə xərclər', 'vat_mode': 'ƏDV rejimi',
}

LABELS = {
    'name': ['məhsul', 'məhsulun adı', 'malın adı', 'malın təsviri', 'mal və xidmətin adı', 'məhsul adı', 'təsvir',
             'xidmətin adı', 'iş və xidmətin adı', 'adı', 'item', 'description', 'product name', 'item description',
             'product', 'goods', 'service', 'particulars'],
    'unit': ['vahid', 'ölçü vahidi', 'ölçü', 'ölçü vah.', 'vahidi', 'unit', 'uom', 'u/m', 'units'],
    'qty': ['miqdar', 'miqdarı', 'say', 'sayı', 'quantity', 'qty', 'ədəd sayı', 'qnt'],
    'price': ['vahid qiyməti', 'vahid qiymət', 'birinin qiyməti', 'qiyməti', 'qiymət', 'vahidin qiyməti', 'unit price',
              'unit cost', 'price', 'rate', 'price per unit'],
    'amount': ['məbləğ', 'məbləği', 'sətir məbləği', 'ümumi məbləğ', 'sətir cəmi', 'cəmi', 'line total', 'amount',
               'line amount', 'total', 'sum', 'net amount'],
    'index': ['sıra', 'sıra nömrəsi', 'no', 's/n', '№', 'nömrə', '#', 'n'],
}
META_LABELS = {
    'number': ['faktura №', 'faktura nömrəsi', 'hesab-faktura №', 'sənəd №', 'invoice no', 'invoice number', 'invoice #'],
    'date': ['tarix', 'tarixi', 'invoice date', 'date', 'faktura tarixi'],
    'supplier': ['təchizatçı', 'satıcı', 'supplier', 'vendor', 'seller'],
    'supplier_tax_id': ['təchizatçı voen', 'satıcı voen', 'supplier tax id', 'supplier tin'],
    'currency': ['valyuta', 'currency'],
    'total': ['yekun', 'ümumi yekun', 'grand total', 'total due', 'invoice total'],
}
CURRENCY_CODES = ('AZN', 'USD', 'EUR', 'GBP', 'RUB', 'TRY', 'GEL', 'KZT', 'CNY', 'AED')
CURRENCY_SYMBOLS = {'₼': 'AZN', '€': 'EUR', '£': 'GBP'}
_CUR_RE = r'(?:' + '|'.join(CURRENCY_CODES) + r'|₼|€|£|\$|man\.?|manat)'
TWO = Decimal('0.01')


# ---------------------------------------------------------------- text helpers
def norm(s):
    s = str(s).casefold().replace('ı', 'i').replace('̇', '')
    return ' '.join(re.sub(r'[^\w№#]+', ' ', unicodedata.normalize('NFC', s)).split())


_LATIN = str.maketrans({'ə': 'e', 'ı': 'i', 'ö': 'o', 'ü': 'u', 'ğ': 'g', 'ş': 's', 'ç': 'c'})


def latin(s):
    return norm(s).translate(_LATIN)


def grams(s):
    text = '^' + norm(s) + '$'
    return Counter(text[i:i + n] for n in (2, 3) for i in range(len(text) - n + 1))


class LabelModel:
    """TF-IDF nearest neighbour over labelled header examples; abstain on weak matches."""

    def __init__(self, labels):
        records = [(k, grams(s)) for k, words in labels.items() for s in words]
        df = Counter(g for _, v in records for g in v)
        self.idf = {g: math.log((1 + len(records)) / (1 + n)) + 1 for g, n in df.items()}
        self.examples = [(k, self.vector(v)) for k, v in records]
        self.exact = {latin(s): k for k, words in labels.items() for s in words}

    def vector(self, counts):
        weighted = {g: n * self.idf[g] for g, n in counts.items() if g in self.idf}
        length = math.sqrt(sum(v * v for v in weighted.values())) or 1
        return {g: n / length for g, n in weighted.items()}

    def predict(self, s):
        key = latin(s)
        if key in self.exact:
            return self.exact[key]
        if not key:
            return None
        v = self.vector(grams(s))
        scores = defaultdict(float)
        for k, e in self.examples:
            scores[k] = max(scores[k], sum(value * e.get(g, 0) for g, value in v.items()))
        ranked = sorted(scores, key=scores.get, reverse=True)
        if scores[ranked[0]] < .65 or scores[ranked[0]] - scores[ranked[1]] < .07:
            return None
        return ranked[0]


HEADER_MODEL = LabelModel(LABELS)
META_MODEL = LabelModel(META_LABELS)


# ---------------------------------------------------------------- PDF reading
def read_pages(data):
    if len(data) > 6 * 1024 * 1024 or b'%PDF-' not in data[:1024]:
        raise ValueError('Mətni seçilə bilən PDF yüklə. Faylın həddi 6 MB-dır.')
    try:
        reader = PdfReader(io.BytesIO(data), strict=False)
        if reader.is_encrypted:
            raise ValueError('Parolla qorunan PDF oxunmur. Açıq nüsxə yüklə.')
        if not 1 <= len(reader.pages) <= 20:
            raise ValueError('Bir sənəd üçün 1–20 səhifə dəstəklənir.')
        pages = [p.extract_text(extraction_mode='layout', layout_mode_space_vertically=False) or '' for p in reader.pages]
    except ValueError:
        raise
    except Exception as ex:
        raise ValueError('PDF oxunmadı. Faylı yenidən PDF kimi saxlayıb yoxla.') from ex
    if any(len(s.strip()) < 15 for s in pages):
        raise ValueError('Ən azı bir səhifədə seçilə bilən mətn tapılmadı. Skan üçün əvvəlcə OCR ilə mətnli PDF yarat.')
    if sum(map(len, pages)) > 100000:
        raise ValueError('Bu prototip ən çox 100 000 mətn simvolu qəbul edir.')
    return pages


# ---------------------------------------------------------------- numbers
def number(value, decimal=None):
    """Parse a printed, non-negative number into Decimal.

    Accepts 1234,56 / 1234.56 / 1.234,56 / 1,234.56 / 1 234,56.
    ``decimal`` (',' or '.') is the document's decimal separator; it resolves
    ambiguous strings such as '1,234' (thousands vs. decimals). Without it the
    single separator is treated as the decimal mark (historic behaviour).
    Anything else, including two numbers glued by one space, raises ValueError.
    """
    s = str(value).strip().replace(' ', ' ').replace(' ', ' ')
    if ' ' in s:
        if not re.fullmatch(r'\d{1,3}(?: \d{3})+(?:[.,]\d{1,4})?', s):
            raise ValueError
        s = s.replace(' ', '')
    if ',' in s and '.' in s:
        group, dec = ('.', ',') if s.rfind(',') > s.rfind('.') else (',', '.')
        if not re.fullmatch(r'\d{1,3}(?:' + re.escape(group) + r'\d{3})+' + re.escape(dec) + r'\d+', s):
            raise ValueError
        s = s.replace(group, '').replace(dec, '.')
    elif decimal and s.count(',' if decimal == '.' else '.') >= 1:
        group = ',' if decimal == '.' else '.'
        if not re.fullmatch(r'\d{1,3}(?:' + re.escape(group) + r'\d{3})+', s):
            raise ValueError
        s = s.replace(group, '')
    else:
        if s.count(',') > 1 or s.count('.') > 1:
            raise ValueError
        s = s.replace(',', '.')
    if not re.fullmatch(r'\d{1,12}(?:\.\d{1,4})?', s):
        raise ValueError
    try:
        return Decimal(s)
    except InvalidOperation as ex:
        raise ValueError from ex


def signed_number(value, decimal=None):
    """Parse a summary amount that may be printed negative: -50,00 / −50,00 / (50,00)."""
    s = strip_currency(str(value))
    neg = False
    if s.startswith('(') and s.endswith(')'):
        s, neg = s[1:-1].strip(), True
    if s[:1] in '-−–':
        s, neg = s[1:].strip(), True
    elif s[:1] == '+':
        s = s[1:].strip()
    n = number(s, decimal)
    return -n if neg else n


def strip_currency(value):
    s = str(value).strip()
    s = re.sub(r'(?i)^\s*' + _CUR_RE + r'\s*', '', s)
    s = re.sub(r'(?i)\s*' + _CUR_RE + r'\s*$', '', s)
    return s.strip()


def currency_in(value):
    m = re.search(r'(?<![A-Za-z])(' + '|'.join(CURRENCY_CODES) + r')(?![A-Za-z])', str(value))
    if m:
        return m.group(1)
    for sym, code in CURRENCY_SYMBOLS.items():
        if sym in str(value):
            return code
    return ''


def money(d):
    return d.quantize(TWO, rounding=ROUND_HALF_UP)


def az(d):
    return format(money(d), ',.2f').replace(',', ' ').replace('.', ',')


def az_plain(d):
    return format(money(d), '.2f').replace('.', ',')


def qty_text(q):
    q = q.normalize()
    return format(q, 'f').replace('.', ',')


def is_numeric_cell(s):
    s = strip_currency(s)
    return bool(re.fullmatch(r'[-−(+]?\s*\d[\d\s.,  ]*\)?', s))


def infer_decimal(values):
    """Majority decimal separator among money-like strings ('1,50' vs '1.50')."""
    votes = Counter()
    for v in values:
        m = re.search(r'\d([.,])\d{2}\s*\)?\s*$', strip_currency(str(v or '')))
        if m:
            votes[m.group(1)] += 1
    if not votes:
        return None
    (sep, n), *rest = votes.most_common()
    return sep if not rest or n > rest[0][1] else None


# ---------------------------------------------------------------- dates
_AZ_MONTHS = {'yanvar': 1, 'fevral': 2, 'mart': 3, 'aprel': 4, 'may': 5, 'iyun': 6, 'iyul': 7, 'avqust': 8,
              'sentyabr': 9, 'oktyabr': 10, 'noyabr': 11, 'dekabr': 12}


def normalized_date(s):
    s = str(s or '').strip()
    for fmt in ('%d.%m.%Y', '%Y-%m-%d', '%d/%m/%Y', '%d-%m-%Y', '%Y.%m.%d', '%d %B %Y', '%B %d, %Y', '%d %b %Y', '%b %d, %Y'):
        try:
            return datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            pass
    m = re.fullmatch(r'(\d{1,2})\s+(\w+)\s+(\d{4})(?:\s*\w{0,3}\.?)?', s)
    if m:
        month = {latin(k): v for k, v in _AZ_MONTHS.items()}.get(latin(m.group(2)))
        if month:
            try:
                return datetime(int(m.group(3)), month, int(m.group(1))).date().isoformat()
            except ValueError:
                return None
    return None


# ---------------------------------------------------------------- layout helpers
def cells_with_spans(raw):
    """Split a layout line into cells separated by 2+ spaces, '|' or tabs, keeping character offsets."""
    line = raw.expandtabs(4).replace('|', ' ')
    return [(m.group(0), m.start(), m.end()) for m in re.finditer(r'\S+(?: \S+)*', line)]


def is_footer(raw):
    low = latin(raw)
    if low.startswith(('sinaq senedi',)):
        return True
    if re.search(r'(?i)\b(səhifə|sehife|page|стр)\.?\s*\d+\s*(?:/|of|-|из)\s*\d+\b', raw):
        return True
    return bool(re.search(r'\s{3,}\d{1,3}\s*/\s*\d{1,3}\s*$', raw)) or bool(re.fullmatch(r'\s*\d{1,3}\s*/\s*\d{1,3}\s*', raw))


_VAT_WORDS = ('edv', 'vat', 'tax', 'vergi', 'nds', 'gst')
_IGNORE_SUMMARY = ('setirlerin hesablanmis', 'hesablanmis cem', 'ferq', 'difference', 'carried forward', 'brought forward',
                   'kecirilir', 'sehife uzre', 'page total', 'tax id', 'vat no', 'vat number', 'vat reg', 'voen')
_TOTAL_EXPLICIT = ('yekun', 'odenilecek', 'grand total', 'total due', 'amount due', 'balance due', 'invoice total',
                   'total payable', 'total amount due', 'umumi yekun', 'total to pay')
_SUBTOTAL_WORDS = ('subtotal', 'sub total', 'ara cem', 'net total', 'total net', 'total before', 'total excl',
                   'total without')
_GENERIC_TOTAL = ('cem', 'cemi', 'total', 'umumi mebleg', 'umumi cem', 'mebleg', 'sum')
_DISCOUNT_WORDS = ('endirim', 'discount', 'guzest', 'rebate', 'skidka')
_CHARGE_WORDS = ('dasinma', 'catdirilma', 'shipping', 'delivery', 'freight', 'elave xerc', 'additional charge',
                 'handling', 'surcharge', 'qablasdirma', 'packaging', 'xidmet haqqi', 'service charge', 'nəqliyyat',
                 'neqliyyat', 'transport')
_NOT_SUMMARY_START = ('qeyd', 'note', 'payment', 'terms', 'odenis sert', 'bank', 'iban', 'swift', 'hesab no',
                      'imza', 'signature', 'tel', 'phone', 'email', 'unvan', 'address')


def _has(label, words):
    padded = ' ' + label + ' '
    return any((' ' + w + ' ') in padded for w in words)


def classify_summary(label):
    """Classify a summary label (latinised). Returns a kind or None."""
    lab = re.sub(r'\d+', ' ', label)
    lab = ' '.join(lab.split())
    if not lab or lab.startswith(_NOT_SUMMARY_START):
        return None
    if any(w in lab for w in _IGNORE_SUMMARY):
        return 'ignore'
    has_vat = _has(lab, _VAT_WORDS)
    if has_vat:
        if _has(lab, ('siz', 'excl', 'excluding', 'without', 'before', 'xaric', 'haric', 'qeder', 'net')) or 'edv siz' in lab:
            return 'subtotal'
        if _has(lab, ('yekun', 'total', 'cemi', 'cem', 'odenilecek', 'grand', 'due', 'payable', 'mebleg')) and \
                _has(lab, ('daxil', 'incl', 'including', 'with', 'ile', 'daxil olmaqla')):
            return 'total'
        if 'cumleden' in lab or _has(lab, ('including', 'included', 'incl', 'daxil', 'of which', 'inclusive')):
            return 'vat_included'
        return 'vat'
    if _has(lab, _DISCOUNT_WORDS):
        return 'discount'
    if _has(lab, _CHARGE_WORDS):
        return 'charges'
    if any(w in lab for w in _TOTAL_EXPLICIT):
        return 'total'
    if any(w in lab for w in _SUBTOTAL_WORDS):
        return 'subtotal'
    if _has(lab, _GENERIC_TOTAL):
        return 'generic_total'
    return None


def parse_summary_line(raw, cells):
    """Return (kind, label, value_text, rate_text, currency) for 'Label ... amount' lines, else None."""
    if not cells:
        return None
    text = ' '.join(c[0] for c in cells)
    label, value = None, None
    if len(cells) >= 2 and is_numeric_cell(cells[-1][0]):
        label, value = ' '.join(c[0] for c in cells[:-1]), cells[-1][0]
    elif ':' in text:
        left, right = text.rsplit(':', 1)
        if is_numeric_cell(right.strip()):
            label, value = left, right.strip()
        elif not right.strip():
            label, value = left, ''
    if label is None:
        m = re.fullmatch(r'(.*?[^\d\s.,])\s+([-−(+]?\s*\d[\d.,\s]*\)?\s*' + _CUR_RE + r'?)', text, flags=re.I)
        if m and is_numeric_cell(m.group(2)):
            label, value = m.group(1), m.group(2)
        else:
            label, value = text, ''
    rate = ''
    rm = re.search(r'(\d{1,2}(?:[.,]\d{1,2})?)\s*%', label)
    if rm:
        rate = rm.group(1)
    bare = re.sub(r'\d{1,2}(?:[.,]\d{1,2})?\s*%', ' ', label)
    if re.search(r'\d[.,]?\d*', re.sub(r'\(\s*\)', '', bare)):
        return None  # other numbers in the label: this is a product row, not a summary line
    lab = latin(bare)
    if len(lab.split()) > 7:
        return None
    kind = classify_summary(lab)
    if not kind:
        return None
    if not value and not rate and kind != 'ignore':
        return None
    return kind, label.strip(' :'), value.strip(), rate, currency_in(value) or currency_in(label)


# ---------------------------------------------------------------- extraction
def _label_amount(cells):
    """'Some label ...  1 234,56' in the summary area that no vocabulary recognises."""
    if len(cells) >= 2:
        label, value = ' '.join(c[0] for c in cells[:-1]), cells[-1][0]
    else:
        text = cells[0][0]
        if ':' not in text:
            return None
        label, value = (x.strip() for x in text.rsplit(':', 1))
    value = value.strip()
    if not is_numeric_cell(value) or not re.search(r'\d[.,]\d{2}\s*\)?\s*' + _CUR_RE + r'?$', value, flags=re.I):
        return None
    lab = latin(label)
    if not lab or re.search(r'\d', label) or len(lab.split()) > 6 or lab.startswith(_NOT_SUMMARY_START):
        return None
    return label.strip(' :'), value


def _meta_key(label):
    n = latin(label).replace(' № ', ' no ')
    if not n:
        return None
    if any(x in n.split() for x in ('alici', 'buyer', 'customer', 'musteri', 'sifarisci', 'payer')) or n.startswith('bill to'):
        return None
    if any(x in n for x in ('techizatci voen', 'satici voen', 'supplier tax id', 'supplier tin')):
        return 'supplier_tax_id'
    if any(x in n for x in ('voen', 'tax id', 'unvan', 'address', 'telefon', 'phone', 'iban', 'bank')):
        return None
    if any(x in n for x in ('faktura', 'hesab faktura', 'invoice', 'sened', 'qaime')) and \
            any(x in n.split() or x in n for x in ('no', 'nomre', 'nomresi', '№', 'number', '#')):
        return 'number'
    if n in ('tarix', 'tarixi', 'invoice date', 'date', 'faktura tarixi', 'sened tarixi', 'issue date', 'date of issue'):
        return 'date'
    if any(x in n for x in ('techizatci', 'satici', 'supplier', 'vendor', 'seller')):
        return 'supplier'
    if n in ('valyuta', 'currency'):
        return 'currency'
    if n in ('yekun', 'total') or any(x in n for x in _TOTAL_EXPLICIT):
        return 'total'
    predicted = META_MODEL.predict(label)
    return predicted if predicted != 'total' else None


def _detect_header(cells):
    if len(cells) < 4 or any(is_numeric_cell(c[0]) for c in cells):
        return None
    labels = [HEADER_MODEL.predict(c[0]) for c in cells]
    found = {x for x in labels if x}
    if not {'name', 'qty', 'price', 'amount'} <= found:
        return None
    cols, seen, extra = [], set(), []
    for (text, s, e), key in zip(cells, labels):
        if key in seen and key != 'index':
            extra.append(text)
            key = 'extra'
        elif key is None:
            extra.append(text)
            key = 'extra'
        seen.add(key)
        cols.append({'key': key, 'label': text, 'start': s, 'end': e})
    return {'cols': cols, 'extra': extra}


def _merge_header_lines(prev, cur):
    """Merge a header that wraps onto two lines (e.g. 'Vahid' / 'qiyməti')."""
    merged = [list(c) for c in prev]
    for text, s, e in cur:
        target = None
        for c in merged:
            if min(e, c[2]) - max(s, c[1]) > 0 or abs((s + e) / 2 - (c[1] + c[2]) / 2) <= 4:
                target = c
                break
        if target:
            target[0] = target[0] + ' ' + text
            target[1], target[2] = min(target[1], s), max(target[2], e)
        else:
            merged.append([text, s, e])
    merged.sort(key=lambda c: c[1])
    return [tuple(c) for c in merged]


def _map_cells(cells, header):
    """Assign row cells to header columns.

    Primary: by character position (midpoints between header cells).
    When the row has exactly one cell per column, the ordinal mapping is also
    considered; the mapping whose numeric columns actually contain numbers wins.
    """
    cols = header['cols']
    bounds = [(cols[i]['end'] + cols[i + 1]['start']) / 2 for i in range(len(cols) - 1)]
    positional = defaultdict(list)
    for text, s, e in cells:
        center = (s + e) / 2
        idx = 0
        while idx < len(bounds) and center >= bounds[idx]:
            idx += 1
        positional[cols[idx]['key']].append(text)
    if len(cells) != len(cols):
        return positional
    ordinal = defaultdict(list)
    for (text, _, _), col in zip(cells, cols):
        ordinal[col['key']].append(text)

    def score(m):
        sc = 0
        for k in ('qty', 'price', 'amount'):
            v = m.get(k, [])
            sc += 1 if len(v) == 1 and is_numeric_cell(v[0]) else (-2 if v else 0)
        name = m.get('name', [])
        sc += 1 if len(name) == 1 and not is_numeric_cell(name[0]) else -1
        return sc
    return ordinal if score(ordinal) > score(positional) else positional


def local_extract(pages):
    """Extract invoice data from selectable-text PDFs.

    Columns are mapped by character position under the detected header, so
    right-aligned numbers, empty cells, an index column and different column
    orders are handled. Summary lines (subtotal, VAT, discount, charges,
    total) are recognised by label and never become product rows.
    """
    meta = {k: '' for k in META}
    rows, warnings, notes, adjustments, entries = [], [], [], [], []
    extra_columns = False
    header = None
    header_seen = False
    table_active = False
    supplier_heading = False
    total_currency = ''

    def warn(msg):
        warnings.append(msg)

    def assign_meta(key, value, pn):
        value = value.strip().strip('|').strip()
        if not key or not value or key == 'total':
            return
        if key == 'currency':
            value = currency_in(value) or value.upper()
        if meta[key] and latin(meta[key]) != latin(value):
            warn(f'{FIELD_NAMES[key]} üçün sənəddə fərqli qiymətlər var: “{meta[key]}” və “{value}”.')
        elif not meta[key]:
            meta[key] = value

    for pn, page in enumerate(pages, 1):
        last_row = None
        note_mode = False
        prev_text_cells = None
        summary_zone = False
        table_active = False  # each page must re-confirm the table (header or a full row)
        for raw in page.splitlines():
            if not raw.strip():
                continue
            if is_footer(raw):
                continue
            low = latin(raw)
            if re.match(r'(qeyd|note|notes|remarks|serh)( |$)', low) and (':' in raw or low in ('qeyd', 'note', 'notes')):
                if header_seen:
                    note_mode = True
                continue
            if note_mode:
                continue
            cells = cells_with_spans(raw)
            if not cells:
                continue

            # 1. Table header (single line, or wrapped onto a second line)
            hdr = _detect_header(cells)
            if not hdr and prev_text_cells and not any(is_numeric_cell(c[0]) for c in cells):
                hdr = _detect_header(_merge_header_lines(prev_text_cells, cells))
            if hdr:
                header, header_seen, table_active, last_row, summary_zone = hdr, True, True, None, False
                if hdr['extra']:
                    extra_columns = True
                    warn(f'{pn}-ci səhifədə cədvəldə əlavə və ya qeyri-müəyyən sütun var ({", ".join(hdr["extra"])}). '
                         'Sətir məbləğinin düzgün sütundan götürüldüyünü yoxla.')
                prev_text_cells = None
                continue
            prev_text_cells = cells if not any(is_numeric_cell(c[0]) for c in cells) else None

            # 2. Financial summary lines (only after a product table was found)
            if header_seen:
                summ = parse_summary_line(raw, cells)
                if not summ and summary_zone:
                    unknown = _label_amount(cells)
                    if unknown:
                        summ = ('unknown', unknown[0], unknown[1], '', currency_in(unknown[1]))
                if summ:
                    summary_zone = True
                    kind, label, value, rate, cur = summ
                    table_active, last_row = False, None
                    if kind != 'ignore':
                        entries.append({'kind': kind, 'label': label, 'value': strip_currency(value) if value else '',
                                        'rate': rate, 'page': pn, 'currency': cur})
                    continue

            # 3. Product rows
            if header and (table_active or header_seen):
                mapped = _map_cells(cells, header)
                numeric = {k: v for k, v in mapped.items() if k in ('qty', 'price', 'amount') and v}
                num_ok = [k for k, v in numeric.items() if len(v) == 1 and is_numeric_cell(v[0])]
                texts = [t for k, v in mapped.items() for t in v if k in ('name', 'unit', 'extra')]
                if len(num_ok) >= 2 or (table_active and len(num_ok) >= 1 and mapped.get('name')):
                    table_active = True
                    row = {k: '' for k in KEYS}
                    row['page'] = str(pn)
                    row['flags'] = []
                    for k in KEYS:
                        vals = mapped.get(k, [])
                        if k in ('qty', 'price', 'amount'):
                            if len(vals) > 1:
                                row['flags'].append('merged:' + k)
                            row[k] = strip_currency(' '.join(vals)) if vals else ''
                        else:
                            row[k] = ' '.join(vals)
                    # "12 cüt" printed in one cell: split into quantity and unit
                    m = re.fullmatch(r'(\d[\d.,]*)\s+([^\d\s][^\d]{0,15})', row['qty'])
                    if m and not row['unit']:
                        row['qty'], row['unit'] = m.group(1), m.group(2)
                        row['flags'].append('split_qty_unit')
                    rows.append(row)
                    last_row = row
                    continue
                if table_active:
                    only_text = not numeric and texts and set(k for k, v in mapped.items() if v) <= {'name', 'index', 'unit'}
                    cont = ' '.join(mapped.get('name', [])).strip()
                    if only_text and cont and last_row is not None and not mapped.get('unit'):
                        starts_soft = cont[:1].islower() or cont[:1] in '(-–/&+,.'
                        prev_open = last_row['name'].rstrip().endswith((',', '-', '–', '/', '(', '&', ' və', ' and', ' ilə'))
                        if starts_soft or prev_open:
                            last_row['name'] = (last_row['name'].rstrip() + ' ' + cont).strip()
                            if 'wrapped' not in last_row['flags']:
                                last_row['flags'].append('wrapped')
                            continue
                    warn(f'{pn}-ci səhifədə cədvəldə tanınmayan sətir var: “{raw.strip()[:90]}”. '
                         'Bu məhsul sətri və ya şərh ola bilər — orijinalla yoxla.')
                    continue

            # 4. Document metadata outside the table
            if latin(cells[0][0]) in ('techizatci', 'satici', 'supplier', 'vendor', 'seller'):
                supplier_heading = True
                continue
            if supplier_heading:
                value = cells[0][0]
                if ':' in value:
                    value = value.split(':', 1)[1].strip()
                if value and latin(value) not in ('faktura melumatlari', 'invoice details'):
                    assign_meta('supplier', value, pn)
                    supplier_heading = False
            used = False
            for text, _, _ in cells:
                if ':' in text:
                    lab, val = text.split(':', 1)
                    key = _meta_key(lab)
                    if key:
                        if key == 'total':
                            continue
                        assign_meta(key, val, pn)
                        used = True
            if not used and len(cells) >= 2 and not header_seen:
                for (lab, _, _), (val, _, _) in zip(cells, cells[1:]):
                    key = _meta_key(lab)
                    if key in ('number', 'date', 'currency') and ':' not in lab and latin(lab) in (
                            'invoice no', 'invoice number', 'invoice date', 'date', 'currency', 'tarix', 'valyuta',
                            'faktura no', 'faktura nomresi'):
                        assign_meta(key, val, pn)

    if not rows:
        raise ValueError('Məhsul cədvəli tanınmadı. PDF-də seçilə bilən mətn olduğuna və cədvəl başlığının '
                         '(məsələn: Məhsulun adı, Miqdar, Vahid qiyməti, Məbləğ) göründüyünə əmin ol.')
    if len(rows) > 250:
        raise ValueError('Məhsul sayı 250 sətri keçir.')

    summary, adjustments = _resolve_summary(entries, warnings)
    for e in entries:
        if e['kind'] in ('total', 'generic_total') and e.get('currency'):
            total_currency = e['currency']
    meta['total'] = summary.pop('_total', '')
    pending = summary.pop('_pending', []) + (['extra_columns'] if extra_columns else [])
    if not meta['currency'] and total_currency:
        meta['currency'] = total_currency
        notes.append(f'Valyuta ayrıca sahədə yox, yekun sətrində göstərilib ({total_currency}).')
    for r in rows:
        if 'wrapped' in r['flags']:
            notes.append(f'{rows.index(r) + 1}-ci sətrin adı iki sətirdən birləşdirildi: “{r["name"]}”.')
    return {'meta': meta, 'rows': rows, 'summary': summary, 'adjustments': adjustments, 'pending_amounts': pending,
            'warnings': list(dict.fromkeys(warnings)), 'notes': list(dict.fromkeys(notes))}


def _resolve_summary(entries, warnings):
    """Turn the ordered summary lines into subtotal/discount/VAT/charges/total."""
    summary = {k: '' for k in SUMMARY}
    adjustments = []
    explicit_total = [e for e in entries if e['kind'] == 'total' and e['value']]
    generic = [e for e in entries if e['kind'] == 'generic_total' and e['value']]
    subtotals = [e for e in entries if e['kind'] == 'subtotal' and e['value']]
    total_entry = explicit_total[-1] if explicit_total else (generic[-1] if generic else None)
    if total_entry in generic:
        generic = generic[:-1]
    if not subtotals and generic:
        subtotals = generic[:1]
        generic = generic[1:]
    for e in generic + [e for e in entries if e['kind'] == 'unknown' and e['value']]:
        adjustments.append({'label': e['label'], 'amount': e['value'], 'page': str(e['page']), 'treat_as': ''})

    def one(kind_entries, key):
        values = list(dict.fromkeys(e['value'] for e in kind_entries))
        if len(values) > 1:
            warnings.append(f'{FIELD_NAMES.get(key, key)} üçün sənəddə bir neçə fərqli məbləğ var: {", ".join(values)}.')
        return values[0] if values else ''

    total_values = list(dict.fromkeys(e['value'] for e in explicit_total))
    if len(total_values) > 1:
        warnings.append('Sənəddə bir neçə fərqli yekun məbləğ var: ' + ', '.join(total_values) + '.')
    summary['_total'] = total_entry['value'] if total_entry else ''
    summary['subtotal'] = one(subtotals, 'subtotal')

    def add_up(kind):
        items = [e for e in entries if e['kind'] == kind]
        vals = [e['value'] for e in items if e['value']]
        rates = [e['rate'] for e in items if e['rate']]
        if items and not vals:
            return '', rates, True
        if len(vals) <= 1:
            return (vals[0] if vals else ''), rates, False
        dec = infer_decimal(vals)
        try:
            total = sum((abs(signed_number(v, dec)) for v in vals), Decimal(0))
            return az_plain(total), rates, False
        except ValueError:
            return ' + '.join(vals), rates, False

    vat_items = [e for e in entries if e['kind'] in ('vat', 'vat_included')]
    vat_vals = [e['value'] for e in vat_items if e['value']]
    vat_rates = list(dict.fromkeys(e['rate'] for e in vat_items if e['rate']))
    if len(vat_vals) == 1:
        summary['vat'] = vat_vals[0]
    elif len(vat_vals) > 1:
        dec = infer_decimal(vat_vals)
        try:
            summary['vat'] = az_plain(sum((signed_number(v, dec) for v in vat_vals), Decimal(0)))
        except ValueError:
            summary['vat'] = ' + '.join(vat_vals)
    summary['vat_rate'] = '; '.join(vat_rates)
    if any(e['kind'] == 'vat_included' for e in vat_items):
        summary['vat_mode'] = 'inclusive'
    disc, disc_rates, disc_rate_only = add_up('discount')
    summary['discount'] = disc
    if disc_rate_only:
        warnings.append(f'Endirim faizlə göstərilib ({", ".join(disc_rates)}%), amma məbləği yazılmayıb.')
        summary['_pending'] = ['discount']
    charges, _, _ = add_up('charges')
    summary['charges'] = charges
    return summary, adjustments


# ---------------------------------------------------------------- reconciliation
def _blank_summary(doc):
    s = doc.get('summary') if isinstance(doc.get('summary'), dict) else {}
    return {k: str(s.get(k, '') or '').strip() for k in SUMMARY}


def validate(doc, duplicates=None, duplicate_ack=False):
    """Verify a document and explain the result.

    Returns a dict with ``status`` (VERIFIED / NEEDS_REVIEW / DISCREPANCY),
    ``ready`` (True only for VERIFIED), a step-by-step ``reconciliation``,
    per-line results and human-readable ``alerts``.
    """
    meta = {k: str(doc.get('meta', {}).get(k, '') or '').strip() for k in META}
    rows = doc.get('rows') or []
    summ = _blank_summary(doc)
    adjustments = doc.get('adjustments') or []
    cur = meta['currency']
    issues = []

    def issue(kind, message, **kw):
        issues.append({'kind': kind, 'message': message, **kw})

    money_values = [r.get('amount', '') for r in rows] + [r.get('price', '') for r in rows] + \
                   [meta['total']] + [summ[k] for k in ('subtotal', 'vat', 'discount', 'charges')]
    dec = infer_decimal(money_values)

    # --- required document fields
    for k in ('number', 'date', 'supplier', 'currency'):
        if not meta[k]:
            issue('review', f'{FIELD_NAMES[k]} oxunmadı və ya göstərilməyib.', scope='meta', field=k)
    if meta['date'] and not normalized_date(meta['date']):
        issue('review', 'Tarix tanınmadı. GG.AA.İİİİ və ya İİİİ-AA-GG formatında yaz.', scope='meta', field='date')
    if meta['currency'] and not re.fullmatch('[A-Z]{3}', meta['currency']):
        issue('review', 'Valyutanı üç böyük hərflə yaz, məsələn AZN.', scope='meta', field='currency')
    if not rows:
        issue('review', 'Ən azı bir məhsul sətri lazımdır.', scope='rows')

    # --- product lines
    lines = []
    reported, calculated = Decimal(0), Decimal(0)
    amounts_complete = calc_complete = bool(rows)
    line_mismatch = 0
    for i, r in enumerate(rows, 1):
        notes, missing, invalid = [], [], []
        flags = r.get('flags') or []
        status = 'ok'
        for k in KEYS:
            if not str(r.get(k, '') or '').strip():
                missing.append(k)
        for k in ('name', 'unit'):
            if k in missing:
                notes.append(f'{FIELD_NAMES[k]} oxunmadı.')
                issue('review', f'{i}-ci sətir · {FIELD_NAMES[k]} oxunmadı.', scope='line', row=i, field=k)
        vals = {}
        for k in ('qty', 'price', 'amount'):
            if k in missing:
                notes.append(f'{FIELD_NAMES[k]} oxunmadı.')
                issue('review', f'{i}-ci sətir · {FIELD_NAMES[k]} oxunmadı.', scope='line', row=i, field=k)
                continue
            try:
                vals[k] = number(strip_currency(r[k]), dec)
            except ValueError:
                invalid.append(k)
                notes.append(f'{FIELD_NAMES[k]} rəqəm kimi oxunmadı (“{r[k]}”).')
                issue('review', f'{i}-ci sətir · {FIELD_NAMES[k]} rəqəm kimi oxunmadı: “{r[k]}”.', scope='line', row=i, field=k)
        for f in flags:
            if f.startswith('merged:'):
                k = f.split(':', 1)[1]
                if k not in invalid:
                    invalid.append(k)
                notes.append(f'{FIELD_NAMES[k]} sütununda birdən çox dəyər var.')
                issue('review', f'{i}-ci sətir · {FIELD_NAMES[k]} sütununda birdən çox dəyər tapıldı.', scope='line', row=i, field=k)
        if 'qty' in vals and vals['qty'] <= 0:
            invalid.append('qty')
            notes.append('Miqdar sıfırdan böyük olmalıdır.')
            issue('review', f'{i}-ci sətir · Miqdar sıfırdan böyük olmalıdır.', scope='line', row=i, field='qty')
        if 'amount' in vals and vals['amount'] != money(vals['amount']):
            invalid.append('amount')
            notes.append('Sətir məbləği ən çox iki onluq rəqəmlə yazılmalıdır.')
            issue('review', f'{i}-ci sətir · Sətir məbləği ən çox iki onluq rəqəmlə yazılmalıdır.', scope='line', row=i, field='amount')
        calc = delta = None
        if 'amount' in vals and 'amount' not in invalid:
            reported += vals['amount']
        else:
            amounts_complete = False
        if 'qty' in vals and 'price' in vals and not {'qty', 'price'} & set(invalid):
            calc = money(vals['qty'] * vals['price'])
            calculated += calc
            if 'amount' in vals and 'amount' not in invalid:
                delta = calc - vals['amount']
                if delta:
                    status = 'discrepancy'
                    line_mismatch += 1
                    msg = (f'{qty_text(vals["qty"])} × {az(vals["price"])} = {az(calc)}, sənəddə {az(vals["amount"])}. '
                           f'Fərq {az(delta)} {cur}.').strip()
                    notes.append(msg)
                    issue('discrepancy', f'{i}-ci sətir · {msg}', scope='line', row=i, field='amount', amount=az(delta))
        else:
            calc_complete = False
        if status == 'ok' and (missing or invalid):
            status = 'review'
        info = []
        if 'wrapped' in flags:
            info.append('Ad iki sətirdən birləşdirildi — orijinalla müqayisə et.')
        if 'split_qty_unit' in flags:
            info.append('Miqdar və vahid eyni xanada yazılıb; ayrıldı.')
        lines.append({'expected': az(calc) if calc is not None else '', 'delta': az(delta) if delta is not None else '',
                      'notes': notes, 'info': info, 'status': status, 'missing': missing, 'invalid': sorted(set(invalid))})

    # --- summary values
    def parse_field(key, label, signed=False, allow_negative=False):
        raw = summ[key] if key in summ else meta.get(key, '')
        if not raw:
            return None
        try:
            v = signed_number(raw, dec) if signed else number(strip_currency(raw), dec)
        except ValueError:
            issue('review', f'{label} rəqəm kimi oxunmadı: “{raw}”.', scope='summary', field=key)
            return 'invalid'
        if v < 0 and not allow_negative:
            issue('review', f'{label} mənfi göstərilib: “{raw}”. Mənasını orijinalla yoxla.', scope='summary', field=key)
            return 'invalid'
        if abs(v) != money(abs(v)):
            issue('review', f'{label} ən çox iki onluq rəqəmlə yazılmalıdır.', scope='summary', field=key)
            return 'invalid'
        return v

    total = parse_field('total', 'Sənədin yekunu')
    subtotal = parse_field('subtotal', 'Ara cəm')
    discount = parse_field('discount', 'Endirim', signed=True, allow_negative=True)
    vat = parse_field('vat', 'ƏDV')
    charges = parse_field('charges', 'Əlavə xərclər')
    if isinstance(discount, Decimal):
        discount = abs(discount)
    rate = None
    if summ['vat_rate']:
        parts = [p for p in re.split(r'[;/]', summ['vat_rate'].replace('%', '')) if p.strip()]
        if len(parts) == 1:
            try:
                rate = number(parts[0].strip())
            except ValueError:
                issue('review', f'ƏDV dərəcəsi oxunmadı: “{summ["vat_rate"]}”.', scope='summary', field='vat_rate')
    vat_mode = summ['vat_mode'] if summ['vat_mode'] in VAT_MODES else ''
    if summ['vat_mode'] not in VAT_MODES:
        issue('review', 'ƏDV rejimi tanınmadı.', scope='summary', field='vat_mode')
    if not meta['total']:
        issue('review', 'Sənədin yekun məbləği oxunmadı. Yekunu PDF-dən yoxlayıb daxil et.', scope='summary', field='total')
    if summ['vat_rate'] and not summ['vat']:
        issue('review', f'ƏDV dərəcəsi ({summ["vat_rate"]}%) göstərilib, amma ƏDV məbləği oxunmadı. '
                        'Sistem məbləği özü hesablamır.', scope='summary', field='vat')

    adj_discount, adj_charge = Decimal(0), Decimal(0)
    adj_info = []
    unclassified = 0
    for a in adjustments:
        label = a.get('label', 'Əlavə sətir')
        treat = a.get('treat_as', '')
        try:
            amount = abs(signed_number(a.get('amount', ''), dec))
        except ValueError:
            issue('review', f'“{label}” sətrinin məbləği oxunmadı.', scope='adjustment')
            continue
        if treat == 'discount':
            adj_discount += amount
            adj_info.append(f'“{label}” endirim kimi nəzərə alındı.')
        elif treat == 'charge':
            adj_charge += amount
            adj_info.append(f'“{label}” əlavə xərc kimi nəzərə alındı.')
        elif treat == 'ignore':
            adj_info.append(f'“{label}” hesablamaya daxil edilmədi (operator qərarı).')
        else:
            unclassified += 1
            issue('review', f'Yekun hissəsində təsnif edilməmiş sətir var: “{label}” {a.get("amount", "")}. '
                            'Onun endirim, əlavə xərc və ya informativ olduğunu seç.', scope='adjustment')

    ok = lambda v: isinstance(v, Decimal)  # noqa: E731
    zero = Decimal(0)
    d_total = (discount if ok(discount) else zero) + adj_discount
    c_total = (charges if ok(charges) else zero) + adj_charge
    summary_valid = all(v is None or ok(v) for v in (subtotal, discount, vat, charges))

    steps = []
    # Step 1: lines
    if rows:
        if line_mismatch:
            st = 'mismatch'
            detail = f'{len(rows)} sətirdən {line_mismatch}-də miqdar × qiymət sənəddəki məbləğə uyğun deyil.'
        elif calc_complete and amounts_complete:
            st, detail = 'ok', f'{len(rows)} sətrin hamısında miqdar × qiymət = sətir məbləği.'
        else:
            st, detail = 'review', 'Bəzi sətirlərdə rəqəmlər tam oxunmadığı üçün hesablama yarımçıqdır.'
        steps.append({'id': 'lines', 'label': 'Sətir hesablamaları', 'formula': 'Miqdar × Vahid qiyməti = Sətir məbləği',
                      'status': st, 'detail': detail,
                      'left': az(calculated) if calc_complete else '', 'right': az(reported) if amounts_complete else '',
                      'difference': az(calculated - reported) if calc_complete and amounts_complete else ''})

    # Step 2: lines vs printed subtotal
    base = None
    if subtotal is not None and ok(subtotal):
        base = subtotal
        if amounts_complete:
            diff = reported - subtotal
            if diff:
                issue('discrepancy', f'Məhsul sətirlərinin cəmi {az(reported)}, sənəddəki ara cəm isə {az(subtotal)} {cur}. '
                                     f'Fərq {az(diff)} {cur}.', scope='summary', field='subtotal', amount=az(diff))
            steps.append({'id': 'subtotal', 'label': 'Sətirlər → ara cəm', 'formula': 'Σ sətir məbləği = Ara cəm',
                          'status': 'mismatch' if diff else 'ok', 'left': az(reported), 'right': az(subtotal),
                          'difference': az(diff),
                          'detail': 'Sətirlərin cəmi sənəddəki ara cəmlə üst-üstə düşür.' if not diff else
                          f'Sətirlərin cəmi ilə ara cəm arasında {az(diff)} {cur} fərq var.'})
        else:
            steps.append({'id': 'subtotal', 'label': 'Sətirlər → ara cəm', 'formula': 'Σ sətir məbləği = Ara cəm',
                          'status': 'review', 'left': '', 'right': az(subtotal), 'difference': '',
                          'detail': 'Bütün sətir məbləğləri oxunmadığı üçün ara cəm yoxlanmadı.'})
    elif subtotal is None:
        if amounts_complete:
            base = reported
        steps.append({'id': 'subtotal', 'label': 'Sətirlər → ara cəm', 'formula': 'Σ sətir məbləği',
                      'status': 'info', 'left': az(reported) if amounts_complete else '', 'right': '', 'difference': '',
                      'detail': 'Sənəddə ayrıca ara cəm göstərilməyib; sətirlərin cəmi əsas götürüldü.'})

    # Step 3: subtotal → grand total
    resolved_mode = vat_mode
    expected_total = None
    if ok(total) and base is not None and summary_valid:
        incl = base - d_total + c_total
        excl = incl + (vat if ok(vat) else zero)
        parts = [f'Ara cəm {az(base)}']
        if d_total:
            parts.append(f'− endirim {az(d_total)}')
        if ok(vat):
            parts.append(f'+ ƏDV {az(vat)}' if vat_mode != 'inclusive' else f'(ƏDV {az(vat)} qiymətə daxildir)')
        if c_total:
            parts.append(f'+ əlavə xərclər {az(c_total)}')
        formula = 'Ara cəm − Endirim + ƏDV + Əlavə xərclər = Yekun'
        if not ok(vat):
            expected_total, st = incl, ('ok' if incl == total else 'mismatch')
        elif vat_mode == 'inclusive':
            expected_total, st = incl, ('ok' if incl == total else 'mismatch')
            formula = 'Ara cəm − Endirim + Əlavə xərclər = Yekun (ƏDV qiymətə daxildir)'
        elif vat_mode == 'exclusive':
            expected_total, st = excl, ('ok' if excl == total else 'mismatch')
        else:
            if excl == total:
                expected_total, st, resolved_mode = excl, 'ok', 'exclusive'
            elif incl == total:
                expected_total, st, resolved_mode = incl, 'review', 'inclusive'
                issue('review', f'ƏDV {az(vat)} {cur} göstərilib, amma yekun {az(total)} ƏDV-siz məbləğə bərabərdir. '
                                'Sənəddə ƏDV-nin qiymətə daxil olub-olmadığı yazılmayıb. ƏDV rejimini seç.',
                      scope='summary', field='vat_mode')
            else:
                expected_total, st = excl, 'mismatch'
        diff = (expected_total - total) if expected_total is not None else None
        pending = [k for k in (doc.get('pending_amounts') or []) if not summ.get(k)]
        if summ['vat_rate'] and not summ['vat']:
            pending.append('vat')
        if st == 'mismatch' and (unclassified or pending):
            st = 'review'
            if unclassified:
                why = 'təsnif edilməmiş sətrin mənasından'
            elif 'extra_columns' in pending:
                why = 'cədvəldəki əlavə sütunların (məs. sətir ƏDV-si) yekuna təsirindən'
            else:
                why = ', '.join(FIELD_NAMES[k] for k in pending) + ' məbləğinin oxunmamasından'
            parts.append('(natamam məlumat)')
            issue('review', f'Yekun tutuşdurması tamamlanmadı: {az(diff)} {cur} fərq {why} asılıdır.',
                  scope='summary', field='total')
        if st == 'mismatch':
            issue('discrepancy', f'{" ".join(parts)} = {az(expected_total)} {cur}, sənədin yekunu isə {az(total)} {cur}. '
                                 f'Fərq {az(diff)} {cur}.', scope='summary', field='total', amount=az(diff))
        steps.append({'id': 'total', 'label': 'Ara cəm → yekun', 'formula': formula, 'status': st,
                      'left': az(expected_total), 'right': az(total), 'difference': az(diff),
                      'detail': ' '.join(parts) + f' = {az(expected_total)} {cur}'.rstrip()})
    else:
        why = 'Sənədin yekunu oxunmadı.' if not ok(total) else (
            'Sətir məbləğləri tam oxunmadı.' if base is None else 'Yekun hissəsindəki məbləğlərdən biri oxunmadı.')
        steps.append({'id': 'total', 'label': 'Ara cəm → yekun', 'formula': 'Ara cəm − Endirim + ƏDV + Əlavə xərclər = Yekun',
                      'status': 'review', 'left': '', 'right': az(total) if ok(total) else '', 'difference': '',
                      'detail': why + ' Yekun tutuşdurması aparılmadı.'})

    # Step 4: VAT rate consistency (never used to invent a VAT amount)
    if ok(vat) and rate is not None and base is not None:
        candidates = {'ara cəm − endirim': base - d_total, 'ara cəm − endirim + əlavə xərclər': base - d_total + c_total,
                      'ara cəm': base}
        matches = []
        for name, b in candidates.items():
            expected_vat = money(b * rate / 100) if resolved_mode != 'inclusive' else money(b * rate / (100 + rate))
            if abs(expected_vat - vat) <= TWO:
                matches.append((name, expected_vat))
        if matches:
            name, ev = matches[0]
            steps.append({'id': 'vat_rate', 'label': 'ƏDV dərəcəsi', 'status': 'ok',
                          'formula': f'{name} × {az(rate).rstrip("0").rstrip(",")}%' + (' / (100 + dərəcə)' if resolved_mode == 'inclusive' else ''),
                          'left': az(ev), 'right': az(vat), 'difference': az(ev - vat),
                          'detail': f'Göstərilən ƏDV {az(vat)} {summ["vat_rate"]}% dərəcəyə uyğundur.'})
        else:
            b = base - d_total
            ev = money(b * rate / 100) if resolved_mode != 'inclusive' else money(b * rate / (100 + rate))
            issue('review', f'ƏDV {az(vat)} {cur} göstərilən {summ["vat_rate"]}% dərəcə ilə uyğun gəlmir '
                            f'({az(b)} × {summ["vat_rate"]}% ≈ {az(ev)}). Vergi bazasını orijinalla yoxla.',
                  scope='summary', field='vat')
            steps.append({'id': 'vat_rate', 'label': 'ƏDV dərəcəsi', 'status': 'review',
                          'formula': 'Vergi bazası × dərəcə', 'left': az(ev), 'right': az(vat), 'difference': az(ev - vat),
                          'detail': 'Göstərilən ƏDV dərəcə ilə hesablanan məbləğdən fərqlənir.'})

    # Extraction warnings from the parser are review items
    for w in doc.get('warnings') or []:
        issue('review', w, scope='extraction')

    # Duplicate Guard
    dup = {'matches': duplicates or [], 'blocking': False, 'acknowledged': bool(duplicate_ack)}
    blocking = [m for m in (duplicates or []) if m.get('blocking')]
    if blocking:
        dup['blocking'] = True
        if not duplicate_ack:
            m = blocking[0]
            issue('review', f'Ehtimal olunan təkrar faktura: {m.get("reason", "")}. Bu sənəd əvvəl təsdiqlənib/ixrac edilib. '
                            'Təkrar ödəniş olmadığını təsdiqləyib səbəb yaz.', scope='duplicate')

    # Recalculated grand total (independent of the printed line amounts)
    recalculated = None
    if calc_complete and summary_valid:
        recalculated = calculated - d_total + c_total
        if ok(vat) and resolved_mode != 'inclusive':
            recalculated += vat
    difference = (recalculated - total) if recalculated is not None and ok(total) else None

    discrepancies = [x for x in issues if x['kind'] == 'discrepancy']
    reviews = [x for x in issues if x['kind'] == 'review']
    status = DISCREPANCY if discrepancies else (NEEDS_REVIEW if reviews else VERIFIED)

    if status == VERIFIED:
        chain = next((s['detail'] for s in steps if s['id'] == 'total'), '')
        explanation = (f'Bütün məcburi sahələr oxundu, {len(rows)} sətrin hesabı düzgündür və yekun tutuşdurması keçdi: '
                       f'{chain}. Təsdiq üçün hazırdır.')
    elif status == DISCREPANCY:
        explanation = (f'{len(discrepancies)} təsdiqlənmiş riyazi uyğunsuzluq tapıldı. Təsdiq və ixrac bağlıdır; '
                       'təchizatçıdan düzəliş edilmiş faktura tələb et və ya mənbəni yoxla.')
        if reviews:
            explanation += f' Bundan əlavə {len(reviews)} sahə yoxlama tələb edir.'
    else:
        explanation = (f'Riyazi uyğunsuzluq təsdiqlənməyib, amma {len(reviews)} məqam insan yoxlaması tələb edir '
                       '(çatışmayan, oxunmayan və ya qeyri-müəyyən məlumat). Hamısı həll olunana qədər təsdiq bağlıdır.')

    extraction_issues = [x for x in issues if x.get('scope') in ('line', 'rows', 'extraction') and x['kind'] == 'review']
    arithmetic = discrepancies
    audit = [x for x in issues if x.get('scope') in ('meta', 'summary', 'adjustment', 'duplicate') and x['kind'] == 'review']
    page_numbers = sorted({str(r.get('page', '')) for r in rows if str(r.get('page', '')).isdigit()}, key=int)
    agents = [
        {'name': 'Sənəd oxuyucu', 'status': 'warn' if extraction_issues else 'ok',
         'detail': f'{len(rows)} məhsul sətri çıxarıldı · PDF səhifələri: {", ".join(page_numbers) or "—"}'
                   + (f' · {len(extraction_issues)} oxuma qeydi' if extraction_issues else ' · oxuma qeydi yoxdur')},
        {'name': 'Maliyyə yoxlayıcısı', 'status': 'warn' if arithmetic else 'ok',
         'detail': f'{len(rows)} sətir və yekun zənciri yoxlandı'
                   + (f' · {len(arithmetic)} uyğunsuzluq' if arithmetic else ' · məbləğlər uyğundur')},
        {'name': 'Uçot nəzarətçisi', 'status': 'warn' if audit else 'ok',
         'detail': 'Məcburi sahələr, ƏDV rejimi və təkrar faktura yoxlandı'
                   + (f' · {len(audit)} yoxlama qeydi' if audit else ' · qeyd yoxdur')},
    ]

    def fmt(v):
        return az(v) if ok(v) else ''

    financials = {
        'currency': cur,
        'lines_reported': az(reported) if amounts_complete else '',
        'lines_calculated': az(calculated) if calc_complete else '',
        'subtotal_printed': fmt(subtotal), 'subtotal_used': az(base) if base is not None else '',
        'subtotal_source': 'document' if ok(subtotal) else ('lines' if base is not None else ''),
        'discount': az(d_total) if (ok(discount) or adj_discount) else '',
        'vat': fmt(vat), 'vat_rate': summ['vat_rate'], 'vat_mode': resolved_mode,
        'charges': az(c_total) if (ok(charges) or adj_charge) else '',
        'total_printed': fmt(total), 'total_expected_from_document': az(expected_total) if expected_total is not None else '',
        'total_recalculated': az(recalculated) if recalculated is not None else '',
        'difference': az(difference) if difference is not None else '',
    }
    alerts = [x['message'] for x in discrepancies] + [x['message'] for x in reviews]
    info = list(doc.get('notes') or []) + adj_info
    if resolved_mode == 'exclusive' and not vat_mode and ok(vat):
        info.append('ƏDV yekuna əlavə olunan vergi kimi tanındı (Ara cəm + ƏDV = Yekun).')
    return {
        'status': status, 'status_label': STATUS_LABELS[status], 'ready': status == VERIFIED,
        'explanation': explanation, 'issues': issues, 'alerts': alerts, 'info': info,
        'lines': lines, 'reconciliation': steps, 'financials': financials, 'duplicates': dup,
        'reported': az_plain(reported) if amounts_complete else '—',
        'expected': az_plain(calculated) if calc_complete else '—',
        'decimal': dec or '', 'agents': agents,
    }
