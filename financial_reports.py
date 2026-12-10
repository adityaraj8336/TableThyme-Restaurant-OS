"""Owner financial overview; SQLite local timestamps, immutable order history."""
import csv, io, json, secrets, time
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from collections import defaultdict

PERIODS={'today':'Today','yesterday':'Yesterday','week':'This week','month':'This month','year':'This year','all':'All time','custom':'Custom dates','session':'Since last reset'}
CATEGORIES=('Food ingredients / COGS','Staff salary','Rent','Electricity','Water','Packaging','Maintenance','Marketing','Internet','Other','Refund (manual adjustment)')

def cents(v):
    return int((Decimal(str(v))*100).quantize(Decimal('1'), rounding=ROUND_HALF_UP))
def money(v): return f'{Decimal(v)/100:,.2f}'
def stamp(): return datetime.now().isoformat(timespec='microseconds')
def initialize(c):
    c.executescript('''CREATE TABLE IF NOT EXISTS finance_expenses(id INTEGER PRIMARY KEY, expense_date TEXT NOT NULL, category TEXT NOT NULL, amount_cents INTEGER NOT NULL CHECK(amount_cents>0), description TEXT NOT NULL, created_at TEXT NOT NULL, created_by TEXT NOT NULL, voided_at TEXT, voided_by TEXT);
    CREATE TABLE IF NOT EXISTS finance_closings(id INTEGER PRIMARY KEY, start_at TEXT NOT NULL, end_at TEXT NOT NULL, created_by TEXT NOT NULL, summary_json TEXT NOT NULL);
    CREATE INDEX IF NOT EXISTS finance_expense_date ON finance_expenses(expense_date);''')

def bounds(args, last=None, now=None):
    now=now or datetime.now(); today=now.date(); p=args.get('period','today')
    if p not in PERIODS: raise ValueError('Invalid reporting period.')
    start=today; end=today
    if p=='yesterday': start=end=today-timedelta(days=1)
    elif p=='week': start=today-timedelta(days=today.weekday())
    elif p=='month': start=today.replace(day=1)
    elif p=='year': start=today.replace(month=1,day=1)
    elif p=='all': start=date(1,1,1)
    elif p=='session': return p,last or today.isoformat(),(today+timedelta(days=1)).isoformat()
    elif p=='custom':
        try: start=date.fromisoformat(args.get('start',''));end=date.fromisoformat(args.get('end',''))
        except (ValueError,TypeError): raise ValueError('Choose valid start and end dates.')
        if start>end or end>today or (end-start).days>3660: raise ValueError('Choose a valid range, up to 10 years, ending no later than today.')
    return p,start.isoformat(),(end+timedelta(days=1)).isoformat()

def collect(c,lo,hi,session_mode=False):
    # Orders use creation time; invoices use receipt creation time. Do not sum orders into revenue.
    orders=[dict(r) for r in c.execute('SELECT id,table_label,status,payment_status,total,created_at FROM orders WHERE created_at>=? AND created_at<? ORDER BY id',(lo,hi))]
    invoices=[dict(r) for r in c.execute('SELECT id,table_label,created_at,subtotal,discount_amount,tax_amount,grand_total,payment_method FROM pos_invoices WHERE created_at>=? AND created_at<? ORDER BY id',(lo,hi))]
    real=[i for i in invoices if 'test' not in i['payment_method'].lower()]; test=[i for i in invoices if 'test' in i['payment_method'].lower()]
    valid={i['id'] for i in real}; payments=defaultdict(int); tables=defaultdict(int); dishes=defaultdict(lambda:[0,0])
    for i in real:
        payments[i['payment_method']]+=cents(i['grand_total']);tables[i['table_label']]+=cents(i['grand_total'])
    for r in c.execute('SELECT l.invoice_id,l.item_name,l.quantity,l.line_total FROM pos_invoice_lines l JOIN pos_invoices i ON i.id=l.invoice_id WHERE i.created_at>=? AND i.created_at<?',(lo,hi)):
        if r['invoice_id'] in valid: dishes[r['item_name']][0]+=r['quantity'];dishes[r['item_name']][1]+=cents(r['line_total'])
    loyalty=0
    if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='loyalty_ledger'").fetchone():
        loyalty=sum(cents(r['discount']) for r in c.execute('SELECT l.invoice_id,l.discount FROM loyalty_ledger l JOIN pos_invoices i ON i.id=l.invoice_id WHERE i.created_at>=? AND i.created_at<?',(lo,hi)) if r['invoice_id'] in valid)
    # Calendar expenses are attributed by expense_date. Session expenses use entry time, not calendar date.
    field='created_at' if session_mode else 'expense_date'; elo=lo if session_mode else lo[:10]; ehi=hi if session_mode else hi[:10]
    expenses=[dict(r) for r in c.execute(f'SELECT * FROM finance_expenses WHERE voided_at IS NULL AND {field}>=? AND {field}<? ORDER BY id',(elo,ehi))]
    by_cat=defaultdict(int)
    for e in expenses: by_cat[e['category']]+=e['amount_cents']
    subtotal=sum(cents(i['subtotal']) for i in real); discount=sum(cents(i['discount_amount']) for i in real); tax=sum(cents(i['tax_amount']) for i in real); receipts=sum(cents(i['grand_total']) for i in real)
    net=subtotal-discount; refunds=by_cat.get('Refund (manual adjustment)',0); cost=by_cat.get('Food ingredients / COGS',0); operating=sum(by_cat.values())-refunds-cost
    active=[o for o in orders if o['status']!='CANCELLED']; pending=[o for o in active if o['payment_status']!='PAID']
    metrics={'Orders':len(orders),'Completed / served':sum(o['status']=='SERVED' for o in orders),'Cancelled':len(orders)-len(active),'Unpaid orders':len(pending),'Order value':sum(cents(o['total']) for o in active),'Unpaid order value':sum(cents(o['total']) for o in pending),'Paid invoices':len(real),'Gross billed sales':subtotal,'Invoice discounts':discount,'Loyalty discount (included above)':loyalty,'Tax collected':tax,'Payment receipts':receipts,'Net sales before refund adjustments':net,'Manual refund adjustments':refunds,'Food cost entered':cost,'Operating expenses entered':operating,'Total recorded expenses (excluding refunds)':cost+operating,'Estimated gross profit':net-refunds-cost,'Estimated net profit / loss':net-refunds-cost-operating,'Test invoice count':len(test),'Test payment value (excluded)':sum(cents(i['grand_total']) for i in test)}
    return dict(metrics=metrics,orders=orders,invoices=invoices,expenses=expenses,payments=sorted(payments.items()),tables=sorted(tables.items()),dishes=sorted([(k,*v) for k,v in dishes.items()],key=lambda x:(-x[1],x[0])),categories=sorted(by_cat.items()),session_mode=session_mode)

