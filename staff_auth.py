"""Stage 14.5: single owner login and self-service credentials; staff security retained."""
import hashlib
import re
import secrets
import sqlite3
import time

ROLES = {'owner': ('Restaurant Owner', 'dashboard'), 'cashier': ('Cashier', 'cashier_dashboard'), 'kitchen': ('Kitchen Staff', 'kitchen'), 'waiter': ('Waiter', 'waiter')}
SCHEMA = '''
CREATE TABLE IF NOT EXISTS staff_profiles (
 user_id INTEGER PRIMARY KEY REFERENCES users(id),
 email TEXT NOT NULL COLLATE NOCASE UNIQUE,
 full_name TEXT NOT NULL, mobile TEXT NOT NULL,
 active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)),
 created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS staff_invites (
 id INTEGER PRIMARY KEY, code_hash TEXT NOT NULL UNIQUE,
 email TEXT NOT NULL COLLATE NOCASE, role TEXT NOT NULL,
 created_by TEXT NOT NULL, expires_at INTEGER NOT NULL,
 used_at INTEGER, revoked INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS staff_access (
 user_id INTEGER PRIMARY KEY REFERENCES users(id),
 state TEXT NOT NULL CHECK(state IN ('active','pending','suspended','removed','rejected')),
 session_version INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS staff_security_log (
 id INTEGER PRIMARY KEY, at INTEGER NOT NULL, actor TEXT NOT NULL,
 event TEXT NOT NULL, target TEXT NOT NULL DEFAULT '', detail TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS owner_credentials (
 slot INTEGER PRIMARY KEY CHECK(slot=1), user_id INTEGER NOT NULL UNIQUE REFERENCES users(id),
 login_id TEXT NOT NULL COLLATE NOCASE UNIQUE, email TEXT NOT NULL COLLATE NOCASE UNIQUE,
 full_name TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS staff_auth_attempts (
 bucket TEXT PRIMARY KEY, count INTEGER NOT NULL, expires_at INTEGER NOT NULL
);
'''

def initialize_security(c):
    c.executescript(SCHEMA)
    # Preserve every prior account, including disabled email accounts.
    c.execute("""INSERT OR IGNORE INTO staff_access(user_id,state)
        SELECT u.id,CASE WHEN p.active=0 THEN 'suspended' ELSE 'active' END
        FROM users u LEFT JOIN staff_profiles p ON p.user_id=u.id""")


def audit(c, actor, event, target='', detail=''):
    c.execute('INSERT INTO staff_security_log(at,actor,event,target,detail) VALUES(?,?,?,?,?)',
              (int(time.time()),str(actor),event,str(target),str(detail)))


ACCOUNT_QUERY = """SELECT u.*,p.email,p.full_name,p.active AS profile_active,
    COALESCE(a.state,CASE WHEN p.active=0 THEN 'suspended' ELSE 'active' END) AS state,
    COALESCE(a.session_version,0) AS session_version
    FROM users u LEFT JOIN staff_profiles p ON p.user_id=u.id
    LEFT JOIN staff_access a ON a.user_id=u.id"""


def owner_record(c):
    return c.execute('SELECT * FROM owner_credentials WHERE slot=1').fetchone()


def validate_owner_identity(c, uid, login_id, email, name):
    login_id=login_id.strip().lower(); email=normalize_email(email); name=name.strip()
    if not re.fullmatch(r'[a-z0-9][a-z0-9_.-]{2,39}',login_id):
        raise ValueError('User ID must be 3–40 characters: letters, numbers, dot, underscore or hyphen.')
    if not 2<=len(name)<=100: raise ValueError('Enter your full name (2–100 characters).')
    if c.execute('SELECT 1 FROM users WHERE username=? COLLATE NOCASE AND id!=?',(login_id,uid)).fetchone():
        raise ValueError('That User ID is already in use.')
    if c.execute('SELECT 1 FROM staff_profiles WHERE email=? AND user_id!=?',(email,uid)).fetchone():
        raise ValueError('That email is already in use.')
    return login_id,email,name


