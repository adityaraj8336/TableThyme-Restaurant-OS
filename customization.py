"""Owner-configurable item modifiers; all checkout prices and stock are server-side."""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import secrets
from flask import abort, jsonify, render_template, request, redirect, url_for, session


def money_cents(value):
    try:
        n = Decimal(str(value))
        if not n.is_finite() or abs(n)>100000: raise ValueError('Invalid price')
        return int((n*100).quantize(Decimal('1'), rounding=ROUND_HALF_UP))
    except (InvalidOperation, TypeError): raise ValueError('Invalid price')


def selection(c, item_id, base_price, ids):
    if not isinstance(ids,list) or len(ids)>20 or any(type(i) is not int or i<=0 for i in ids) or len(set(ids))!=len(ids):
        raise ValueError('Invalid customization selection')
    rows=[]; single=set(); extras={}; price=money_cents(base_price)
    for option in sorted(ids):
        r=c.execute('''SELECT o.*,g.name AS group_name,g.mode FROM cust_options o JOIN cust_groups g ON g.id=o.group_id
          WHERE o.id=? AND g.menu_id=? AND o.active=1 AND g.active=1''',(option,item_id)).fetchone()
        if not r: raise ValueError('A customization is no longer available. Refresh your menu.')
        if r['mode']=='single' and r['group_id'] in single: raise ValueError('Choose only one option in '+r['group_name'])
        single.add(r['group_id']); price+=r['price_cents']; rows.append(r['group_name']+': '+r['name'])
        if r['ingredient_id'] is not None:
            iid=r['ingredient_id']; extras[iid]=extras.get(iid,0)+r['extra_qty']
    if price<0: raise ValueError('Invalid customized price')
    return price, '; '.join(rows), extras


def customized_line(c, item_id, base_price, x):
    price, details, extras=selection(c,item_id,base_price,x.get('option_ids',[]))
    notes=x.get('notes','')
    if not isinstance(notes,str) or len(notes)>200: raise ValueError('Special instructions must be at most 200 characters')
    notes=' '.join(notes.split())
    return price/100, ' | '.join(v for v in (details, 'Request: '+notes if notes else '') if v), extras


def combined_needs(c, base, extra):
    for iid,qty in extra.items(): base[iid]=base.get(iid,0)+qty
    for iid,qty in base.items():
        r=c.execute('SELECT name,qty FROM inv_ingredients WHERE id=?',(iid,)).fetchone()
        if not r or r['qty']<qty: raise ValueError('Insufficient stock: '+(r['name'] if r else 'ingredient'))
    return base


