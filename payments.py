"""Local TEST ONLY Razorpay hosted payment links for Table & Thyme."""
import base64, io, json, os, re, secrets, sqlite3, time
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlparse
import requests
import qrcode
from dotenv import load_dotenv
from flask import abort, redirect, render_template, request, session, url_for
from billing import amount, percent, totals, enforce_policy
from loyalty import prepare_reward, record_reward, settle_reserved_reward

TEST_DB = 'restaurant_payment_test.db'
API = 'https://api.razorpay.com/v1/'

class PaymentError(ValueError): pass

def hosted_demo_database(c):
    if os.environ.get('TT_HOSTED_PAYMENT_DEMO') != '1':
        return False

    if os.environ.get('TT_ENV', '').strip().lower() != 'production':
        return False

    if os.environ.get('PAYMENT_MODE') != 'test':
        return False

    configured = os.environ.get('TT_HOSTED_PAYMENT_DEMO_DB', '')
    active = os.environ.get('RESTAURANT_DB', '')

    if not configured or not active:
        return False

    target = Path(configured)

    if not target.is_absolute() or target.name != 'restaurant.db':
        return False

    row = c.execute('PRAGMA database_list').fetchone()

    if not row or not row[2]:
        return False

    return (
        target.resolve() == Path(active).resolve()
        == Path(row[2]).resolve()
    )


def test_database(c):
    row = c.execute('PRAGMA database_list').fetchone()

    local = bool(
        row and row[2]
        and Path(row[2]).name == TEST_DB
        and os.environ.get('RESTAURANT_DB')
        and Path(os.environ['RESTAURANT_DB']).resolve()
            == Path(row[2]).resolve()
    )

    return local or hosted_demo_database(c)


def locked(c, oid):
    if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='rz_test_locks'").fetchone(): return False
    return bool(c.execute('SELECT 1 FROM rz_test_locks WHERE order_id=?',(oid,)).fetchone())

def initialize(c):
    c.executescript('''
    BEGIN IMMEDIATE;
    CREATE TABLE IF NOT EXISTS rz_test_links(
      ref TEXT PRIMARY KEY, gateway_id TEXT UNIQUE NOT NULL, short_url TEXT NOT NULL,
      table_label TEXT NOT NULL, created_at TEXT NOT NULL, cashier TEXT NOT NULL,
      snapshot TEXT NOT NULL, subtotal TEXT NOT NULL, discount_rate TEXT NOT NULL,
      discount_amount TEXT NOT NULL, tax_rate TEXT NOT NULL, tax_amount TEXT NOT NULL,
      grand_total TEXT NOT NULL, member_id INTEGER REFERENCES loyalty_members(id),
      state TEXT NOT NULL DEFAULT 'PENDING', payment_id TEXT UNIQUE,
      invoice_id INTEGER UNIQUE REFERENCES pos_invoices(id));
    CREATE TABLE IF NOT EXISTS rz_test_locks(
      order_id INTEGER PRIMARY KEY REFERENCES orders(id), ref TEXT NOT NULL REFERENCES rz_test_links(ref));
    CREATE TRIGGER IF NOT EXISTS rz_test_block_manual_invoice BEFORE INSERT ON pos_invoice_orders
      WHEN EXISTS(SELECT 1 FROM rz_test_locks WHERE order_id=NEW.order_id)
      BEGIN SELECT RAISE(ABORT,'Order has pending online payment'); END;
    DROP TRIGGER IF EXISTS rz_test_block_order_update;
    CREATE TRIGGER rz_test_block_order_update BEFORE UPDATE OF payment_status,status ON orders
      WHEN (NEW.payment_status!=OLD.payment_status OR NEW.status!=OLD.status)
        AND EXISTS(SELECT 1 FROM rz_test_locks WHERE order_id=OLD.id)
        AND NOT (NEW.payment_status=OLD.payment_status AND EXISTS(
          SELECT 1 FROM rz_test_locks k JOIN rz_test_links l ON l.ref=k.ref
          WHERE k.order_id=OLD.id AND substr(l.ref,1,8)='ttguest_' AND l.state='PENDING')
          AND ((OLD.status='NEW' AND NEW.status='PREPARING') OR
               (OLD.status='PREPARING' AND NEW.status='READY') OR
               (OLD.status='READY' AND NEW.status='SERVED')))
      BEGIN SELECT RAISE(ABORT,'Order has pending online payment'); END;
    CREATE TRIGGER IF NOT EXISTS rz_test_block_paid_guest_cancel BEFORE UPDATE OF status ON orders
      WHEN NEW.status='CANCELLED' AND OLD.status!='CANCELLED' AND EXISTS(
        SELECT 1 FROM pos_invoice_orders p JOIN rz_test_links l ON l.invoice_id=p.invoice_id
        WHERE p.order_id=OLD.id AND substr(l.ref,1,8)='ttguest_' AND l.state='PAID')
      BEGIN SELECT RAISE(ABORT,'Paid test order requires refund review'); END;
    CREATE TRIGGER IF NOT EXISTS rz_release_reward_hold AFTER UPDATE OF state ON rz_test_links
      WHEN NEW.state IN ('PAID','CANCELLED','EXPIRED')
      BEGIN DELETE FROM loyalty_holds WHERE ref=NEW.ref; END;
    COMMIT;
    ''')

