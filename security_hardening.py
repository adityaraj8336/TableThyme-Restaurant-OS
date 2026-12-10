"""Stage 15B: compatible baseline security. No external requests."""
import os
import secrets
from urllib.parse import urlsplit
from pathlib import Path


def canonical_origin(value):
    try:
        p = urlsplit(value)
        if p.scheme not in ('http', 'https') or not p.hostname or p.username or p.password:
            return None
        port = p.port or (443 if p.scheme == 'https' else 80)
        return (p.scheme, p.hostname.lower(), port)
    except (ValueError, TypeError, AttributeError):
        return None


def configured_origin(value):
    p = urlsplit(value)
    if p.path not in ('', '/') or p.query or p.fragment or not canonical_origin(value):
        raise ValueError('TT_PUBLIC_ORIGIN must be an origin, for example https://restaurant.example.com')
    return canonical_origin(value)


def browser_write_allowed(expected, origin=None, referer=None, fetch_site=None):
    if not expected or fetch_site in ('cross-site', 'same-site'):
        return False
    if origin is not None:
        if origin == 'null' or not canonical_origin(origin) == expected:
            return False
        # Origin headers must contain an origin, not a URL path.
        try:
            if configured_origin(origin) != expected:
                return False
        except ValueError:
            return False
    if referer is not None and canonical_origin(referer) != expected:
        return False
    # Non-browser clients and legacy browsers without these headers remain compatible.
    # Existing form tokens and dining tokens are still checked by their handlers.
    return True


def strong_secret(value):
    return isinstance(value, str) and len(value) >= 32 and len(set(value)) >= 12 and not any(x in value.lower() for x in ('change-me','change-this','dev-only','your-secret','your_generated'))


def configure_security(app, root):
    from dotenv import dotenv_values
    # Load only the early security settings. Preserve original database-selection behavior.
    path = Path(root) / '.env'
    if path.exists():
        values = dotenv_values(path)
        for name in ('FLASK_SECRET_KEY', 'TT_ENV', 'TT_PUBLIC_ORIGIN'):
            if name not in os.environ and values.get(name) is not None:
                os.environ[name] = values[name]
    mode = os.environ.get('TT_ENV', 'development').strip().lower()
    if mode not in ('development', 'production'):
        raise RuntimeError('TT_ENV must be development or production')
    production = mode == 'production'
    key = os.environ.get('FLASK_SECRET_KEY', '')
    origin_text = os.environ.get('TT_PUBLIC_ORIGIN', '').strip()
    origin = configured_origin(origin_text) if origin_text else None
    if production and (not strong_secret(key) or not origin or origin[0] != 'https'):
        raise RuntimeError('Production requires a strong FLASK_SECRET_KEY and HTTPS TT_PUBLIC_ORIGIN.')
    app.secret_key = key or secrets.token_bytes(32)
    app.config.update(TT_PRODUCTION=production, TT_PUBLIC_ORIGIN=origin, SESSION_COOKIE_HTTPONLY=True,
                      SESSION_COOKIE_SAMESITE='Lax', SESSION_COOKIE_SECURE=production, DEBUG=False)
    if not key:
        app.logger.warning('FLASK_SECRET_KEY missing: sessions will expire on restart. Run security_hardening.py setup-key.')
    if key and not strong_secret(key):
        app.logger.warning('Existing secret is not sufficiently strong; rotate before production.')


def known_default_accounts(c, verify):
    from staff_auth import ACCOUNT_QUERY
    rows = c.execute(ACCOUNT_QUERY + " WHERE COALESCE(a.state,'active')='active' AND p.user_id IS NULL").fetchall()
    found=[]
    for u in rows:
        candidates = {u['username']+'123', 'admin123','kitchen123','waiter123','cashier123'}
        if any(verify(u['password'], p) for p in candidates):
            found.append(u['username'])
    return found


def register_security(app, db):
    from flask import abort, request, session
    from werkzeug.security import check_password_hash
    import click
    from staff_auth import owner_record

    def review():
        with db() as c:
            owner=owner_record(c)
            weak=known_default_accounts(c, check_password_hash)
        return bool(owner), weak

    if app.config['TT_PRODUCTION']:
        configured, weak = review()
        if not configured or weak:
            raise RuntimeError('Production blocked: configure the owner and rotate/suspend active default accounts in development mode first.')

    @app.before_request
    def tt_browser_guard():
        if request.method in ('POST','PUT','PATCH','DELETE') or request.endpoint == 'logout':
            expected = app.config['TT_PUBLIC_ORIGIN'] or canonical_origin(request.host_url)
            if not browser_write_allowed(expected, request.headers.get('Origin'), request.headers.get('Referer'), request.headers.get('Sec-Fetch-Site')):
                abort(403)

    @app.after_request
    def tt_security_headers(response):
        response.headers.setdefault('X-Content-Type-Options', 'nosniff')
        response.headers.setdefault('X-Frame-Options', 'SAMEORIGIN')
        response.headers.setdefault('Referrer-Policy', 'strict-origin-when-cross-origin')
        if app.config['TT_PRODUCTION']:
            response.headers.setdefault('Strict-Transport-Security', 'max-age=31536000')
        if session.get('user'):
            response.headers['Cache-Control']='no-store'
        return response

    @app.cli.command('security-review')
    def security_review():
        configured, weak = review()
        click.echo('Owner configured: '+('YES' if configured else 'NO'))
        click.echo('Strong persistent key: '+('YES' if strong_secret(os.environ.get('FLASK_SECRET_KEY','')) else 'NO'))
        click.echo('Production mode: '+('YES' if app.config['TT_PRODUCTION'] else 'NO (local development)'))
        if weak:
            click.echo('REVIEW | Active legacy accounts using known default passwords: '+', '.join(weak))
            click.echo('Change each account password or suspend it from Owner Staff Management. Existing accounts were not modified.')
        else:
            click.echo('PASS | No known default passwords on active legacy accounts.')
        click.echo('This is not a complete password-strength or security audit.')


def setup_key(root):
    from dotenv import dotenv_values
    path=Path(root)/'.env'
    values=dotenv_values(path) if path.exists() else {}
    existing=os.environ.get('FLASK_SECRET_KEY') or values.get('FLASK_SECRET_KEY')
    if existing:
        print('Existing FLASK_SECRET_KEY preserved. '+('Length/format check passed.' if strong_secret(existing) else 'Review weak key before production.'))
        return
    if 'FLASK_SECRET_KEY' in values:
        raise SystemExit('Empty FLASK_SECRET_KEY already exists in .env. Replace that line locally with a random key; no file changed.')
    if 'FLASK_SECRET_KEY' in os.environ:
        raise SystemExit('Empty FLASK_SECRET_KEY environment variable is set. Clear it first.')
    # Preserve every existing .env line. Never display the new secret.
    with path.open('a', encoding='utf-8') as f:
        f.write('\nFLASK_SECRET_KEY='+secrets.token_hex(32)+'\n')
    print('Persistent key saved in .env. Keep it private and backed up. Old sessions may need to sign in again.')

if __name__ == '__main__':
    import sys
    if sys.argv[1:] != ['setup-key']:
        raise SystemExit('Usage: python security_hardening.py setup-key')
    setup_key(Path(__file__).resolve().parent)
