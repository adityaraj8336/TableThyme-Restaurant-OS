"""Owner-only, read-only analytics for the paperless POS schema."""
from collections import defaultdict, Counter
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
import csv
import io
from flask import Response, render_template, request


def cents(value):
    return int((Decimal(str(value)) * 100).quantize(Decimal('1'), rounding=ROUND_HALF_UP))


def money(value):
    return f'{Decimal(value) / 100:,.2f}'


def dates(args, today=None):
    today = today or date.today()
    period = args.get('period', '7')
    error = ''
    if period == 'custom':
        try:
            start, end = date.fromisoformat(args.get('start', '')), date.fromisoformat(args.get('end', ''))
            if start > end or (end-start).days > 365 or end == date.max:
                raise ValueError
            return period, start, end, error
        except ValueError:
            error = 'Choose a valid date range of at most 366 days. Showing the last 7 days instead.'
            period = '7'
    if period not in ('1','7','30','365'):
        period = '7'
    return period, today-timedelta(days=int(period)-1), today, error


def collect(c, start, end):
    lo, hi = start.isoformat(), (end+timedelta(days=1)).isoformat()
    invoices = c.execute('SELECT * FROM pos_invoices WHERE created_at>=? AND created_at<? AND (payment_method IS NULL OR LOWER(payment_method) NOT LIKE ?)', (lo,hi, "%test%")).fetchall()
    orders = c.execute('SELECT status,payment_status,created_at FROM orders WHERE created_at>=? AND created_at<?', (lo,hi)).fetchall()
    lines = c.execute('''SELECT l.item_name,l.quantity,l.line_total FROM pos_invoice_lines l
        JOIN pos_invoices i ON i.id=l.invoice_id WHERE i.created_at>=? AND i.created_at<? AND (i.payment_method IS NULL OR LOWER(i.payment_method) NOT LIKE ?)''', (lo,hi, "%test%")).fetchall()
    linked = c.execute('''SELECT COUNT(*) FROM pos_invoice_orders p JOIN pos_invoices i ON i.id=p.invoice_id
        WHERE i.created_at>=? AND i.created_at<? AND (i.payment_method IS NULL OR LOWER(i.payment_method) NOT LIKE ?)''', (lo,hi, "%test%")).fetchone()[0]
    subtotal = sum(cents(i['subtotal']) for i in invoices)
    discount = sum(cents(i['discount_amount']) for i in invoices)
    tax = sum(cents(i['tax_amount']) for i in invoices)
    total = sum(cents(i['grand_total']) for i in invoices)
    payments = {k:0 for k in ('Cash','UPI','Card')}
    tables = defaultdict(int)
    buckets = defaultdict(int)
    monthly = (end-start).days >= 31
    for n in range((end-start).days+1):
        d = (start+timedelta(days=n)).isoformat()
        buckets[d[:7] if monthly else d] += 0
    for i in invoices:
        v = cents(i['grand_total'])
        payments[i['payment_method']] = payments.get(i['payment_method'],0)+v
        tables[i['table_label']] += v
        buckets[i['created_at'][:7 if monthly else 10]] += v
    dishes = defaultdict(lambda: [0,0])
    for l in lines:
        dishes[l['item_name']][0] += l['quantity']
        dishes[l['item_name']][1] += cents(l['line_total'])
    ranked = sorted([(k,v[0],v[1]) for k,v in dishes.items()],key=lambda x:(-x[1],x[0]))
    least = sorted(ranked,key=lambda x:(x[1],x[0]))[:5]
    hours = Counter()
    for o in orders:
        if o['status'] != 'CANCELLED':
            try:
                h = int(o['created_at'][11:13])
                if 0 <= h < 24: hours[h] += 1
            except (ValueError, TypeError): pass
    cancelled = sum(o['status']=='CANCELLED' for o in orders)
    return dict(subtotal=subtotal,discount=discount,tax=tax,total=total,net=subtotal-discount,
        invoices=len(invoices),billed_orders=linked,average=int((Decimal(total)/len(invoices)).quantize(Decimal('1'), rounding=ROUND_HALF_UP)) if invoices else 0,
        orders=len(orders),cancelled=cancelled,unpaid=sum(o['payment_status']=='UNPAID' and o['status']!='CANCELLED' for o in orders),
        cancellation_rate=round(100*cancelled/len(orders),1) if orders else 0,
        trend=sorted(buckets.items()),monthly=monthly,payments=list(payments.items()),
        tables=sorted(tables.items(),key=lambda x:(-x[1],x[0])),best=ranked[:5],least=least,
        dishes=ranked,hours=[(f'{h:02d}:00',hours[h]) for h in range(24)])


def safe_cell(value):
    if isinstance(value,str) and value.lstrip().startswith(('=','+','-','@','\t','\r','\n')):
        return "'"+value
    return value


def csv_report(data,start,end):
    out=io.StringIO()
    writer=csv.writer(out)
    def row(*values): writer.writerow([safe_cell(v) for v in values])
    def rs(v): return f'{Decimal(v)/100:.2f}'
    row('Table & Thyme Analytics',start.isoformat(),end.isoformat())
    row('Metric','Value')
    for key in ('subtotal','discount','net','tax','total','average'): row(key+' (INR)',rs(data[key]))
    for key in ('invoices','billed_orders','orders','cancelled','unpaid','cancellation_rate'): row(key,data[key])
    for name,series in [('Collections by date',data['trend']),('Payment collections',data['payments']),('Table collections',data['tables'])]:
        row();row(name,'Amount (INR)')
        for label,v in series: row(label,rs(v))
    row();row('Billed item','Quantity','Gross item sales before discount/tax (INR)')
    for name,q,v in data['dishes']: row(name,q,rs(v))
    row();row('Order placement hour (non-cancelled)','Count')
    for h,v in data['hours']: row(h,v)
    return '\ufeff'+out.getvalue()


def register_analytics(app, db, login_required):
    @app.get('/analytics')
    @login_required('owner')
    def analytics_page():
        period,start,end,error=dates(request.args)
        with db() as c:
            data=collect(c,start,end)
        return render_template('analytics.html',a=data,period=period,start=start.isoformat(),end=end.isoformat(),error=error,money=money)

    @app.get('/analytics/export.csv')
    @login_required('owner')
    def analytics_export():
        period,start,end,error=dates(request.args)
        if error: return Response(error,status=400,mimetype='text/plain')
        with db() as c:
            data=collect(c,start,end)
        return Response(csv_report(data,start,end),content_type='text/csv; charset=utf-8',headers={
            'Content-Disposition':f'attachment; filename="analytics-{start}-{end}.csv"','Cache-Control':'no-store'})
