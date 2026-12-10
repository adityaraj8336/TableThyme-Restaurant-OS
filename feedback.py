"""Private, verified-order feedback. No external services."""
import csv, hashlib, io, re, secrets, time
from datetime import datetime
from flask import abort, redirect, render_template, request, session, url_for, Response

TAGS = ('Delicious food','Quick service','Friendly staff','Cleanliness','Good ambience','Value for money')
TAG_HI = ('स्वादिष्ट खाना','तेज़ सेवा','मिलनसार स्टाफ','साफ़-सफ़ाई','अच्छा माहौल','पैसे का सही मूल्य')

def init_feedback(c):
    c.executescript('''CREATE TABLE IF NOT EXISTS guest_feedback (
        order_id INTEGER PRIMARY KEY REFERENCES orders(id), rating INTEGER NOT NULL CHECK(rating BETWEEN 1 AND 5),
        food INTEGER NOT NULL, service INTEGER NOT NULL, cleanliness INTEGER NOT NULL,
        tags TEXT NOT NULL, comment TEXT NOT NULL, created_at TEXT NOT NULL,
        resolved INTEGER NOT NULL DEFAULT 0 CHECK(resolved IN (0,1)));
        CREATE TABLE IF NOT EXISTS guest_item_feedback (
        order_id INTEGER NOT NULL REFERENCES guest_feedback(order_id), item_name TEXT NOT NULL,
        rating INTEGER NOT NULL CHECK(rating BETWEEN 1 AND 5), PRIMARY KEY(order_id,item_name));''')

def eligible(c, browser_hash, now):
    if not browser_hash: return []
    return c.execute('''SELECT o.id,o.table_label,o.created_at FROM orders o
        JOIN customer_tracking t ON t.order_id=o.id
        WHERE t.browser_hash=? AND t.expires_at>? AND o.status='SERVED' AND o.payment_status='PAID'
        AND NOT EXISTS(SELECT 1 FROM guest_feedback f WHERE f.order_id=o.id)
        ORDER BY o.id DESC''',(browser_hash,now)).fetchall()

def dishes(c, oid):
    return [r['item_name'] for r in c.execute('SELECT DISTINCT item_name FROM order_items WHERE order_id=? ORDER BY item_name',(oid,))]

def browser_hash():
    token=request.cookies.get('tt_customer_tracking','')
    return hashlib.sha256(token.encode('ascii')).hexdigest() if re.fullmatch(r'[A-Za-z0-9_-]{43}',token) else None

