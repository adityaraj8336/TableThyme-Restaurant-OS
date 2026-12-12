"""Customer-owned Razorpay test checkout. Never enabled on the public production DB."""
import json
import hashlib
import os
import re
import secrets
import sqlite3
import time
from datetime import datetime
from decimal import Decimal
from urllib.parse import urlencode

from flask import abort, render_template, request, session, redirect, url_for, make_response
from billing import totals, amount, percent, billing_policy
from loyalty import prepare_reward, reward_for_member, rules
from tracking import _token, _digest
import payments as gateway


def register_customer_payments(app, db):
    from customer_payment_webhook import register_test_webhook
    register_test_webhook(app, db)
    def enabled(c):
        if os.environ.get('TT_CUSTOMER_PAYMENT_TEST') != '1':
            return False

        if app.config.get('TT_PRODUCTION'):
            return gateway.hosted_demo_database(c)

        return gateway.test_database(c)

    def available():
        if os.environ.get('TT_CUSTOMER_PAYMENT_TEST') != '1':
            return False

        try:
            gateway.credentials()
        except gateway.PaymentError:
            return False

        with db() as c:
            return enabled(c)

    @app.context_processor
    def tt_customer_payment_context():
        return {'tt_customer_payment_test': available()}

    def owned(c, oid):
        if not enabled(c): abort(404)
        token = _token()
        if not token: abort(404)
        order = c.execute('''SELECT o.* FROM orders o JOIN customer_tracking t ON t.order_id=o.id
            WHERE o.id=? AND t.browser_hash=? AND t.expires_at>?''',
            (oid, _digest(token), int(time.time()))).fetchone()
        if not order: abort(404)
        return order

    # Stage 17K: use the scope recorded atomically by Stage 15D. Never group
    # merely by table or browser. Old orders without a recorded scope stay single.
    def scope_ids(c, order):
        if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='order_request_keys'").fetchone():
            return {order['id']}
        scope=c.execute('SELECT scope_hash FROM order_request_keys WHERE order_id=?',(order['id'],)).fetchone()
        if not scope or not scope['scope_hash']:
            return {order['id']}
        return {r['id'] for r in c.execute("""SELECT o.id FROM orders o
            JOIN customer_tracking t ON t.order_id=o.id
            JOIN order_request_keys k ON k.order_id=o.id
            WHERE o.table_label=? AND t.browser_hash=? AND t.expires_at>? AND k.scope_hash=?""",
            (order['table_label'],_digest(_token()),int(time.time()),scope['scope_hash']))}

    def selection(c, order, full=False):
        ids=scope_ids(c,order) if full else {order['id']}
        selected=[]
        for oid in sorted(ids):
            o=c.execute('SELECT * FROM orders WHERE id=?',(oid,)).fetchone()
            if o['status'] not in ('NEW','PREPARING','READY','SERVED') or o['payment_status']!='UNPAID': continue
            if c.execute('SELECT 1 FROM pos_invoice_orders WHERE order_id=?',(oid,)).fetchone():
                raise gateway.PaymentError('Order already billed. Ask staff to reconcile.')
            if c.execute('SELECT 1 FROM rz_test_locks WHERE order_id=?',(oid,)).fetchone():
                raise gateway.PaymentError('A payment is already pending for this dining bill. Open its order in Track Order and verify or cancel first.')
            selected.append(o)
        if order['id'] not in [o['id'] for o in selected]:
            raise gateway.PaymentError('Only active, unpaid orders can use this test checkout.')
        if len(selected)>100:
            raise gateway.PaymentError('Too many outstanding orders. Ask staff to review the bill.')
        return selected

    def own_link(c, oid):
        row = c.execute('''SELECT l.* FROM rz_test_locks k JOIN rz_test_links l ON l.ref=k.ref
            WHERE k.order_id=?''', (oid,)).fetchone()
        if row:
            ids=json.loads(row['snapshot'])['ids']
            order=owned(c,oid)
            if (not row['ref'].startswith('ttguest_') or row['state']!='PENDING' or
                    row['table_label']!=order['table_label'] or oid not in ids or
                    not set(ids).issubset(scope_ids(c,order))):
                raise gateway.PaymentError('This bill is already locked or cannot be shown privately. Ask staff to reconcile before paying again.')
        return row

    def verified_link(row, link):
        gid = link.get('id',''); url = link.get('short_url','')
        if not re.fullmatch(r'plink_[A-Za-z0-9]+', gid) or not gateway.valid_url(url):
            raise gateway.PaymentError('Invalid gateway response. Ask staff to review the test payment.')
        gateway.check_link({'gateway_id': gid, 'ref': row['ref'], 'grand_total': row['grand_total']}, link)
        if not row['gateway_id'].startswith('reserved_') and row['gateway_id'] != gid:
            raise gateway.PaymentError('Gateway link changed. Ask staff to reconcile.')
        return gid, url

    def attach(c, row, link):
        gid, url = verified_link(row, link)
        c.execute('UPDATE rz_test_links SET gateway_id=?,short_url=? WHERE ref=? AND state=\'PENDING\'', (gid,url,row['ref']))

    def fetch_link(row):
        if row['gateway_id'].startswith('reserved_'):
            # Only recover an existing link; never retry a potentially successful create.
            result = gateway.api('GET', 'payment_links/?'+urlencode({'reference_id':row['ref']}))
            matches = [x for x in (result.get('payment_links') or []) if isinstance(x,dict) and x.get('reference_id')==row['ref']]
            if len(matches)!=1:
                raise gateway.PaymentError('Link creation is uncertain. Ask staff to reconcile using reference '+row['ref']+'. Do not pay again.')
            return gateway.api('GET','payment_links/'+verified_link(row,matches[0])[0])
        return gateway.api('GET','payment_links/'+row['gateway_id'])

    def quote(c, order, form=None, saved=None, full=False):
        orders=selection(c,order,full)
        ids=[o['id'] for o in orders]
        lines=[]
        for o in orders:
            part=[dict(x) for x in c.execute('SELECT order_id,item_name,quantity,unit_price FROM order_items WHERE order_id=? ORDER BY id',(o['id'],))]
            if not part or totals(part,Decimal(0),Decimal(0))[0]!=amount(o['total']):
                raise gateway.PaymentError('Order amount mismatch. Ask staff.')
            lines.extend(part)
        policy=billing_policy(c)
        disc=percent(policy['discount'] if policy['enabled'] else '0')
        tax=percent(policy['tax'] if policy['enabled'] else '0')
        sub, reduction, _, _=totals(lines,disc,tax)
        if form is not None:
            # Guest authentication uses only the private membership code, never phone lookup.
            m,rd,pts=prepare_reward(c,{'loyalty_code':form.get('loyalty_code',''),'loyalty_points':form.get('loyalty_points','0')},sub-reduction)
        elif saved and saved.get('member') is not None:
            m=c.execute('SELECT * FROM loyalty_members WHERE id=?',(saved['member'],)).fetchone()
            if not m: raise gateway.PaymentError('Membership no longer available.')
            m,rd,pts=reward_for_member(c,m,saved['points'],sub-reduction)
        else:
            m,rd,pts=None,Decimal('0.00'),0
        net=sub-reduction-rd; gst=amount(net*tax/100); grand=net+gst
        r=rules(c); earned=int(net//Decimal(r['earn_step'])) if m else 0
        q=dict(oid=order['id'],ids=ids,full=full,member=m['id'] if m else None,points=pts,earned=earned,subtotal=str(sub),discount_rate=str(disc),discount=str(reduction),reward=str(rd),tax_rate=str(tax),tax=str(gst),grand=str(grand),lines=lines,rate=r['redeem_rate'],cap=r['cap'])
        q['signature']=hashlib.sha256(json.dumps(q,sort_keys=True).encode()).hexdigest()
        return q

    def save_quote(q):
        session['tt_customer_quote']={'oid':q['oid'],'full':q['full'],'member':q['member'],'points':q['points'],'signature':q['signature'],'expires':int(time.time())+600}

    def csrf():
        token = session.get('tt_customer_pay_csrf','')
        if not token or not secrets.compare_digest(token,request.form.get('csrf','')): abort(403)

    @app.route('/customer/pay/<int:oid>', methods=['GET','POST'])
    def tt_customer_pay(oid):
        full=request.args.get('full')=='1'
        def back(**kw):
            return url_for('tt_customer_pay',oid=oid,full='1' if full else None,**kw)
        message = ''
        if request.method == 'POST':
            csrf()
            try:
                action = request.form.get('action')
                if action not in ('create','verify','cancel','preview'): abort(400)
                if action=='preview':
                    with db() as c:
                        c.execute('BEGIN IMMEDIATE')
                        order=owned(c,oid)
                        if own_link(c,oid) or order['payment_status']!='UNPAID' or order['status']=='CANCELLED': raise gateway.PaymentError('This bill is not editable.')
                        preview=quote(c,order,form=request.form,full=full)
                        save_quote(preview)
                    return redirect(back(preview='1'),code=303)
                # Credentials checked before reserving an order.
                with db() as c: owned(c,oid)
                gateway.credentials()
                created = False
                with db() as c:
                    c.execute('BEGIN IMMEDIATE')
                    order = owned(c,oid)
                    row = own_link(c,oid)
                    if order['payment_status']=='PAID':
                        return redirect(back(),code=303)
                    if order['status'] not in ('NEW','PREPARING','READY','SERVED') or order['payment_status']!='UNPAID':
                        raise gateway.PaymentError('Only active, unpaid orders can use this test checkout.')
                    if action == 'create' and not row:
                        if c.execute('SELECT 1 FROM pos_invoice_orders WHERE order_id=?',(oid,)).fetchone():
                            raise gateway.PaymentError('Order already billed.')
                        saved=session.get('tt_customer_quote',{})
                        if saved.get('oid')!=oid or saved.get('full')!=full or saved.get('expires',0)<int(time.time()): raise gateway.PaymentError('Bill preview expired. Review the bill again.')
                        q=quote(c,order,saved=saved,full=full)
                        if q['signature']!=saved.get('signature') or request.form.get('quote')!=q['signature'] or request.form.get('amount')!=q['grand']: raise gateway.PaymentError('Amount changed. Review the bill again.')
                        if Decimal(q['grand'])<1: raise gateway.PaymentError('Online payment requires at least ₹1. Ask staff for a zero or small bill.')
                        lines=q['lines']
                        ref = 'ttguest_'+secrets.token_hex(12)
                        c.execute('''INSERT INTO rz_test_links(ref,gateway_id,short_url,table_label,created_at,cashier,snapshot,subtotal,discount_rate,discount_amount,tax_rate,tax_amount,grand_total,member_id)
                            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',(ref,'reserved_'+ref,'',order['table_label'],datetime.now().isoformat(timespec='seconds'),'Customer TEST',json.dumps({'ids':q['ids'],'lines':lines,'reward_reserved':q['member'] is not None,'reward_discount':q['reward'],'reward_points':q['points']}),q['subtotal'],q['discount_rate'],str(Decimal(q['discount'])+Decimal(q['reward'])),q['tax_rate'],q['tax'],q['grand'],q['member']))
                        if q['member'] is not None:
                            c.execute('INSERT INTO loyalty_holds VALUES(?,?,?,?,?)',(ref,q['member'],q['points'],q['earned'],q['reward']))
                        c.executemany('INSERT INTO rz_test_locks VALUES(?,?)',[(i,ref) for i in q['ids']])
                        row = own_link(c,oid); created=True
                    elif not row: raise gateway.PaymentError('No pending test link.')
                # Network operations outside the SQLite write transaction.
                if created:
                    link = gateway.api('POST','payment_links',{'amount':int(Decimal(row['grand_total'])*100),'currency':'INR','accept_partial':False,'expire_by':int(time.time())+3600,'reference_id':row['ref'],'description':'Table & Thyme TEST '+('combined dining bill' if len(json.loads(row['snapshot'])['ids'])>1 else 'order #'+str(oid)),'notify':{'sms':False,'email':False},'reminder_enable':False})
                else:
                    link = fetch_link(row)
                gid,_ = verified_link(row,link)
                if action=='cancel' and link.get('status')=='created' and link.get('amount_paid')==0:
                    gateway.api('POST','payment_links/'+gid+'/cancel')
                    link=gateway.api('GET','payment_links/'+gid)
                    verified_link(row,link)
                # Reuse the existing amount, currency and captured-payment validation.
                checkrow=dict(row); checkrow['gateway_id']=gid
                pid=gateway.captured_id(checkrow,link,lambda p: gateway.api('GET','payments/'+p))
                terminal=link.get('status') in ('cancelled','expired') and link.get('amount_paid')==0 and not link.get('payments')
                with db() as c:
                    c.execute('BEGIN IMMEDIATE'); order=owned(c,oid)
                    fresh=c.execute('SELECT * FROM rz_test_links WHERE ref=?',(row['ref'],)).fetchone()
                    if fresh['state']=='PAID': return redirect(back(),code=303)
                    if fresh['state']!='PENDING': raise gateway.PaymentError('Link already closed. Review order.')
                    if not own_link(c,oid): raise gateway.PaymentError('Payment lock missing. Ask staff to reconcile.')
                    attach(c,fresh,link)
                    fresh=c.execute('SELECT * FROM rz_test_links WHERE ref=?',(row['ref'],)).fetchone()
                    if pid:
                        gateway.settle(c,fresh,pid)
                    elif terminal:
                        c.execute('DELETE FROM rz_test_locks WHERE ref=?',(row['ref'],))
                        c.execute('UPDATE rz_test_links SET state=? WHERE ref=?',(link['status'].upper(),row['ref']))
                return redirect(back(),code=303)
            except (ValueError, sqlite3.IntegrityError) as exc:
                message=str(exc) if isinstance(exc,ValueError) else 'Unable to safely finish payment. Ask staff to reconcile before paying again.'
                session.pop('tt_customer_quote',None)
        with db() as c:
            order=owned(c,oid)
            row=None; receipt=None; blocked=False
            try: row=own_link(c,oid)
            except gateway.PaymentError as exc: message=str(exc); blocked=True
            receipt_ids=[]
            if order['payment_status']=='PAID':
                candidate=c.execute('''SELECT i.* FROM pos_invoices i JOIN pos_invoice_orders p ON p.invoice_id=i.id WHERE p.order_id=?''',(oid,)).fetchone()
                if candidate:
                    ids=[x['order_id'] for x in c.execute('SELECT order_id FROM pos_invoice_orders WHERE invoice_id=? ORDER BY order_id',(candidate['id'],))]
                    # A staff-combined receipt can include another guest. Never expose it.
                    guest_link=c.execute("SELECT 1 FROM rz_test_links WHERE invoice_id=? AND substr(ref,1,8)='ttguest_' AND state='PAID'",(candidate['id'],)).fetchone()
                    if ids==[oid] or (guest_link and oid in ids and set(ids).issubset(scope_ids(c,order))):
                        receipt=candidate; receipt_ids=ids
            lines=[dict(x) for x in c.execute('SELECT item_name,quantity,unit_price FROM order_items WHERE order_id=? ORDER BY id',(oid,))]
            subtotal=totals(lines,Decimal(0),Decimal(0))[0]
            url=row['short_url'] if row and gateway.valid_url(row['short_url']) else None
            q=None
            if row:
                snap=json.loads(row['snapshot']); rd=Decimal(snap.get('reward_discount','0'))
                q=dict(ids=snap['ids'],subtotal=row['subtotal'],discount=str(Decimal(row['discount_amount'])-rd),reward=str(rd.quantize(Decimal('.01'))),tax=row['tax_amount'],tax_rate=row['tax_rate'],discount_rate=row['discount_rate'],grand=row['grand_total'],points=snap.get('reward_points',0),lines=snap['lines'])
            elif receipt:
                invoice=receipt
                lines=[dict(x) for x in c.execute('SELECT order_id,item_name,quantity,CAST(unit_price AS REAL) unit_price FROM pos_invoice_lines WHERE invoice_id=? ORDER BY order_id,id',(receipt['id'],))]
                ledger=c.execute('SELECT * FROM loyalty_ledger WHERE invoice_id=?',(receipt['id'],)).fetchone()
                rd=Decimal(ledger['discount']) if ledger else Decimal('0.00')
                q=dict(ids=receipt_ids,subtotal=invoice['subtotal'],discount=str(Decimal(invoice['discount_amount'])-rd),reward=str(rd),tax=invoice['tax_amount'],tax_rate=invoice['tax_rate'],discount_rate=invoice['discount_rate'],grand=invoice['grand_total'],points=ledger['redeemed'] if ledger else 0,earned=ledger['earned'] if ledger else 0,lines=lines)
            elif not blocked and order['payment_status']=='UNPAID' and order['status']!='CANCELLED':
                saved=session.get('tt_customer_quote',{})
                try:
                    if request.args.get('preview')=='1' and saved.get('oid')==oid and saved.get('full')==full and saved.get('expires',0)>=int(time.time()):
                        q=quote(c,order,saved=saved,full=full)
                        if q['signature']!=saved.get('signature'): raise ValueError('Bill or rewards changed. Apply rewards again.')
                    else:
                        q=quote(c,order,full=full)
                    save_quote(q)
                except ValueError as exc:
                    message=str(exc); q=None
                    if saved.get('member') is not None:
                        try:
                            q=quote(c,order,full=full); save_quote(q)
                        except ValueError:
                            pass
            reward_rules=rules(c)
            can_combine=(not full and not row and not blocked and order['payment_status']=='UNPAID' and order['status']!='CANCELLED' and len(scope_ids(c,order))>1)
        response=make_response(render_template('customer_payment_test.html',order=order,subtotal=str(subtotal),q=q,full_bill=full,can_combine=can_combine,reward_rules=reward_rules,link=row,pay_url=url,receipt=receipt,blocked=blocked,message=message,csrf=session.setdefault('tt_customer_pay_csrf',secrets.token_urlsafe(32))))
        response.headers['Cache-Control']='no-store'
        response.headers['X-TT-Payment-State'] = ('paid' if order['payment_status']=='PAID' else 'review' if message or blocked else 'pending' if row else 'idle')
        return response
