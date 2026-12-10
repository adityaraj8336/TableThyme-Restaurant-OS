"""Stage 14.7B: email verification and owner-controlled encrypted Gmail settings."""
import os, time, secrets, hashlib, hmac, re, json, sqlite3
from email_recovery import otp_digest, send_email, smtp_config

SCHEMA='''CREATE TABLE IF NOT EXISTS email_verifications (
 id TEXT PRIMARY KEY, purpose TEXT NOT NULL, binding TEXT NOT NULL,
 digest TEXT NOT NULL, created INTEGER NOT NULL, expires INTEGER NOT NULL,
 attempts INTEGER NOT NULL DEFAULT 0, used INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS ev_binding ON email_verifications(binding,created);
CREATE TABLE IF NOT EXISTS smtp_settings (slot INTEGER PRIMARY KEY CHECK(slot=1), encrypted BLOB NOT NULL);'''


def binding(*parts):
    return hashlib.sha256(json.dumps(parts, separators=(',',':')).encode()).hexdigest()


def issue(c,purpose,target,key,now):
    c.execute('DELETE FROM email_verifications WHERE expires<=?',(now,))
    if c.execute('SELECT 1 FROM email_verifications WHERE purpose=? AND binding=? AND created>?',(purpose,target,now-60)).fetchone():
        return None
    c.execute('UPDATE email_verifications SET used=1 WHERE purpose=? AND binding=?',(purpose,target))
    cid=secrets.token_urlsafe(32); code=f'{secrets.randbelow(1000000):06d}'
    c.execute('INSERT INTO email_verifications(id,purpose,binding,digest,created,expires) VALUES(?,?,?,?,?,?)',(cid,purpose,target,otp_digest(key,cid,code),now,now+600))
    return cid,code


def consume(c,cid,purpose,target,code,key,now):
    r=c.execute('SELECT * FROM email_verifications WHERE id=? AND purpose=? AND binding=?',(cid,purpose,target)).fetchone()
    if not r or r['used'] or r['expires']<=now or r['attempts']>=5: return False
    c.execute('UPDATE email_verifications SET attempts=attempts+1 WHERE id=?',(cid,))
    if not re.fullmatch(r'[0-9]{6}',code) or not hmac.compare_digest(r['digest'],otp_digest(key,cid,code)): return False
    c.execute('UPDATE email_verifications SET used=1 WHERE id=?',(cid,)); return True


def cipher():
    from cryptography.fernet import Fernet
    key=os.environ.get('TT_SMTP_CONFIG_KEY','').strip()
    return Fernet(key.encode()) if key else None


def notify(app,email,subject,body):
    if not email: return False
    try:
        cfg=smtp_config()
        if not cfg: return False
        send_email(cfg,email,subject,body); return True
    except Exception:
        app.logger.warning('Account email submission failed (details withheld).')
        return False


