"""Stage 15D: transaction-bound order deduplication. No external services."""
import hashlib
import json
import re

KEY = re.compile(r'[a-f0-9]{32}')


def init_order_idempotency(db):
    with db() as c:
        c.execute('''CREATE TABLE IF NOT EXISTS order_request_keys (
            request_key TEXT PRIMARY KEY, scope_hash TEXT NOT NULL,
            payload_hash TEXT NOT NULL, order_id INTEGER NOT NULL UNIQUE
                REFERENCES orders(id), total REAL NOT NULL)''')


def valid_key(key):
    return isinstance(key, str) and KEY.fullmatch(key) is not None


def digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=True,
                                     separators=(',', ':')).encode('utf-8')).hexdigest()


def lookup_order(c, key, scope, payload):
    """Call only inside BEGIN IMMEDIATE after dining authorization."""
    row = c.execute('SELECT scope_hash,payload_hash,order_id,total FROM order_request_keys WHERE request_key=?', (key,)).fetchone()
    if not row:
        return None
    if row[0] != digest(scope) or row[1] != digest(payload):
        raise ValueError('Order request key conflicts with an earlier submission. Ask staff to confirm your order.')
    return {'ok': True, 'order_id': row[2], 'total': row[3], 'replayed': True}


def remember_order(c, key, scope, payload, order_id, total):
    """Atomic with order, lines and stock deduction; caller commits together."""
    c.execute('INSERT INTO order_request_keys(request_key,scope_hash,payload_hash,order_id,total) VALUES(?,?,?,?,?)',
              (key, digest(scope), digest(payload), order_id, total))