def bump_session(c, uid):
    c.execute("UPDATE staff_access SET session_version=session_version+1 WHERE user_id=?",(uid,))


def setup_owner_credentials(c, uid, login_id, email, name, password_hash):
    if owner_record(c): raise ValueError('Owner already configured. Use Account Settings.')
    u=c.execute(ACCOUNT_QUERY+' WHERE u.id=? AND u.role=\'owner\'',(uid,)).fetchone()
    if not u or u['state']!='active': raise ValueError('An active existing owner account is required.')
    login_id,email,name=validate_owner_identity(c,uid,login_id,email,name)
    c.execute('INSERT INTO owner_credentials VALUES(1,?,?,?,?)',(uid,login_id,email,name))
    c.execute('UPDATE users SET password=? WHERE id=?',(password_hash,uid))
    # Preserve internal user identity used by old receipts and audit records.
    c.execute('UPDATE staff_profiles SET email=?,full_name=? WHERE user_id=?',(email,name,uid))
    bump_session(c,uid)
    c.execute("UPDATE staff_access SET state='removed',session_version=session_version+1 WHERE user_id IN (SELECT id FROM users WHERE role='owner' AND id!=?)",(uid,))
    c.execute("UPDATE staff_profiles SET active=0 WHERE user_id IN (SELECT id FROM users WHERE role='owner' AND id!=?)",(uid,))
    c.execute("UPDATE staff_invites SET revoked=1 WHERE used_at IS NULL AND (role='owner' OR email=?)",(email,))
    audit(c,u['username'],'owner_setup',u['username'],'Owner credentials configured; other owner accounts disabled')


def owner_login_lookup(c, identifier):
    return c.execute(ACCOUNT_QUERY+" JOIN owner_credentials oc ON oc.user_id=u.id WHERE u.role='owner' AND (oc.login_id=? COLLATE NOCASE OR oc.email=? COLLATE NOCASE)",(identifier,identifier)).fetchone()


def save_owner_identity(c, u, login_id, email, name, password_hash=None):
    login_id,email,name=validate_owner_identity(c,u['id'],login_id,email,name)
    if not c.execute('UPDATE owner_credentials SET login_id=?,email=?,full_name=? WHERE user_id=?',(login_id,email,name,u['id'])).rowcount:
        raise ValueError('Owner setup required.')
    c.execute('UPDATE staff_profiles SET email=?,full_name=? WHERE user_id=?',(email,name,u['id']))
    if password_hash is not None:
        c.execute('UPDATE users SET password=? WHERE id=?',(password_hash,u['id']))
    c.execute('UPDATE staff_invites SET revoked=1 WHERE email=? AND used_at IS NULL',(email,))
    bump_session(c,u['id'])
    audit(c,u['username'],'owner_credentials_changed',u['username'],'All sessions revoked; credentials not recorded')


def change_access(c, uid, action, actor):
    target=c.execute(ACCOUNT_QUERY+' WHERE u.id=?',(uid,)).fetchone()
    if not target: raise ValueError('Account not found.')
    state=target['state']
    transitions={
        'approve':({'pending'},'active'), 'reject':({'pending'},'rejected'),
        'suspend':({'active'},'suspended'), 'remove':({'active','suspended','pending'},'removed'),
        'reactivate':({'suspended','removed'},'active'), 'force_logout':({'active'},'active'),
    }
    if action not in transitions: raise ValueError('Invalid account action.')
    if target['username']==actor: raise ValueError('You cannot change your own access here.')
    if target['role']=='owner':
        raise ValueError('Existing owner accounts are protected from removal here.')
    allowed,new_state=transitions[action]
    if state not in allowed: raise ValueError('Account status changed. Refresh and try again.')
    # Removed pending users must never bypass initial approval via a reactivation.
    if action=='remove' and state=='pending': new_state='rejected'
    c.execute("""INSERT INTO staff_access(user_id,state,session_version) VALUES(?,?,1)
      ON CONFLICT(user_id) DO UPDATE SET state=excluded.state,session_version=staff_access.session_version+1""",(uid,new_state))
    c.execute('UPDATE staff_profiles SET active=? WHERE user_id=?',(int(new_state=='active'),uid))
    if target['email'] and new_state!='active':
        c.execute('UPDATE staff_invites SET revoked=1 WHERE email=? AND used_at IS NULL',(target['email'],))
    audit(c,actor,action,target['username'],state+' -> '+new_state)