def credentials():
    k=os.environ.get('RAZORPAY_KEY_ID',''); s=os.environ.get('RAZORPAY_KEY_SECRET','')
    if os.environ.get('PAYMENT_MODE')!='test' or not k.startswith('rzp_test_') or not s:
        raise PaymentError('Test credentials required. Live keys are deliberately blocked.')
    return k,s

def api(method,path,data=None):
    try:
        r=requests.request(method,API+path,auth=credentials(),json=data,timeout=(5,12),allow_redirects=False)
        if not 200<=r.status_code<300: raise PaymentError('Razorpay rejected the request (HTTP '+str(r.status_code)+'). Check the Test dashboard.')
        result=r.json()
        if not isinstance(result,dict): raise PaymentError('Unexpected Razorpay response.')
        return result
    except requests.RequestException as e: raise PaymentError('Razorpay connection uncertain. Check the Test dashboard before retrying.') from e
    except (TypeError, json.JSONDecodeError) as e: raise PaymentError('Unexpected Razorpay response.') from e

def eligible(c,table):
    ids=[r['id'] for r in c.execute("""SELECT id FROM orders WHERE table_label=? AND status='SERVED' AND payment_status='UNPAID'
      AND NOT EXISTS(SELECT 1 FROM pos_invoice_orders p WHERE p.order_id=orders.id)
      AND NOT EXISTS(SELECT 1 FROM rz_test_locks l WHERE l.order_id=orders.id) ORDER BY id""",(table,))]
    lines=[]
    for oid in ids:
        lines.extend(dict(r) for r in c.execute('SELECT order_id,item_name,quantity,unit_price FROM order_items WHERE order_id=? ORDER BY id',(oid,)))
    return ids,lines

def valid_url(url):
    p=urlparse(url)
    return p.scheme=='https' and p.hostname in ('rzp.io','razorpay.com','www.razorpay.com','pay.razorpay.com') and not p.username and not p.password

def check_link(row,link):
    if (link.get('id')!=row['gateway_id'] or link.get('reference_id')!=row['ref'] or link.get('currency')!='INR'
        or link.get('amount')!=int(Decimal(row['grand_total'])*100) or link.get('accept_partial') is not False):
        raise PaymentError('Gateway details do not match the saved bill. Keep the order locked and investigate.')

