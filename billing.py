from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from datetime import datetime
import secrets
import sqlite3
from flask import abort, redirect, render_template, request, session, url_for

from loyalty import prepare_reward, record_reward, rules
# LOYALTY_POS_V1

CENT = Decimal('0.01')

def amount(value):
    return Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)

def percent(value):
    try:
        n = Decimal(str(value))
        if not n.is_finite() or not 0 <= n <= 100:
            raise ValueError
        return n.quantize(CENT, rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError('Enter percentages between 0 and 100.')

def init_billing_policy(c):
    c.execute("""CREATE TABLE IF NOT EXISTS billing_policy(id INTEGER PRIMARY KEY CHECK(id=1), enabled INTEGER NOT NULL DEFAULT 0, discount TEXT NOT NULL DEFAULT '0.00', tax TEXT NOT NULL DEFAULT '0.00')""")
    c.execute('INSERT OR IGNORE INTO billing_policy(id) VALUES(1)')


def billing_policy(c):
    r=c.execute('SELECT * FROM billing_policy WHERE id=1').fetchone()
    return dict(r)


def enforce_policy(c, discount, tax):
    policy=billing_policy(c)
    if policy['enabled'] and (discount != percent(policy['discount']) or tax != percent(policy['tax'])):
        raise ValueError('Restaurant billing rates changed. Reload and review the bill.')


def totals(lines, discount, tax):
    sub = sum((amount(x['unit_price']) * x['quantity'] for x in lines), Decimal('0.00'))
    reduction = amount(sub * discount / 100)
    gst = amount((sub - reduction) * tax / 100)
    return sub, reduction, gst, sub - reduction + gst

def receipt_text(invoice, lines):
    """Build a plain-text receipt; do not include customer contact data."""
    out = ["TABLE & THYME", "GOOD FOOD. GOOD MOOD.",
           f"Payment receipt: INV-{invoice['id']:05d}",
           f"Table: {invoice['table_label']}",
           f"Date: {invoice['created_at']}", "", "ITEMS"]
    for line in lines:
        name = ' '.join(str(line['item_name']).split())
        out.append(f"{line['quantity']} x {name} @ ₹{line['unit_price']} = ₹{line['line_total']}")
    out.extend(["", f"Subtotal: ₹{invoice['subtotal']}",
                f"Total discount (including rewards if used): -₹{invoice['discount_amount']}",
                f"Tax ({invoice['tax_rate']}%): ₹{invoice['tax_amount']}",
                f"Total paid: ₹{invoice['grand_total']}",
                f"Payment: {invoice['payment_method']} | PAID", f"Cashier: {invoice['cashier']}", "",
                "Thank you for dining with us!", "Payment receipt; not a statutory GST tax invoice."])
    return "\n".join(out)

def register_billing(app, db, login_required):
    with db() as c:
        c.executescript('''
        CREATE TABLE IF NOT EXISTS pos_invoices(
          id INTEGER PRIMARY KEY, table_label TEXT NOT NULL, created_at TEXT NOT NULL,
          subtotal TEXT NOT NULL, discount_rate TEXT NOT NULL, discount_amount TEXT NOT NULL,
          tax_rate TEXT NOT NULL, tax_amount TEXT NOT NULL, grand_total TEXT NOT NULL,
          payment_method TEXT NOT NULL, cashier TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS pos_invoice_orders(
          invoice_id INTEGER NOT NULL REFERENCES pos_invoices(id),
          order_id INTEGER NOT NULL UNIQUE REFERENCES orders(id)
        );
        CREATE TABLE IF NOT EXISTS pos_invoice_lines(
          id INTEGER PRIMARY KEY, invoice_id INTEGER NOT NULL REFERENCES pos_invoices(id),
          order_id INTEGER NOT NULL, item_name TEXT NOT NULL, quantity INTEGER NOT NULL,
          unit_price TEXT NOT NULL, line_total TEXT NOT NULL
        );
        ''')

    with db() as c: init_billing_policy(c)

    def eligible(c, table):
        orders = c.execute("""SELECT id FROM orders WHERE table_label=? AND status='SERVED'
            AND payment_status='UNPAID' AND NOT EXISTS
            (SELECT 1 FROM pos_invoice_orders p WHERE p.order_id=orders.id) ORDER BY id""", (table,)).fetchall()
        lines = c.execute("""SELECT i.order_id,i.item_name,i.quantity,i.unit_price
            FROM order_items i JOIN orders o ON o.id=i.order_id WHERE o.table_label=?
            AND o.status='SERVED' AND o.payment_status='UNPAID' AND NOT EXISTS
            (SELECT 1 FROM pos_invoice_orders p WHERE p.order_id=o.id) ORDER BY i.order_id,i.id""", (table,)).fetchall()
        return orders, lines

    @app.get('/billing')
    @login_required('owner','cashier')
    def billing_page():
        with db() as c:
            tables = c.execute('SELECT label FROM tables ORDER BY id').fetchall()
            table = request.args.get('table') or (tables[0]['label'] if tables else '')
            if table and table not in [r['label'] for r in tables]: abort(404)
            orders, lines = eligible(c, table)
            history = c.execute('SELECT * FROM pos_invoices ORDER BY id DESC LIMIT 100').fetchall()
            reward_rules = rules(c)
            policy = billing_policy(c)
        token = session.setdefault('billing_csrf', secrets.token_urlsafe(32))
        return render_template('billing.html', tables=tables, table=table, orders=orders,
            lines=lines, subtotal=totals(lines, Decimal(0), Decimal(0))[0], history=history,
            token=token, reward_rules=reward_rules, policy=policy, error=request.args.get('error',''))

    @app.post('/billing/finalize')
    @login_required('owner','cashier')
    def billing_finalize():
        token = session.get('billing_csrf', '')
        if not token or not secrets.compare_digest(token, request.form.get('csrf','')): abort(403)
        table = request.form.get('table','')
        def fail(message):
            return redirect(url_for('billing_page', table=table, error=message))
        try:
            discount = percent(request.form.get('discount','0'))
            tax = percent(request.form.get('tax','0'))
        except ValueError as e: return fail(str(e))
        method = request.form.get('payment','')
        if method not in ('Cash','UPI','Card'): return fail('Select a payment method.')
        if request.form.get('confirmed') != 'yes': return fail('Confirm payment was received first.')
        try:
            with db() as c:
                c.execute('BEGIN IMMEDIATE')
                enforce_policy(c, discount, tax)
                if not c.execute('SELECT 1 FROM tables WHERE label=?',(table,)).fetchone(): abort(404)
                orders, lines = eligible(c, table)
                ids = [r['id'] for r in orders]
                if not ids or not lines: return fail('No served, unpaid orders to bill.')
                if request.form.get('order_ids','') != ','.join(map(str,ids)):
                    return fail('Orders changed. Review the updated bill and confirm again.')
                if set(ids) != {r['order_id'] for r in lines}: return fail('An order has no items. Review orders first.')
                sub, reduction, gst, grand = totals(lines, discount, tax)
                member, reward_discount, points = prepare_reward(c, request.form, sub - reduction)
                reduction += reward_discount
                gst = amount((sub - reduction) * tax / 100)
                grand = sub - reduction + gst
                if member is not None and request.form.get('loyalty_preview') != str(grand):
                    raise ValueError('Bill or reward rules changed. Review the amount before recording payment.')
                cur = c.execute('''INSERT INTO pos_invoices(table_label,created_at,subtotal,discount_rate,
                    discount_amount,tax_rate,tax_amount,grand_total,payment_method,cashier)
                    VALUES(?,?,?,?,?,?,?,?,?,?)''',(table,datetime.now().isoformat(timespec='seconds'),
                    str(sub),str(discount),str(reduction),str(tax),str(gst),str(grand),method,str(session['user'])))
                iid = cur.lastrowid
                c.executemany('INSERT INTO pos_invoice_orders VALUES(?,?)',[(iid,i) for i in ids])
                c.executemany('''INSERT INTO pos_invoice_lines(invoice_id,order_id,item_name,quantity,unit_price,line_total)
                    VALUES(?,?,?,?,?,?)''',[(iid,r['order_id'],r['item_name'],r['quantity'],str(amount(r['unit_price'])),
                    str(amount(r['unit_price'])*r['quantity'])) for r in lines])
                c.executemany("UPDATE orders SET payment_status='PAID' WHERE id=?",[(i,) for i in ids])
                record_reward(c, iid, member, points, reward_discount, sub - reduction)
        except ValueError as e:
            return fail(str(e))
        except sqlite3.IntegrityError:
            return fail('These orders may already be billed. Review billing history.')
        return redirect(url_for('billing_invoice', invoice_id=iid))

    @app.get('/billing/invoice/<int:invoice_id>')
    @login_required('owner','cashier')
    def billing_invoice(invoice_id):
        with db() as c:
            invoice = c.execute('SELECT * FROM pos_invoices WHERE id=?',(invoice_id,)).fetchone()
            if not invoice: abort(404)
            lines = c.execute('SELECT * FROM pos_invoice_lines WHERE invoice_id=? ORDER BY id',(invoice_id,)).fetchall()
        return render_template('billing.html', invoice=invoice, lines=lines, receipt_message=receipt_text(invoice, lines))
