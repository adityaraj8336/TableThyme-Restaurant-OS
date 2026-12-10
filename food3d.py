"""Optional 3D/AR assets, independent of menu prices, inventory and billing."""
import json, secrets, struct, uuid, zipfile, io, re
from pathlib import Path
from flask import abort, render_template, request, redirect, url_for, session

SAMPLES={'margherita':'Margherita Pizza','farmhouse':'Farmhouse Pizza','burger':'Classic Burger','coffee':'Cold Coffee','brownie':'Brownie','fries':'French Fries'}
LIMIT=20*1024*1024

def validate_glb(data):
    if len(data)<20 or data[:4]!=b'glTF' or struct.unpack_from('<II',data,4)!=(2,len(data)): raise ValueError('Choose a valid GLB 2.0 file.')
    n,typ=struct.unpack_from('<I4s',data,12)
    if typ!=b'JSON' or n+20>len(data): raise ValueError('Invalid GLB JSON chunk.')
    doc=json.loads(data[20:20+n])
    if not isinstance(doc,dict) or not doc.get('meshes'): raise ValueError('GLB must contain mesh geometry.')
    if any('uri' in x for k in ('buffers','images') for x in doc.get(k,[])): raise ValueError('Use a self-contained GLB with embedded textures.')

def validate_usdz(data):
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            files=z.infolist()
            if not files or not files[0].filename.lower().endswith(('.usd','.usda','.usdc')) or sum(x.file_size for x in files)>100*1024*1024: raise ValueError('Invalid USDZ package.')
            if any(x.compress_type!=zipfile.ZIP_STORED or x.filename.startswith('/') or '..' in Path(x.filename).parts or '\\' in x.filename for x in files): raise ValueError('Use an uncompressed, self-contained USDZ package.')
    except zipfile.BadZipFile: raise ValueError('Choose a valid USDZ file.')

def register_food3d(app,db,login_required):
    root=Path(app.static_folder)/'food3d'; uploads=root/'uploads'; uploads.mkdir(parents=True,exist_ok=True)
    with db() as c:
        c.execute('''CREATE TABLE IF NOT EXISTS food3d_assets (item_id INTEGER PRIMARY KEY REFERENCES menu_items(id) ON DELETE CASCADE, glb TEXT, usdz TEXT, poster TEXT, enabled INTEGER NOT NULL DEFAULT 0, ar_enabled INTEGER NOT NULL DEFAULT 0)''')
        c.execute('CREATE TABLE IF NOT EXISTS food3d_setup (id INTEGER PRIMARY KEY)')
        if not c.execute('SELECT 1 FROM food3d_setup WHERE id=1').fetchone():
            for key,name in SAMPLES.items():
                for item in c.execute('SELECT id FROM menu_items WHERE lower(trim(name))=lower(?)',(name,)).fetchall():
                    c.execute('INSERT OR IGNORE INTO food3d_assets VALUES(?,?,?,?,1,1)',(item['id'],f'samples/{key}.glb',None,f'samples/{key}.png'))
            c.execute('INSERT INTO food3d_setup VALUES(1)')
    def items():
        with db() as c: return [dict(x) for x in c.execute('SELECT m.id,m.name,m.image,m.available,a.glb,a.usdz,a.poster,a.enabled,a.ar_enabled FROM menu_items m LEFT JOIN food3d_assets a ON a.item_id=m.id ORDER BY m.name')]
    @app.context_processor
    def food3d_context():
        if request.path!='/': return {}
        return {'food3d_ids':{x['id'] for x in items() if x['enabled'] and x['glb'] and x['available']}}
    def token():
        if 'food3d_csrf' not in session: session['food3d_csrf']=secrets.token_urlsafe(32)
        return session['food3d_csrf']
    def page(error=None): return render_template('food3d_admin.html',items=items(),samples=SAMPLES,token=token(),error=error)
    @app.get('/food3d')
    @login_required('owner')
    def food3d_admin(): return page()
    @app.post('/food3d/<int:item_id>')
    @login_required('owner')
    def food3d_save(item_id):
        request.max_content_length=2*LIMIT+1024*1024
        if not secrets.compare_digest(request.form.get('csrf',''),token()): abort(403)
        old=next((x for x in items() if x['id']==item_id),None)
        if old is None: abort(404)
        glb,usdz,poster=old['glb'],old['usdz'],old['poster']; new=[]
        try:
            action=request.form.get('action','save')
            if action=='remove': glb=usdz=poster=None
            else:
                sample=request.form.get('sample','')
                if sample:
                    if sample not in SAMPLES: raise ValueError('Unknown sample.')
                    glb,usdz,poster=f'samples/{sample}.glb',None,f'samples/{sample}.png'
                for field,ext,validator in [('glb','.glb',validate_glb),('usdz','.usdz',validate_usdz)]:
                    f=request.files.get(field)
                    if not f or not f.filename: continue
                    data=f.read(LIMIT+1)
                    if len(data)>LIMIT or not f.filename.lower().endswith(ext): raise ValueError(f'{ext} only, maximum 20 MB per file.')
                    validator(data)
                    name=uuid.uuid4().hex+ext; path=uploads/name; path.write_bytes(data); new.append(path)
                    if field=='glb': glb='uploads/'+name; poster=None; usdz=None
                    else: usdz='uploads/'+name
            enabled=int(bool(glb and action!='remove' and request.form.get('enabled'))); ar=int(bool(enabled and request.form.get('ar_enabled')))
            with db() as c: c.execute('INSERT INTO food3d_assets VALUES(?,?,?,?,?,?) ON CONFLICT(item_id) DO UPDATE SET glb=excluded.glb,usdz=excluded.usdz,poster=excluded.poster,enabled=excluded.enabled,ar_enabled=excluded.ar_enabled',(item_id,glb,usdz,poster,enabled,ar))
        except (ValueError,TypeError,KeyError,AttributeError,struct.error,OSError) as e:
            for p in new: p.unlink(missing_ok=True)
            return page(str(e)),400
        for path in (old['glb'],old['usdz']):
            if path and path not in (glb,usdz) and re.fullmatch(r'uploads/[a-f0-9]{32}\.(glb|usdz)',path):
                try: (root/path).unlink(missing_ok=True)
                except OSError: pass
        return redirect(url_for('food3d_admin'))
    @app.get('/food3d/view/<int:item_id>')
    def food3d_view(item_id):
        item=next((x for x in items() if x['id']==item_id),None)
        if not item or not item['glb'] or (not (item['available'] and item['enabled']) and session.get('role')!='owner'): abort(404)
        table=request.args.get('table','T01')
        return render_template('food3d_view.html',item=item,table=table)
