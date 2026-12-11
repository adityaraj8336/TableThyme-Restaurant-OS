"""Opt-in loyalty with atomic POS redemption and private membership codes."""
import hashlib, re, secrets
from urllib.parse import urlencode
# THYME_LOYALTY_PHONE_V2
from decimal import Decimal, ROUND_HALF_UP
from flask import jsonify, abort, render_template, request, session, redirect, url_for

def digest(code):
    return hashlib.sha256(code.strip().encode()).hexdigest()

def init(c):
    c.executescript('''CREATE TABLE IF NOT EXISTS loyalty_members(id INTEGER PRIMARY KEY, phone TEXT UNIQUE NOT NULL, code_hash TEXT UNIQUE NOT NULL, points INTEGER NOT NULL DEFAULT 0 CHECK(points>=0), earned INTEGER NOT NULL DEFAULT 0, active INTEGER NOT NULL DEFAULT 1);
    CREATE TABLE IF NOT EXISTS loyalty_rules(id INTEGER PRIMARY KEY CHECK(id=1), earn_step INTEGER NOT NULL, redeem_rate INTEGER NOT NULL, cap INTEGER NOT NULL);
    INSERT OR IGNORE INTO loyalty_rules VALUES(1,10,10,20);
    CREATE TABLE IF NOT EXISTS loyalty_holds(ref TEXT PRIMARY KEY, member_id INTEGER NOT NULL REFERENCES loyalty_members(id), points INTEGER NOT NULL CHECK(points>=0), earned INTEGER NOT NULL CHECK(earned>=0), discount TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS loyalty_ledger(invoice_id INTEGER PRIMARY KEY REFERENCES pos_invoices(id), member_id INTEGER NOT NULL REFERENCES loyalty_members(id), earned INTEGER NOT NULL, redeemed INTEGER NOT NULL, discount TEXT NOT NULL);''')

def rules(c):
    return c.execute('SELECT * FROM loyalty_rules WHERE id=1').fetchone()

def normalize_phone(raw):
    phone = re.sub(r'[\s()-]', '', str(raw))
    if phone.startswith('+91'): phone = phone[3:]
    elif len(phone)==12 and phone.startswith('91'): phone=phone[2:]
    return phone if re.fullmatch(r'[6-9][0-9]{9}', phone) else None

def available_points(c, member):
    held=c.execute('SELECT COALESCE(SUM(points),0) FROM loyalty_holds WHERE member_id=?',(member['id'],)).fetchone()[0]
    return member['points']-held


