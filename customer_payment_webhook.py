"""Stage 17M: signed Razorpay Payment Link notifications, isolated TEST only."""
import hashlib
import hmac
import json
import os
import re
import sqlite3
from flask import request, abort, make_response
import payments as gateway

EVENTS = {'payment_link.paid', 'payment_link.cancelled', 'payment_link.expired'}


def signature_valid(raw, signature, secret):
    if not isinstance(signature, str) or not re.fullmatch(r'[0-9a-f]{64}', signature):
        return False
    return hmac.compare_digest(hmac.new(secret.encode('utf-8'), raw, hashlib.sha256).hexdigest(), signature)


def register_test_webhook(app, db):
    @app.post('/webhooks/razorpay/test')
    def tt_razorpay_test_webhook():
        # Fail closed, even if a production deployment accidentally sets the flag.
        if (app.config.get('TT_PRODUCTION') or os.environ.get('TT_CUSTOMER_PAYMENT_TEST') != '1'
                or os.environ.get('TT_RAZORPAY_WEBHOOK_TEST') != '1'):
            abort(404)
        with db() as c:
            if not gateway.test_database(c): abort(404)
        secret = os.environ.get('RAZORPAY_TEST_WEBHOOK_SECRET', '')
        if len(secret) < 32 or secret == os.environ.get('RAZORPAY_KEY_SECRET'):
            abort(503)
        if request.content_length is not None and request.content_length > 262144:
            abort(413)
        raw = request.get_data(cache=True)
        if len(raw) > 262144: abort(413)
        if not signature_valid(raw, request.headers.get('X-Razorpay-Signature',''), secret):
            abort(403)
        try:
            event = json.loads(raw)
            if not isinstance(event, dict): raise ValueError()
            if event.get('event') not in EVENTS: return '', 204
            entity = event['payload']['payment_link']['entity']
            ref, gid = entity['reference_id'], entity['id']
            if not isinstance(ref,str) or not isinstance(gid,str): raise ValueError()
            if not re.fullmatch(r'plink_[A-Za-z0-9]+', gid): raise ValueError()
        except (ValueError, TypeError, KeyError, UnicodeError):
            abort(400)
        # Only customer test links. Other products and staff-created links remain unchanged.
        if not re.fullmatch(r'ttguest_[0-9a-f]{24}', ref): return '', 204
        try:
            gateway.credentials()
            with db() as c:
                row = c.execute('SELECT * FROM rz_test_links WHERE ref=?',(ref,)).fetchone()
                if not row: return '', 204
                if row['gateway_id'] not in (gid, 'reserved_'+ref):
                    raise gateway.PaymentError('Link identity mismatch')
                if row['state'] in ('PAID','CANCELLED','EXPIRED'):
                    return '', 204
                if row['state'] != 'PENDING': raise gateway.PaymentError('Unexpected state')
            # Do not trust event amount/status alone. Fetch authoritative gateway state.
            # No SQLite write lock is held during network I/O.
            link = gateway.api('GET','payment_links/'+gid)
            checkrow = dict(row); checkrow['gateway_id'] = gid
            gateway.check_link(checkrow,link)
            url = link.get('short_url','')
            if not isinstance(url,str) or not gateway.valid_url(url):
                raise gateway.PaymentError('Invalid checkout URL')
            pid = gateway.captured_id(checkrow,link,lambda p: gateway.api('GET','payments/'+p))
            terminal = link.get('status') in ('cancelled','expired') and link.get('amount_paid')==0 and not link.get('payments')
            if not pid and not terminal:
                # Event may precede authoritative API visibility. Ask Razorpay to retry.
                return '', 503
            with db() as c:
                c.execute('BEGIN IMMEDIATE')
                fresh = c.execute('SELECT * FROM rz_test_links WHERE ref=?',(ref,)).fetchone()
                if not fresh or fresh['gateway_id'] not in (gid,'reserved_'+ref):
                    raise gateway.PaymentError('Link changed')
                if fresh['state'] in ('PAID','CANCELLED','EXPIRED'):
                    return '', 204
                if fresh['state']!='PENDING': raise gateway.PaymentError('Unexpected state')
                checked=dict(fresh); checked['gateway_id']=gid
                gateway.check_link(checked,link)
                c.execute('UPDATE rz_test_links SET gateway_id=?,short_url=? WHERE ref=?',(gid,url,ref))
                fresh=c.execute('SELECT * FROM rz_test_links WHERE ref=?',(ref,)).fetchone()
                if pid:
                    # Existing settlement atomically verifies all locked orders and records
                    # one invoice, payment, and loyalty ledger entry. Replay is a no-op.
                    gateway.settle(c,fresh,pid)
                elif terminal:
                    c.execute('DELETE FROM rz_test_locks WHERE ref=?',(ref,))
                    c.execute('UPDATE rz_test_links SET state=? WHERE ref=?',(link['status'].upper(),ref))
            return '', 204
        except (ValueError, TypeError, KeyError, sqlite3.Error):
            # No PII, request content or secrets in logs. Keep the bill locked on error.
            app.logger.warning('Razorpay TEST webhook reconciliation pending')
            return '', 503
