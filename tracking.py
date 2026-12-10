
"""Private, browser-bound customer order tracking for Restaurant OS."""

import hashlib
import re
import secrets
import time
from flask import jsonify, render_template, request

COOKIE = 'tt_customer_tracking'
LIFETIME = 24 * 60 * 60


def _token():
    value = request.cookies.get(COOKIE, '')
    return value if re.fullmatch(r'[A-Za-z0-9_-]{43}', value) else None


def _digest(value):
    return hashlib.sha256(value.encode('ascii')).hexdigest()


def register_tracking(app, db):
    with db() as c:
        c.execute('''CREATE TABLE IF NOT EXISTS customer_tracking (
            order_id INTEGER PRIMARY KEY REFERENCES orders(id) ON DELETE CASCADE,
            browser_hash TEXT NOT NULL,
            expires_at INTEGER NOT NULL)''')

        c.execute(
            'CREATE INDEX IF NOT EXISTS idx_tracking_browser '
            'ON customer_tracking(browser_hash, expires_at)'
        )

        c.execute(
            'DELETE FROM customer_tracking WHERE expires_at <= ?',
            (int(time.time()),)
        )

    @app.after_request
    def link_customer_order(response):

        # Establish a private browser token before checkout.
        if (
            request.method == 'GET'
            and request.path in ('/', '/track')
            and response.status_code == 200
        ):
            if not _token():
                response.set_cookie(
                    COOKIE,
                    secrets.token_urlsafe(32),
                    max_age=LIFETIME,
                    httponly=True,
                    secure=request.is_secure,
                    samesite='Lax'
                )

            response.headers['Cache-Control'] = 'no-store'

        if (
            request.method != 'POST'
            or request.path != '/api/orders'
            or not 200 <= response.status_code < 300
        ):
            return response

        result = response.get_json(silent=True)

        if (
            not isinstance(result, dict)
            or not result.get('ok')
            or type(result.get('order_id')) is not int
        ):
            return response

        # Stage 15D: Do not register tracking again
        # when an existing order response is replayed.
        if result.get('replayed') is True:
            return response

        token = _token() or secrets.token_urlsafe(32)
        now = int(time.time())

        try:
            with db() as c:
                c.execute(
                    'DELETE FROM customer_tracking WHERE expires_at <= ?',
                    (now,)
                )

                c.execute(
                    '''INSERT INTO customer_tracking
                    (order_id, browser_hash, expires_at)
                    VALUES (?, ?, ?)''',
                    (
                        result['order_id'],
                        _digest(token),
                        now + LIFETIME
                    )
                )

        except Exception:
            # The order was already committed.
            # Never turn it into a failed checkout.
            app.logger.exception(
                'Could not link new order to customer tracking'
            )
            return response

        response.set_cookie(
            COOKIE,
            token,
            max_age=LIFETIME,
            httponly=True,
            secure=request.is_secure,
            samesite='Lax'
        )

        return response

    @app.get('/track')
    def customer_tracking_page():
        return render_template('tracking.html')

    @app.get('/api/customer/tracking')
    def customer_tracking_api():
        token = _token()
        orders = []

        if token:
            with db() as c:
                rows = c.execute(
                    '''SELECT
                        o.id,
                        o.table_label,
                        o.status,
                        o.payment_status,
                        o.total,
                        o.created_at
                    FROM customer_tracking t
                    JOIN orders o ON o.id = t.order_id
                    WHERE t.browser_hash = ?
                    AND t.expires_at > ?
                    ORDER BY o.id DESC''',
                    (
                        _digest(token),
                        int(time.time())
                    )
                ).fetchall()

                for row in rows:
                    order = dict(row)

                    order['items'] = [
                        dict(i) for i in c.execute(
                            '''SELECT
                                item_name,
                                quantity,
                                unit_price,
                                notes
                            FROM order_items
                            WHERE order_id = ?
                            ORDER BY id''',
                            (row['id'],)
                        )
                    ]

                    orders.append(order)

        response = jsonify(orders=orders)
        response.headers['Cache-Control'] = 'no-store'

        return response