def register_feedback(app, db, login_required):
    with db() as c: init_feedback(c)
    def csrf():
        if 'feedback_csrf' not in session: session['feedback_csrf']=secrets.token_urlsafe(32)
        return session['feedback_csrf']
    def check_csrf():
        if not secrets.compare_digest(str(session.get('feedback_csrf','!')),request.form.get('csrf','')): abort(403)
    def lang(): return 'hi' if request.args.get('lang')=='hi' else 'en'
    @app.route('/feedback',methods=['GET','POST'])
    def guest_feedback_page():
        language=lang(); error=''; key=browser_hash()
        with db() as c:
            if request.method=='POST':
                check_csrf(); c.execute('BEGIN IMMEDIATE')
                try:
                    oid=int(request.form.get('order_id',''))
                    if oid not in {r['id'] for r in eligible(c,key,int(time.time()))}: raise ValueError('This order is not eligible or has already been reviewed.')
                    values=[int(request.form.get(k,'')) for k in ('rating','food','service','cleanliness')]
                    if any(not 1<=x<=5 for x in values): raise ValueError('Choose ratings from 1 to 5.')
                    tags='; '.join(t for t in TAGS if t in request.form.getlist('tags'))
                    comment=request.form.get('comment','').strip()
                    if len(comment)>500: raise ValueError('Feedback must be at most 500 characters.')
                    scores=[]
                    for i,name in enumerate(dishes(c,oid)):
                        score=request.form.get('item_'+str(i),'')
                        if score:
                            n=int(score)
                            if not 1<=n<=5: raise ValueError('Invalid dish rating.')
                            scores.append((oid,name,n))
                    c.execute('INSERT INTO guest_feedback(order_id,rating,food,service,cleanliness,tags,comment,created_at) VALUES(?,?,?,?,?,?,?,?)',(oid,*values,tags,comment,datetime.now().isoformat(timespec='seconds')))
                    c.executemany('INSERT INTO guest_item_feedback VALUES(?,?,?)',scores)
                    return redirect(url_for('guest_feedback_page',lang=language,thanks=1))
                except ValueError as e: error=str(e)
            orders=eligible(c,key,int(time.time()))
            try: selected=int(request.args.get('order',orders[0]['id'] if orders else 0))
            except ValueError: selected=0
            if selected not in {r['id'] for r in orders}: selected=orders[0]['id'] if orders else 0
            items=dishes(c,selected) if selected else []
        response=app.make_response(render_template('feedback_guest.html',orders=orders,selected=selected,items=items,lang=language,token=csrf(),tags=list(zip(TAGS,TAG_HI)),error=error,thanks=request.args.get('thanks')=='1'))
        response.headers['Cache-Control']='no-store'; return response

    def review_rows(c):
        start=request.args.get('start',''); end=request.args.get('end',''); table=request.args.get('table','').strip()
        for s in (start,end):
            if s:
                try: datetime.strptime(s,'%Y-%m-%d')
                except ValueError: abort(400,'Invalid date')
        if start and end and start>end: abort(400,'Invalid date range')
        return c.execute('''SELECT f.*,o.table_label FROM guest_feedback f JOIN orders o ON o.id=f.order_id
            WHERE (?='' OR substr(f.created_at,1,10)>=?) AND (?='' OR substr(f.created_at,1,10)<=?) AND (?='' OR o.table_label=?) ORDER BY f.created_at DESC''',(start,start,end,end,table,table)).fetchall()
    @app.get('/feedback/admin')
    @login_required('owner')
    def feedback_admin():
        with db() as c:
            rows=review_rows(c); ids={r['order_id'] for r in rows}; counts={}
            for r in c.execute('SELECT * FROM guest_item_feedback'):
                if r['order_id'] in ids: counts.setdefault(r['item_name'],[]).append(r['rating'])
        stats={k:round(sum(r[k] for r in rows)/len(rows),2) if rows else None for k in ('rating','food','service','cleanliness')}
        items=sorted([(k,round(sum(v)/len(v),2),len(v)) for k,v in counts.items()],key=lambda x:(-x[1],x[0]))
        return render_template('feedback_admin.html',rows=rows,stats=stats,items=items,token=csrf(),positive=sum(r['rating']>=4 for r in rows),negative=sum(r['rating']<=2 for r in rows),pending=sum(r['rating']<=2 and not r['resolved'] for r in rows))
    @app.post('/feedback/admin/<int:oid>/resolve')
    @login_required('owner')
    def feedback_resolve(oid):
        check_csrf()
        with db() as c: c.execute('UPDATE guest_feedback SET resolved=1 WHERE order_id=? AND rating<=2',(oid,))
        return redirect(url_for('feedback_admin'))
    @app.get('/feedback/export.csv')
    @login_required('owner')
    def feedback_export():
        with db() as c: rows=review_rows(c)
        s=io.StringIO(); w=csv.writer(s); w.writerow(['Order','Table','Overall','Food','Service','Cleanliness','Tags','Comment','Date','Resolved'])
        def safe(v): return "'"+v if isinstance(v,str) and v.lstrip().startswith(('=','+','-','@','\t','\r','\n')) else v
        for r in rows: w.writerow([safe(r[k]) for k in ('order_id','table_label','rating','food','service','cleanliness','tags','comment','created_at','resolved')])
        return Response('\ufeff'+s.getvalue(),mimetype='text/csv',headers={'Content-Disposition':'attachment; filename=guest-feedback.csv'})