def register_verification(app,db,login_required,roles,account_query,normalize_email,allow_attempt,audit,owner_record,session_allowed,bump_session):
    from flask import request,session,abort,render_template,redirect,url_for
    from werkzeug.security import check_password_hash
    with db() as c: c.executescript(SCHEMA)

    def override():
        with db() as c: row=c.execute('SELECT encrypted FROM smtp_settings WHERE slot=1').fetchone()
        if not row: return False,None
        try:
            box=cipher()
            if not box: return True,None
            user,password=json.loads(box.decrypt(row['encrypted']))
            return True,('smtp.gmail.com',587,user,password,user)
        except Exception: return True,None
    app.extensions['tt_smtp_override']=override

    def request_code(purpose,target,email):
        now=int(time.time()); ip=request.remote_addr or 'unknown'
        if not smtp_config(): raise ValueError('Email service unavailable. Contact the restaurant owner.')
        with db() as c:
            c.execute('BEGIN IMMEDIATE')
            ok=allow_attempt(c,'ev-send-ip:'+ip,now,limit=8,window=900)
            if ok: ok=allow_attempt(c,'ev-send-email:'+binding(email),now,limit=3,window=900)
            result=issue(c,purpose,target,app.secret_key,now) if ok else None
        if not result: raise ValueError('Wait at least 60 seconds, or try again in 15 minutes if rate limited.')
        cid,code=result
        if not notify(app,email,'Restaurant OS email verification',f'Your verification code is {code}. It expires in 10 minutes. Do not share it. Ignore this email if you did not request it.'):
            with db() as c: c.execute('UPDATE email_verifications SET used=1 WHERE id=?',(cid,))
            raise ValueError('Could not send verification email. Check the email configuration and try again later.')
        session['ev_'+purpose]=cid

    def verify(c,purpose,target,code):
        now=int(time.time()); ip=request.remote_addr or 'unknown'
        ok=allow_attempt(c,'ev-verify-ip:'+ip,now,limit=20,window=900)
        return ok and consume(c,session.get('ev_'+purpose,''),purpose,target,code,app.secret_key,now)

    def check():
        token=session.get('staff_auth_csrf','')
        if not token or not secrets.compare_digest(token,request.form.get('csrf','')): abort(403)
    def page(name,**kw):
        resp=app.make_response(render_template(name,token=session.setdefault('staff_auth_csrf',secrets.token_urlsafe(32)),**kw)); resp.headers['Cache-Control']='no-store'; return resp
    def account(c,owner_only=False):
        u=c.execute(account_query+' WHERE u.username=?',(session.get('user',''),)).fetchone()
        if not session_allowed(u,session.get('role'),session.get('staff_session_version')): abort(403)
        p=owner_record(c) if u['role']=='owner' else None
        if u['role']=='owner' and (not p or p['user_id']!=u['id']): abort(403)
        if owner_only and u['role']!='owner': abort(403)
        return u,p
    def password_check(u):
        pw=request.form.get('current','')
        if len(pw)>128 or not check_password_hash(u['password'],pw): raise ValueError('Current password is incorrect.')
    def throttle(kind):
        with db() as c:
            c.execute('BEGIN IMMEDIATE'); return allow_attempt(c,kind+':'+(request.remote_addr or 'unknown'),int(time.time()),limit=8,window=300)

    @app.route('/staff/email',methods=['GET','POST'])
    @login_required()
    def staff_email_change():
        error=''; notice=''; new=''
        with db() as c: u,p=account(c); old=p['email'] if p else u['email']
        if not old: return page('staff_email_change.html',old='',new='',error='Legacy username-only accounts need owner-assisted migration.',notice='')
        if request.method=='POST':
            check()
            try:
                if not throttle('email-change'): raise ValueError('Too many attempts. Try again in five minutes.')
                new=normalize_email(request.form.get('email',''))
                if new==old: raise ValueError('Enter a different email address.')
                action=request.form.get('action','')
                with db() as c:
                    c.execute('BEGIN IMMEDIATE'); u,p=account(c); password_check(u)
                    old=p['email'] if p else u['email']
                    if new==old: raise ValueError('Enter a different email address.')
                    if c.execute('SELECT 1 FROM staff_profiles WHERE email=? AND user_id!=?',(new,u['id'])).fetchone() or c.execute('SELECT 1 FROM owner_credentials WHERE email=? AND user_id!=?',(new,u['id'])).fetchone(): raise ValueError('Email already in use.')
                    target=binding(u['id'],u['session_version'],old,new)
                    if action=='save':
                        if not verify(c,'change',target,request.form.get('otp','').strip()):
                            c.commit(); raise ValueError('Invalid or expired OTP. Request a new code if necessary.')
                        if p: c.execute('UPDATE owner_credentials SET email=? WHERE user_id=?',(new,u['id']))
                        c.execute('UPDATE staff_profiles SET email=? WHERE user_id=?',(new,u['id']))
                        c.execute('UPDATE staff_invites SET revoked=1 WHERE email=? AND used_at IS NULL',(new,))
                        bump_session(c,u['id']); audit(c,u['username'],'email_changed',u['username'],'New address verified; sessions revoked')
                    elif action!='send': raise ValueError('Invalid action.')
                if action=='send': request_code('change',target,new); notice='Code sent to the new email address.'
                else:
                    notify(app,old,'Restaurant OS email changed','Your account email was changed after verification. If this was not you, contact the restaurant administrator immediately.')
                    session.clear(); return redirect(url_for('staff_email_login',role=u['role'],settings_changed='1'),code=303)
            except (ValueError,sqlite3.IntegrityError) as exc: error=str(exc) if isinstance(exc,ValueError) else 'Email could not be updated.'
        return page('staff_email_change.html',old=old,new=new,error=error,notice=notice)

    @app.route('/owner/email-service',methods=['GET','POST'])
    @login_required('owner')
    def owner_email_service():
        error=''; notice=''
        with db() as c: u,p=account(c,True)
        try: key_ready=bool(cipher())
        except Exception: key_ready=False
        if request.method=='POST':
            check()
            try:
                if not throttle('email-service'): raise ValueError('Too many attempts. Try again in five minutes.')
                with db() as c: u,p=account(c,True); password_check(u)
                version=u['session_version']; action=request.form.get('action','')
                if action=='test':
                    if not notify(app,p['email'],'Restaurant OS email test','The active email service accepted this test message.'): raise ValueError('Test failed. Check email service configuration.')
                    notice='Test email accepted. Check your inbox and spam.'
                elif action in ('save','revert'):
                    if action=='save':
                        if not key_ready: raise ValueError('Installer must configure the encryption key first.')
                        sender=normalize_email(request.form.get('sender','')); secret=request.form.get('app_password','').replace(' ','')
                        if not re.fullmatch(r'[A-Za-z0-9]{16}',secret): raise ValueError('Enter a 16-character Google App Password.')
                        cfg=('smtp.gmail.com',587,sender,secret,sender)
                    else:
                        from email_recovery import env_smtp_config
                        cfg=env_smtp_config()
                        if not cfg: raise ValueError('No valid .env fallback is configured.')
                    try: send_email(cfg,p['email'],'Restaurant OS sender verification','A sender configuration test was accepted. No account password is included.')
                    except Exception: raise ValueError('Sender test failed; existing settings were not changed.')
                    with db() as c:
                        c.execute('BEGIN IMMEDIATE'); fresh,profile=account(c,True); password_check(fresh)
                        if fresh['session_version']!=version: abort(403)
                        if action=='save': c.execute('INSERT INTO smtp_settings VALUES(1,?) ON CONFLICT(slot) DO UPDATE SET encrypted=excluded.encrypted',(cipher().encrypt(json.dumps([sender,secret]).encode()),))
                        else: c.execute('DELETE FROM smtp_settings WHERE slot=1')
                        audit(c,fresh['username'],'smtp_config_changed',fresh['username'],'Sender settings updated after SMTP test')
                    notice='Email service saved. Test email was accepted; check inbox and spam.'
                else: raise ValueError('Invalid action.')
            except ValueError as exc: error=str(exc)
        configured,cfg=override(); active=smtp_config()
        return page('owner_email_service.html',source='Encrypted dashboard settings' if configured else 'Server .env settings',sender=active[2] if active else '',key_ready=key_ready,error=error,notice=notice,configured=configured)
    return request_code,verify
