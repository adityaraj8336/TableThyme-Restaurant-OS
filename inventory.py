"""Inventory and recipe stock ledger. Quantities are integer thousandths of a unit."""
import csv, io, secrets, hmac, sqlite3
from datetime import datetime, date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from flask import render_template, request, session, redirect, url_for, abort, Response

SCHEMA = '''
CREATE TABLE IF NOT EXISTS inv_ingredients(id INTEGER PRIMARY KEY, name TEXT NOT NULL COLLATE NOCASE UNIQUE, unit TEXT NOT NULL, qty INTEGER NOT NULL DEFAULT 0 CHECK(qty>=0), minimum INTEGER NOT NULL DEFAULT 0, cost INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS inv_recipes(menu_id INTEGER NOT NULL REFERENCES menu_items(id), ingredient_id INTEGER NOT NULL REFERENCES inv_ingredients(id), qty INTEGER NOT NULL CHECK(qty>0), PRIMARY KEY(menu_id,ingredient_id));
CREATE TABLE IF NOT EXISTS inv_moves(id INTEGER PRIMARY KEY, ingredient_id INTEGER NOT NULL REFERENCES inv_ingredients(id), kind TEXT NOT NULL, delta INTEGER NOT NULL, balance INTEGER NOT NULL, reason TEXT NOT NULL, actor TEXT NOT NULL, created_at TEXT NOT NULL, order_id INTEGER REFERENCES orders(id), supplier TEXT, invoice TEXT, purchase_date TEXT, expiry TEXT, payment TEXT, unit_cost INTEGER, purchase_total INTEGER);
CREATE UNIQUE INDEX IF NOT EXISTS inv_order_move ON inv_moves(order_id,ingredient_id,kind) WHERE order_id IS NOT NULL;
'''
# Append to public menu queries (alias m). Never override owner's manual availability.
AVAILABLE_SQL = ''' AND NOT EXISTS (SELECT 1 FROM inv_recipes r JOIN inv_ingredients i ON i.id=r.ingredient_id WHERE r.menu_id=m.id AND i.qty<r.qty)'''

def scaled(value, factor=1000):
    try:
        n=Decimal(str(value)); q=n*factor
        if not n.is_finite() or q<0 or q>10**12 or q!=q.to_integral_value(): raise ValueError()
        return int(q)
    except (InvalidOperation, ValueError, TypeError, OverflowError):
        raise ValueError('Enter a valid non-negative number (quantity: up to 3 decimals; money: up to 2).')

def rounded(n): return int(Decimal(n).quantize(Decimal('1'),rounding=ROUND_HALF_UP))
def stamp(): return datetime.now().isoformat(timespec='seconds')
def qty(v): return f'{v/1000:.3f}'.rstrip('0').rstrip('.')
def money(v): return f'{v/100:,.2f}'
def text(v, limit=150): return str(v or '').strip()[:limit]

def move(c, iid, delta, kind, reason, actor, order_id=None, **meta):
    row=c.execute('SELECT qty FROM inv_ingredients WHERE id=?',(iid,)).fetchone()
    if not row: raise ValueError('Ingredient not found')
    balance=row['qty']+delta
    if not 0<=balance<=10**12: raise ValueError('Not enough stock or quantity too large')
    c.execute('UPDATE inv_ingredients SET qty=? WHERE id=?',(balance,iid))
    c.execute('''INSERT INTO inv_moves(ingredient_id,kind,delta,balance,reason,actor,created_at,order_id,supplier,invoice,purchase_date,expiry,payment,unit_cost,purchase_total) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''', (iid,kind,delta,balance,reason,actor,stamp(),order_id,*[meta.get(k) for k in ('supplier','invoice','purchase_date','expiry','payment','unit_cost','purchase_total')]))