COUNTS={'Orders','Completed / served','Cancelled','Unpaid orders','Paid invoices','Test invoice count'}
def margin(d):
    m=d['metrics']; net=m['Net sales before refund adjustments']-m['Manual refund adjustments']
    return round(100*m['Estimated net profit / loss']/net,2) if net>0 else None

def sections(d,lo,hi):
    yield 'Summary',['Metric','Value'],[['Period start',lo],['End exclusive',hi]]+[[k,v if k in COUNTS else float(Decimal(v)/100)] for k,v in d['metrics'].items()]+[['Estimated profit margin (%)', margin(d) if margin(d) is not None else 'N/A']]
    for key,title in [('payments','Payment methods'),('tables','Table receipts'),('categories','Expense categories')]:
        yield title,['Name','INR'],[[k,float(Decimal(v)/100)] for k,v in d[key]]
    yield 'Food sales',['Item','Quantity','Gross line value INR'],[[k,q,float(Decimal(v)/100)] for k,q,v in d['dishes']]
    yield 'Orders',['ID','Table','Status','Payment status','Order value INR','Created'],[[o[k] for k in ('id','table_label','status','payment_status','total','created_at')] for o in d['orders']]
    yield 'Invoices',['ID','Table','Date','Subtotal','Discount','Tax','Paid total','Method'],[[i['id'],i['table_label'],i['created_at'],*[float(Decimal(i[k])) for k in ('subtotal','discount_amount','tax_amount','grand_total')],i['payment_method']] for i in d['invoices']]
    yield 'Expenses',['ID','Expense date','Category','INR','Description','Entry date'],[[e['id'],e['expense_date'],e['category'],float(Decimal(e['amount_cents'])/100),e['description'],e['created_at']] for e in d['expenses']]
def safe(v):
    return "'"+v if isinstance(v,str) and (v.lstrip().startswith(('=','+','-','@')) or v.startswith(('\t','\r','\n'))) else v

def csv_report(d,lo,hi):
    f=io.StringIO(); w=csv.writer(f)
    for title,headers,rows in sections(d,lo,hi):
        w.writerow([title]);w.writerow(headers);w.writerows([[safe(v) for v in r] for r in rows]);w.writerow([])
    return '\ufeff'+f.getvalue()

def add_expense(c,form,actor):
    category=form.get('category',''); desc=form.get('description','').strip()
    try:
        dt=date.fromisoformat(form.get('expense_date','')); val=Decimal(form.get('amount',''))
        if not val.is_finite() or val<=0 or val>Decimal('100000000') or val!=val.quantize(Decimal('.01')) or dt>date.today(): raise ValueError
        amount=cents(val)
    except (ValueError,InvalidOperation,TypeError): raise ValueError('Enter a valid past/today date and positive amount with up to 2 decimals.')
    if category not in CATEGORIES or len(desc)>500: raise ValueError('Invalid category or description.')
    c.execute('INSERT INTO finance_expenses(expense_date,category,amount_cents,description,created_at,created_by) VALUES(?,?,?,?,?,?)',(dt.isoformat(),category,amount,desc,stamp(),actor))

