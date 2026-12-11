"""Stage 14.6C: restaurant contacts, social links and weekly opening schedule."""
import hashlib
import io
import json
import re
import secrets
from datetime import datetime, timezone, timedelta
from urllib.parse import quote, urlencode, urlsplit
from PIL import Image, ImageOps, UnidentifiedImageError
from billing import billing_policy, percent, init_billing_policy

DEFAULTS = {'name': 'Table & Thyme', 'tagline': 'GOOD FOOD. GOOD MOOD.', 'address': '', 'phone': '', 'email': '', 'hours': '', 'logo': None, 'logo_version': '', 'updated_at': ''}
DAYS = ('Monday','Tuesday','Wednesday','Thursday','Friday','Saturday','Sunday')
IST = timezone(timedelta(hours=5, minutes=30))
EXTRA_COLUMNS = {'whatsapp': "TEXT NOT NULL DEFAULT ''", 'instagram': "TEXT NOT NULL DEFAULT ''", 'weekly_schedule': "TEXT NOT NULL DEFAULT ''", 'restrict_orders': 'INTEGER NOT NULL DEFAULT 0', 'maps_link': "TEXT NOT NULL DEFAULT ''"}
LIMITS = {'name': 60, 'tagline': 80, 'address': 300, 'phone': 32, 'email': 254, 'hours': 300}
SCHEMA = '''CREATE TABLE IF NOT EXISTS restaurant_settings (
 id INTEGER PRIMARY KEY CHECK(id=1), name TEXT NOT NULL, tagline TEXT NOT NULL,
 address TEXT NOT NULL DEFAULT '', phone TEXT NOT NULL DEFAULT '', email TEXT NOT NULL DEFAULT '',
 hours TEXT NOT NULL DEFAULT '', logo BLOB, logo_version TEXT NOT NULL DEFAULT '', updated_at TEXT NOT NULL DEFAULT ''
)'''

def initialize(c):
    c.execute('BEGIN IMMEDIATE')
    c.execute(SCHEMA)
    columns={r[1] for r in c.execute('PRAGMA table_info(restaurant_settings)')}
    for name, definition in EXTRA_COLUMNS.items():
        if name not in columns: c.execute(f'ALTER TABLE restaurant_settings ADD COLUMN {name} {definition}')
    c.execute('INSERT OR IGNORE INTO restaurant_settings(id,name,tagline) VALUES(1,?,?)', (DEFAULTS['name'], DEFAULTS['tagline']))

def public_settings(c):
    row = c.execute('SELECT name,tagline,address,phone,email,hours,logo_version,updated_at,whatsapp,instagram,weekly_schedule,restrict_orders,maps_link FROM restaurant_settings WHERE id=1').fetchone()
    result = dict(row)
    result['schedule'] = decode_schedule(result['weekly_schedule'])
    result['schedule_enabled'] = bool(result['weekly_schedule'])
    result['open_status'] = open_status(result['schedule'])
    result['days'] = DAYS
    result['phone_url'] = 'tel:' + re.sub(r'[^0-9+]','',result['phone']) if result['phone'] else ''
    result['email_url'] = 'mailto:' + quote(result['email'],safe='@') if result['email'] else ''
    # A saved share link takes precedence; no server-side URL fetching.
    try: shared = validate_maps_link(result['maps_link'])
    except ValueError: shared = ''
    result['maps_url'] = shared or ('https://www.google.com/maps/dir/?' + urlencode({'api':1,'destination':result['address']}) if result['address'] else '')
    result['whatsapp_url'] = 'https://wa.me/' + result['whatsapp'] if result['whatsapp'] else ''
    result['instagram_url'] = 'https://www.instagram.com/' + result['instagram'] + '/' if result['instagram'] else ''
    return result


def minutes(value):
    if not re.fullmatch(r'(?:[01][0-9]|2[0-3]):[0-5][0-9]', value):
        raise ValueError('Enter opening and closing times in HH:MM format.')
    h,m=map(int,value.split(':'))
    return h*60+m


def decode_schedule(raw):
    if not raw: return None
    schedule=json.loads(raw)
    if not isinstance(schedule,list) or len(schedule)!=7: raise ValueError('Invalid weekly schedule.')
    for entry in schedule:
        if entry is not None:
            if not isinstance(entry,list) or len(entry)!=2 or not all(isinstance(x,str) for x in entry): raise ValueError('Invalid weekly schedule.')
            if minutes(entry[0])==minutes(entry[1]): raise ValueError('Opening and closing times must differ.')
    return schedule


def open_status(schedule, now=None):
    if schedule is None: return 'unknown'
    local=(now or datetime.now(IST)).astimezone(IST)
    day=local.weekday(); t=local.hour*60+local.minute
    today=schedule[day]; previous=schedule[(day-1)%7]
    if today:
        start,end=map(minutes,today)
        if start<=t and (end<start or t<end): return 'open'
    if previous:
        start,end=map(minutes,previous)
        if end<start and t<end: return 'open'
    return 'closed'