def session_allowed(u, role, version):
    return bool(u and u['role']==role and u['state']=='active' and version==u['session_version'])


def normalize_email(value):
    value = value.strip().lower()
    if len(value) > 254 or not re.fullmatch(r'[a-z0-9.!#$%&\'*+/=?^_`{|}~-]+@[a-z0-9-]+(?:\.[a-z0-9-]+)+', value):
        raise ValueError('Enter a valid email address.')
    return value

def code_digest(value):
    return hashlib.sha256(value.strip().encode('utf-8')).hexdigest()

def create_invite(c, email, role, owner, now):
    if role not in ROLES or role=='owner': raise ValueError('Owner invitations are disabled. Select a staff role.')
    email = normalize_email(email)
    if (c.execute('SELECT 1 FROM staff_profiles WHERE email=?', (email,)).fetchone()
        or c.execute('SELECT 1 FROM owner_credentials WHERE email=?', (email,)).fetchone()):
        raise ValueError('This email already has an account.')
    c.execute('UPDATE staff_invites SET revoked=1 WHERE email=? AND used_at IS NULL', (email,))
    code = secrets.token_urlsafe(24)
    c.execute('INSERT INTO staff_invites(code_hash,email,role,created_by,expires_at) VALUES(?,?,?,?,?)', (code_digest(code),email,role,owner,now+86400))
    return code

def redeem_invite(c, email, role, code, full_name, mobile, password_hash, now):
    if role not in ROLES or role=='owner': raise ValueError('Owner registration is disabled.')
    invite = c.execute('SELECT * FROM staff_invites WHERE code_hash=? AND email=? AND role=? AND revoked=0 AND used_at IS NULL AND expires_at>?', (code_digest(code),email,role,now)).fetchone()
    if not invite: raise ValueError('Invitation is invalid, expired, already used, or does not match your email and role.')
    if (c.execute('SELECT 1 FROM staff_profiles WHERE email=?', (email,)).fetchone()
        or c.execute('SELECT 1 FROM owner_credentials WHERE email=?', (email,)).fetchone()):
        raise ValueError('This email already has an account.')
    username = role+'-'+secrets.token_hex(8)
    uid = c.execute('INSERT INTO users(username,password,role) VALUES(?,?,?)',(username,password_hash,role)).lastrowid
    c.execute('INSERT INTO staff_profiles(user_id,email,full_name,mobile,created_at,active) VALUES(?,?,?,?,?,0)',(uid,email,full_name,mobile,now))
    c.execute("INSERT INTO staff_access(user_id,state) VALUES(?,'pending')",(uid,))
    c.execute('UPDATE staff_invites SET used_at=? WHERE id=?',(now,invite['id']))
    audit(c,username,'registration_pending',username,'Invitation redeemed; owner approval required')
    return username

def allow_attempt(c, bucket, now, limit=12, window=300):
    c.execute('DELETE FROM staff_auth_attempts WHERE expires_at<=?',(now,))
    row = c.execute('SELECT count FROM staff_auth_attempts WHERE bucket=?',(bucket,)).fetchone()
    if row and row['count']>=limit: return False
    c.execute('INSERT INTO staff_auth_attempts VALUES(?,1,?) ON CONFLICT(bucket) DO UPDATE SET count=count+1',(bucket,now+window))
    return True

