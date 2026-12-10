"""Local, explainable food ranking; no external AI service."""
import re, secrets, hmac, time
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from flask import jsonify, request, render_template, session, redirect, url_for, abort

TASTES = ('spicy','sweet','cheesy','refreshing','savory','high protein')
DIETS = ('unknown','vegetarian','non-vegetarian','vegan')
MOODS = {'filling','refreshing','sweet','anything'}
DEFAULTS = {'margherita pizza':'cheesy,savory','farmhouse pizza':'cheesy,savory','classic burger':'savory','cold coffee':'refreshing,sweet','brownie':'sweet','french fries':'savory'}

def cents(n):
    v=Decimal(str(n))
    if not v.is_finite() or v<0 or v>1000000: raise ValueError('Invalid amount')
    return int((v*100).quantize(Decimal('1'),rounding=ROUND_HALF_UP))

def ids(value):
    if not isinstance(value,list) or len(value)>2000: raise ValueError('Invalid item list')
    if any(type(x) is not int or x<=0 for x in value): raise ValueError('Invalid item ID')
    return set(value)

def tags_for(row):
    raw=row['tags'] if row['tags'] is not None else DEFAULTS.get(row['name'].casefold(),'')
    return set(raw.split(','))-{''}

def rank(rows, budget, taste, mood, diet, cart, popular, previous):
    ranked=[]
    for row in rows:
        if row['id'] in cart or row['price_cents']>budget or not row['enabled']: continue
        tags=tags_for(row)
        if diet!='any' and not (row['diet']==diet or diet=='vegetarian' and row['diet']=='vegan'): continue
        if taste!='any' and taste not in tags: continue
        if mood=='refreshing' and 'refreshing' not in tags: continue
        if mood=='sweet' and 'sweet' not in tags: continue
        if mood=='filling' and not (row['category'].casefold() in ('pizza','burgers','burger','chinese','main course','mains') or 'high protein' in tags): continue
        why=['Within remaining budget']; score=10
        if taste!='any': score+=20; why.append('Matches your taste')
        if mood!='anything': score+=15; why.append('Matches your craving')
        if diet!='any': score+=10; why.append('Admin-labelled dietary preference')
        n=popular.get(row['name'],0); p=previous.get(row['name'],0)
        if n: score+=min(10,n); why.append('Previously ordered by guests')
        if p: score+=min(8,p*2); why.append('Ordered in this browser before')
        if cart and row['category'].casefold() in ('drinks','desserts'): score+=4; why.append('Possible cart add-on')
        ranked.append(dict(id=row['id'],name=row['name'],price=row['price_cents']/100,category=row['category'],reason=' · '.join(why),score=score))
    return sorted(ranked,key=lambda r:(-r['score'],r['price'],r['id']))