def captured_id(row,link,fetch):
    check_link(row,link)
    if link.get('status')!='paid': return None
    expected=int(Decimal(row['grand_total'])*100)
    entries=link.get('payments') or []
    if link.get('amount_paid')!=expected or len(entries)!=1: raise PaymentError('Unexpected payment amount/count. Review in Razorpay.')
    pid=entries[0].get('payment_id','')
    if not re.fullmatch(r'pay_[A-Za-z0-9]+',pid): raise PaymentError('Missing valid payment reference.')
    payment=fetch(pid)
    if (payment.get('id')!=pid or payment.get('status')!='captured' or payment.get('captured') is not True
        or payment.get('currency')!='INR' or payment.get('amount')!=expected or payment.get('amount_refunded')!=0):
        raise PaymentError('Payment not fully captured, refunded or amount mismatch. No receipt recorded.')
    return pid

def settle(c,row,pid):
    snap=json.loads(row['snapshot']); ids=snap['ids']; lines=snap['lines']
    for oid in ids:
        r=c.execute('SELECT table_label,status,payment_status FROM orders WHERE id=?',(oid,)).fetchone()
        allowed_status = ('NEW','PREPARING','READY','SERVED') if row['ref'].startswith('ttguest_') else ('SERVED',)
        if not r or r['table_label']!=row['table_label'] or r['status'] not in allowed_status or r['payment_status']!='UNPAID' or not c.execute('SELECT 1 FROM rz_test_locks WHERE order_id=? AND ref=?',(oid,row['ref'])).fetchone():
            raise PaymentError('Order changed. Keep payment locked and reconcile manually.')
        if c.execute('SELECT 1 FROM pos_invoice_orders WHERE order_id=?',(oid,)).fetchone(): raise PaymentError('Order already billed. Investigate.')
    current=[]
    for oid in ids: current.extend(dict(x) for x in c.execute('SELECT order_id,item_name,quantity,unit_price FROM order_items WHERE order_id=? ORDER BY id',(oid,)))
    if current!=lines: raise PaymentError('Order items changed. Investigate before recording.')
    # Release only within the SAME transaction that inserts the invoice.
    c.execute('DELETE FROM rz_test_locks WHERE ref=?',(row['ref'],))
    iid=c.execute('''INSERT INTO pos_invoices(table_label,created_at,subtotal,discount_rate,discount_amount,tax_rate,tax_amount,grand_total,payment_method,cashier)
      VALUES(?,?,?,?,?,?,?,?,?,?)''',(row['table_label'],datetime.now().isoformat(timespec='seconds'),row['subtotal'],row['discount_rate'],row['discount_amount'],row['tax_rate'],row['tax_amount'],row['grand_total'],'Razorpay TEST',row['cashier'])).lastrowid
    c.executemany('INSERT INTO pos_invoice_orders VALUES(?,?)',[(iid,i) for i in ids])
    c.executemany('INSERT INTO pos_invoice_lines(invoice_id,order_id,item_name,quantity,unit_price,line_total) VALUES(?,?,?,?,?,?)',[(iid,r['order_id'],r['item_name'],r['quantity'],str(amount(r['unit_price'])),str(amount(r['unit_price'])*r['quantity'])) for r in lines])
    c.executemany("UPDATE orders SET payment_status='PAID' WHERE id=?",[(i,) for i in ids])
    if row['member_id'] is not None:
        m=c.execute('SELECT * FROM loyalty_members WHERE id=?',(row['member_id'],)).fetchone()
        if not m: raise PaymentError('Membership missing. Reconcile before recording.')
        if snap.get('reward_reserved'):
            settle_reserved_reward(c,iid,row['ref'],row['member_id'])
        else:
            record_reward(c,iid,m,0,Decimal('0.00'),Decimal(row['subtotal'])-Decimal(row['discount_amount']))
    c.execute("UPDATE rz_test_links SET state='PAID',payment_id=?,invoice_id=? WHERE ref=?",(pid,iid,row['ref']))
    return iid

def qr_data(url):
    img=qrcode.make(url); out=io.BytesIO(); img.save(out,format='PNG')
    return 'data:image/png;base64,'+base64.b64encode(out.getvalue()).decode('ascii')

