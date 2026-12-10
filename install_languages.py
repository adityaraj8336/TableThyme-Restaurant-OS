from pathlib import Path
from datetime import datetime
import re, shutil, sys
ROOT=Path(__file__).resolve().parent

def patch(a,b):
    if 'register_languages(app, db, login_required)' not in a:
        matches=list(re.finditer(r'''(?m)^if __name__\s*==\s*['"]__main__['"]\s*:''',a))
        if len(matches)!=1: raise ValueError('Expected exactly one server start block in app.py')
        i=matches[0].start();a=a[:i]+'from languages import register_languages\nregister_languages(app, db, login_required)\n\n'+a[i:]
    if 'href="/languages"' not in b:
        owner=re.search(r'''{%\s*if\s+session\.get\(['"]role['"]\)\s*==\s*['"]owner['"]\s*%}(?:(?!{%\s*endif\s*%}).)*?<a\b[^>]*href=['"]/dashboard['"][^>]*>.*?</a>''',b,re.S)
        if not owner: raise ValueError('Owner navigation not found in base.html')
        i=owner.end();b=b[:i]+' <a href="/languages">Language Studio</a>'+b[i:]
    if 'guest_languages.js' not in b:
        if b.count('</body>')!=1: raise ValueError('Expected one closing body tag in base.html')
        b=b.replace('</body>', '''{% if request.path in ['/', '/track'] %}
<script src="{{ url_for('static',filename='guest_languages.js') }}?v=2" defer></script>
{% endif %}
</body>''')
    # Refresh the asset URL on projects that already installed the previous addon.
    b=b.replace("filename='guest_languages.js') }}?v=1", "filename='guest_languages.js') }}?v=2")
    compile(a,'app.py','exec');return a,b

def main():
    paths=[ROOT/'app.py',ROOT/'templates/base.html'];backup=None;written=[]
    try:
        for n in ['languages.py','templates/languages_admin.html','static/guest_languages.js']:
            if not (ROOT/n).is_file() or not (ROOT/n).stat().st_size: raise ValueError('Missing or empty '+n)
        compile((ROOT/'languages.py').read_text(encoding='utf-8'),'languages.py','exec')
        old=[p.read_text(encoding='utf-8') for p in paths];new=patch(*old)
        if list(new)==old: print('Already installed. No changes.');return 0
        backup=ROOT/('languages_backup_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f'));backup.mkdir()
        for p in paths: shutil.copy2(p,backup/p.name)
        for p,s in zip(paths,new): written.append(p);p.write_text(s,encoding='utf-8')
        print('Multilingual menu integration complete. Backup:',backup.name);return 0
    except (OSError,ValueError,SyntaxError) as e:
        if backup:
            for p in written: shutil.copy2(backup/p.name,p)
        print('STOP:',e);return 1
if __name__=='__main__': sys.exit(main())
