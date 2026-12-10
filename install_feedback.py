from pathlib import Path
from datetime import datetime
import re, shutil, sys
ROOT=Path(__file__).resolve().parent

def patch(a,b):
    if 'register_feedback(app, db, login_required)' not in a:
        matches=list(re.finditer(r'''(?m)^if __name__\s*==\s*['"]__main__['"]\s*:''',a))
        if len(matches)!=1: raise ValueError('Expected exactly one server start block in app.py')
        i=matches[0].start(); a=a[:i]+'from feedback import register_feedback\nregister_feedback(app, db, login_required)\n\n'+a[i:]
    if 'href="/feedback/admin"' not in b:
        owner=re.search(r'''{%\s*if\s+session\.get\(['"]role['"]\)\s*==\s*['"]owner['"]\s*%}(?:(?!{%\s*endif\s*%}).)*?<a\b[^>]*href=['"]/dashboard['"][^>]*>.*?</a>''',b,re.S)
        if not owner: raise ValueError('Owner navigation not found in base.html')
        i=owner.end(); b=b[:i]+' <a href="/feedback/admin">Feedback Studio</a>'+b[i:]
    if 'href="/feedback"' not in b:
        link=re.search(r'''<a\b[^>]*href=['"]/track['"][^>]*>.*?</a>''',b,re.S)
        if not link: raise ValueError('Track Order navigation link not found in base.html')
        i=link.end(); b=b[:i]+' <a href="/feedback">Feedback / प्रतिक्रिया</a>'+b[i:]
    compile(a,'app.py','exec'); return a,b

def main():
    paths=[ROOT/'app.py',ROOT/'templates/base.html']; backup=None; written=[]
    try:
        for name in ['feedback.py','templates/feedback_guest.html','templates/feedback_admin.html']:
            p=ROOT/name
            if not p.is_file() or not p.stat().st_size: raise ValueError('Missing or empty '+name)
        compile((ROOT/'feedback.py').read_text(encoding='utf-8'),'feedback.py','exec')
        old=[p.read_text(encoding='utf-8') for p in paths]; new=patch(*old)
        if list(new)==old: print('Already installed. No changes.');return 0
        backup=ROOT/('feedback_backup_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f'));backup.mkdir()
        for p in paths: shutil.copy2(p,backup/p.name)
        for p,s in zip(paths,new): written.append(p);p.write_text(s,encoding='utf-8')
        print('Feedback integration complete. Backup:',backup.name);return 0
    except (OSError,ValueError,SyntaxError) as e:
        if backup:
            for p in written: shutil.copy2(backup/p.name,p)
        print('STOP:',e);return 1
if __name__=='__main__': sys.exit(main())