def register_recommendations(app, db, login_required):
    with db() as c:
        c.executescript('''CREATE TABLE IF NOT EXISTS recommendation_preferences(item_id INTEGER PRIMARY KEY REFERENCES menu_items(id) ON DELETE CASCADE, tags TEXT NOT NULL DEFAULT '', diet TEXT NOT NULL DEFAULT 'unknown', enabled INTEGER NOT NULL DEFAULT 1);
        CREATE TABLE IF NOT EXISTS recommendation_settings(id INTEGER PRIMARY KEY CHECK(id=1), enabled INTEGER NOT NULL DEFAULT 1);
        INSERT OR IGNORE INTO recommendation_settings(id,enabled) VALUES(1,1);''')
    def menu_rows(c):
        return c.execute('''SELECT m.id,m.name,m.price,m.available,k.name category,p.tags,COALESCE(p.diet,'unknown') diet,COALESCE(p.enabled,1) enabled FROM menu_items m JOIN categories k ON k.id=m.category_id LEFT JOIN recommendation_preferences p ON p.item_id=m.id ORDER BY k.name,m.name''').fetchall()
    def active(c): return bool(c.execute('SELECT enabled FROM recommendation_settings WHERE id=1').fetchone()[0])
    @app.get('/api/customer/recommendations/settings')
    def recommendation_settings():
        with db() as c: return jsonify(enabled=active(c))
    @app.post('/api/customer/recommendations')
    def recommend_food():
        d=request.get_json(silent=True)
        if not isinstance(d,dict): return jsonify(error='Invalid request'),400
        try:
            budget=cents(d.get('budget',500)); eligible=ids(d.get('menu_ids',[])); cart=d.get('cart',[])
            if not isinstance(cart,list) or len(cart)>200: raise ValueError('Invalid cart')
            qty={}
            for entry in cart:
                if not isinstance(entry,dict) or type(entry.get('id')) is not int or type(entry.get('quantity')) is not int or not 1<=entry['quantity']<=20 : raise ValueError('Invalid cart')
                qty[entry['id']]=qty.get(entry['id'],0)+entry['quantity']
            taste=d.get('taste','any'); mood=d.get('mood','anything'); diet=d.get('diet','any')
            if taste not in ('any',*TASTES) or mood not in MOODS or diet not in ('any',*DIETS[1:]): raise ValueError('Invalid preferences')
        except (ValueError,TypeError,InvalidOperation): return jsonify(error='Check budget, preferences and cart.'),400
        with db() as c:
            if not active(c): return jsonify(enabled=False,items=[],combo=[])
            rows=[dict(r) for r in menu_rows(c) if r['available'] and r['id'] in eligible]
            rows_by_id={r['id']:r for r in rows}
            if any(i not in rows_by_id for i in qty): return jsonify(error='A cart item is unavailable. Refresh the menu and check your bag.'),409
            for row in rows: row['price_cents']=cents(row['price'])
            from customization import selection
            try:
                spent=sum(selection(c,entry['id'],rows_by_id[entry['id']]['price'],entry.get('option_ids',[]))[0]*entry['quantity'] for entry in cart)
            except ValueError as e: return jsonify(error=str(e)),409
            remaining=budget-spent
            popular=dict(c.execute("SELECT i.item_name,SUM(i.quantity) FROM order_items i JOIN orders o ON o.id=i.order_id WHERE o.status='SERVED' GROUP BY i.item_name").fetchall())
            previous={}
            if d.get('history') is True:
                from tracking import _token, _digest
                token=_token()
                if token:
                    previous=dict(c.execute("SELECT i.item_name,SUM(i.quantity) FROM order_items i JOIN orders o ON o.id=i.order_id JOIN customer_tracking t ON t.order_id=o.id WHERE t.browser_hash=? AND t.expires_at>? AND o.status='SERVED' GROUP BY i.item_name",(_digest(token),int(time.time()))).fetchall())
        ranked=rank(rows,max(-1,remaining),taste,mood,diet,qty,popular,previous)
        # Both dishes must match selected constraints; prefer different categories.
        pair=[]
        for i,a in enumerate(ranked[:30]):
            for b in ranked[i+1:30]:
                if a['category']!=b['category'] and cents(a['price'])+cents(b['price'])<=remaining:
                    pair=[a,b]; break
            if pair: break
        response=jsonify(enabled=True,remaining=remaining/100,items=ranked[:6],combo=pair)
        response.headers['Cache-Control']='no-store'; return response
    @app.route('/recommendations',methods=['GET','POST'])
    @login_required('owner')
    def recommendations_admin():
        if request.method=='POST':
            expected=session.get('recommendation_csrf',''); actual=request.form.get('csrf','')
            if not expected or not hmac.compare_digest(expected.encode(),actual.encode()): abort(403)
            with db() as c:
                if request.form.get('action')=='global':
                    c.execute('UPDATE recommendation_settings SET enabled=? WHERE id=1',(int(request.form.get('enabled')=='1'),))
                else:
                    item_id=request.form.get('item_id',type=int); tags=set(request.form.getlist('tags')); diet=request.form.get('diet','unknown')
                    if not item_id or not tags.issubset(TASTES) or diet not in DIETS or not c.execute('SELECT 1 FROM menu_items WHERE id=?',(item_id,)).fetchone(): abort(400)
                    c.execute('INSERT INTO recommendation_preferences(item_id,tags,diet,enabled) VALUES(?,?,?,?) ON CONFLICT(item_id) DO UPDATE SET tags=excluded.tags,diet=excluded.diet,enabled=excluded.enabled',(item_id,','.join(sorted(tags)),diet,int(request.form.get('enabled')=='1')))
            return redirect(url_for('recommendations_admin'))
        if 'recommendation_csrf' not in session: session['recommendation_csrf']=secrets.token_urlsafe(24)
        with db() as c:
            rows=[dict(r, selected=tags_for(r)) for r in menu_rows(c)]; enabled=active(c)
        return render_template('recommendations_admin.html',rows=rows,tastes=TASTES,diets=DIETS,enabled=enabled,csrf=session['recommendation_csrf'])
