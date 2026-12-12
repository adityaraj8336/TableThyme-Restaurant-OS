import qrcode
import click
import secrets
from decimal import Decimal
import re
import csv, io, os, sqlite3, uuid, math
from pathlib import Path
from datetime import datetime
from contextlib import contextmanager
from functools import wraps
from flask import Flask, render_template, request, jsonify, redirect, url_for, session, Response, abort
from werkzeug.security import generate_password_hash, check_password_hash
from PIL import Image, UnidentifiedImageError

ROOT = Path(__file__).resolve().parent
app = Flask(__name__)
# Stage 15B security baseline
from security_hardening import configure_security, register_security
configure_security(app, ROOT)
DB = Path(os.environ.get('RESTAURANT_DB', ROOT / 'restaurant.db'))
UPLOAD = ROOT / 'static' / 'uploads'
UPLOAD.mkdir(parents=True, exist_ok=True)
MAX_IMAGE = 5 * 1024 * 1024
app.config.update(MAX_CONTENT_LENGTH=MAX_IMAGE + 128 * 1024, SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Lax')
Image.MAX_IMAGE_PIXELS = 25_000_000

@contextmanager
def db():
    c = sqlite3.connect(DB, timeout=10.0)
    c.row_factory = sqlite3.Row
    c.execute('PRAGMA foreign_keys=ON')
    try:
        with c: yield c
    finally: c.close()

def now(): return datetime.now().isoformat(timespec='seconds')

def init_db():
    with db() as c:
        c.executescript('''
        CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, username TEXT UNIQUE, password TEXT, role TEXT);
        CREATE TABLE IF NOT EXISTS tables(id INTEGER PRIMARY KEY, label TEXT UNIQUE, active INTEGER DEFAULT 1);
        CREATE TABLE IF NOT EXISTS table_qr_keys(table_id INTEGER PRIMARY KEY REFERENCES tables(id), token TEXT NOT NULL UNIQUE);
        CREATE TABLE IF NOT EXISTS categories(id INTEGER PRIMARY KEY, name TEXT UNIQUE);
        CREATE TABLE IF NOT EXISTS menu_items(id INTEGER PRIMARY KEY, category_id INTEGER, name TEXT, description TEXT, price REAL, available INTEGER DEFAULT 1, image TEXT, FOREIGN KEY(category_id) REFERENCES categories(id));
        CREATE TABLE IF NOT EXISTS orders(id INTEGER PRIMARY KEY, table_label TEXT, customer_name TEXT, status TEXT DEFAULT 'NEW', payment_status TEXT DEFAULT 'UNPAID', total REAL, created_at TEXT);
        CREATE TABLE IF NOT EXISTS order_items(id INTEGER PRIMARY KEY, order_id INTEGER, item_name TEXT, quantity INTEGER, unit_price REAL, notes TEXT, FOREIGN KEY(order_id) REFERENCES orders(id) ON DELETE CASCADE);
        CREATE TABLE IF NOT EXISTS table_calls(id INTEGER PRIMARY KEY, table_label TEXT, call_type TEXT, status TEXT DEFAULT 'OPEN', created_at TEXT);
        ''')
        if 'image' not in {r['name'] for r in c.execute('PRAGMA table_info(menu_items)')}:
            c.execute('ALTER TABLE menu_items ADD COLUMN image TEXT')
        if not c.execute('SELECT 1 FROM users LIMIT 1').fetchone():
            for username, role in [('admin','owner'),('kitchen','kitchen'),('waiter','waiter')]:
                password = os.environ.get(username.upper()+'_PASSWORD') or secrets.token_urlsafe(32)
                c.execute('INSERT INTO users(username,password,role) VALUES(?,?,?)',(username,generate_password_hash(password),role))
        if not c.execute('SELECT 1 FROM tables LIMIT 1').fetchone():
            c.executemany('INSERT INTO tables(label) VALUES(?)', [(f'T{i:02}',) for i in range(1,7)])
        if not c.execute('SELECT 1 FROM categories LIMIT 1').fetchone():
            c.executemany('INSERT INTO categories(name) VALUES(?)', [(x,) for x in ['Pizza','Burgers','Drinks','Desserts']])
            ids={r['name']:r['id'] for r in c.execute('SELECT * FROM categories')}
            c.executemany('INSERT INTO menu_items(category_id,name,description,price) VALUES(?,?,?,?)', [(ids[k],n,d,p) for k,n,d,p in [('Pizza','Margherita Pizza','Classic tomato, mozzarella and basil',249),('Pizza','Farmhouse Pizza','Vegetables and mozzarella',329),('Burgers','Classic Burger','Veg patty, lettuce and sauce',149),('Drinks','Cold Coffee','Chilled coffee',99),('Desserts','Brownie','Chocolate brownie',119)]])
init_db()

# Stage 15D duplicate order protection
from order_idempotency import init_order_idempotency, valid_key, lookup_order, remember_order
init_order_idempotency(db)

# Stage 14.8 performance
from performance import init_performance, recent_orders, register_performance
init_performance(db)
register_performance(app)

def error(msg, code=400): return jsonify(error=msg),code

def login_required(*roles):
    def deco(fn):
        @wraps(fn)
        def wrapped(*a, **kw):
            if not session.get('user'):
                return error('Please log in again',401) if request.path.startswith('/api/') else redirect(url_for('staff_portal'))
            if roles and session.get('role') not in roles:
                return error('Permission denied',403) if request.path.startswith('/api/') else abort(403)
            return fn(*a, **kw)
        return wrapped
    return deco

def json_data():
    d=request.get_json(silent=True)
    return d if isinstance(d,dict) else {}

def menu_data(): return json_data() if request.is_json else request.form

def save_image(file):
    if not file or not file.filename: return None
    data=file.stream.read(MAX_IMAGE+1)
    if len(data)>MAX_IMAGE: raise ValueError('Image must be at most 5 MB')
    try:
        with Image.open(io.BytesIO(data)) as im:
            if im.format not in {'JPEG','PNG','WEBP'}: raise ValueError('Only JPG, PNG or WEBP images are accepted')
            im.verify()
        with Image.open(io.BytesIO(data)) as im:
            im.load()
            im.thumbnail((1200,1200))
            filename=uuid.uuid4().hex+'.webp'
            path=UPLOAD/filename
            try: im.convert('RGB').save(path,'WEBP',quality=82)
            except Exception:
                path.unlink(missing_ok=True)
                raise
        return filename
    except (UnidentifiedImageError,OSError,Image.DecompressionBombError) as e:
        raise ValueError('Invalid or unreadable image. Try another JPG, PNG or WEBP.') from e

def delete_image(name):
    if name:
        try: (UPLOAD/Path(name).name).unlink(missing_ok=True)
        except OSError: app.logger.warning('Could not remove old image')

# Stage 14.5C: explicit table selection and QR-bound dining sessions.
DINING_TTL = 12 * 60 * 60

def dining_selection(c):
    selection = session.get('dining_selection')
    if not isinstance(selection, dict) or selection.get('expires',0) <= datetime.now().timestamp():
        return None
    row = c.execute('SELECT id,label FROM tables WHERE id=? AND active=1', (selection.get('id'),)).fetchone()
    if not row:
        return None
    if selection.get('qr'):
        key = c.execute('SELECT token FROM table_qr_keys WHERE table_id=?', (row['id'],)).fetchone()
        if not key or not secrets.compare_digest(key['token'], selection['qr']):
            return None
    return {'id':row['id'], 'label':row['label'], 'locked':bool(selection.get('qr'))}

def set_dining(row, qr=None):
    old = session.get('dining_selection')
    if old and (old.get('expires',0) <= datetime.now().timestamp() or old.get('id') != row['id'] or old.get('qr') != qr):
        session['dining_cart'] = secrets.token_urlsafe(18)
    session.setdefault('dining_cart', secrets.token_urlsafe(18))
    session['dining_selection'] = {'id':row['id'], 'qr':qr, 'expires':int(datetime.now().timestamp())+DINING_TTL}
    session['dining_csrf'] = secrets.token_urlsafe(32)

def dining_token():
    return session.setdefault('dining_csrf', secrets.token_urlsafe(32))

def dining_csrf_ok(value):
    saved = session.get('dining_csrf','')
    return bool(saved and secrets.compare_digest(saved, value))

@app.context_processor
def dining_nav_context():
    return {'dining_cart_key':session.get('dining_cart','')}

@app.get('/')
def home():
    with db() as c:
        selected = dining_selection(c)
        if not selected and session.pop('dining_selection',None):
            session['dining_cart'] = secrets.token_urlsafe(18)
            session['dining_csrf'] = secrets.token_urlsafe(32)
        active_tables=c.execute('SELECT id,label FROM tables WHERE active=1 ORDER BY id').fetchall()
        items=c.execute('SELECT m.*,c.name category FROM menu_items m JOIN categories c ON c.id=m.category_id WHERE m.available=1'+AVAILABLE_SQL+' ORDER BY c.name,m.name').fetchall()
    session.setdefault('dining_cart',secrets.token_urlsafe(18))
    suggested=request.args.get('table','')
    return render_template('menu.html',table=selected['label'] if selected else '',items=items,
        active_tables=active_tables,table_locked=bool(selected and selected['locked']),
        dining_csrf=dining_token(),suggested_table=suggested)

@app.post('/dining/select')
def select_dining_table():
    if not dining_csrf_ok(request.form.get('csrf','')): abort(403)
    with db() as c:
        current=dining_selection(c)
        if current and current['locked']:
            return redirect(url_for('home',table_notice='locked')+'#tt-menu-start')
        row=c.execute('SELECT id,label FROM tables WHERE label=? AND active=1',(request.form.get('table',''),)).fetchone()
        if not row:
            return redirect(url_for('home',table_notice='unavailable')+'#tt-menu-start')
        if not current or current['id']!=row['id']:
            set_dining(row)
    return redirect(url_for('home')+'#tt-menu-start')

@app.get('/dine/<token>')
def scan_dining_qr(token):
    if not re.fullmatch(r'[A-Za-z0-9_-]{43}',token): abort(404)
    with db() as c:
        row=c.execute('SELECT t.id,t.label FROM tables t JOIN table_qr_keys k ON k.table_id=t.id WHERE k.token=? AND t.active=1',(token,)).fetchone()
        if not row: abort(404)
        current=dining_selection(c)
        if not current or not current['locked'] or current['id']!=row['id']:
            set_dining(row,token)
    response=redirect(url_for('home'))
    response.headers['Referrer-Policy']='no-referrer'
    return response

def check_dining_order(c, data):
    if not dining_csrf_ok(request.headers.get('X-Dining-CSRF','')):
        return error('Dining session changed. Refresh the menu and try again.',403)
    selected=dining_selection(c)
    if not selected: return error('Select an active dining table or scan its QR code first.',409)
    if data.get('table')!=selected['label']:
        return error('Table changed. Refresh the menu before continuing.',409)
    return None

@app.route('/login',methods=['GET','POST'])
def login():
    err=None
    if request.method=='POST':
        with db() as c: u=c.execute('SELECT * FROM users WHERE username=?',(request.form.get('username',''),)).fetchone()
        if u and check_password_hash(u['password'],request.form.get('password','')):
            session.clear(); session.update(user=u['username'],role=u['role'])
            return redirect(url_for({'owner':'dashboard','kitchen':'kitchen','waiter':'waiter','cashier':'cashier_dashboard'}[u['role']]))
        err='Invalid username or password'
    return render_template('login.html',error=err)

@app.get('/logout')
def logout(): session.clear(); return redirect(url_for('staff_portal'))

@app.get('/dashboard')
@login_required('owner')
def dashboard(): return render_template('dashboard.html')

@app.get('/kitchen')
@login_required('owner','kitchen')
def kitchen(): return render_template('kitchen.html')

@app.get('/waiter')
@login_required('owner','waiter')
def waiter(): return render_template('waiter.html')

# Stage 14.2: explicit password setup. No default cashier password.
@app.cli.command('setup-cashier')
def setup_cashier():
    with db() as c:
        existing = c.execute("SELECT role FROM users WHERE username='cashier'").fetchone()
    if existing:
        if existing['role'] != 'cashier':
            raise click.ClickException('Username cashier is already assigned to another role; no changes made.')
        click.echo('Cashier already exists. Existing password unchanged.')
        return
    password = click.prompt('Create cashier password (minimum 12 characters)', hide_input=True, confirmation_prompt=True)
    if len(password) < 12 or len(password) > 128 or not password.strip():
        raise click.ClickException('Use a password of 12–128 characters. No account created.')
    with db() as c:
        c.execute('INSERT INTO users(username,password,role) VALUES(?,?,?)', ('cashier',generate_password_hash(password),'cashier'))
    click.echo(f'Cashier account created in {DB.resolve()}. Username: cashier')

@app.get('/cashier')
@login_required('owner','cashier')
def cashier_dashboard():
    today = datetime.now().date().isoformat()
    with db() as c:
        candidates = c.execute("""SELECT id,table_label,total FROM orders WHERE status='SERVED' AND payment_status='UNPAID'
          AND NOT EXISTS(SELECT 1 FROM pos_invoice_orders p WHERE p.order_id=orders.id) ORDER BY table_label,id""").fetchall()
        grouped = {}
        for row in candidates:
            table = grouped.setdefault(row['table_label'], {'table':row['table_label'],'orders':0,'total':Decimal('0.00'),'locked':False})
            table['orders'] += 1
            table['total'] += Decimal(str(row['total']))
            table['locked'] = table['locked'] or online_payment_locked(c,row['id'])
        pending = list(grouped.values())
        receipts = c.execute("SELECT grand_total FROM pos_invoices WHERE substr(created_at,1,10)=? AND (payment_method IS NULL OR LOWER(payment_method) NOT LIKE ?)",(today,"%test%")).fetchall()
        collection = sum((Decimal(r['grand_total']) for r in receipts),Decimal('0.00'))
        calls = c.execute("SELECT id,table_label,created_at FROM table_calls WHERE status='OPEN' AND call_type='BILL' ORDER BY id").fetchall()
        history = c.execute('SELECT id,table_label,grand_total,payment_method,cashier,created_at FROM pos_invoices ORDER BY id DESC LIMIT 30').fetchall()
    return render_template('cashier.html', pending=pending, collection=collection, paid_count=len(receipts), calls=calls,
        history=history, today=today, token=session.setdefault('cashier_csrf',secrets.token_urlsafe(32)))

@app.post('/cashier/calls/<int:cid>/resolve')
@login_required('owner','cashier')
def cashier_resolve_bill(cid):
    token = session.get('cashier_csrf','')
    if not token or not secrets.compare_digest(token,request.form.get('csrf','')): abort(403)
    with db() as c:
        changed = c.execute("UPDATE table_calls SET status='RESOLVED' WHERE id=? AND call_type='BILL' AND status='OPEN'",(cid,)).rowcount
        if not changed: abort(404)
    return redirect(url_for('cashier_dashboard')+'#bill-requests')

@app.get('/api/categories')
@login_required('owner')
def categories_api():
    with db() as c: rows=c.execute('SELECT id,name FROM categories ORDER BY name').fetchall()
    return jsonify([dict(r) for r in rows])

@app.post('/api/categories')
@login_required('owner')
def add_category():
    name=str(json_data().get('name','')).strip()
    if not 1<=len(name)<=50: return error('Enter a category name (1–50 characters)')
    try:
        with db() as c:
            if c.execute('SELECT 1 FROM categories WHERE name=? COLLATE NOCASE',(name,)).fetchone(): return error('Category already exists',409)
            id=c.execute('INSERT INTO categories(name) VALUES(?)',(name,)).lastrowid
    except sqlite3.IntegrityError: return error('Category already exists',409)
    return jsonify(id=id,name=name),201

@app.get('/api/menu')
def menu_api():
    sql='SELECT m.*,c.name category FROM menu_items m JOIN categories c ON c.id=m.category_id'
    if session.get('role')!='owner': sql+=' WHERE m.available=1'+AVAILABLE_SQL
    with db() as c: rows=c.execute(sql+' ORDER BY m.id').fetchall()
    return jsonify([dict(r) for r in rows])

def save_item(item_id=None):
    d=menu_data(); name=str(d.get('name','')).strip(); desc=str(d.get('description','')).strip()
    try: cat=int(d.get('category_id')); price=float(d.get('price'))
    except (ValueError,TypeError): return error('Invalid category or price')
    if not 1<=len(name)<=100 or len(desc)>500 or not math.isfinite(price) or not 0<price<=1000000: return error('Enter a valid name, description and positive price')
    new=None; old=None
    try:
        with db() as c:
            if not c.execute('SELECT 1 FROM categories WHERE id=?',(cat,)).fetchone(): return error('Invalid category')
            if item_id is not None:
                row=c.execute('SELECT image FROM menu_items WHERE id=?',(item_id,)).fetchone()
                if not row: return error('Item not found',404)
                old=row['image']
            new=save_image(request.files.get('image'))
            if item_id is None:
                item_id=c.execute('INSERT INTO menu_items(category_id,name,description,price,image) VALUES(?,?,?,?,?)',(cat,name,desc,round(price,2),new)).lastrowid
            else:
                c.execute('UPDATE menu_items SET category_id=?,name=?,description=?,price=?,image=? WHERE id=?',(cat,name,desc,round(price,2),new or old,item_id))
    except ValueError as e: return error(str(e))
    except Exception:
        delete_image(new); app.logger.exception('Menu save failed'); return error('Could not save menu item',500)
    if new and old and new!=old: delete_image(old)
    return jsonify(id=item_id,message='Item saved',image=new or old)

@app.post('/api/menu')
@login_required('owner')
def add_menu_item():
    result=save_item()
    return (result,201) if not isinstance(result,tuple) else result

@app.put('/api/menu/<int:item_id>')
@login_required('owner')
def edit_menu_item(item_id): return save_item(item_id)

@app.post('/api/menu/<int:item_id>/availability')
@login_required('owner')
def availability(item_id):
    value=json_data().get('available')
    if value not in (0,1,True,False): return error('Invalid availability')
    with db() as c:
        if not c.execute('UPDATE menu_items SET available=? WHERE id=?',(int(value),item_id)).rowcount: return error('Item not found',404)
    return jsonify(ok=True)

@app.delete('/api/menu/<int:item_id>')
@login_required('owner')
def archive_menu_item(item_id):
    with db() as c:
        if not c.execute('UPDATE menu_items SET available=0 WHERE id=?',(item_id,)).rowcount: return error('Item not found',404)
    return jsonify(ok=True,message='Item archived')

@app.post('/api/orders')
def create_order():
    d=json_data(); items=d.get('items'); table=d.get('table')
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        invalid=check_dining_order(c,d)
        if invalid: return invalid
        key=request.headers.get('Idempotency-Key','')
        scope=session.get('dining_cart')
        if not valid_key(key) or not isinstance(scope,str) or not scope:
            return error('Missing or invalid order key. Refresh the menu before ordering.',400)
        try:
            previous=lookup_order(c,key,scope,d)
        except ValueError as exc:
            return error(str(exc),409)
        if previous is not None:
            return jsonify(previous)
        def reject(message, code=400):
            return jsonify(error=message,order_not_created=True),code
        if not isinstance(items,list) or not 1<=len(items)<=100: return reject('Cart is empty or invalid')
        if not orders_allowed(c): return reject('The restaurant is currently closed for new orders. Please check opening hours.',409)
        if not c.execute('SELECT 1 FROM tables WHERE label=? AND active=1',(table,)).fetchone(): return reject('Invalid table')
        valid=[]; total=0; extra_needs={}
        for x in items:
            try: id=int(x['id']); qty=int(x['quantity'])
            except (KeyError,ValueError,TypeError): return reject('Invalid cart item')
            if not 1<=qty<=20: return reject('Quantity must be 1–20')
            row=c.execute('SELECT name,price FROM menu_items WHERE id=? AND available=1',(id,)).fetchone()
            if not row: return reject('An item is unavailable')
            try:
                unit_price, notes, extras = customized_line(c, id, row['price'], x)
            except ValueError as e: return reject(str(e),400)
            valid.append((row['name'],qty,unit_price,notes)); total+=unit_price*qty
            for iid, amount in extras.items(): extra_needs[iid]=extra_needs.get(iid,0)+amount*qty
        try:
            needs=order_requirements(c, items)
            needs=combined_needs(c, needs, extra_needs)
        except ValueError as e: return reject(str(e),409)
        total=round(total,2)
        oid=c.execute('INSERT INTO orders(table_label,customer_name,status,total,created_at) VALUES(?,?,?,?,?)',(table,str(d.get('customer') or 'Guest')[:80],'NEW',total,now())).lastrowid
        c.executemany('INSERT INTO order_items(order_id,item_name,quantity,unit_price,notes) VALUES(?,?,?,?,?)',[(oid,*v) for v in valid])
        deduct_order_stock(c, oid, needs)
        remember_order(c,key,scope,d,oid,total)
    return jsonify(ok=True,order_id=oid,total=total)

@app.get('/api/orders')
@login_required('owner','kitchen','waiter')
def orders_api():
    with db() as c:
        c.execute('BEGIN')  # consistent read snapshot
        out=recent_orders(c)
    return jsonify(out)

@app.post('/api/orders/<int:oid>/status')
@login_required('owner','kitchen','waiter')
def update_status(oid):
    status=json_data().get('status'); role=session['role']
    allowed={'owner':{'NEW','PREPARING','READY','SERVED','CANCELLED'},'kitchen':{'PREPARING','READY'},'waiter':{'SERVED'}}
    if not isinstance(status,str) or status not in allowed[role]: return error('Status not permitted',403)
    transitions={'NEW':{'PREPARING','CANCELLED'},'PREPARING':{'READY','CANCELLED'},'READY':{'SERVED','CANCELLED'},'SERVED':set(),'CANCELLED':set()}
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        row=c.execute('SELECT status FROM orders WHERE id=?',(oid,)).fetchone()
        if not row: return error('Order not found',404)
        if status not in transitions.get(row['status'],set()): return error('Invalid status transition',409)
        if status=='CANCELLED' and online_payment_locked(c,oid):
            return error('Online payment pending. Cancel or verify the payment link first.',409)
        try:
            c.execute('UPDATE orders SET status=? WHERE id=?',(status,oid))
        except sqlite3.IntegrityError as exc:
            if 'Paid test order requires refund review' in str(exc) or 'Order has pending online payment' in str(exc):
                return error('Payment must be reconciled before cancelling this order.',409)
            raise
        if status=='CANCELLED' and row['status']=='NEW': restore_new_cancel(c, oid)
    return jsonify(ok=True)

@app.post('/api/orders/<int:oid>/payment')
@login_required('owner')
def mark_payment(oid):
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        if online_payment_locked(c, oid): return error('Online payment pending. Verify or cancel the link in Online Payments first.',409)
        if not c.execute("UPDATE orders SET payment_status='PAID' WHERE id=? AND status!='CANCELLED'",(oid,)).rowcount: return error('Order not found or cancelled',404)
    return jsonify(ok=True)

@app.post('/api/call')
def call_staff():
    d=json_data(); table=d.get('table'); kind=d.get('type','WAITER')
    if kind not in ('WAITER','BILL'): return error('Invalid call type')
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        invalid=check_dining_order(c,d)
        if invalid: return invalid
        if not c.execute('SELECT 1 FROM tables WHERE label=? AND active=1',(table,)).fetchone(): return error('Invalid table')
        if not c.execute("SELECT 1 FROM table_calls WHERE table_label=? AND call_type=? AND status='OPEN'",(table,kind)).fetchone(): c.execute('INSERT INTO table_calls(table_label,call_type,created_at) VALUES(?,?,?)',(table,kind,now()))
    return jsonify(ok=True)

@app.get('/api/calls')
@login_required('owner','waiter')
def calls_api():
    with db() as c: rows=c.execute("SELECT * FROM table_calls WHERE status='OPEN' ORDER BY id DESC").fetchall()
    return jsonify([dict(r) for r in rows])

@app.post('/api/calls/<int:cid>/resolve')
@login_required('owner','waiter')
def resolve_call(cid):
    with db() as c:
        if not c.execute("UPDATE table_calls SET status='RESOLVED' WHERE id=?",(cid,)).rowcount: return error('Call not found',404)
    return jsonify(ok=True)

@app.get('/reports.csv')
@login_required('owner')
def reports():
    with db() as c: rows=c.execute('SELECT id,table_label,customer_name,status,payment_status,total,created_at FROM orders ORDER BY id DESC').fetchall()
    s=io.StringIO(); w=csv.writer(s); w.writerow(['Order','Table','Customer','Status','Payment','Total','Created'])
    for r in rows: w.writerow(["'"+v if isinstance(v,str) and v.startswith(('=','+','-','@','\t','\r')) else v for v in r])
    return Response(s.getvalue(),mimetype='text/csv',headers={'Content-Disposition':'attachment; filename=restaurant-orders.csv'})

@app.errorhandler(413)
def file_too_large(e): return error('Image must be at most 5 MB',413)

@app.after_request
def prevent_stale(response):
    if request.path.endswith('/app.js') or request.path.startswith('/api/') or response.mimetype=='text/html': response.headers['Cache-Control']='no-store'
    return response

# ================= TABLE MANAGEMENT =================
@app.get("/tables")
@login_required("owner")
def table_management():

    with db() as c:
        tables = c.execute("""
            SELECT t.*,
                (SELECT COUNT(*) FROM orders o
                 WHERE o.table_label = t.label) AS order_count
            FROM tables t
            ORDER BY t.id
        """).fetchall()

    return render_template(
        "tables.html",
        tables=tables,
        error=request.args.get("error", ""),
        table_admin_csrf=session.setdefault("table_admin_csrf",secrets.token_urlsafe(32))
    )


# ================= ADD NEW TABLE =================

@app.post("/tables/add")
@login_required("owner")
def add_table():
    saved=session.get("table_admin_csrf", "")
    if not saved or not secrets.compare_digest(saved, request.form.get("csrf", "")): abort(403)

    label = request.form.get("label", "").strip().upper()

    if not re.fullmatch(r"T[0-9]{2,6}", label):
        return redirect(url_for(
            "table_management",
            error="Use a table number like T07"
        ))

    try:
        with db() as c:
            c.execute(
                "INSERT INTO tables(label, active) VALUES(?, 1)",
                (label,)
            )

    except sqlite3.IntegrityError:
        return redirect(url_for(
            "table_management",
            error="This table already exists"
        ))

    return redirect(url_for("table_management"))


# ================= ACTIVATE / DEACTIVATE =================

@app.post("/tables/<int:table_id>/toggle")
@login_required("owner")
def toggle_table(table_id):
    saved=session.get("table_admin_csrf", "")
    if not saved or not secrets.compare_digest(saved, request.form.get("csrf", "")): abort(403)

    with db() as c:
        table = c.execute(
            "SELECT * FROM tables WHERE id=?",
            (table_id,)
        ).fetchone()

        if not table:
            abort(404)

        if table["label"] == "T01" and table["active"]:
            return redirect(url_for(
                "table_management",
                error="T01 is the default table and must remain active"
            ))

        c.execute(
            "UPDATE tables SET active=? WHERE id=?",
            (0 if table["active"] else 1, table_id)
        )
        if table["active"]:
            c.execute("DELETE FROM table_qr_keys WHERE table_id=?",(table_id,))

    return redirect(url_for("table_management"))


# ================= GENERATE QR CODE =================

@app.get("/tables/<int:table_id>/qr")
@login_required("owner")
def table_qr(table_id):

    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        table = c.execute('SELECT * FROM tables WHERE id=? AND active=1',(table_id,)).fetchone()
        if not table: abort(404)
        c.execute('INSERT OR IGNORE INTO table_qr_keys(table_id,token) VALUES(?,?)',(table_id,secrets.token_urlsafe(32)))
        key=c.execute('SELECT token FROM table_qr_keys WHERE table_id=?',(table_id,)).fetchone()['token']
    base_url=os.environ.get('RESTAURANT_PUBLIC_URL',request.host_url).rstrip('/')
    menu_url=f'{base_url}/dine/{key}'

    qr = qrcode.QRCode(
        version=None,
        box_size=10,
        border=4
    )

    qr.add_data(menu_url)
    qr.make(fit=True)

    image = qr.make_image(
        fill_color="black",
        back_color="white"
    )

    buffer = io.BytesIO()
    image.save(buffer, format="PNG")

    disposition = (
        "attachment"
        if request.args.get("download") == "1"
        else "inline"
    )

    return Response(
        buffer.getvalue(),
        mimetype="image/png",
        headers={
            "Content-Disposition":
                f"{disposition}; filename=Table-{table['label']}.png"
        }
    )
from billing import register_billing
register_billing(app, db, login_required)

from tracking import register_tracking
register_tracking(app, db)

from analytics import register_analytics
register_analytics(app, db, login_required)

from inventory import register_inventory, order_requirements, deduct_order_stock, restore_new_cancel, AVAILABLE_SQL
register_inventory(app, db, login_required)

from food3d import register_food3d
register_food3d(app, db, login_required)

from recommendations import register_recommendations
register_recommendations(app, db, login_required)

from customization import register_customization, customized_line, combined_needs
register_customization(app, db, login_required)

from languages import register_languages
register_languages(app, db, login_required)

from feedback import register_feedback
register_feedback(app, db, login_required)

from loyalty import register_loyalty
register_loyalty(app, db, login_required)

from payments import register_payments, locked as online_payment_locked
register_payments(app, db, login_required)

from customer_payments import register_customer_payments
register_customer_payments(app, db)

from staff_auth import register_staff_auth
register_staff_auth(app, db, login_required)

from restaurant_settings import register_restaurant_settings, orders_allowed
register_restaurant_settings(app, db, login_required)

from financial_reports import register_finance
register_finance(app, db, login_required)

register_security(app, db)

from backup_service import register_backups
register_backups(app, db, login_required, DB)

if __name__ == "__main__":
    app.run(
        debug=False,
        host="127.0.0.1",
        port=5000
    )