def order_requirements(c, items):
    """Call inside BEGIN IMMEDIATE before inserting order. Does not write."""
    needs={}
    for item in items:
        for r in c.execute('SELECT ingredient_id,qty FROM inv_recipes WHERE menu_id=?',(int(item['id']),)):
            iid=r['ingredient_id']; needs[iid]=needs.get(iid,0)+r['qty']*int(item['quantity'])
    for iid, amount in needs.items():
        r=c.execute('SELECT name,qty FROM inv_ingredients WHERE id=?',(iid,)).fetchone()
        if r['qty']<amount: raise ValueError('Insufficient stock: '+r['name'])
    return needs

def deduct_order_stock(c, oid, needs):
    for iid, amount in needs.items():
        if not c.execute("SELECT 1 FROM inv_moves WHERE order_id=? AND ingredient_id=? AND kind='ORDER'",(oid,iid)).fetchone():
            move(c,iid,-amount,'ORDER','Recipe deduction','system',oid)

def restore_new_cancel(c, oid):
    for r in c.execute("SELECT ingredient_id,delta FROM inv_moves WHERE order_id=? AND kind='ORDER'",(oid,)).fetchall():
        iid=r['ingredient_id']
        if not c.execute("SELECT 1 FROM inv_moves WHERE order_id=? AND ingredient_id=? AND kind='RETURN'",(oid,iid)).fetchone():
            move(c,iid,-r['delta'],'RETURN','Cancelled before preparation','system',oid)

def apply_form(c, f, actor):
    action=f.get('action'); iid=int(f.get('ingredient',0))
    if action=='add':
        name=text(f.get('name'),100); unit=f.get('unit'); minimum=scaled(f.get('minimum',0)); cost=scaled(f.get('cost',0),100); initial=scaled(f.get('quantity',0))
        if not name or unit not in ('kg','g','L','ml','pcs'): raise ValueError('Enter an ingredient and valid unit')
        iid=c.execute('INSERT INTO inv_ingredients(name,unit,minimum,cost) VALUES(?,?,?,?)',(name,unit,minimum,cost)).lastrowid
        if initial: move(c,iid,initial,'OPENING','Opening stock',actor)
    elif action=='edit':
        name=text(f.get('name'),100)
        if not name: raise ValueError('Name required')
        if not c.execute('UPDATE inv_ingredients SET name=?,minimum=?,cost=? WHERE id=?',(name,scaled(f.get('minimum')),scaled(f.get('cost'),100),iid)).rowcount: raise ValueError('Ingredient not found')
    elif action in ('purchase','out','adjust'):
        amount=scaled(f.get('quantity')); r=c.execute('SELECT * FROM inv_ingredients WHERE id=?',(iid,)).fetchone()
        if not r: raise ValueError('Ingredient not found')
        if action!='adjust' and not amount: raise ValueError('Quantity must be positive')
        if action=='purchase':
            cost=scaled(f.get('cost'),100); supplier=text(f.get('supplier')); purchase=date.fromisoformat(f.get('purchase_date','')); expiry=f.get('expiry',''); payment=f.get('payment')
            if expiry and date.fromisoformat(expiry)<purchase: raise ValueError('Expiry cannot be before purchase date')
            if not supplier or payment not in ('Paid','Unpaid'): raise ValueError('Supplier and payment status required')
            avg=rounded((Decimal(r['qty'])*r['cost']+Decimal(amount)*cost)/(r['qty']+amount))
            move(c,iid,amount,'PURCHASE','Purchased stock',actor,supplier=supplier,invoice=text(f.get('invoice')),purchase_date=purchase.isoformat(),expiry=expiry or None,payment=payment,unit_cost=cost,purchase_total=rounded(Decimal(amount)*cost/1000))
            c.execute('UPDATE inv_ingredients SET cost=? WHERE id=?',(avg,iid))
        else:
            reason=text(f.get('reason'))
            if not reason: raise ValueError('Reason required')
            delta=-amount if action=='out' else amount-r['qty']
            if not delta: raise ValueError('No change to stock')
            move(c,iid,delta,'OUT' if action=='out' else 'ADJUST',reason,actor)
    elif action in ('recipe','remove_recipe'):
        mid=int(f.get('menu',0))
        if action=='remove_recipe': c.execute('DELETE FROM inv_recipes WHERE menu_id=? AND ingredient_id=?',(mid,iid)); return
        amount=scaled(f.get('quantity'))
        if not amount: raise ValueError('Recipe quantity must be positive')
        c.execute('INSERT INTO inv_recipes(menu_id,ingredient_id,qty) VALUES(?,?,?) ON CONFLICT(menu_id,ingredient_id) DO UPDATE SET qty=excluded.qty',(mid,iid,amount))
    else: raise ValueError('Invalid action')