def orders_allowed(c, now=None):
    row=c.execute('SELECT weekly_schedule,restrict_orders FROM restaurant_settings WHERE id=1').fetchone()
    return not row['restrict_orders'] or open_status(decode_schedule(row['weekly_schedule']),now)=='open'


def validate_maps_link(value):
    value = value.strip()
    if not value: return ''
    message = 'Paste a permanent HTTPS Google Maps place, pin or directions link (not a live location sharing link).'
    if len(value)>2048 or any(ch.isspace() or ord(ch)<32 or ord(ch)==127 or ch=='\\' for ch in value):
        raise ValueError(message)
    try:
        parsed = urlsplit(value)
        host = parsed.netloc.lower()
        path = parsed.path
        if parsed.scheme != 'https' or parsed.fragment: raise ValueError(message)
        # Exact host matching excludes lookalike hosts, credentials and custom ports.
        if host == 'maps.app.goo.gl':
            valid = bool(re.fullmatch(r'/[A-Za-z0-9_-]{5,128}/?',path))
        elif host == 'goo.gl':
            valid = bool(re.fullmatch(r'/maps/[A-Za-z0-9_-]{5,128}/?',path))
        elif host in ('www.google.com','google.com','maps.google.com','www.google.co.in','google.co.in','maps.google.co.in'):
            valid = path in ('/maps','/maps/') or path.startswith(('/maps/place/','/maps/search/','/maps/dir/','/maps/@')) or (host.startswith('maps.') and path in ('','/'))
            if re.search(r'(?i)(?:^|[?&])(?:share|location_sharing|redirect|url|continue)=', '?' + parsed.query): valid = False
        else: valid = False
        if not valid: raise ValueError(message)
    except ValueError:
        raise ValueError(message) from None
    return value


def extra_values(form):
    wa=form.get('whatsapp','').strip()
    if wa:
        if not re.fullmatch(r'\+?[0-9 ()-]{7,30}',wa): raise ValueError('Enter WhatsApp number with country code, e.g. +91 followed by 10 digits.')
        international=wa.startswith('+')
        wa=re.sub(r'\D','',wa)
        if not international and not re.fullmatch(r'91[0-9]{10}',wa): raise ValueError('Include the WhatsApp country code, beginning with + (for example +91).')
        if not re.fullmatch(r'[1-9][0-9]{7,14}',wa): raise ValueError('WhatsApp requires an international number including country code.')
    ig=form.get('instagram','').strip()
    if ig.startswith(('https://','http://')):
        try: parsed=urlsplit(ig)
        except ValueError: raise ValueError('Enter a valid Instagram profile URL.')
        if parsed.netloc.lower() not in ('instagram.com','www.instagram.com') or parsed.scheme!='https' or parsed.fragment or parsed.query:
            raise ValueError('Use an Instagram HTTPS profile URL or username.')
        ig=parsed.path.strip('/')
        if not ig: raise ValueError('Enter an Instagram profile username.')
    else: ig=ig.removeprefix('@')
    if ig and (not re.fullmatch(r'[A-Za-z0-9._]{1,30}',ig) or ig.lower() in ('p','reel','reels','stories','explore','accounts')):
        raise ValueError('Enter an Instagram profile username, not a post or reel link.')
    enabled=form.get('schedule_enabled')=='1'; restrict=form.get('restrict_orders')=='1'
    if restrict and not enabled: raise ValueError('Enable weekly opening times before restricting orders.')
    schedule=[]
    if enabled:
        for i,day in enumerate(DAYS):
            if form.get(f'day_{i}')!='1': schedule.append(None); continue
            start=form.get(f'open_{i}',''); end=form.get(f'close_{i}','')
            if minutes(start)==minutes(end): raise ValueError(f'{day}: opening and closing times must differ.')
            schedule.append([start,end])
    return {'whatsapp':wa,'instagram':ig,'weekly_schedule':json.dumps(schedule,separators=(',',':')) if enabled else '', 'restrict_orders':int(restrict), 'maps_link':validate_maps_link(form.get('maps_link',''))}

def validate(form):
    result = {}
    for field, limit in LIMITS.items():
        value = form.get(field, '').strip()
        if len(value) > limit or any(ord(ch)<32 and ch not in '\n\r\t' for ch in value):
            raise ValueError(f'Invalid {field}: maximum {limit} characters.')
        if field not in ('address','hours') and any(ch in value for ch in '\n\r\t'):
            raise ValueError(f'Enter {field} on one line.')
        result[field] = value
    if not result['name'] or not result['tagline']:
        raise ValueError('Restaurant name and tagline are required.')
    if result['phone'] and (not re.fullmatch(r'\+?[0-9 ()-]+',result['phone']) or not 7<=len(re.sub(r'\D','',result['phone']))<=15):
        raise ValueError('Enter a valid public phone number.')
    if result['email'] and not re.fullmatch(r'[A-Za-z0-9.!#$%&\'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+', result['email']):
        raise ValueError('Enter a valid public business email.')
    result.update(extra_values(form))
    return result

