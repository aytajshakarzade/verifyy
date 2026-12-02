"""Create ERP-ready exports with the verification result and change history.

Both formats are produced only for documents the server has verified and
approved (see app.py). Values are written from the approved document; all
arithmetic is Decimal and is re-derived here, never copied from the browser.
"""
import csv
import io
from decimal import Decimal

from engine import KEYS, META, SUMMARY, FIELD_NAMES, STATUS_LABELS, number, normalized_date, money, strip_currency, \
    signed_number
import xlsxwriter

COLUMNS = ['invoice_number', 'invoice_date', 'supplier', 'currency', 'line_no', 'item_name', 'unit', 'quantity',
           'unit_price', 'line_amount', 'source_page',
           # Invoice-level reconciliation, repeated on every line (ERP friendly, no extra summary rows)
           'invoice_subtotal', 'invoice_discount', 'invoice_vat', 'invoice_vat_rate', 'invoice_charges',
           'invoice_total', 'recalculated_total', 'verification_status', 'approved_by', 'approved_at']
VAT_MODE_TEXT = {'exclusive': 'ƏDV yekuna əlavə olunur', 'inclusive': 'ƏDV qiymətlərə daxildir', '': 'ƏDV göstərilməyib'}


def safe_text(s):
    """Neutralise spreadsheet formulas (CSV/Excel injection)."""
    s = str(s)
    return "'" + s if s.lstrip().startswith(('=', '+', '-', '@')) or s.startswith(('\t', '\r')) else s


def _dec(value, dec, signed=False):
    if not str(value or '').strip():
        return None
    v = signed_number(value, dec) if signed else number(strip_currency(value), dec)
    return abs(v) if signed else v


def figures(doc, review):
    """Decimal figures of the approved document, re-derived for the export."""
    dec = review.get('decimal') or None
    s = doc.get('summary') or {}
    rows = []
    calc_total = src_total = Decimal(0)
    for i, r in enumerate(doc['rows'], 1):
        qty, price, amount = (number(strip_currency(r[k]), dec) for k in ('qty', 'price', 'amount'))
        calculated = money(qty * price)
        calc_total += calculated
        src_total += amount
        rows.append({'no': i, 'name': r['name'], 'unit': r['unit'], 'qty': qty, 'price': price, 'amount': amount,
                     'calculated': calculated, 'difference': money(calculated - amount),
                     'page': int(r['page']) if str(r.get('page', '')).isdigit() else None})
    fin = review.get('financials', {})
    discount = _dec(s.get('discount'), dec, signed=True) or Decimal(0)
    charges = _dec(s.get('charges'), dec) or Decimal(0)
    for a in doc.get('adjustments') or []:
        if a.get('treat_as') == 'discount':
            discount += _dec(a.get('amount'), dec, signed=True)
        elif a.get('treat_as') == 'charge':
            charges += abs(_dec(a.get('amount'), dec, signed=True))
    vat = _dec(s.get('vat'), dec)
    subtotal_printed = _dec(s.get('subtotal'), dec)
    total = _dec(doc['meta']['total'], dec)
    mode = fin.get('vat_mode', '')
    recalculated = calc_total - discount + charges + (vat if vat is not None and mode != 'inclusive' else 0)
    return {
        'rows': rows, 'lines_calculated': calc_total, 'lines_reported': src_total,
        'subtotal': subtotal_printed if subtotal_printed is not None else src_total,
        'subtotal_source': 'Sənəddə göstərilən' if subtotal_printed is not None else 'Sətirlərin cəmi (sənəddə ayrıca yoxdur)',
        'discount': discount, 'vat': vat, 'vat_rate': s.get('vat_rate', ''), 'vat_mode': mode, 'charges': charges,
        'total': total, 'recalculated': money(recalculated), 'difference': money(recalculated - total),
    }


