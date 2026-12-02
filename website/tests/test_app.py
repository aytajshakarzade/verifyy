import base64
import copy
import csv
import io
import json
import os
import sys
import threading
import unittest
import zipfile
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import HTTPCookieProcessor, ProxyHandler, Request, build_opener
from http.cookiejar import CookieJar

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import app
import engine as e
import groq_mode
from pypdf import PdfWriter

def example(n=2):
    return next((e.ROOT/'samples').glob(f'0{n}_*.pdf')).read_bytes()

def extract(n=2):
    return e.local_extract(e.read_pages(example(n)))

class Extraction(unittest.TestCase):
    def test_wrong_amount_preserved_and_flagged(self):
        d=extract(1);r=e.validate(d)
        self.assertEqual(d['rows'][0]['amount'],'45,00')
        self.assertEqual(r['lines'][0]['expected'],'54,00')
        self.assertEqual(r['lines'][0]['delta'],'9,00')
        self.assertFalse(r['ready'])

    def test_two_column_supplier_and_invoice_total(self):
        source=(Path(__file__).parent/'fixtures'/'two_column_invoice.pdf').read_bytes()
        d=e.local_extract(e.read_pages(source));r=e.validate(d)
        self.assertEqual(d['meta']['supplier'],'Xəzər Təchizat MMC')
        self.assertEqual(d['meta']['currency'],'AZN')
        self.assertEqual(d['meta']['total'],'125.10')
        self.assertEqual(d['rows'][0]['name'],'Ofis kağızı A4')
        self.assertEqual(d['rows'][0]['amount'],'45.00')
        self.assertEqual(r['expected'],'134,10')
        self.assertEqual(r['reported'],'125,10')
        self.assertEqual(r['lines'][0]['delta'],'9,00')
        self.assertFalse(r['ready'])

    def test_corrected_document(self):
        d=extract();self.assertEqual(len(d['rows']),4)
        self.assertEqual(d['meta']['number'],'HF-026-R1');self.assertTrue(e.validate(d)['ready'])

    def test_twenty_rows_and_second_page(self):
        d=extract(3);r=e.validate(d)
        self.assertEqual(len(d['rows']),20);self.assertEqual(r['expected'],'720,70');self.assertTrue(r['ready'])
        self.assertEqual([v['page'] for v in d['rows']],['1']*12+['2']*8)
        self.assertTrue(any(r['name']=='Örtük materialı' and r['qty']=='2,5' for r in d['rows']))

    def test_new_header_names_and_order(self):
        lines='Vendor: Demo LTD\nInvoice number: INV-202\nDate: 2026-12-01\nCurrency: EUR\nQuantity  Product name  Unit cost  UOM  Line amount\n7  Spare gear  3.20  pcs  22.40\nGrand total: 22.40 EUR'
        d=e.local_extract([lines]);self.assertTrue(e.validate(d)['ready']);self.assertEqual(d['rows'][0]['name'],'Spare gear')
        self.assertEqual(e.HEADER_MODEL.predict('Məhsulun ad'),'name')

    def test_partial_row_held(self):
        pages=e.read_pages(example());pages[0]=pages[0].replace('Yekun:','Qismən oxunan sətir\nYekun:')
        self.assertFalse(e.validate(e.local_extract(pages))['ready'])

    def test_adjustment_held(self):
        # A VAT line was inserted but the printed total still equals the VAT-free subtotal.
        # Whether VAT is included in prices is not stated -> ambiguous -> NEEDS_REVIEW (not ready).
        # (Updated: VAT is no longer rejected generically; see test_verification.py for VAT that reconciles.)
        pages=e.read_pages(example());pages[0]=pages[0].replace('Yekun:','ƏDV: 24,14\nYekun:')
        r=e.validate(e.local_extract(pages))
        self.assertFalse(r['ready']);self.assertEqual(r['status'],e.NEEDS_REVIEW)

    def test_money_and_dates(self):
        self.assertEqual(e.number('1.234,56'),Decimal('1234.56'));self.assertEqual(e.number('1,234.56'),Decimal('1234.56'))
        self.assertEqual(e.money(e.number('0,045')),Decimal('0.05'));self.assertIsNone(e.normalized_date('31.02.2026'))
        for s in ['NaN','inf','-2','1,2,3','1.2,33']:
            with self.assertRaises(ValueError):e.number(s)

    def test_bad_source(self):
        with self.assertRaises(ValueError):e.read_pages(b'broken')
        w=PdfWriter();w.add_blank_page(100,100);b=io.BytesIO();w.write(b)
        with self.assertRaisesRegex(ValueError,'OCR'):e.read_pages(b.getvalue())

    def test_missing_values_held(self):
        d=extract();d['rows'][0]['price']='';d['meta']['supplier']='';self.assertFalse(e.validate(d)['ready'])

    def test_groq_response_and_schema(self):
        d=extract()
        def fake(req,timeout):
            body=json.loads(req.data)
            self.assertTrue(body['response_format']['json_schema']['strict'])
            self.assertIn('HF-026',body['messages'][1]['content'])
            return io.BytesIO(json.dumps({'choices':[{'message':{'content':json.dumps(d)}}]}).encode())
        with patch.object(groq_mode,'settings',return_value=('test-only','mock')):
            self.assertEqual(groq_mode.extract(e.read_pages(example()),opener=fake),d)

    def test_groq_without_key(self):
        with patch.object(groq_mode,'settings',return_value=('','mock')),self.assertRaisesRegex(ValueError,'GROQ_API_KEY'):
            groq_mode.extract(['placeholder'])


    def test_agent_bridge_reports_independent_line_sum_and_grand_total(self):
        agent_root = e.ROOT.parent / 'agent'
        sys.path.insert(0, str(agent_root))
        from faktura_core.config import Config
        from faktura_core.pipeline import verify_invoice
        from faktura_core.presenter import build_view

        fixture_path = agent_root / 'test-invoices' / 'synthetic' / 'syn-001-correct.json'
        invoice = json.loads(fixture_path.read_text(encoding='utf-8'))
        expected_rows = [('5', '18.00', '90.00'), ('2', '65.00', '130.00'), ('3', '12.00', '36.00')]
        for line, (qty, price, amount) in zip(invoice['line_items'], expected_rows):
            for key, value in [('quantity', qty), ('unit_price', price), ('line_net', amount)]:
                line[key]['value'] = value
                line[key]['raw_text'] = value
            line.pop('vat_rate', None)
            line.pop('line_vat', None)
        for key in ('vat_total', 'vat_breakdown', 'net_total', 'discount_total'):
            invoice['totals'].pop(key, None)
        invoice['totals']['subtotal']['value'] = '250.00'
        invoice['totals']['subtotal']['raw_text'] = '250.00'
        invoice['totals']['grand_total']['value'] = '295.00'
        invoice['totals']['grand_total']['raw_text'] = '295.00'

        config = Config.load(agent_root / 'config')
        result = verify_invoice(invoice, config, as_of=__import__('datetime').date(2026, 12, 2))
        view = build_view(invoice, result, {
            'method': 'pdf_text_layer', 'page_count': 1, 'line_items': 3,
            'fields_present': 20, 'fields_missing': 0, 'fields_unreadable': 0,
            'fields_ambiguous': 0, 'readability': 'readable'
        })
        check = app.agent_bridge.result_to_site_check(invoice, result, view)
        self.assertEqual(check['financials']['lines_reported'], '256,00')
        self.assertEqual(check['financials']['lines_calculated'], '256,00')
        self.assertEqual(check['financials']['total_recalculated'], '256,00')
        self.assertEqual(check['financials']['difference'], '-39,00')