def register_staff_auth(app, db, login_required):
    from flask import abort, redirect, render_template, request, session, url_for, g
    from werkzeug.security import check_password_hash, generate_password_hash
    import click
    with db() as c: initialize_security(c)
    dummy_hash = generate_password_hash(secrets.token_urlsafe(24))
    from email_recovery import register_email_recovery
    register_email_recovery(app, db, ROLES, ACCOUNT_QUERY, normalize_email, allow_attempt, audit)
    from email_verification import register_verification, binding, notify
    request_code, verify_code = register_verification(app,db,login_required,ROLES,ACCOUNT_QUERY,normalize_email,allow_attempt,audit,owner_record,session_allowed,bump_session)

    @app.cli.command('setup-owner')
    def setup_owner():
        with db() as c:
            if owner_record(c):
                click.echo('Owner already configured. Sign in and use Account Settings. No changes made.')
                return
            candidates=c.execute(ACCOUNT_QUERY+" WHERE u.role='owner' ORDER BY u.id").fetchall()
            database_path=c.execute('PRAGMA database_list').fetchone()[2]
        click.echo('Selected database: '+database_path)
        active=[u for u in candidates if u['state']=='active']
        if not active: raise click.ClickException('No active existing owner found. No changes made.')
        selected=next((u for u in active if u['username']=='admin'),None)
        if selected is None:
            if len(active)!=1: raise click.ClickException('Multiple active owners and no original admin. Resolve locally before setup.')
            selected=active[0]
        click.echo('Converting existing account: '+selected['username']+' (history retained).')
        click.echo('All other owner accounts and old owner invitations will be disabled; staff accounts stay unchanged.')
        name=click.prompt('Owner full name',default=selected['full_name'] or 'Restaurant Owner')
        login_id=click.prompt('Owner User ID',default='owner')
        email=click.prompt('Owner email address')
        password=click.prompt('New owner password (minimum 12 characters)',hide_input=True,confirmation_prompt=True)
        if not 12<=len(password)<=128 or not password.strip(): raise click.ClickException('Use a password of 12–128 characters.')
        if check_password_hash(selected['password'],password): raise click.ClickException('Choose a different password from the old account.')
        click.confirm('Apply owner conversion to the currently selected database?',abort=True)
        try:
            with db() as c:
                c.execute('BEGIN IMMEDIATE')
                setup_owner_credentials(c,selected['id'],login_id,email,name,generate_password_hash(password))
        except (ValueError,sqlite3.IntegrityError) as e: raise click.ClickException(str(e))
        click.echo('Owner configured. Sign in at /owner/login with your new User ID or email and password.')

    def token(): return session.setdefault('staff_auth_csrf', secrets.token_urlsafe(32))
    def check():
        saved = session.get('staff_auth_csrf','')
        if not saved or not secrets.compare_digest(saved,request.form.get('csrf','')): abort(403)
    def throttle(kind):
        with db() as c:
            c.execute('BEGIN IMMEDIATE')
            return allow_attempt(c,kind+':'+(request.remote_addr or 'unknown'),int(time.time()))
    def start_session(u):
        with db() as c: audit(c,u['username'],'login',u['username'],'Successful sign-in')
        session.clear(); session.update(user=u['username'],role=u['role'],staff_session_version=u['session_version'])
        return redirect(url_for(ROLES[u['role']][1]))
    def page(template, **kw):
        response = app.make_response(render_template(template,roles=ROLES,token=token(),**kw))
        response.headers['Cache-Control']='no-store'
        return response

    @app.before_request
    def active_staff_session():
        if not session.get('user'): return
        with db() as c:
            u=c.execute(ACCOUNT_QUERY+' WHERE u.username=?',(session['user'],)).fetchone()
            configured=owner_record(c) if session.get('role')=='owner' else None
        if not session_allowed(u,session.get('role'),session.get('staff_session_version')) or (session.get('role')=='owner' and (not configured or configured['user_id']!=u['id'])):
            session.clear()
            return
        g.staff_actor=u['username']

    # This is request history, not a financial audit or proof of payment.
    tracked={'update_status','mark_payment','resolve_call','cashier_resolve_bill',
             'billing_finalize','payments_create','payments_check','loyalty_lookup',
             'add_category','add_menu_item','edit_menu_item','availability','archive_menu_item',
             'loyalty_admin','cashier_rewards'}
    @app.after_request
    def staff_activity(response):
        actor=getattr(g,'staff_actor',None)
        if actor:
            response.headers['Cache-Control']='no-store'
            endpoint=request.endpoint or ''
            if endpoint=='logout' or (request.method in ('POST','PUT','DELETE','PATCH') and endpoint in tracked):
                try:
                    with db() as c:
                        audit(c,actor,'logout' if endpoint=='logout' else 'operation_request',endpoint,'HTTP '+str(response.status_code))
                except sqlite3.Error:
                    app.logger.exception('Could not record staff request history')
        return response

    @app.get('/staff')
    def staff_portal(): return page('staff_portal.html')

    @app.route('/<role>/login',methods=['GET','POST'])
    def staff_email_login(role):
        if role not in ROLES: abort(404)
        err=''
        if request.method=='POST':
            check()
            if not throttle('login'): err='Too many attempts. Try again in five minutes.'
            else:
                email=request.form.get('email','').strip().lower(); password=request.form.get('password','')
                with db() as c:
                    u=owner_login_lookup(c,email) if role=='owner' else c.execute(ACCOUNT_QUERY+' WHERE p.email=? AND u.role=?',(email,role)).fetchone()
                valid=len(password)<=128 and check_password_hash(u['password'] if u else dummy_hash,password)
                if valid and u and u['state']=='active': return start_session(u)
                if valid and u and u['state']=='pending': err='Account awaiting owner approval. Contact your restaurant owner.'
                else: err='Invalid sign-in details for this portal, or account unavailable.'
        with db() as c: needs_setup=(role=='owner' and not owner_record(c))
        return page('staff_account.html',portal_role=role,mode='login',error=err,needs_setup=needs_setup)

    @app.route('/<role>/register',methods=['GET','POST'])
    def staff_email_register(role):
        if role not in ROLES or role=='owner': abort(404)
        err=''
        if request.method=='POST':
            check()
            if not throttle('register'): err='Too many attempts. Try again in five minutes.'
            else:
                try:
                    email=normalize_email(request.form.get('email',''))
                    name=request.form.get('full_name','').strip()
                    mobile=re.sub(r'[\s()-]','',request.form.get('mobile',''))
                    password=request.form.get('password',''); code=request.form.get('invite','').strip()
                    target=binding(role,email,code_digest(code))
                    if request.form.get('action')=='send_otp':
                        with db() as c:
                            if not c.execute('SELECT 1 FROM staff_invites WHERE code_hash=? AND email=? AND role=? AND revoked=0 AND used_at IS NULL AND expires_at>?',(code_digest(code),email,role,int(time.time()))).fetchone(): raise ValueError('Invitation is invalid or expired.')
                        request_code('register',target,email)
                        return page('staff_account.html',portal_role=role,mode='register',error='',notice='Code sent. Enter it below and complete registration.')
                    if not 2<=len(name)<=100: raise ValueError('Enter your full name (2–100 characters).')
                    if not re.fullmatch(r'\+?[0-9]{10,15}',mobile): raise ValueError('Enter a valid mobile number (10–15 digits).')
                    if not 12<=len(password)<=128 or not password.strip(): raise ValueError('Use a password of 12–128 characters.')
                    if password!=request.form.get('confirm',''): raise ValueError('Passwords do not match.')
                    if not 16<=len(code)<=100: raise ValueError('Enter your invitation code.')
                    hashed=generate_password_hash(password)
                    with db() as c:
                        c.execute('BEGIN IMMEDIATE')
                        if not verify_code(c,'register',target,request.form.get('otp','').strip()):
                            c.commit(); raise ValueError('Invalid or expired email OTP. Request a new code if necessary.')
                        redeem_invite(c,email,role,code,name,mobile,hashed,int(time.time()))
                    session.pop('ev_register',None)
                    return redirect(url_for('staff_email_login',role=role,registered='1'))
                except ValueError as e: err=str(e)
                except sqlite3.IntegrityError: err='Account could not be created. Check the invitation and email.'
        return page('staff_account.html',portal_role=role,mode='register',error=err)

    @app.route('/staff/manage',methods=['GET','POST'])
    @login_required('owner')
    def staff_manage():
        err=''; code=''; invited_email=''; invited_role=''; notice=''; recipient=None
        if request.method=='POST':
            check()
            try:
                with db() as c:
                    c.execute('BEGIN IMMEDIATE')
                    action=request.form.get('action','')
                    if action=='invite':
                        invited_email=normalize_email(request.form.get('email','')); invited_role=request.form.get('role','')
                        code=create_invite(c,invited_email,invited_role,session['user'],int(time.time()))
                        audit(c,session['user'],'invitation_created',invited_email,invited_role)
                    elif action=='revoke':
                        iid=int(request.form.get('id',''))
                        if not c.execute('UPDATE staff_invites SET revoked=1 WHERE id=? AND used_at IS NULL AND revoked=0',(iid,)).rowcount:
                            raise ValueError('Invitation is unavailable.')
                        audit(c,session['user'],'invitation_revoked',iid)
                    elif action in ('approve','reject','suspend','remove','reactivate','force_logout'):
                        uid=int(request.form.get('id','')); change_access(c,uid,action,session['user'])
                        if action in ('approve','reject'):
                            row=c.execute('SELECT email FROM staff_profiles WHERE user_id=?',(uid,)).fetchone()
                            recipient=row['email'] if row else None
                    else: raise ValueError('Invalid action.')
            except (ValueError,sqlite3.IntegrityError) as e: err=str(e); code=''
            if not err and code:
                sent=notify(app,invited_email,'Restaurant OS staff invitation',f'You have been invited as {ROLES[invited_role][0]}. Your one-time code is {code}. It expires after 24 hours. Open your restaurant website and select the matching staff registration portal. Do not share this code.')
                notice='Invitation email accepted by SMTP.' if sent else 'Invitation created, but email submission failed. Share the code privately.'
            if not err and recipient:
                sent=notify(app,recipient,'Restaurant OS account update',f'Your staff registration was {"approved" if action=="approve" else "rejected"}. Contact the restaurant owner for questions.')
                notice='Account updated and notification accepted.' if sent else 'Account updated; notification could not be sent.'
            if not err and not code: return redirect(url_for('staff_manage',notice=notice),code=303)
        with db() as c:
            members=c.execute('SELECT u.id,COALESCE(oc.login_id,u.username) AS username,u.role,COALESCE(oc.email,p.email) AS email,COALESCE(oc.full_name,p.full_name) AS full_name,COALESCE(a.state,CASE WHEN p.active=0 THEN \'suspended\' ELSE \'active\' END) AS state FROM users u LEFT JOIN staff_profiles p ON p.user_id=u.id LEFT JOIN staff_access a ON a.user_id=u.id LEFT JOIN owner_credentials oc ON oc.user_id=u.id ORDER BY u.role,u.id').fetchall()
            events=c.execute('SELECT *,datetime(at,\'unixepoch\',\'localtime\') AS display_at FROM staff_security_log ORDER BY id DESC LIMIT 100').fetchall()
            invites=c.execute('SELECT id,email,role,expires_at,used_at,revoked FROM staff_invites ORDER BY id DESC LIMIT 100').fetchall()
        return page('staff_manage.html',members=members,invites=invites,events=events,code=code,invited_email=invited_email,invited_role=invited_role,error=err,notice=notice or (request.args.get('notice','') if request.method=='GET' else ''),now=int(time.time()))

    # Existing username/password accounts remain usable from the separate staff portal.
    # Use the same CSRF and attempt protection for the legacy login.
    def legacy_login():
        err=''
        if request.method=='POST':
            check()
            if not throttle('legacy-login'): err='Too many attempts. Try again in five minutes.'
            else:
                username=request.form.get('username',''); password=request.form.get('password','')
                with db() as c:
                    u=c.execute(ACCOUNT_QUERY+" WHERE u.username=? AND p.user_id IS NULL AND u.role!='owner'",(username,)).fetchone()
                valid=len(password)<=128 and check_password_hash(u['password'] if u else dummy_hash,password)
                if valid and u and u['role'] in ROLES and u['state']=='active': return start_session(u)
                err='Invalid username or password.'
        return page('login.html',error=err)
    app.view_functions['login']=legacy_login


    @app.route('/staff/password',methods=['GET','POST'])
    @login_required()
    def staff_password():
        if session.get('role')=='owner': return redirect(url_for('owner_settings'),code=303)
        error=''; notice=''
        if request.method=='POST':
            check()
            if not throttle('password'): error='Too many attempts. Try again in five minutes.'
            else:
                old=request.form.get('current',''); new=request.form.get('password','')
                if not 12<=len(new)<=128 or not new.strip(): error='Use a password of 12–128 characters.'
                elif new!=request.form.get('confirm',''): error='Passwords do not match.'
                elif old==new: error='Choose a new password.'
                else:
                    with db() as c:
                        c.execute('BEGIN IMMEDIATE')
                        u=c.execute(ACCOUNT_QUERY+' WHERE u.username=?',(session['user'],)).fetchone()
                        if not session_allowed(u,session.get('role'),session.get('staff_session_version')): abort(403)
                        if len(old)>128 or not check_password_hash(u['password'],old): error='Current password is incorrect.'
                        else:
                            c.execute('UPDATE users SET password=? WHERE id=?',(generate_password_hash(new),u['id']))
                            c.execute("""INSERT INTO staff_access(user_id,state,session_version) VALUES(?,'active',1)
                                ON CONFLICT(user_id) DO UPDATE SET session_version=staff_access.session_version+1""",(u['id'],))
                            audit(c,u['username'],'password_changed',u['username'],'All sessions revoked')
                    if not error:
                        notify(app,u['email'],'Restaurant OS password changed','Your staff account password was changed. Contact the restaurant owner if this was not you.')
                        session.clear()
                        return redirect(url_for('staff_portal',password_changed='1'))
        return page('staff_password.html',error=error,notice=notice)


    @app.route('/owner/settings', methods=['GET','POST'])
    @login_required('owner')
    def owner_settings():
        error=''
        if request.method=='POST':
            check()
            if not throttle('owner-settings'): error='Too many attempts. Try again in five minutes.'
            else:
                try:
                    with db() as c:
                        c.execute('BEGIN IMMEDIATE')
                        u=c.execute(ACCOUNT_QUERY+' WHERE u.username=?',(session['user'],)).fetchone()
                        profile=owner_record(c)
                        if not session_allowed(u,'owner',session.get('staff_session_version')) or not profile or profile['user_id']!=u['id']: abort(403)
                        current=request.form.get('current','')
                        if len(current)>128 or not check_password_hash(u['password'],current): raise ValueError('Current password is incorrect.')
                        action=request.form.get('action','')
                        if action=='logout_all':
                            bump_session(c,u['id']); audit(c,u['username'],'owner_force_logout',u['username'],'All sessions revoked')
                        elif action=='save':
                            new=request.form.get('password',''); confirm=request.form.get('confirm','')
                            if new or confirm:
                                if not 12<=len(new)<=128 or not new.strip(): raise ValueError('Use a new password of 12–128 characters.')
                                if new!=confirm: raise ValueError('Passwords do not match.')
                                if new==current: raise ValueError('Choose a different password.')
                            if normalize_email(request.form.get('email',''))!=profile['email']: raise ValueError('Use Verify & change email to update your email address.')
                            save_owner_identity(c,u,request.form.get('login_id',''),profile['email'],request.form.get('full_name',''),generate_password_hash(new) if new else None)
                        else: raise ValueError('Invalid action.')
                    if action=='save' and new: notify(app,profile['email'],'Restaurant OS password changed','Your owner password was changed. If this was not you, recover your account and contact your administrator.')
                    session.clear()
                    return redirect(url_for('staff_email_login',role='owner',settings_changed='1'))
                except (ValueError,sqlite3.IntegrityError) as e: error=str(e)
        with db() as c:
            profile=owner_record(c)
            if not profile: abort(403)
            history=c.execute("SELECT event,datetime(at,'unixepoch','localtime') AS display_at FROM staff_security_log WHERE actor=? AND event IN ('login','owner_setup','owner_credentials_changed','owner_force_logout','password_recovered','email_changed','smtp_config_changed') ORDER BY id DESC LIMIT 30",(session['user'],)).fetchall()
        return page('owner_settings.html',profile=profile,history=history,error=error)