def register_finance(app,db,login_required):
    from flask import abort, render_template, request, session, redirect, url_for, Response, send_file
    from werkzeug.security import check_password_hash
    with db() as c: initialize(c)
    def owner(c):
        u=c.execute("SELECT u.password FROM users u JOIN owner_credentials o ON o.user_id=u.id JOIN staff_access a ON a.user_id=u.id WHERE o.slot=1 AND u.username=? AND u.role='owner' AND a.state='active'",(session.get('user'),)).fetchone()
        if not u: abort(403)
        return u
    def token():
        if 'finance_csrf' not in session: session['finance_csrf']=secrets.token_urlsafe(32)
        return session['finance_csrf']
    def view(c):
        if not c.in_transaction: c.execute('BEGIN')
        owner(c); last=c.execute('SELECT end_at FROM finance_closings ORDER BY id DESC LIMIT 1').fetchone()
        p,lo,hi=bounds(request.args,last[0] if last else None)
        return dict(finance=collect(c,lo,hi,p=='session'),period=p,lo=lo,hi=hi,periods=PERIODS,counts=COUNTS,finance_money=money,finance_margin=margin,finance_token=token(),end_date=(date.fromisoformat(hi[:10])-timedelta(days=1)).isoformat(),today=date.today().isoformat(),categories=CATEGORIES)
    @app.context_processor
    def finance_overview():
        if request.path!='/dashboard' or session.get('role')!='owner': return {}
        try:
            with db() as c: return view(c)
        except ValueError: return {'finance_error':'Invalid date range. Open Financial Reports to choose dates.'}
    @app.route('/owner/finance',methods=['GET','POST'])
    @login_required('owner')
    def owner_finance():
        error=None
        if request.method=='POST':
            if not secrets.compare_digest(token(),request.form.get('csrf','')): abort(403)
            try:
                with db() as c:
                    u=owner(c); action=request.form.get('action'); actor=session['user']
                    if action in ('void','close'):
                        if time.time()-session.get('finance_password_attempt',0)<2: abort(429)
                        session['finance_password_attempt']=time.time()
                        pw=request.form.get('password','')
                        if len(pw)>128 or not check_password_hash(u['password'],pw): raise ValueError('Current owner password is incorrect.')
                    if action=='add': add_expense(c,request.form,actor)
                    elif action=='void':
                        if not c.execute('UPDATE finance_expenses SET voided_at=?,voided_by=? WHERE id=? AND voided_at IS NULL',(stamp(),actor,int(request.form.get('id','0')))).rowcount: raise ValueError('Expense not found or already voided.')
                    elif action=='close':
                        c.execute('BEGIN IMMEDIATE'); last=c.execute('SELECT end_at FROM finance_closings ORDER BY id DESC LIMIT 1').fetchone(); end=datetime.now().isoformat(timespec="seconds"); start=last[0] if last else date.today().isoformat()
                        if last and (datetime.fromisoformat(end)-datetime.fromisoformat(start)).total_seconds()<60: raise ValueError('Wait at least one minute between resets.')
                        d=collect(c,start,end,True)
                        c.execute('INSERT INTO finance_closings(start_at,end_at,created_by,summary_json) VALUES(?,?,?,?)',(start,end,actor,json.dumps(d,ensure_ascii=False)))
                    else: abort(400)
                return redirect(url_for('owner_finance',period='session' if action=='close' else 'today'),code=303)
            except (ValueError,TypeError) as e: error=str(e)
        with db() as c:
            try: v=view(c)
            except ValueError as e: return str(e),400
            v['closings']=c.execute('SELECT id,start_at,end_at FROM finance_closings ORDER BY id DESC LIMIT 100').fetchall()
        r=app.make_response(render_template('owner_finance.html',**v,error=error));r.headers['Cache-Control']='private, no-store';return r
    @app.get('/owner/finance/export')
    @login_required('owner')
    def finance_export():
        with db() as c:
            owner(c)
            try:
                if request.args.get('closing'):
                    row=c.execute('SELECT * FROM finance_closings WHERE id=?',(int(request.args['closing']),)).fetchone()
                    if not row: abort(404)
                    d=json.loads(row['summary_json']);lo,hi=row['start_at'],row['end_at']
                else:
                    v=view(c);d,lo,hi=v['finance'],v['lo'],v['hi']
            except ValueError: abort(400)
        fmt=request.args.get('format','csv')
        if fmt=='xlsx':
            try: from openpyxl import Workbook
            except ImportError: return 'Install openpyxl: python -m pip install openpyxl',503
            w=Workbook();w.remove(w.active)
            for title,headers,rows in sections(d,lo,hi):
                s=w.create_sheet(title);s.append(headers)
                for row in rows: s.append([safe(x) for x in row])
                s.freeze_panes='A2'
            b=io.BytesIO();w.save(b);b.seek(0);r=send_file(b,download_name='restaurant-finance.xlsx',as_attachment=True,mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',max_age=0)
        elif fmt=='print': r=app.make_response(render_template('finance_print.html',sections=list(sections(d,lo,hi)),lo=lo,hi=hi))
        elif fmt=='csv': r=Response(csv_report(d,lo,hi),mimetype='text/csv',headers={'Content-Disposition':'attachment; filename=restaurant-finance.csv'})
        else: abort(400)
        r.headers['Cache-Control']='private, no-store';return r
