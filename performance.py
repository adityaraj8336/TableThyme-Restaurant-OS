"""Stage 14.8: isolated optimizations. No credentials or user data cached."""
import re

INDEX_SQL = '''
CREATE INDEX IF NOT EXISTS tt_perf_items_order ON order_items(order_id);
CREATE INDEX IF NOT EXISTS tt_perf_orders_table ON orders(table_label);
CREATE INDEX IF NOT EXISTS tt_perf_orders_payment ON orders(status,payment_status,table_label,id);
CREATE INDEX IF NOT EXISTS tt_perf_calls_status ON table_calls(status,id);
CREATE INDEX IF NOT EXISTS tt_perf_calls_table ON table_calls(table_label,call_type,status);
'''

def init_performance(db):
    with db() as c:
        c.executescript(INDEX_SQL)

def recent_orders(c):
    """Same latest 100 orders and nested item rows, using at most 2 SELECTs."""
    orders = [dict(r) for r in c.execute('SELECT * FROM orders ORDER BY id DESC LIMIT 100')]
    if not orders:
        return orders
    by_id = {o['id']: o for o in orders}
    for o in orders:
        o['items'] = []
    marks = ','.join('?' for _ in by_id)
    for r in c.execute(f'SELECT * FROM order_items WHERE order_id IN ({marks}) ORDER BY id', tuple(by_id)):
        by_id[r['order_id']]['items'].append(dict(r))
    return orders

def register_performance(app):
    from flask import request
    @app.after_request
    def tt_cache_menu_images(response):
        # UUID-named public menu images are replaced with a new filename on edit.
        # Never cache API, HTML, OTP, or account responses here.
        if (request.endpoint == 'static' and request.method in ('GET', 'HEAD')
                and response.status_code in (200, 206, 304)
                and re.fullmatch(r'/static/uploads/[0-9a-f]{32}\.webp', request.path)):
            response.headers['Cache-Control'] = 'public, max-age=86400'
        return response
