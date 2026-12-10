import unittest, sqlite3
from datetime import datetime,date
from financial_reports import *
class Tests(unittest.TestCase):
    def setUp(self):
        self.c=sqlite3.connect(':memory:'); self.c.row_factory=sqlite3.Row
        self.c.executescript('''CREATE TABLE orders(id INTEGER,table_label TEXT,status TEXT,payment_status TEXT,total REAL,created_at TEXT); CREATE TABLE pos_invoices(id INTEGER,table_label TEXT,created_at TEXT,subtotal TEXT,discount_amount TEXT,tax_amount TEXT,grand_total TEXT,payment_method TEXT); CREATE TABLE pos_invoice_lines(invoice_id INTEGER,item_name TEXT,quantity INTEGER,line_total TEXT); INSERT INTO orders VALUES(1,'T01','SERVED','PAID',100,'2026-12-10T10:00:00'),(2,'T01','CANCELLED','UNPAID',50,'2026-12-10T11:00:00'); INSERT INTO pos_invoices VALUES(1,'T01','2026-12-10T10:00:00','100','10','5','95','Cash'),(2,'T01','2026-12-10T11:00:00','200','0','0','200','Razorpay TEST'); INSERT INTO pos_invoice_lines VALUES(1,'Pizza',1,'100'),(2,'Test food',2,'200');''');initialize(self.c)
    def tearDown(self): self.c.close()
    def test_calendar(self):
        n=datetime(2026,12,10);self.assertEqual(bounds({'period':'week'},now=n)[1:],('2026-12-07','2026-12-11'));self.assertEqual(bounds({'period':'month'},now=n)[1],'2026-12-01')
    def test_paid_and_test(self):
        d=collect(self.c,'2026-12-10','2026-12-11');m=d['metrics'];self.assertEqual(m['Payment receipts'],9500);self.assertEqual(m['Order value'],10000);self.assertEqual(m['Test payment value (excluded)'],20000);self.assertEqual(m['Estimated net profit / loss'],9000);self.assertEqual(d['dishes'],[('Pizza',1,10000)])
    def test_expenses(self):
        self.c.execute("INSERT INTO finance_expenses(expense_date,category,amount_cents,description,created_at,created_by) VALUES('2026-12-10','Food ingredients / COGS',3000,'cost','2026-12-10T10:01:00','owner')");self.assertEqual(collect(self.c,'2026-12-10','2026-12-11')['metrics']['Estimated net profit / loss'],6000);self.c.execute("UPDATE finance_expenses SET voided_at='now'");self.assertEqual(collect(self.c,'2026-12-10','2026-12-11')['metrics']['Estimated net profit / loss'],9000)
    def test_reset(self):
        self.assertEqual(collect(self.c,'2026-12-10T12:00:00','2026-12-11',True)['metrics']['Orders'],0);self.assertEqual(self.c.execute('SELECT COUNT(*) FROM orders').fetchone()[0],2)
    def test_validation(self):
        with self.assertRaises(ValueError): add_expense(self.c,{'category':'Rent','amount':'NaN','expense_date':date.today().isoformat()},'owner')
        with self.assertRaises(ValueError): bounds({'period':'custom','start':'bad','end':'bad'})
    def test_csv(self):
        self.assertEqual(safe('=1+1'),"'=1+1");self.assertIn('Payment receipts,95.0',csv_report(collect(self.c,'2026-12-10','2026-12-11'),'2026-12-10','2026-12-11'))
if __name__=='__main__': unittest.main()
