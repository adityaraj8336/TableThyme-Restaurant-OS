"""Stage 14.7A: email OTP password recovery for configured, active accounts."""
import hashlib
import hmac
import os
import re
import secrets
import smtplib
import ssl
import time
from email.message import EmailMessage
from pathlib import Path

TTL = 600
MAX_TRIES = 5
SCHEMA = '''CREATE TABLE IF NOT EXISTS staff_recovery (
 id TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id),
 role TEXT NOT NULL, email TEXT NOT NULL, session_version INTEGER NOT NULL,
 digest TEXT NOT NULL, created INTEGER NOT NULL, expires INTEGER NOT NULL,
 attempts INTEGER NOT NULL DEFAULT 0, used INTEGER NOT NULL DEFAULT 0
); CREATE INDEX IF NOT EXISTS staff_recovery_user ON staff_recovery(user_id);'''


def env_smtp_config():
    host = os.getenv('TT_SMTP_HOST', '').strip()
    user = os.getenv('TT_SMTP_USER', '').strip()
    password = os.getenv('TT_SMTP_PASSWORD', '')
    sender = os.getenv('TT_SMTP_FROM', '').strip() or user
    try: port = int(os.getenv('TT_SMTP_PORT', '587'))
    except ValueError: return None
    if not (host and user and password and sender and port in (465,587)):
        return None
    return host, port, user, password, sender


def smtp_config():
    from flask import has_app_context, current_app
    if has_app_context():
        provider=current_app.extensions.get('tt_smtp_override')
        if provider:
            configured, cfg=provider()
            if configured: return cfg
    return env_smtp_config()


def send_email(config, email, subject, body):
    host, port, user, password, sender = config
    msg = EmailMessage()
    msg['From'] = sender
    msg['To'] = email
    msg['Subject'] = subject
    msg.set_content(body)
    context = ssl.create_default_context()
    if port == 465:
        with smtplib.SMTP_SSL(host, port, timeout=12, context=context) as smtp:
            smtp.login(user, password)
            if smtp.send_message(msg): raise RuntimeError('SMTP refused recipient')
    else:
        with smtplib.SMTP(host, port, timeout=12) as smtp:
            smtp.ehlo()
            smtp.starttls(context=context)
            smtp.ehlo()
            smtp.login(user, password)
            if smtp.send_message(msg): raise RuntimeError('SMTP refused recipient')


def otp_digest(key, challenge, code):
    if isinstance(key, str): key = key.encode('utf-8')
    return hmac.new(key, (challenge+':'+code).encode('utf-8'), hashlib.sha256).hexdigest()


def issue(c, u, email, key, now):
    """Caller holds write transaction; returns (challenge, OTP) or None during cooldown."""
    c.execute('DELETE FROM staff_recovery WHERE expires<=?', (now,))
    if c.execute('SELECT 1 FROM staff_recovery WHERE user_id=? AND created>?', (u['id'],now-60)).fetchone():
        return None
    c.execute('UPDATE staff_recovery SET used=1 WHERE user_id=?',(u['id'],))
    challenge = secrets.token_urlsafe(32)
    code = f'{secrets.randbelow(1000000):06d}'
    c.execute('INSERT INTO staff_recovery(id,user_id,role,email,session_version,digest,created,expires) VALUES(?,?,?,?,?,?,?,?)',
        (challenge,u['id'],u['role'],email,u['session_version'],otp_digest(key,challenge,code),now,now+TTL))
    return challenge,code


def consume(c, challenge, role, code, key, now, lookup, new_hash, audit):
    """Validate and reset in a single write transaction. Invalid attempts commit too."""
    r=c.execute('SELECT * FROM staff_recovery WHERE id=? AND role=?',(challenge,role)).fetchone()
    if not r or r['used'] or r['expires']<=now or r['attempts']>=MAX_TRIES: return False
    c.execute('UPDATE staff_recovery SET attempts=attempts+1 WHERE id=?',(challenge,))
    if not re.fullmatch(r'[0-9]{6}',code) or not hmac.compare_digest(r['digest'],otp_digest(key,challenge,code)):
        return False
    u=lookup(c,role,r['email'])
    if not u or u['id']!=r['user_id'] or u['state']!='active' or u['session_version']!=r['session_version']:
        c.execute('UPDATE staff_recovery SET used=1 WHERE id=?',(challenge,))
        return False
    c.execute('UPDATE users SET password=? WHERE id=?',(new_hash,u['id']))
    c.execute('UPDATE staff_access SET session_version=session_version+1 WHERE user_id=?',(u['id'],))
    c.execute('UPDATE staff_recovery SET used=1 WHERE user_id=?',(u['id'],))
    audit(c,u['username'],'password_recovered',u['username'],'Email OTP verified; all sessions revoked')
    return True


