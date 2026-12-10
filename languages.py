"""Optional guest menu translations; does not modify order or inventory records."""
import secrets
from flask import render_template, request, session, jsonify, redirect, url_for, abort

LANGS = ('hi',)
# Examples for the original seed menu; staff may edit or remove translations.
SEEDS = {'margherita pizza': [('मार्गरीटा पिज़्ज़ा', 'टमाटर, मोज़रेला और तुलसी')],
 'farmhouse pizza': [('फार्महाउस पिज़्ज़ा', 'सब्ज़ियाँ और मोज़रेला')],
 'classic burger': [('क्लासिक बर्गर', '')],
 'cold coffee': [('कोल्ड कॉफी', 'ठंडी कॉफी')],
 'brownie': [('ब्राउनी', '')],
 'french fries': [('फ्रेंच फ्राइज़', '')]}

def register_languages(app, db, login_required):
    with db() as c:
        c.execute('''CREATE TABLE IF NOT EXISTS guest_translations (
            item_id INTEGER NOT NULL REFERENCES menu_items(id) ON DELETE CASCADE,
            lang TEXT NOT NULL, name TEXT NOT NULL DEFAULT '', description TEXT NOT NULL DEFAULT '',
            PRIMARY KEY(item_id,lang))''')
        c.execute('CREATE TABLE IF NOT EXISTS guest_language_meta (key TEXT PRIMARY KEY)')
        if not c.execute("SELECT 1 FROM guest_language_meta WHERE key='seeded'").fetchone():
            for item in c.execute('SELECT id,name FROM menu_items').fetchall():
                for lang,(name,desc) in zip(LANGS,SEEDS.get(item['name'].strip().lower(),[])):
                    # Names only: do not invent ingredient information or overwrite actual descriptions.
                    c.execute('INSERT OR IGNORE INTO guest_translations(item_id,lang,name,description) VALUES(?,?,?,?)',(item['id'],lang,name,''))
            c.execute("INSERT INTO guest_language_meta VALUES('seeded')")

    @app.get('/api/customer/languages')
    def guest_language_data():
        with db() as c:
            rows=c.execute('''SELECT m.id,m.name original_name,COALESCE(m.description,'') original_description,
                t.lang,t.name,t.description FROM guest_translations t JOIN menu_items m ON m.id=t.item_id
                WHERE m.available=1 AND t.lang IN (?)''', LANGS).fetchall()
        resp=jsonify(items=[dict(r) for r in rows]);resp.headers['Cache-Control']='no-store';return resp

    @app.route('/languages', methods=['GET','POST'])
    @login_required('owner')
    def language_studio():
        if 'language_csrf' not in session: session['language_csrf']=secrets.token_urlsafe(32)
        if request.method=='POST':
            if not secrets.compare_digest(request.form.get('csrf',''),session['language_csrf']): abort(403)
            try: item_id=int(request.form.get('item',''))
            except ValueError: abort(400)
            with db() as c:
                if not c.execute('SELECT 1 FROM menu_items WHERE id=?',(item_id,)).fetchone(): abort(404)
                for lang in LANGS:
                    name=request.form.get(lang+'_name','').strip(); desc=request.form.get(lang+'_description','').strip()
                    if len(name)>150 or len(desc)>1500: abort(400)
                    c.execute('''INSERT INTO guest_translations(item_id,lang,name,description) VALUES(?,?,?,?)
                        ON CONFLICT(item_id,lang) DO UPDATE SET name=excluded.name,description=excluded.description''',(item_id,lang,name,desc))
            return redirect(url_for('language_studio',item=item_id,saved=1))
        with db() as c:
            items=c.execute('SELECT id,name,description FROM menu_items ORDER BY name,id').fetchall()
            item_id=request.args.get('item',type=int) or (items[0]['id'] if items else None)
            item=next((i for i in items if i['id']==item_id),None)
            translations={r['lang']:dict(r) for r in c.execute('SELECT * FROM guest_translations WHERE item_id=?',(item_id,))}
        return render_template('languages_admin.html',items=items,item=item,translations=translations,token=session['language_csrf'],saved=request.args.get('saved')=='1')