def reward_for_member(c, m, pts, net):
    if m is None:
        if pts: raise ValueError('Private membership code required.')
        return None, Decimal('0.00'), 0
    if not m['active']: raise ValueError('Membership is not active.')
    r=rules(c); rate=r['redeem_rate']
    if pts<0 or pts>available_points(c,m) or pts%rate: raise ValueError(f'Insufficient available points or redeem in multiples of {rate}.')
    discount=Decimal(pts//rate).quantize(Decimal('.01'))
    if discount>net*Decimal(r['cap'])/100: raise ValueError('Reward discount exceeds the permitted percentage of net sales.')
    return m, discount, pts


def prepare_reward(c, form, net):
    code=form.get('loyalty_code','').strip(); raw=form.get('loyalty_points','0') or '0'
    try: pts=int(raw)
    except ValueError: raise ValueError('Enter whole reward points.')
    if pts<0 or pts>100000000: raise ValueError('Invalid reward points.')
    phone_raw=form.get('loyalty_phone','').strip()
    m=None
    if phone_raw:
        phone=normalize_phone(phone_raw)
        if not phone or form.get('loyalty_consent')!='yes':
            raise ValueError('Enter a valid member mobile number and confirm customer consent.')
        m=c.execute('SELECT * FROM loyalty_members WHERE phone=? AND active=1',(phone,)).fetchone()
        if not m: raise ValueError('No active member for this number. Clear the number for an ordinary bill.')
    if code:
        if not re.fullmatch(r'[A-Za-z0-9_-]{24}',code): raise ValueError('Invalid membership code.')
        by_code=c.execute('SELECT * FROM loyalty_members WHERE code_hash=? AND active=1',(digest(code),)).fetchone()
        if not by_code or (m is not None and m['id']!=by_code['id']):
            raise ValueError('Invalid code or code does not match the mobile number.')
        m=by_code
    if pts and not code: raise ValueError('Private membership code required to redeem points.')
    return reward_for_member(c,m,pts,net)

def record_reward(c,iid,m,pts,discount,net):
    if m is None: return
    if pts>available_points(c,m): raise ValueError('Reward points are reserved for another checkout.')
    earned=int(net//Decimal(rules(c)['earn_step']))
    c.execute('UPDATE loyalty_members SET points=points+?,earned=earned+? WHERE id=?',(earned-pts,earned,m['id']))
    c.execute('INSERT INTO loyalty_ledger VALUES(?,?,?,?,?)',(iid,m['id'],earned,pts,str(discount)))

def settle_reserved_reward(c, iid, ref, member_id):
    hold=c.execute('SELECT * FROM loyalty_holds WHERE ref=?',(ref,)).fetchone()
    if not hold or hold['member_id']!=member_id: raise ValueError('Missing reward reservation. Reconcile payment.')
    m=c.execute('SELECT * FROM loyalty_members WHERE id=?',(member_id,)).fetchone()
    if not m or m['points']<hold['points']: raise ValueError('Reward balance mismatch. Reconcile payment.')
    c.execute('UPDATE loyalty_members SET points=points+?,earned=earned+? WHERE id=?',(hold['earned']-hold['points'],hold['earned'],member_id))
    c.execute('INSERT INTO loyalty_ledger VALUES(?,?,?,?,?)',(iid,member_id,hold['earned'],hold['points'],hold['discount']))
    c.execute('DELETE FROM loyalty_holds WHERE ref=?',(ref,))


def register_loyalty(app,db,login_required):
    with db() as c: init(c)
    def token(): return session.setdefault('loyalty_csrf',secrets.token_urlsafe(32))
    def check():
        csrf = session.get('loyalty_csrf','')
        if not csrf or not secrets.compare_digest(csrf,request.form.get('csrf','')): abort(403)
    @app.route('/loyalty/admin',methods=['GET','POST'])
    @login_required('owner')
    def loyalty_admin():
        message=''; code=''; error=''; share_url=''
        with db() as c:
            if request.method=='POST':
                check(); c.execute('BEGIN IMMEDIATE')
                try:
                    action=request.form.get('action')
                    if action=='enroll':
                        phone=re.sub(r'[\s-]','',request.form.get('phone',''))
                        if phone.startswith('+91'): phone=phone[3:]
                        if not re.fullmatch(r'[6-9]\d{9}',phone) or request.form.get('consent')!='yes': raise ValueError('Valid Indian mobile number and consent required.')
                        if c.execute('SELECT 1 FROM loyalty_members WHERE phone=?',(phone,)).fetchone(): raise ValueError('Membership already exists. Use the existing code; do not create a duplicate.')
                        code=secrets.token_urlsafe(18)
                        c.execute('INSERT INTO loyalty_members(phone,code_hash) VALUES(?,?)',(phone,digest(code)))
                        message='Member enrolled. Give the private code directly to the member; it is shown only once.'
                        text='TABLE & THYME | Thyme Rewards\nWelcome! Your private membership code: '+code+'\nKeep it safe. Use it to view or redeem points. Do not share with anyone except authorized restaurant staff when redeeming.'
                        share_url='https://wa.me/91'+phone+'?'+urlencode({'text':text})
                    elif action=='rules':
                        step,rate,cap=(int(request.form.get(k,'')) for k in ('earn_step','redeem_rate','cap'))
                        if not (1<=step<=10000 and 1<=rate<=10000 and 0<=cap<=100): raise ValueError('Invalid reward rules.')
                        c.execute('UPDATE loyalty_rules SET earn_step=?,redeem_rate=?,cap=? WHERE id=1',(step,rate,cap)); message='Rules saved.'
                    elif action=='toggle':
                        c.execute('UPDATE loyalty_members SET active=1-active WHERE id=?',(int(request.form.get('member','')),)); message='Member status updated.'
                    else: raise ValueError('Invalid action.')
                except ValueError as e: error=str(e)
            members=c.execute('SELECT id,substr(phone,-4) last4,points,earned,active FROM loyalty_members ORDER BY id DESC LIMIT 200').fetchall()
            history=c.execute('SELECT l.*,substr(m.phone,-4) last4 FROM loyalty_ledger l JOIN loyalty_members m ON m.id=l.member_id ORDER BY invoice_id DESC LIMIT 100').fetchall()
            r=rules(c)
        response=app.make_response(render_template('loyalty_admin.html',members=members,history=history,r=r,token=token(),message=message,code=code,error=error,share_url=share_url)); response.headers['Cache-Control']='no-store';return response
    @app.route('/cashier/rewards',methods=['GET','POST'])
    @login_required('owner','cashier')
    def cashier_rewards():
        code=''; message=''; error=''; share_url=''
        if request.method=='POST':
            check()
            try:
                phone=normalize_phone(request.form.get('phone',''))
                if not phone or request.form.get('consent')!='yes':
                    raise ValueError('Valid Indian mobile number and consent required.')
                with db() as c:
                    c.execute('BEGIN IMMEDIATE')
                    if c.execute('SELECT 1 FROM loyalty_members WHERE phone=?',(phone,)).fetchone():
                        raise ValueError('Membership already exists. Use the existing private code.')
                    new_code=secrets.token_urlsafe(18)
                    c.execute('INSERT INTO loyalty_members(phone,code_hash) VALUES(?,?)',(phone,digest(new_code)))
                code=new_code
                message='Member enrolled. Give the private code directly to the member; it is shown only once.'
                text='TABLE & THYME | Thyme Rewards\nWelcome! Your private membership code: '+code+'\nKeep it safe and share only with authorized staff when redeeming.'
                share_url='https://wa.me/91'+phone+'?'+urlencode({'text':text})
            except ValueError as e: error=str(e)
        response=app.make_response(render_template('cashier_rewards.html',token=token(),code=code,message=message,error=error,share_url=share_url))
        response.headers['Cache-Control']='no-store'
        return response

    @app.post('/loyalty/admin/lookup')
    @login_required('owner','cashier')
    def loyalty_lookup():
        data=request.get_json(silent=True)
        csrf=session.get('billing_csrf','')
        if not isinstance(data,dict) or not csrf or not secrets.compare_digest(csrf,str(data.get('csrf',''))): abort(403)
        phone=normalize_phone(data.get('phone',''))
        if not phone or data.get('consent') is not True:
            return jsonify(error='Valid phone and customer consent required.'),400
        with db() as c:
            m=c.execute('SELECT id,points,earned FROM loyalty_members WHERE phone=? AND active=1',(phone,)).fetchone()
            r=rules(c)
            available=available_points(c,m) if m else 0
        response=jsonify(found=False) if m is None else jsonify(found=True,points=available,tier='Platinum' if m['earned']>=1500 else 'Gold' if m['earned']>=500 else 'Silver',value=available//r['redeem_rate'])
        response.headers['Cache-Control']='no-store'
        return response

    @app.route('/loyalty',methods=['GET','POST'])
    def loyalty_guest():
        m=None; history=[]; error=False; lang='hi' if request.args.get('lang')=='hi' else 'en'
        with db() as c:
            if request.method=='POST':
                check(); code=request.form.get('code','').strip()
                if re.fullmatch(r'[A-Za-z0-9_-]{24}',code): m=c.execute('SELECT id,points,earned FROM loyalty_members WHERE code_hash=? AND active=1',(digest(code),)).fetchone()
                if m: history=c.execute('SELECT * FROM loyalty_ledger WHERE member_id=? ORDER BY invoice_id DESC LIMIT 50',(m['id'],)).fetchall()
                else: error=True
            r=rules(c)
        response=app.make_response(render_template('loyalty_guest.html',m=m,history=history,r=r,token=token(),error=error,lang=lang));response.headers['Cache-Control']='no-store';return response