def clean_logo(stream):
    raw=stream.read(2*1024*1024+1)
    if len(raw)>2*1024*1024: raise ValueError('Logo must be at most 2 MB.')
    try:
        with Image.open(io.BytesIO(raw)) as im:
            if im.format not in ('PNG','JPEG','WEBP') or getattr(im,'is_animated',False):
                raise ValueError('Use a static PNG, JPG or WebP logo.')
            if im.width*im.height>12_000_000: raise ValueError('Logo image is too large.')
            im.verify()
        with Image.open(io.BytesIO(raw)) as im:
            im=ImageOps.exif_transpose(im).convert('RGBA')
            im.thumbnail((512,512))
            out=io.BytesIO(); im.save(out,format='PNG',optimize=True)
            return out.getvalue()
    except (UnidentifiedImageError,OSError,Image.DecompressionBombError) as e:
        raise ValueError('Invalid logo image. Use PNG, JPG or WebP.') from e

def save_settings(c, values, logo=None, remove=False):
    c.execute('UPDATE restaurant_settings SET name=?,tagline=?,address=?,phone=?,email=?,hours=?,updated_at=? WHERE id=1', tuple(values[k] for k in LIMITS)+(datetime.now().isoformat(timespec='seconds'),))
    c.execute('UPDATE restaurant_settings SET whatsapp=?,instagram=?,weekly_schedule=?,restrict_orders=?,maps_link=? WHERE id=1', tuple(values[k] for k in EXTRA_COLUMNS))
    if remove:
        c.execute("UPDATE restaurant_settings SET logo=NULL,logo_version='' WHERE id=1")
    elif logo is not None:
        c.execute('UPDATE restaurant_settings SET logo=?,logo_version=? WHERE id=1',(logo,hashlib.sha256(logo).hexdigest()))

def register_restaurant_settings(app, db, login_required):
    from flask import abort, redirect, render_template, request, session, url_for, Response, g
    with db() as c:
        initialize(c)
        init_billing_policy(c)

    @app.context_processor
    def inject_restaurant_brand():
        if not hasattr(g,'restaurant_brand'):
            with db() as c: g.restaurant_brand=public_settings(c)
        return {'restaurant_brand':g.restaurant_brand}

    @app.get('/restaurant/status')
    def restaurant_open_status():
        from flask import jsonify
        with db() as c: values=public_settings(c)
        response=jsonify(status=values['open_status'],restrict_orders=bool(values['restrict_orders']))
        response.headers['Cache-Control']='no-store'
        return response

    @app.get('/restaurant/logo')
    def restaurant_logo():
        with db() as c:
            row=c.execute('SELECT logo FROM restaurant_settings WHERE id=1').fetchone()
        if not row or row['logo'] is None: abort(404)
        return Response(row['logo'],mimetype='image/png',headers={'Cache-Control':'no-cache','X-Content-Type-Options':'nosniff'})

    @app.route('/restaurant/settings',methods=['GET','POST'])
    @login_required('owner')
    def restaurant_settings_studio():
        token=session.setdefault('restaurant_settings_csrf',secrets.token_urlsafe(32))
        error=''
        with db() as c:
            values=public_settings(c)
            policy=billing_policy(c)
        if request.method=='POST':
            if not secrets.compare_digest(token.encode(),request.form.get('csrf','').encode()): abort(403)
            try:
                updated=validate(request.form)
                policy={'enabled':int(request.form.get('billing_policy_enabled')=='1'),'discount':str(percent(request.form.get('billing_discount','0'))),'tax':str(percent(request.form.get('billing_tax','0')))}
                file=request.files.get('logo')
                remove=request.form.get('remove_logo')=='1'
                if remove and file and file.filename: raise ValueError('Choose either upload or remove logo, not both.')
                logo=clean_logo(file.stream) if file and file.filename else None
                with db() as c:
                    c.execute('BEGIN IMMEDIATE')
                    save_settings(c,updated,logo,remove)
                    c.execute('UPDATE billing_policy SET enabled=?,discount=?,tax=? WHERE id=1',(policy['enabled'],policy['discount'],policy['tax']))
                return redirect(url_for('restaurant_settings_studio',saved='1'))
            except ValueError as e:
                error=str(e)
                values.update({k:request.form.get(k,'')[:n] for k,n in LIMITS.items()})
                values.update(maps_link=request.form.get('maps_link','')[:2048],whatsapp=request.form.get('whatsapp','')[:32],instagram=request.form.get('instagram','')[:150],schedule_enabled=request.form.get('schedule_enabled')=='1',restrict_orders=request.form.get('restrict_orders')=='1')
                values['schedule']=[[request.form.get(f'open_{i}','')[:5],request.form.get(f'close_{i}','')[:5]] if request.form.get(f'day_{i}')=='1' else None for i in range(7)]
        response=app.make_response(render_template('restaurant_settings.html',settings=values,token=token,error=error,policy=policy))
        response.headers['Cache-Control']='no-store'
        return response