def export(doc, original, reason, fmt, review, approval):
    m = doc['meta']
    f = figures(doc, review)
    status = STATUS_LABELS.get(review['status'], review['status'])
    approved_by, approved_at = approval.get('by', ''), approval.get('at', '')
    header_values = [f['subtotal'], f['discount'], f['vat'] if f['vat'] is not None else '', f['vat_rate'],
                     f['charges'], f['total'], f['recalculated'], review['status'], approved_by, approved_at]
    entries = [[m['number'], normalized_date(m['date']), m['supplier'], m['currency'], r['no'], r['name'], r['unit'],
                r['qty'], r['price'], r['amount'], r['page'], *header_values] for r in f['rows']]

    if fmt == 'csv':
        out = io.StringIO(newline='')
        w = csv.writer(out)
        w.writerow(COLUMNS)
        for row in entries:
            w.writerow([safe_text(v) if isinstance(v, str) else ('' if v is None else v) for v in row])
        return out.getvalue().encode('utf-8-sig')

    data = io.BytesIO()
    with xlsxwriter.Workbook(data, {'in_memory': True, 'strings_to_formulas': False, 'strings_to_urls': False,
                                    'strings_to_numbers': False}) as book:
        head = book.add_format({'bold': True, 'font_color': '#FFFFFF', 'bg_color': '#173D36', 'valign': 'vcenter', 'text_wrap': True})
        subhead = book.add_format({'bold': True, 'font_color': '#173D36', 'bg_color': '#E7EFE7', 'valign': 'vcenter'})
        amount_fmt = book.add_format({'num_format': '#,##0.00'})
        bold_amount = book.add_format({'num_format': '#,##0.00', 'bold': True})
        precision = book.add_format({'num_format': '0.00##'})
        warning_fmt = book.add_format({'font_color': '#9A5B1B', 'bg_color': '#FFF2DE'})
        good_fmt = book.add_format({'font_color': '#246044', 'bg_color': '#EAF3E8'})
        wrap_fmt = book.add_format({'text_wrap': True, 'valign': 'top'})

        def text(sheet, r, c, value, fmt_=None):
            sheet.write_string(r, c, safe_text('' if value is None else value), *(fmt_ and [fmt_] or []))

        # Sheet 1: clean rows for an ERP import.
        sh = book.add_worksheet('ERP')
        sh.write_row(0, 0, COLUMNS, head)
        sh.set_row(0, 30)
        sh.freeze_panes(1, 0)
        for j, width in enumerate([18, 13, 34, 10, 8, 34, 11, 11, 13, 15, 11, 15, 14, 13, 13, 14, 14, 16, 18, 22, 22]):
            sh.set_column(j, j, width)
        for i, row in enumerate(entries, 1):
            for j, v in enumerate(row):
                if j in (7, 8):
                    sh.write_number(i, j, float(v), precision)
                elif j in (9, 11, 12, 14, 15, 16) or (j == 13 and v != ''):
                    if isinstance(v, Decimal):
                        sh.write_number(i, j, float(v), amount_fmt)
                    else:
                        text(sh, i, j, v)
                elif j in (4,) or (j == 10 and v is not None):
                    sh.write_number(i, j, v)
                else:
                    text(sh, i, j, v)
        sh.autofilter(0, 0, len(entries), len(COLUMNS) - 1)

        # Sheet 2: human-readable audit trail (what was read vs. what was approved).
        audit = book.add_worksheet('Yoxlama')
        audit.set_column(0, 0, 32)
        audit.set_column(1, 2, 48)
        audit.write_row(0, 0, ['Sahə', 'İlkin oxunan', 'Təsdiqlənən'], head)
        j = 1
        for k in META:
            for c, v in enumerate([FIELD_NAMES[k], original['meta'].get(k, ''), m.get(k, '')]):
                text(audit, j, c, v, wrap_fmt)
            j += 1
        osum, dsum = original.get('summary') or {}, doc.get('summary') or {}
        for k in SUMMARY:
            if osum.get(k, '') or dsum.get(k, ''):
                for c, v in enumerate([FIELD_NAMES[k], osum.get(k, ''), dsum.get(k, '')]):
                    text(audit, j, c, v, wrap_fmt)
                j += 1
        changes = 0
        for i, (a, b) in enumerate(zip(original['rows'], doc['rows']), 1):
            for k in KEYS:
                if a[k] != b[k]:
                    for c, v in enumerate([f'{i}. {FIELD_NAMES[k]}', a[k], b[k]]):
                        text(audit, j, c, v, wrap_fmt)
                    j += 1
                    changes += 1
        changes += sum(1 for k in SUMMARY if osum.get(k, '') != dsum.get(k, ''))
        for adj in doc.get('adjustments') or []:
            if adj.get('treat_as'):
                for c, v in enumerate([f'Əlavə sətir: {adj.get("label", "")}', adj.get('amount', ''), adj['treat_as']]):
                    text(audit, j, c, v, wrap_fmt)
                j += 1
        audit.write_row(j + 1, 0, ['Dəyişiklik sayı', changes])
        text(audit, j + 2, 0, 'Operator qeydi')
        text(audit, j + 2, 1, reason or 'Düzəliş edilməyib.', wrap_fmt)
        text(audit, j + 3, 0, 'Yoxlama nəticəsi')
        text(audit, j + 3, 1, status)
        text(audit, j + 4, 0, 'Təsdiqləyən')
        text(audit, j + 4, 1, f'{approved_by} · {approved_at}')
        dup = review.get('duplicates') or {}
        if dup.get('matches'):
            text(audit, j + 5, 0, 'Təkrar faktura yoxlaması')
            text(audit, j + 5, 1, '; '.join(x.get('reason', '') for x in dup['matches'])
                 + (' — operator tərəfindən təsdiqləndi' if dup.get('acknowledged') else ''), wrap_fmt)

        # Sheet 3: transparent line-by-line arithmetic and the financial reconciliation.
        calc = book.add_worksheet('Sətir yoxlaması')
        calc.set_column(0, 0, 30)
        calc.set_column(1, 1, 34)
        calc.set_column(2, 2, 13)
        calc.set_column(3, 8, 16)
        calc.set_column(9, 9, 17)
        cur = m.get('currency', '')
        block = [
            ('Faktura nömrəsi', m['number']), ('Yoxlama nəticəsi', status),
            ('Məhsul sətirlərinin cəmi (PDF)', f['lines_reported']), ('Yenidən hesablanan sətir cəmi', f['lines_calculated']),
            ('Ara cəm', f['subtotal']), ('Ara cəmin mənbəyi', f['subtotal_source']), ('Endirim', f['discount']),
            ('ƏDV' + (f' ({f["vat_rate"]}%)' if f['vat_rate'] else ''), f['vat'] if f['vat'] is not None else 'Göstərilməyib'),
            ('ƏDV rejimi', VAT_MODE_TEXT.get(f['vat_mode'], f['vat_mode'])), ('Əlavə xərclər', f['charges']),
            ('Sənədin yekunu (PDF)', f['total']), ('Yenidən hesablanan yekun', f['recalculated']),
            ('Fərq', f['difference']), ('Valyuta', cur), ('Təsdiqləyən', approved_by), ('Təsdiq vaxtı', approved_at),
        ]
        for r, (label, value) in enumerate(block):
            calc.write(r, 0, label, subhead)
            if isinstance(value, Decimal):
                calc.write_number(r, 1, float(value), bold_amount if label.startswith(('Sənədin', 'Yenidən hesablanan yekun')) else amount_fmt)
            else:
                text(calc, r, 1, value)
        top = len(block) + 1
        calc.write_row(top, 0, ['Tutuşdurma addımı', 'Düstur', 'Hesablanan', 'Sənəddə', 'Fərq', 'Nəticə'], head)
        r = top + 1
        for step in review.get('reconciliation', []):
            text(calc, r, 0, step.get('label', ''))
            text(calc, r, 1, step.get('formula', ''), wrap_fmt)
            for c, key in ((2, 'left'), (3, 'right'), (4, 'difference')):
                text(calc, r, c, step.get(key, ''))
            ok = step.get('status') in ('ok', 'info')
            text(calc, r, 5, {'ok': 'Uyğundur', 'info': 'Məlumat', 'mismatch': 'Fərq var', 'review': 'Yoxlama'}.get(step.get('status'), ''),
                 good_fmt if ok else warning_fmt)
            r += 1
        start = r + 1
        headers = ['Sətir', 'Məhsul', 'Vahid', 'Miqdar', 'Vahid qiyməti', 'PDF-dəki məbləğ', 'Hesablanan', 'Fərq', 'Səhifə', 'Status']
        calc.write_row(start, 0, headers, head)
        calc.set_row(start, 28)
        calc.freeze_panes(start + 1, 0)
        for i, row in enumerate(f['rows'], start + 1):
            calc.write_number(i, 0, row['no'])
            text(calc, i, 1, row['name'], wrap_fmt)
            text(calc, i, 2, row['unit'])
            calc.write_number(i, 3, float(row['qty']), precision)
            calc.write_number(i, 4, float(row['price']), precision)
            for c, k in ((5, 'amount'), (6, 'calculated'), (7, 'difference')):
                calc.write_number(i, c, float(row[k]), amount_fmt)
            if row['page'] is not None:
                calc.write_number(i, 8, row['page'])
            text(calc, i, 9, 'Uyğundur' if row['difference'] == 0 else 'Fərq var', good_fmt if row['difference'] == 0 else warning_fmt)
        calc.autofilter(start, 0, start + len(f['rows']), len(headers) - 1)
    return data.getvalue()