def register_email_recovery(app, db, roles, account_query, normalize_email, allow_attempt, audit):
    from flask import abort, redirect, render_template, request, session, url_for
    from werkzeug.security import generate_password_hash
    import click
    from dotenv import load_dotenv
    load_dotenv(Path(app.root_path)/'.env', override=False)
    with db() as c: c.executescript(SCHEMA)

    def lookup(c, role, email):
        if role=='owner':
            return c.execute(account_query+" JOIN owner_credentials oc ON oc.user_id=u.id WHERE u.role='owner' AND oc.email=? COLLATE NOCASE",(email,)).fetchone()
        return c.execute(account_query+' WHERE u.role=? AND p.email=? COLLATE NOCASE',(role,email)).fetchone()

    @app.cli.command('test-recovery-email')
    def test_recovery_email():
        config=smtp_config()
        if not config: raise click.ClickException('SMTP settings missing or invalid. Check TT_SMTP_* in .env.')
        try:
            recipient=normalize_email(click.prompt('Send test email to'))
            send_email(config,recipient,'Restaurant OS email test','Email delivery is configured. No account or password was changed.')
        except ValueError as exc: raise click.ClickException(str(exc))
        except (OSError,smtplib.SMTPException,RuntimeError): raise click.ClickException('SMTP delivery failed. Check credentials, network and provider settings.')
        click.echo('SMTP server accepted test email. Check Inbox and Spam.')

    @app.route('/staff/recovery/<role>/login',methods=['GET','POST'])
    def staff_recovery(role):
        if role not in roles: abort(404)
        error=''; notice=''; enabled=bool(smtp_config())
        current=session.get('tt_recovery',{})
        if not isinstance(current,dict) or current.get('role')!=role: current={}
        if request.method=='POST':
            token=session.get('staff_auth_csrf','')
            if not token or not secrets.compare_digest(token,request.form.get('csrf','')): abort(403)
            action=request.form.get('action','')
            now=int(time.time()); ip=request.remote_addr or 'unknown'
            if not enabled: error='Email recovery is not configured. Contact the restaurant owner or administrator.'
            elif action=='request':
                try: email=normalize_email(request.form.get('email',''))
                except ValueError: email=''; error='Enter your registered email address.'
                if email:
                    result=None
                    with db() as c:
                        c.execute('BEGIN IMMEDIATE')
                        ip_ok=allow_attempt(c,'recovery-send-ip:'+ip,now,limit=5,window=900)
                        email_ok=allow_attempt(c,'recovery-send-email:'+hashlib.sha256(email.encode()).hexdigest(),now,limit=3,window=900) if ip_ok else False
                        if ip_ok and email_ok:
                            u=lookup(c,role,email)
                            if u and u['state']=='active': result=issue(c,u,email,app.secret_key,now)
                    if not ip_ok or not email_ok:
                        error='Too many requests. Try again in 15 minutes.'
                    else:
                        notice='If an eligible account exists, a code will be sent. Check your inbox and spam. Wait at least 60 seconds before requesting another code.'
                        # Do not disclose whether an account exists. Keep an existing valid challenge on cooldown.
                        if result:
                            challenge, code=result
                            current={'role':role,'challenge':challenge}; session['tt_recovery']=current
                            try:
                                send_email(smtp_config(),email,'Restaurant OS password reset code',f'Your password reset code is {code}. It expires in 10 minutes. Do not share it. If you did not request a reset, ignore this message.')
                            except (OSError,smtplib.SMTPException,RuntimeError,ValueError,TypeError):
                                with db() as c: c.execute('UPDATE staff_recovery SET used=1 WHERE id=?',(challenge,))
                                app.logger.warning('Password recovery email delivery failed; use test-recovery-email to diagnose.')
                        elif not current:
                            current={'role':role,'challenge':secrets.token_urlsafe(32)}; session['tt_recovery']=current
            elif action=='reset':
                code=request.form.get('otp','').strip(); password=request.form.get('password','')
                if not 12<=len(password)<=128 or not password.strip(): error='Choose a password of 12–128 characters.'
                elif password!=request.form.get('confirm',''): error='Passwords do not match.'
                else:
                    with db() as c:
                        c.execute('BEGIN IMMEDIATE')
                        allowed=allow_attempt(c,'recovery-verify-ip:'+ip,now,limit=15,window=900)
                        row=c.execute('SELECT email FROM staff_recovery WHERE id=? AND role=?',(current.get('challenge',''),role)).fetchone()
                        ok=allowed and consume(c,current.get('challenge',''),role,code,app.secret_key,now,lookup,generate_password_hash(password),audit)
                    if ok:
                        from email_verification import notify
                        if row: notify(app,row['email'],'Restaurant OS password reset','Your account password was reset after email verification. Contact your restaurant administrator if you did not request this.')
                        session.clear()
                        return redirect(url_for('staff_email_login',role=role,recovered='1'),code=303)
                    error='Invalid, expired or unavailable code. Request a new code if necessary.' if allowed else 'Too many attempts. Try again in 15 minutes.'
            else: abort(400)
        response=app.make_response(render_template('staff_recovery.html',role_name=roles[role][0],portal_role=role,token=session.setdefault('staff_auth_csrf',secrets.token_urlsafe(32)),enabled=enabled,error=error,notice=notice,has_challenge=bool(current)))
        response.headers['Cache-Control']='no-store'
        return response