def register_inventory(app, db, login_required):
    with db() as c: c.executescript(SCHEMA)
    @app.route('/inventory',methods=['GET','POST'])
    @login_required('owner')
    def inventory_page():
        token=session.setdefault('inv_csrf',secrets.token_urlsafe(32)); error=None
        if request.method=='POST':
            if not hmac.compare_digest(token,request.form.get('csrf','')): abort(400)
            try:
                with db() as c:
                    c.execute('BEGIN IMMEDIATE'); apply_form(c,request.form,session.get('user','owner'))
                return redirect(url_for('inventory_page',saved=1))
            except (ValueError,sqlite3.IntegrityError,TypeError) as e: error=str(e) if not isinstance(e,sqlite3.IntegrityError) else 'Duplicate ingredient or invalid selection.'
        with db() as c:
            ingredients=c.execute('SELECT * FROM inv_ingredients ORDER BY name').fetchall()
            menu=c.execute('SELECT id,name,price FROM menu_items ORDER BY name').fetchall()
            recipes=c.execute('SELECT r.*,m.name AS dish,i.name,i.unit,i.cost FROM inv_recipes r JOIN menu_items m ON m.id=r.menu_id JOIN inv_ingredients i ON i.id=r.ingredient_id ORDER BY m.name,i.name').fetchall()
            moves=c.execute('SELECT v.*,i.name,i.unit FROM inv_moves v JOIN inv_ingredients i ON i.id=v.ingredient_id ORDER BY v.id DESC LIMIT 100').fetchall()
            purchases=c.execute("SELECT v.*,i.name,i.unit FROM inv_moves v JOIN inv_ingredients i ON i.id=v.ingredient_id WHERE kind='PURCHASE' ORDER BY v.id DESC").fetchall()
        return render_template('inventory.html',ingredients=ingredients,menu=menu,recipes=recipes,moves=moves,purchases=purchases,token=token,error=error,saved=request.args.get('saved'),today=date.today().isoformat(),qty=qty,money=money,low=sum(r['qty']<=r['minimum'] for r in ingredients),value=sum(rounded(Decimal(r['qty'])*r['cost']/1000) for r in ingredients))
    @app.get('/inventory/export.csv')
    @login_required('owner')
    def inventory_export():
        with db() as c: rows=c.execute('SELECT v.*,i.name,i.unit FROM inv_moves v JOIN inv_ingredients i ON i.id=v.ingredient_id ORDER BY v.id DESC').fetchall()
        s=io.StringIO(); w=csv.writer(s); w.writerow(['Date','Ingredient','Unit','Type','Change','Balance','Reason','Actor','Order','Supplier','Invoice','Purchase date','Expiry','Payment','Cost/unit INR','Purchase total INR'])
        def safe(x): return "'"+x if isinstance(x,str) and x.lstrip().startswith(('=','+','-','@','\t','\r')) else x
        for r in rows: w.writerow([safe(x) for x in [r['created_at'],r['name'],r['unit'],r['kind'],r['delta']/1000,r['balance']/1000,r['reason'],r['actor'],r['order_id'],r['supplier'],r['invoice'],r['purchase_date'],r['expiry'],r['payment'],None if r['unit_cost'] is None else r['unit_cost']/100,None if r['purchase_total'] is None else r['purchase_total']/100]])
        return Response('\ufeff'+s.getvalue(),mimetype='text/csv',headers={'Content-Disposition':'attachment; filename=inventory.csv'})