def register_customization(app, db, login_required):
    with db() as c:
        c.executescript('''CREATE TABLE IF NOT EXISTS cust_groups(id INTEGER PRIMARY KEY,menu_id INTEGER NOT NULL REFERENCES menu_items(id),name TEXT NOT NULL,mode TEXT NOT NULL CHECK(mode IN ('single','multiple')),active INTEGER NOT NULL DEFAULT 1);
        CREATE TABLE IF NOT EXISTS cust_options(id INTEGER PRIMARY KEY,group_id INTEGER NOT NULL REFERENCES cust_groups(id),name TEXT NOT NULL,price_cents INTEGER NOT NULL DEFAULT 0,ingredient_id INTEGER REFERENCES inv_ingredients(id),extra_qty INTEGER NOT NULL DEFAULT 0,active INTEGER NOT NULL DEFAULT 1);
        CREATE INDEX IF NOT EXISTS cust_group_menu ON cust_groups(menu_id);
        CREATE INDEX IF NOT EXISTS cust_option_group ON cust_options(group_id);''')
        # Demo options only on first install, not on every restart. No invented recipe or ingredient mappings.
        c.execute('CREATE TABLE IF NOT EXISTS cust_settings(id INTEGER PRIMARY KEY CHECK(id=1),seeded INTEGER NOT NULL)')
        if not c.execute('SELECT 1 FROM cust_settings WHERE id=1').fetchone():
            for r in c.execute('SELECT m.id,m.name,k.name category FROM menu_items m JOIN categories k ON k.id=m.category_id').fetchall():
                if r['name'].casefold() in ('margherita pizza','farmhouse pizza'):
                    groups=[('Size','single',[('Regular',0),('Large',12000)]),('Crust','single',[('Regular',0),('Thin crust',0),('Cheese burst',6000)]),('Extra toppings','multiple',[('Extra cheese',4000),('Extra paneer',5000),('Extra vegetables',3000)])]
                elif r['name'].casefold()=='cold coffee': groups=[('Sweetness','single',[('Regular',0),('Less sugar',0),('No added sugar',0)])]
                else: continue
                for name,mode,opts in groups:
                    gid=c.execute('INSERT INTO cust_groups(menu_id,name,mode,active) VALUES(?,?,?,0)',(r['id'],name,mode)).lastrowid
                    c.executemany('INSERT INTO cust_options(group_id,name,price_cents) VALUES(?,?,?)',[(gid,n,p) for n,p in opts])
            c.execute('INSERT INTO cust_settings VALUES(1,1)')
    @app.get('/api/customer/customizations/<int:item_id>')
    def customer_customizations(item_id):
        with db() as c:
            r=c.execute('SELECT id,name,price FROM menu_items WHERE id=? AND available=1',(item_id,)).fetchone()
            if not r: return jsonify(error='Item unavailable'),404
            groups=[]
            for g in c.execute('SELECT * FROM cust_groups WHERE menu_id=? AND active=1 ORDER BY id',(item_id,)):
                opts=[dict(o) for o in c.execute('''SELECT o.id,o.name,o.price_cents,CASE WHEN o.ingredient_id IS NULL THEN 1 WHEN i.qty>=o.extra_qty THEN 1 ELSE 0 END AS in_stock FROM cust_options o LEFT JOIN inv_ingredients i ON i.id=o.ingredient_id WHERE o.group_id=? AND o.active=1 ORDER BY o.id''',(g['id'],))]
                if opts: groups.append(dict(id=g['id'],name=g['name'],mode=g['mode'],options=opts))
            return jsonify(id=r['id'],name=r['name'],price=r['price'],groups=groups)
    @app.route('/customizations',methods=['GET','POST'])
    @login_required('owner')
    def customization_admin():
        mid=request.values.get('item',type=int); error=''
        if request.method=='POST':
            expected=session.get('customization_csrf','')
            if not expected or not secrets.compare_digest(expected.encode(),request.form.get('csrf','').encode()): abort(403)
            try:
                with db() as c:
                    if not c.execute('SELECT 1 FROM menu_items WHERE id=?',(mid,)).fetchone(): raise ValueError('Select a menu item')
                    f=request.form; action=f.get('action'); gid=f.get('group',type=int); oid=f.get('option',type=int)
                    def name():
                        n=f.get('name','').strip()
                        if not 1<=len(n)<=60: raise ValueError('Enter a name up to 60 characters')
                        return n
                    if action in ('group_add','group_edit'):
                        mode=f.get('mode')
                        if mode not in ('single','multiple'): raise ValueError('Invalid selection mode')
                        values=(name(),mode,int(f.get('active')=='1'))
                        if action=='group_add': c.execute('INSERT INTO cust_groups(name,mode,active,menu_id) VALUES(?,?,?,?)',(*values,mid))
                        elif not c.execute('UPDATE cust_groups SET name=?,mode=?,active=? WHERE id=? AND menu_id=?',(*values,gid,mid)).rowcount: raise ValueError('Group not found')
                    elif action in ('option_add','option_edit'):
                        if not c.execute('SELECT 1 FROM cust_groups WHERE id=? AND menu_id=?',(gid,mid)).fetchone(): raise ValueError('Group not found')
                        p=money_cents(f.get('price','0')); iid=f.get('ingredient',type=int); qty=0
                        if iid:
                            try:
                                n=Decimal(f.get('extra_qty','0'))
                                if not n.is_finite() or not 0<n<=100000: raise ValueError('Enter positive extra stock quantity')
                                qty=int((n*1000).quantize(Decimal('1'),rounding=ROUND_HALF_UP))
                            except InvalidOperation: raise ValueError('Invalid stock quantity')
                            if not qty or not c.execute('SELECT 1 FROM inv_ingredients WHERE id=?',(iid,)).fetchone(): raise ValueError('Select a valid ingredient and amount')
                        values=(name(),p,iid or None,qty,int(f.get('active')=='1'))
                        if action=='option_add': c.execute('INSERT INTO cust_options(name,price_cents,ingredient_id,extra_qty,active,group_id) VALUES(?,?,?,?,?,?)',(*values,gid))
                        elif not c.execute('UPDATE cust_options SET name=?,price_cents=?,ingredient_id=?,extra_qty=?,active=? WHERE id=? AND group_id=?',(*values,oid,gid)).rowcount: raise ValueError('Option not found')
                    else: raise ValueError('Invalid action')
                return redirect(url_for('customization_admin',item=mid))
            except ValueError as e: error=str(e)
        token=session.setdefault('customization_csrf',secrets.token_urlsafe(24))
        with db() as c:
            items=c.execute('SELECT id,name,price FROM menu_items ORDER BY name').fetchall(); mid=mid or (items[0]['id'] if items else None)
            ingredients=c.execute('SELECT id,name,unit FROM inv_ingredients ORDER BY name').fetchall(); groups=[]
            for g in c.execute('SELECT * FROM cust_groups WHERE menu_id=? ORDER BY id',(mid,)):
                groups.append(dict(g,options=c.execute('SELECT * FROM cust_options WHERE group_id=? ORDER BY id',(g['id'],)).fetchall()))
        return render_template('customization_admin.html',items=items,mid=mid,ingredients=ingredients,groups=groups,token=token,error=error)
