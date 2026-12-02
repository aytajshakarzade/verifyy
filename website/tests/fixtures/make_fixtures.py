"""Regenerate the synthetic invoice PDFs used by the regression tests.

The generated PDFs are committed, so running the test suite does NOT need
reportlab. Run this script only if you want to change or recreate a fixture:

    pip install reportlab
    python tests/fixtures/make_fixtures.py

All companies, numbers and products are fictional. Numeric columns are
right-aligned (as in most real invoices) so the parser has to map cells by
column position rather than by simple text splitting.
"""
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

HERE = Path(__file__).resolve().parent
FONT_PATHS = [
    '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',
    'C:/Windows/Fonts/arial.ttf',
]
for p in FONT_PATHS:
    if Path(p).is_file():
        pdfmetrics.registerFont(TTFont('Uni', p))
        break
else:  # pragma: no cover
    raise SystemExit('A Unicode TTF font (DejaVuSans or Arial) is required.')

W, H = A4


class Doc:
    def __init__(self, name):
        self.c = canvas.Canvas(str(HERE / name), pagesize=A4)
        self.c.setTitle(name)
        self.y = H - 50

    def text(self, x, s, size=10, right=False):
        self.c.setFont('Uni', size)
        (self.c.drawRightString if right else self.c.drawString)(x, self.y, s)

    def line(self, parts, size=10, step=16):
        for x, s, right in parts:
            self.text(x, s, size, right)
        self.y -= step

    def gap(self, n=8):
        self.y -= n

    def page(self):
        self.c.showPage()
        self.y = H - 50

    def save(self):
        self.c.save()


# Column layout used by the Azerbaijani fixtures: (x, right-aligned?)
AZ_COLS = {'name': (50, False), 'unit': (250, False), 'qty': (360, True), 'price': (450, True), 'amount': (545, True)}
AZ_HEAD = {'name': 'Məhsulun adı', 'unit': 'Vahid', 'qty': 'Miqdar', 'price': 'Vahid qiyməti', 'amount': 'Məbləğ'}


def az_header(d, number, supplier='Xəzər Sənaye Təchizatı MMC', date='02.12.2026'):
    d.line([(50, 'Hesab-faktura', False)], 16, 26)
    for s in (f'Faktura №: {number}', f'Təchizatçı: {supplier}', 'Alıcı: Bakı İstehsal Mərkəzi MMC',
              f'Tarix: {date}', 'Valyuta: AZN'):
        d.line([(50, s, False)])
    d.gap(10)
    d.line([(x, AZ_HEAD[k], r) for k, (x, r) in AZ_COLS.items()], 10, 18)


def az_rows(d, rows):
    for r in rows:
        d.line([(AZ_COLS[k][0], v, AZ_COLS[k][1]) for k, v in zip(AZ_COLS, r)])


def summary(d, items, label_x=330, value_x=545):
    d.gap(8)
    for label, value in items:
        d.line([(label_x, label, False), (value_x, value, True)])


BASE_ROWS = [
    ('Qoruyucu əlcək', 'cüt', '12', '4,50', '54,00'),
    ('Ölçü lenti', 'ədəd', '3', '8,20', '24,60'),
    ('İş eynəyi', 'ədəd', '5', '6,40', '32,00'),
    ('Siqnal lenti', 'rulon', '2', '11,75', '23,50'),
]


def vat_invoice():
    """TEST A: subtotal 134,10 + VAT 24,14 = 158,24 → VERIFIED."""
    d = Doc('vat_invoice.pdf')
    az_header(d, 'HF-031')
    az_rows(d, BASE_ROWS)
    summary(d, [('Cəmi (ƏDV-siz):', '134,10 AZN'), ('ƏDV (18%):', '24,14 AZN'), ('Yekun:', '158,24 AZN')])
    d.save()


def vat_line_error():
    """TEST B with VAT: 12 × 4,50 printed as 45,00 → 9,00 line discrepancy."""
    d = Doc('vat_line_error.pdf')
    az_header(d, 'HF-032')
    rows = [('Qoruyucu əlcək', 'cüt', '12', '4,50', '45,00')] + BASE_ROWS[1:]
    az_rows(d, rows)
    summary(d, [('Cəmi (ƏDV-siz):', '125,10 AZN'), ('ƏDV (18%):', '22,52 AZN'), ('Yekun:', '147,62 AZN')])
    d.save()


def subtotal_error():
    """TEST C: lines add up to 256,00 but the printed subtotal is 250,00."""
    d = Doc('subtotal_error.pdf')
    az_header(d, 'HF-033')
    az_rows(d, [
        ('Elektrod 3 mm', 'qutu', '10', '12,00', '120,00'),
        ('Kəsici disk 125', 'ədəd', '8', '9,50', '76,00'),
        ('Qaynaq maskası', 'ədəd', '5', '6,00', '30,00'),
        ('Metal fırça', 'ədəd', '3', '10,00', '30,00'),
    ])
    summary(d, [('Cəmi:', '250,00 AZN'), ('Yekun:', '250,00 AZN')])
    d.save()


def vat_included():
    """Prices include VAT; the VAT figure is informational ('o cümlədən')."""
    d = Doc('vat_included.pdf')
    az_header(d, 'HF-034')
    az_rows(d, BASE_ROWS)
    summary(d, [('Yekun (ƏDV daxil):', '134,10 AZN'), ('o cümlədən ƏDV (18%):', '20,46 AZN')])
    d.save()


