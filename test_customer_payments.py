import os, sqlite3, tempfile, unittest, time, sys, types
from pathlib import Path
from contextlib import contextmanager
from unittest.mock import patch
from flask import Flask
# Exercise real loyalty, billing and payment modules with mocked gateway.
import loyalty
import payments, billing, tracking
from customer_payments import register_customer_payments

class Checkout(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
  self.path=Path(self.tmp.name)/payments.TEST_DB
  env=patch.dict(os.environ,{'RESTAURANT_DB':str(self.path),'TT_CUSTOMER_PAYMENT_TEST':'1','PAYMENT_MODE':'test','RAZORPAY_KEY_ID':'rzp_test_mock','RAZORPAY_KEY_SECRET':'mocksecret'})
  env.start();self.addCleanup(env.stop)
  @contextmanager
  def db():
   c=sqlite3.connect(self.path);c.row_factory=sqlite3.Row;c.execute('PRAGMA foreign_keys=ON')
   try:
    with c:yield c
   finally:c.close()
  self.db=db
  self.app=Flask(__name__,template_folder=str(Path(__file__).resolve().parent / 'templates'));self.app.secret_key='mock'; self.app.testing=True
  # Real template, simplified base for isolated route test.
  from jinja2 import ChoiceLoader,DictLoader
  self.app.jinja_loader=ChoiceLoader([DictLoader({'base.html':'{% block content %}{% endblock %}'}),self.app.jinja_loader])
  with db() as c:
   c.executescript('''CREATE TABLE orders(id INTEGER PRIMARY KEY,table_label TEXT,status TEXT,payment_status TEXT,total REAL);CREATE TABLE order_items(id INTEGER PRIMARY KEY,order_id INTEGER,item_name TEXT,quantity INTEGER,unit_price REAL);INSERT INTO orders VALUES(1,'T01','SERVED','UNPAID',119);INSERT INTO order_items VALUES(1,1,'Brownie',1,119);''')
  billing.register_billing(self.app,db,lambda *roles:lambda f:f)
  tracking.register_tracking(self.app,db)
  with db() as c:
   loyalty.init(c);payments.initialize(c);c.execute('INSERT INTO customer_tracking VALUES(?,?,?)',(1,tracking._digest('A'*43),int(time.time())+3600))
  register_customer_payments(self.app,db);self.client=self.app.test_client();self.client.set_cookie(tracking.COOKIE,'A'*43)
  self.client.get('/customer/pay/1')
  with self.client.session_transaction() as s:self.csrf=s['tt_customer_pay_csrf']
  self.link=None;self.creates=0;self.paid=False
  def api(method,path,data=None):
   if method=='POST' and path=='payment_links':
    self.creates+=1;self.link=dict(id='plink_TEST',short_url='https://rzp.io/i/test',reference_id=data['reference_id'],currency='INR',amount=data['amount'],accept_partial=False,status='created',amount_paid=0,payments=[]);return self.link
   if path.startswith('payment_links/'):
    if self.paid:self.link.update(status='paid',amount_paid=self.link['amount'],payments=[{'payment_id':'pay_TEST'}])
    return self.link
   if path=='payments/pay_TEST':return dict(id='pay_TEST',status='captured',captured=True,currency='INR',amount=self.link['amount'],amount_refunded=0)
   raise AssertionError(path)
  m=patch.object(payments,'api',side_effect=api);m.start();self.addCleanup(m.stop)
 def post(self,action='create',amount='119.00',csrf=None):
  with self.client.session_transaction() as s: quote=s.get('tt_customer_quote',{}).get('signature','')
  return self.client.post('/customer/pay/1',data={'action':action,'amount':amount,'quote':quote,'csrf':self.csrf if csrf is None else csrf})
 def test_ownership(self):self.assertEqual(self.app.test_client().get('/customer/pay/1').status_code,404)
 def test_production_disabled(self):self.app.config['TT_PRODUCTION']=True;self.assertEqual(self.client.get('/customer/pay/1').status_code,404)
 def test_bad_amount(self):self.assertIn(b'Amount changed',self.post(amount='1.00').data);self.assertEqual(self.creates,0)
 def test_csrf(self):self.assertEqual(self.post(csrf='bad').status_code,403)
 def test_unserved(self):
  with self.db() as c:c.execute("UPDATE orders SET status='NEW'")
  self.assertEqual(self.post().status_code,303);self.assertEqual(self.creates,1)
  self.paid=True;self.assertEqual(self.post('verify').status_code,303)
  with self.db() as c:
   self.assertEqual(tuple(c.execute('SELECT status,payment_status FROM orders').fetchone()),('NEW','PAID'))
   self.assertEqual(c.execute('SELECT count(*) FROM pos_invoices').fetchone()[0],1)
   with self.assertRaises(sqlite3.IntegrityError):c.execute("UPDATE orders SET status='CANCELLED'")
   for status in ('PREPARING','READY','SERVED'):c.execute('UPDATE orders SET status=?',(status,))
 def test_pending_kitchen_progress(self):
  with self.db() as c:c.execute("UPDATE orders SET status='NEW'")
  self.assertEqual(self.post().status_code,303)
  with self.db() as c:
   with self.assertRaises(sqlite3.IntegrityError):c.execute("UPDATE orders SET status='CANCELLED'")
   with self.assertRaises(sqlite3.IntegrityError):c.execute("UPDATE orders SET payment_status='PAID'")
   for status in ('PREPARING','READY','SERVED'):c.execute('UPDATE orders SET status=?',(status,))
  self.paid=True;self.assertEqual(self.post('verify').status_code,303)
  self.assertEqual(self.client.get('/customer/pay/1').headers['X-TT-Payment-State'],'paid')
 def test_cancelled_cannot_create(self):
  with self.db() as c:c.execute("UPDATE orders SET status='CANCELLED'")
  self.assertIn(b'Only active',self.post().data);self.assertEqual(self.creates,0)
 def test_auto_verification_state(self):
  self.assertEqual(self.client.get('/customer/pay/1').headers['X-TT-Payment-State'],'idle')
  self.assertEqual(self.post().status_code,303)
  self.assertEqual(self.client.get('/customer/pay/1').headers['X-TT-Payment-State'],'pending')
  self.paid=True
  response=self.client.post('/customer/pay/1',data={'action':'verify','csrf':self.csrf},follow_redirects=True)
  self.assertEqual(response.headers['X-TT-Payment-State'],'paid')
 def test_wrong_gateway_amount(self):
  self.assertEqual(self.post().status_code,303)
  self.link['amount']=100
  self.assertIn(b'Gateway details do not match',self.post('verify').data)
  with self.db() as c:self.assertTrue(payments.locked(c,1));self.assertEqual(c.execute('SELECT count(*) FROM pos_invoices').fetchone()[0],0)
 def test_success_and_replay(self):
  self.assertEqual(self.post().status_code,303);self.assertEqual(self.post().status_code,303);self.assertEqual(self.creates,1)
  with self.db() as c:self.assertTrue(payments.locked(c,1));self.assertEqual(c.execute('SELECT payment_status FROM orders').fetchone()[0],'UNPAID')
  self.paid=True;self.assertEqual(self.post('verify').status_code,303);self.assertEqual(self.post('verify').status_code,303)
  with self.db() as c:
   self.assertEqual(c.execute('SELECT payment_status FROM orders').fetchone()[0],'PAID');self.assertEqual(c.execute('SELECT count(*) FROM pos_invoices').fetchone()[0],1);self.assertFalse(payments.locked(c,1))
 def test_wrong_database(self):
  with patch.dict(os.environ,{'RESTAURANT_DB':str(self.path.parent/'restaurant.db')}):self.assertEqual(self.client.get('/customer/pay/1').status_code,404)
 def test_uncertain_create(self):
  with patch.object(payments,'api',side_effect=payments.PaymentError('Network uncertain')):self.assertIn(b'Network uncertain',self.post().data)
  with self.db() as c:self.assertTrue(payments.locked(c,1));self.assertEqual(c.execute('SELECT payment_status FROM orders').fetchone()[0],'UNPAID')
 def test_policy_and_rewards(self):
  with self.db() as c:
   c.execute("UPDATE billing_policy SET enabled=1,discount='10.00',tax='5.00'")
   c.execute('INSERT INTO loyalty_members(phone,code_hash,points) VALUES(?,?,?)',('9876543210',loyalty.digest('B'*24),100))
  r=self.client.post('/customer/pay/1',data={'action':'preview','csrf':self.csrf,'loyalty_code':'B'*24,'loyalty_points':'50'},follow_redirects=True)
  self.assertIn(b'107.21',r.data)
  self.assertEqual(self.post(amount='107.21').status_code,303)
  with self.db() as c:
   self.assertEqual(c.execute('SELECT points FROM loyalty_holds').fetchone()[0],50)
   m=c.execute('SELECT * FROM loyalty_members').fetchone()
   self.assertEqual(loyalty.available_points(c,m),50)
   with self.assertRaises(ValueError):loyalty.prepare_reward(c,{'loyalty_code':'B'*24,'loyalty_points':'100'},119)
   c.execute('UPDATE loyalty_rules SET earn_step=1')
  self.paid=True;self.assertEqual(self.post('verify').status_code,303)
  with self.db() as c:
   self.assertEqual(c.execute('SELECT grand_total FROM pos_invoices').fetchone()[0],'107.21')
   self.assertEqual(c.execute('SELECT points FROM loyalty_members').fetchone()[0],60)
   self.assertEqual(c.execute('SELECT count(*) FROM loyalty_holds').fetchone()[0],0)
   self.assertEqual(tuple(c.execute('SELECT earned,redeemed FROM loyalty_ledger').fetchone()),(10,50))
 def test_changed_policy_rejected(self):
  with self.db() as c:c.execute("UPDATE billing_policy SET enabled=1,tax='5.00'")
  self.assertIn(b'Amount changed',self.post().data);self.assertEqual(self.creates,0)
 def test_hold_released_on_terminal(self):
  with self.db() as c:c.execute('INSERT INTO loyalty_members(phone,code_hash,points) VALUES(?,?,?)',('9876543210',loyalty.digest('B'*24),100))
  self.client.post('/customer/pay/1',data={'action':'preview','csrf':self.csrf,'loyalty_code':'B'*24,'loyalty_points':'50'},follow_redirects=True)
  self.assertEqual(self.post(amount='114.00').status_code,303)
  self.link.update(status='expired')
  self.assertEqual(self.post('verify').status_code,303)
  with self.db() as c:
   self.assertEqual(c.execute('SELECT count(*) FROM loyalty_holds').fetchone()[0],0)
   self.assertEqual(c.execute('SELECT points FROM loyalty_members').fetchone()[0],100)
 def group(self, oid=2, table='T01', status='NEW', paid='UNPAID', browser='A'*43, scope='scope-a', expires=None, total=99):
  with self.db() as c:
   c.execute('CREATE TABLE IF NOT EXISTS order_request_keys(request_key TEXT PRIMARY KEY,scope_hash TEXT NOT NULL,payload_hash TEXT NOT NULL,order_id INTEGER NOT NULL UNIQUE REFERENCES orders(id),total REAL NOT NULL)')
   c.execute('INSERT OR IGNORE INTO order_request_keys VALUES(?,?,?,?,?)',('key1','scope-a','payload1',1,119))
   c.execute('INSERT INTO orders VALUES(?,?,?,?,?)',(oid,table,status,paid,total))
   c.execute('INSERT INTO order_items VALUES(?,?,?,?,?)',(oid,oid,'Coffee',1,total))
   c.execute('INSERT INTO order_request_keys VALUES(?,?,?,?,?)',('key'+str(oid),scope,'payload',oid,total))
   c.execute('INSERT INTO customer_tracking VALUES(?,?,?)',(oid,tracking._digest(browser),expires if expires is not None else int(time.time())+3600))
 def full_post(self,action='create',amount='218.00',oid=1):
  with self.client.session_transaction() as s: quote=s.get('tt_customer_quote',{}).get('signature','')
  return self.client.post('/customer/pay/'+str(oid)+'?full=1',data={'action':action,'amount':amount,'quote':quote,'csrf':self.csrf})
 def test_combined_one_receipt_and_replay(self):
  self.group()
  r=self.client.get('/customer/pay/1?full=1');self.assertIn(b'218.00',r.data)
  self.assertEqual(self.full_post().status_code,303)
  self.assertEqual(self.full_post().status_code,303);self.assertEqual(self.creates,1)
  with self.db() as c:self.assertEqual(c.execute('SELECT count(*) FROM rz_test_locks').fetchone()[0],2)
  self.paid=True
  self.assertEqual(self.full_post('verify',oid=2).status_code,303)
  self.assertEqual(self.full_post('verify').status_code,303)
  with self.db() as c:
   self.assertEqual(c.execute("SELECT count(*) FROM orders WHERE payment_status='PAID'").fetchone()[0],2)
   self.assertEqual(c.execute('SELECT count(*) FROM pos_invoices').fetchone()[0],1)
   self.assertEqual(c.execute('SELECT count(*) FROM pos_invoice_orders').fetchone()[0],2)
   self.assertEqual(c.execute('SELECT count(*) FROM rz_test_locks').fetchone()[0],0)
  self.assertIn(b'218.00',self.client.get('/customer/pay/2').data)
 def test_combined_excludes_other_browser_scope_table_paid_cancelled_expired(self):
  self.group();self.group(3,browser='C'*43);self.group(4,scope='other');self.group(5,table='T02');self.group(6,paid='PAID');self.group(7,status='CANCELLED');self.group(8,expires=1)
  self.client.get('/customer/pay/1?full=1');self.assertEqual(self.full_post().status_code,303)
  with self.db() as c:self.assertEqual([x[0] for x in c.execute('SELECT order_id FROM rz_test_locks ORDER BY order_id')],[1,2])
 def test_combined_changed_orders_rejected(self):
  self.group();self.client.get('/customer/pay/1?full=1');self.group(3)
  self.assertIn(b'Amount changed',self.full_post().data);self.assertEqual(self.creates,0)
 def test_combined_pending_single_blocks_new_checkout(self):
  self.group();self.client.get('/customer/pay/2')
  with self.client.session_transaction() as s: quote=s['tt_customer_quote']['signature']
  self.assertEqual(self.client.post('/customer/pay/2',data={'action':'create','amount':'99.00','quote':quote,'csrf':self.csrf}).status_code,303)
  self.assertIn(b'already pending',self.client.get('/customer/pay/1?full=1').data);self.assertEqual(self.creates,1)
 def test_combined_rewards_and_policy(self):
  self.group()
  with self.db() as c:
   c.execute("UPDATE billing_policy SET enabled=1,discount='10.00',tax='5.00'")
   c.execute('INSERT INTO loyalty_members(phone,code_hash,points) VALUES(?,?,?)',('9876543210',loyalty.digest('B'*24),100))
  r=self.client.post('/customer/pay/1?full=1',data={'action':'preview','csrf':self.csrf,'loyalty_code':'B'*24,'loyalty_points':'50'},follow_redirects=True)
  self.assertIn(b'200.76',r.data);self.assertEqual(self.full_post(amount='200.76').status_code,303)
  self.paid=True;self.assertEqual(self.full_post('verify').status_code,303)
  with self.db() as c:
   self.assertEqual(c.execute('SELECT grand_total FROM pos_invoices').fetchone()[0],'200.76')
   self.assertEqual(tuple(c.execute('SELECT earned,redeemed FROM loyalty_ledger').fetchone()),(19,50))
   self.assertEqual(c.execute('SELECT count(*) FROM loyalty_holds').fetchone()[0],0)
 def test_combined_expired_releases_all_locks(self):
  self.group();self.client.get('/customer/pay/1?full=1');self.assertEqual(self.full_post().status_code,303)
  self.link.update(status='expired');self.assertEqual(self.full_post('verify').status_code,303)
  with self.db() as c:self.assertEqual(c.execute('SELECT count(*) FROM rz_test_locks').fetchone()[0],0)
 def test_combined_receipt_privacy_after_tracking_expiry(self):
  self.group();self.client.get('/customer/pay/1?full=1');self.assertEqual(self.full_post().status_code,303)
  self.paid=True;self.assertEqual(self.full_post('verify').status_code,303)
  with self.db() as c:c.execute('UPDATE customer_tracking SET expires_at=1 WHERE order_id=2')
  self.assertNotIn(b'218.00',self.client.get('/customer/pay/1').data)
 def test_combined_old_orders_stay_single(self):
  r=self.client.get('/customer/pay/1?full=1');self.assertIn(b'119.00',r.data)
  self.assertEqual(self.full_post(amount='119.00').status_code,303)
  with self.db() as c:self.assertEqual(c.execute('SELECT count(*) FROM rz_test_locks').fetchone()[0],1)
 def webhook(self,event='payment_link.paid',bad=False,client=None):
  import hashlib,hmac,json
  secret='mock-webhook-secret-distinct-from-api-key-123456789'
  raw=json.dumps({'event':event,'payload':{'payment_link':{'entity':{'id':self.link['id'],'reference_id':self.link['reference_id']}}}}).encode()
  sig=hmac.new(secret.encode(),raw,hashlib.sha256).hexdigest()
  with patch.dict(os.environ,{'TT_RAZORPAY_WEBHOOK_TEST':'1','RAZORPAY_TEST_WEBHOOK_SECRET':secret}):
   return (client or self.app.test_client()).post('/webhooks/razorpay/test',data=raw,content_type='application/json',headers={'X-Razorpay-Signature':('0'*64 if bad else sig)})
 def test_webhook_paid_without_browser_and_replay(self):
  self.group();self.client.get('/customer/pay/1?full=1');self.assertEqual(self.full_post().status_code,303)
  self.paid=True
  with self.db() as c:c.execute('DELETE FROM customer_tracking')
  self.assertEqual(self.webhook().status_code,204);self.assertEqual(self.webhook().status_code,204)
  with self.db() as c:
   self.assertEqual(c.execute('SELECT count(*) FROM orders WHERE payment_status="PAID"').fetchone()[0],2)
   self.assertEqual(c.execute('SELECT count(*) FROM pos_invoices').fetchone()[0],1)
   self.assertEqual(c.execute('SELECT count(*) FROM rz_test_locks').fetchone()[0],0)
 def test_webhook_bad_signature(self):
  self.assertEqual(self.post().status_code,303);self.paid=True
  self.assertEqual(self.webhook(bad=True).status_code,403)
  with self.db() as c:self.assertTrue(payments.locked(c,1))
 def test_webhook_disabled_production(self):
  self.assertEqual(self.post().status_code,303);self.app.config['TT_PRODUCTION']=True
  self.assertEqual(self.webhook().status_code,404)
 def test_webhook_disabled_default(self):
  with patch.dict(os.environ,{'TT_RAZORPAY_WEBHOOK_TEST':'0'}):
   self.assertEqual(self.app.test_client().post('/webhooks/razorpay/test').status_code,404)
 def test_webhook_unconfirmed_retry(self):
  self.assertEqual(self.post().status_code,303)
  self.assertEqual(self.webhook().status_code,503)
  with self.db() as c:self.assertTrue(payments.locked(c,1))
 def test_webhook_amount_mismatch(self):
  self.assertEqual(self.post().status_code,303);self.paid=True;self.link['amount']=100
  self.assertEqual(self.webhook().status_code,503)
  with self.db() as c:self.assertTrue(payments.locked(c,1));self.assertEqual(c.execute('SELECT count(*) FROM pos_invoices').fetchone()[0],0)
 def test_webhook_expiry_releases_combined_holds(self):
  self.group();self.client.get('/customer/pay/1?full=1');self.assertEqual(self.full_post().status_code,303)
  self.link.update(status='expired');self.assertEqual(self.webhook('payment_link.expired').status_code,204)
  with self.db() as c:self.assertEqual(c.execute('SELECT count(*) FROM rz_test_locks').fetchone()[0],0)
 def test_webhook_wrong_database(self):
  self.assertEqual(self.post().status_code,303)
  with patch.dict(os.environ,{'RESTAURANT_DB':str(self.path.parent/'restaurant.db')}):self.assertEqual(self.webhook().status_code,404)
if __name__=='__main__':unittest.main(verbosity=2)