def _register(opener, base):
    import secrets as _s
    payload = {'name': 'Test İstifadəçi', 'company': 'Test MMC', 'email': f't{_s.token_hex(6)}@example.com', 'password': 'Test-Password-2026'}
    req = Request(base + '/auth/register', data=json.dumps(payload).encode(), headers={'Content-Type': 'application/json'})
    with opener.open(req) as res:
        return json.loads(res.read())

class Workflow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import tempfile
        cls._tmp=tempfile.TemporaryDirectory();cls._db=app.DB_PATH;app.DB_PATH=Path(cls._tmp.name)/'test.sqlite3'
        cls.server=app.ThreadingHTTPServer(('127.0.0.1',0),app.Handler)
        cls.thread=threading.Thread(target=cls.server.serve_forever,daemon=True);cls.thread.start()
        app.init_auth_db()
        cls.base=f'http://127.0.0.1:{cls.server.server_port}'
        cls.client=build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))
        cls.anon=build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))
        _register(cls.client, cls.base)
    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown();cls.thread.join();cls.server.server_close()
        app.DB_PATH=cls._db;cls._tmp.cleanup()

    def setUp(self):
        # Each test gets a fresh account/workspace, so Duplicate Guard records from other tests do not interfere.
        _register(self.client, self.base)
    def call(self,path,p):
        req=Request(self.base+path,data=json.dumps(p).encode(),headers={'Content-Type':'application/json'})
        with self.client.open(req) as res:return res.read()
    def start(self,n):
        return json.loads(self.call('/extract',{'data':base64.b64encode(example(n)).decode(),'mode':'local'}))
    def test_auth_is_required_for_invoice_api(self):
        req=Request(self.base+'/auth/session')
        with self.anon.open(req) as response:
            session=json.loads(response.read())
        self.assertFalse(session['authenticated'])
        # the demo login endpoint no longer exists
        request=Request(self.base+'/auth/demo',data=b'{}',headers={'Content-Type':'application/json'})
        with self.assertRaises(HTTPError) as gone: self.anon.open(request)
        self.assertIn(gone.exception.code,(401,404))
        # A new, clean opener is not logged in and cannot extract a document.
        fresh=build_opener(ProxyHandler({}))
        req=Request(self.base+'/extract',data=json.dumps({'data':'eA==','mode':'local'}).encode(),headers={'Content-Type':'application/json'})
        with self.assertRaises(HTTPError) as error: fresh.open(req)
        self.assertEqual(error.exception.code,401)

    def test_register_login_and_logout(self):
        client=build_opener(ProxyHandler({}),HTTPCookieProcessor(CookieJar()))
        def post(path,payload):
            req=Request(self.base+path,data=json.dumps(payload).encode(),headers={'Content-Type':'application/json'})
            with client.open(req) as response:return json.loads(response.read())
        test_email='nigar-'+str(__import__('time').time_ns())+'@example.az'
        user=post('/auth/register',{'name':'Nigar Məmmədova','company':'Demo Mühasibat','email':test_email,'password':'Faktura2026!'})
        self.assertTrue(user['authenticated']);self.assertEqual(user['user']['company'],'Demo Mühasibat')
        req=Request(self.base+'/auth/session')
        with client.open(req) as response:self.assertTrue(json.loads(response.read())['authenticated'])
        post('/auth/logout',{})
        with client.open(req) as response:self.assertFalse(json.loads(response.read())['authenticated'])
        logged=post('/auth/login',{'email':test_email,'password':'Faktura2026!'})
        self.assertTrue(logged['authenticated'])
        with self.assertRaises(HTTPError):post('/auth/login',{'email':test_email,'password':'wrong-pass'})

    def test_account_scoped_document_session(self):
        demo=self.start(2)
        client=build_opener(ProxyHandler({}),HTTPCookieProcessor(CookieJar()))
        req=Request(self.base+'/auth/register',data=json.dumps({'name':'Aysel Test','company':'Başqa Şirkət','email':'other-'+str(__import__('time').time_ns())+'@example.az','password':'Faktura2026!'}).encode(),headers={'Content-Type':'application/json'})
        with client.open(req) as response:json.loads(response.read())
        payload={'id':demo['id'],'doc':demo['doc']}
        req=Request(self.base+'/check',data=json.dumps(payload).encode(),headers={'Content-Type':'application/json'})
        with self.assertRaises(HTTPError) as error:client.open(req)
        self.assertEqual(error.exception.code,400)

    def test_home_and_sample(self):
        with self.client.open(self.base+'/') as res:self.assertIn('Səhvi uçota düşməzdən əvvəl tap.',res.read().decode())
        with self.client.open(self.base+'/samples/01_yoxlama.pdf') as res:self.assertEqual(res.read(),example(1))
    def test_block_conflict_and_missing_approval(self):
        for n,confirmed in [(1,True),(2,False)]:
            a=self.start(n)
            with self.assertRaises(HTTPError) as c:self.call('/export',{**a,'confirmed':confirmed,'format':'csv'})
            self.assertEqual(c.exception.code,400)
    def approve(self,a,**extra):
        return json.loads(self.call('/approve',{'id':a['id'],'doc':a['doc'],**extra}))
    def test_review_and_excel_csv(self):
        # The demo PDF intentionally omits the supplier tax ID; enter a synthetic test value
        # to exercise the human-correction -> revalidation -> approval -> export workflow.
        a=self.start(3);a['doc']['meta']['supplier_tax_id']='1234567891'
        self.assertTrue(json.loads(self.call('/check',a))['ready'])
        self.assertTrue(self.approve(a,reason='Sintetik demo məlumatı təsdiq edildi.')['approved'])
        csvbytes=self.call('/export',{**a,'confirmed':True,'format':'csv'})
        rows=list(csv.DictReader(io.StringIO(csvbytes.decode('utf-8-sig'))));self.assertEqual(len(rows),20)
        self.assertEqual(rows[-1]['LineNo'],'20')
        self.assertEqual(sum(Decimal(r['LineNet']) for r in rows),Decimal('720.70'))
        self.assertEqual(rows[-1]['InvoiceGrandTotal'],'720.70')
        self.assertEqual(rows[-1]['ReviewRequired'],'NO')
        self.assertEqual(len(a['check']['agents']),3)
        x=self.call('/export',{**a,'confirmed':True,'format':'xlsx'})
        with zipfile.ZipFile(io.BytesIO(x)) as z:self.assertIn('xl/worksheets/sheet2.xml',z.namelist());self.assertIn('xl/worksheets/sheet4.xml',z.namelist())
    def test_edit_note_and_revalidation(self):
        a=self.start(2);a['doc']['meta']['supplier_tax_id']='1234567891';a['doc']['rows'][0]['name']='Qoruyucu əlcək (cüt)'
        self.assertTrue(json.loads(self.call('/check',a))['ready'])
        with self.assertRaises(HTTPError):self.call('/export',{**a,'confirmed':True,'format':'csv'})
        # The reason is required when approving an edited document (server-side).
        with self.assertRaises(HTTPError):self.approve(a)
        self.assertTrue(self.approve(a,reason='Mənbədəki ölçü qeydini dəqiqləşdirdim.')['approved'])
        b=self.call('/export',{**a,'confirmed':True,'format':'xlsx'})
        from openpyxl import load_workbook
        wb=load_workbook(io.BytesIO(b),data_only=True)
        product_values=[str(c.value) for row in wb['Product Details'].iter_rows() for c in row if c.value is not None]
        self.assertIn('Qoruyucu əlcək (cüt)',product_values)
        a['doc']['rows'][0]['qty']='13'
        self.assertFalse(json.loads(self.call('/check',a))['ready'])
    def test_unchanged_source_after_edit(self):
        a=self.start(2);a['doc']['meta']['supplier_tax_id']='1234567891'
        self.assertTrue(json.loads(self.call('/check',a))['ready'])
        b=copy.deepcopy(a);b['doc']['meta']['total']='999'
        self.assertFalse(json.loads(self.call('/check',b))['ready'])
        self.assertTrue(json.loads(self.call('/check',a))['ready'])

if __name__=='__main__':unittest.main()