def english_invoice():
    """English headers, two-column header block, wrapped description,
    thousands separators, discount, VAT on discounted subtotal, shipping."""
    d = Doc('english_invoice.pdf')
    d.line([(50, 'INVOICE', False)], 18, 30)
    d.line([(50, 'SUPPLIER', False), (330, 'INVOICE DETAILS', False)])
    d.line([(50, 'Caspian Industrial Supply LLC', False), (330, 'Invoice No: INV-2026-118', False)])
    d.line([(50, '12 Neftchilar Ave, Baku', False), (330, 'Invoice Date: 2026-11-28', False)])
    d.line([(50, 'Tax ID: 1700000002', False), (330, 'Currency: USD', False)])
    d.gap(14)
    cols = [(50, '#', False), (75, 'Description', False), (300, 'Qty', True), (330, 'Unit', False),
            (460, 'Unit Price', True), (545, 'Amount', True)]
    d.line(cols, 10, 18)
    rows = [
        ('1', 'Industrial safety boots, steel toe', '25', 'pair', '48.00', '1,200.00'),
        (None, '(sizes 42-45)'),
        ('2', 'Hydraulic jack 5t', '2', 'pcs', '315.50', '631.00'),
        ('3', 'Cable reel 50 m', '4', 'pcs', '87.25', '349.00'),
        ('4', 'Warning tape', '10', 'roll', '11.75', '117.50'),
    ]
    for r in rows:
        if r[0] is None:
            d.line([(75, r[1], False)])
            continue
        d.line([(cols[i][0], v, cols[i][2]) for i, v in enumerate(r)])
    summary(d, [('Subtotal', '2,297.50'), ('Discount', '-50.00'), ('VAT 18%', '404.55'),
                ('Shipping', '35.00'), ('Total Due', '2,687.05 USD')], label_x=360)
    d.line([(50, 'Payment terms: 30 days. Thank you for your business.', False)], 9)
    d.save()


def multipage_wrapped():
    """Three pages, index column, wrapped product names, repeated header,
    a thousands separator and a full summary block on the last page."""
    d = Doc('multipage_wrapped.pdf')
    cols = [(50, '№', False), (75, 'Malın adı', False), (290, 'Ölçü vahidi', False), (400, 'Miqdarı', True),
            (470, 'Qiyməti', True), (545, 'Cəmi', True)]

    def head(pn):
        d.line([(50, 'HESAB-FAKTURA', False)], 16, 26)
        d.line([(50, 'Satıcı: Abşeron Tikinti Təchizatı MMC', False), (360, 'Faktura №: AT-7781', False)])
        d.line([(50, 'Tarix: 25.11.2026', False), (360, 'Valyuta: AZN', False)])
        d.gap(8)
        d.line(cols, 10, 18)

    items = []
    products = ['Sement M400 (50 kq)', 'Armatur 12 mm', 'Gips suvaq', 'Kərpic', 'Mişar', 'Dübel 8x60',
                'Boya (ağ, 10 l)', 'Rulet 5 m', 'Mastika', 'Silikon hermetik']
    import decimal
    D = decimal.Decimal
    total = D('0')
    for i in range(1, 31):
        name = products[(i - 1) % len(products)] + f' — partiya {i}'
        qty = D(str((i % 7) + 1))
        price = (D('3.15') + D(i) * D('1.35')).quantize(D('.01'))
        amount = (qty * price).quantize(D('.01'))
        total += amount
        items.append((str(i), name, 'ədəd', str(qty), f'{price:.2f}'.replace('.', ','), f'{amount:.2f}'.replace('.', ',')))
    # One large line with a thousands separator, spanning a wrapped name.
    big_amount = D('1250.00')
    total += big_amount
    items.append(('31', 'Metal konstruksiya dəsti,', 'dəst', '1', '1.250,00', '1.250,00'))

    per_page = 13
    pages = [items[i:i + per_page] for i in range(0, len(items), per_page)]
    for pn, chunk in enumerate(pages, 1):
        head(pn)
        for r in chunk:
            d.line([(cols[j][0], v, cols[j][2]) for j, v in enumerate(r)])
            if r[0] in ('5', '31'):
                d.line([(75, 'xüsusi sifariş' if r[0] == '5' else 'qalvanizə edilmiş, montaj ilə', False)])
        if pn < len(pages):
            d.line([(450, f'Səhifə {pn} / {len(pages)}', False)], 8)
            d.page()
    discount = D('25.00')
    taxable = total - discount
    vat = (taxable * D('0.18')).quantize(D('.01'))
    delivery = D('40.00')
    grand = taxable + vat + delivery

    def az(x):
        s = f'{x:,.2f}'
        return s.replace(',', ' ').replace('.', ',').replace(' ', '.')
    summary(d, [('Cəmi:', az(total)), ('Endirim:', az(discount)), ('ƏDV 18%:', az(vat)),
                ('Çatdırılma haqqı:', az(delivery)), ('Ödəniləcək yekun məbləğ:', az(grand) + ' AZN')], label_x=300)
    d.save()
    return total, discount, vat, delivery, grand


if __name__ == '__main__':
    vat_invoice()
    vat_line_error()
    subtotal_error()
    vat_included()
    english_invoice()
    print('multipage:', multipage_wrapped())
    print('fixtures written to', HERE)