def register_payments(app,db,login_required):
    load_dotenv(Path(__file__).with_name('.env'),override=False)
    with db() as c:
        if test_database(c): initialize(c)
    def require_test(c):
        if not test_database(c): raise PaymentError('Start the app with the dedicated payment-test database first.')
        credentials()
    def check_csrf():
        token=session.get('rz_test_csrf','')
        if not token or not secrets.compare_digest(token,request.form.get('rz_csrf',request.form.get('csrf',''))): abort(403)
    # BILLING_INLINE_TEST_V1
    @app.context_processor
    def inline_billing_context():
        if request.endpoint != 'billing_page':
            return {}
        result = dict(inline_test_enabled=False, inline_pending=[], inline_other_pending=[], inline_problem='', inline_token='')
        with db() as c:
            if not test_database(c):
                return result
            result['inline_token'] = session.setdefault('rz_test_csrf', secrets.token_urlsafe(32))
            tables = c.execute('SELECT label FROM tables ORDER BY id').fetchall()
            table = request.args.get('table') or (tables[0]['label'] if tables else '')
            try:
                credentials()
                result['inline_test_enabled'] = True
            except PaymentError as e:
                result['inline_problem'] = str(e)
            for row in c.execute("SELECT * FROM rz_test_links WHERE state='PENDING' ORDER BY created_at DESC"):
                r = dict(row)
                if valid_url(r['short_url']):
                    r['qr'] = qr_data(r['short_url'])
                result['inline_pending' if r['table_label'] == table else 'inline_other_pending'].append(r)
        return result

    def payment_return(**kw):
        endpoint = 'billing_page' if request.form.get('inline_billing') == 'yes' else 'payments_page'
        return url_for(endpoint, **kw)

    @app.get('/payments')
    @login_required('owner','cashier')
    def payments_page():
        token=session.setdefault('rz_test_csrf',secrets.token_urlsafe(32)); enabled=False; tables=[]; ids=[]; lines=[]; links=[]; table=''; sub=Decimal('0.00'); problem=request.args.get('error','')
        with db() as c:
            try:
                require_test(c); enabled=True
                tables=c.execute('SELECT label FROM tables ORDER BY id').fetchall()
                table=request.args.get('table') or (tables[0]['label'] if tables else '')
                if table and table not in [r['label'] for r in tables]: abort(404)
                ids,lines=eligible(c,table); sub=totals(lines,Decimal(0),Decimal(0))[0]
                # Never hide pending links behind a history limit.
                links=[dict(r) for r in c.execute("SELECT * FROM rz_test_links ORDER BY (state='PENDING') DESC,created_at DESC")]
                for r in links:
                    if r['state']=='PENDING' and valid_url(r['short_url']): r['qr']=qr_data(r['short_url'])
            except PaymentError as e: problem=str(e)
        return render_template('payments.html',enabled=enabled,tables=tables,table=table,ids=ids,lines=lines,sub=sub,links=links,token=token,problem=problem,notice=request.args.get('notice',''))
    @app.post('/payments/create')
    @login_required('owner','cashier')
    def payments_create():
        check_csrf(); table=request.form.get('table','')
        try:
            disc=percent(request.form.get('discount','0')); tax=percent(request.form.get('tax','0'))
            with db() as c:
                require_test(c); c.execute('BEGIN IMMEDIATE')
                enforce_policy(c,disc,tax)
                ids,lines=eligible(c,table)
                if not ids or set(ids)!={r['order_id'] for r in lines} or request.form.get('order_ids')!=','.join(map(str,ids)): raise PaymentError('Orders changed. Reload and review the bill.')
                sub,reduction,gst,grand=totals(lines,disc,tax)
                if request.form.get('preview')!=str(grand): raise PaymentError('Total changed. Review the current amount.')
                if grand<1: raise PaymentError('Online payment requires at least ₹1. Use offline billing instead.')
                if request.form.get('loyalty_points','0')!='0': raise PaymentError('Online test checkout does not redeem points.')
                member,rd,pts=prepare_reward(c,request.form,sub-reduction)
                if rd or pts: raise PaymentError('Online test checkout does not redeem points.')
                ref='tttest_'+secrets.token_hex(12); expected=int(grand*100)
                data={'amount':expected,'currency':'INR','accept_partial':False,'expire_by':int(time.time())+3600,'reference_id':ref,'description':'Table & Thyme TEST bill '+table,'notify':{'sms':False,'email':False},'reminder_enable':False}
                link=api('POST','payment_links',data)
                gid=link.get('id',''); url=link.get('short_url','')
                if not re.fullmatch(r'plink_[A-Za-z0-9]+',gid) or not valid_url(url): raise PaymentError('Invalid gateway link. Check Test dashboard.')
                check_link({'gateway_id':gid,'ref':ref,'grand_total':str(grand)},link)
                if link.get('status')!='created' or link.get('amount_paid')!=0: raise PaymentError('Unexpected new link state.')
                c.execute('''INSERT INTO rz_test_links(ref,gateway_id,short_url,table_label,created_at,cashier,snapshot,subtotal,discount_rate,discount_amount,tax_rate,tax_amount,grand_total,member_id)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',(ref,gid,url,table,datetime.now().isoformat(timespec='seconds'),str(session['user']),json.dumps({'ids':ids,'lines':lines}),str(sub),str(disc),str(reduction),str(tax),str(gst),str(grand),member['id'] if member else None))
                c.executemany('INSERT INTO rz_test_locks VALUES(?,?)',[(i,ref) for i in ids])
            return redirect(payment_return(table=table,notice='Test link created. Open or scan it; then verify payment here.'))
        except (ValueError,sqlite3.IntegrityError) as e: return redirect(payment_return(table=table,error=str(e)))
    @app.post('/payments/<ref>/check')
    @login_required('owner','cashier')
    def payments_check(ref):
        check_csrf(); table=''
        try:
            with db() as c:
                require_test(c); row=c.execute('SELECT * FROM rz_test_links WHERE ref=?',(ref,)).fetchone()
                if not row: abort(404)
                table=row['table_label']
                if row['state']=='PAID': return redirect(url_for('billing_invoice',invoice_id=row['invoice_id']))
                if row['state']!='PENDING': return redirect(payment_return(table=table,notice='Link is already closed.'))
                gid=row['gateway_id']
            # Do not hold the write transaction during verification network calls.
            link=api('GET','payment_links/'+gid); check_link(row,link)
            if request.form.get('action')=='cancel' and link.get('status')=='created' and link.get('amount_paid')==0:
                api('POST','payment_links/'+gid+'/cancel'); link=api('GET','payment_links/'+gid); check_link(row,link)
            pid=captured_id(row,link,lambda p: api('GET','payments/'+p))
            terminal=link.get('status') in ('cancelled','expired') and link.get('amount_paid')==0 and not link.get('payments')
            if not pid and not terminal: return redirect(payment_return(table=table,notice='Not captured yet. Orders remain locked. Retry verification after payment.'))
            with db() as c:
                c.execute('BEGIN IMMEDIATE'); fresh=c.execute('SELECT * FROM rz_test_links WHERE ref=?',(ref,)).fetchone()
                if fresh['state']=='PAID': return redirect(url_for('billing_invoice',invoice_id=fresh['invoice_id']))
                if fresh['state']!='PENDING': raise PaymentError('Link already closed; review payment history.')
                if pid: iid=settle(c,fresh,pid)
                else:
                    c.execute('DELETE FROM rz_test_locks WHERE ref=?',(ref,)); c.execute('UPDATE rz_test_links SET state=? WHERE ref=?',(link['status'].upper(),ref))
            if pid: return redirect(url_for('billing_invoice',invoice_id=iid))
            return redirect(payment_return(table=table,notice='Gateway confirmed link closed without payment. Offline billing available again.'))
        except (ValueError,sqlite3.IntegrityError) as e: return redirect(payment_return(table=table,error=str(e)))
