from pathlib import Path
import datetime, re, shutil, sys

def patch(app,base,menu):
    if 'register_recommendations(app, db, login_required)' not in app:
        blocks=list(re.finditer(r'''(?m)^if __name__\s*==\s*['"]__main__['"]\s*:''',app))
        if len(blocks)!=1: raise ValueError('Expected exactly one __main__ block.')
        i=blocks[0].start();app=app[:i]+'from recommendations import register_recommendations\nregister_recommendations(app, db, login_required)\n\n'+app[i:]
    if 'href="/recommendations"' not in base:
        m=re.search(r'''<a\b[^>]*href=['"]/dashboard['"][^>]*>.*?</a>''',base,re.S|re.I)
        if not m: raise ValueError('Admin navigation not found.')
        base=base[:m.end()]+' <a href="/recommendations">AI Studio</a>'+base[m.end():]
    if "recommendations_widget.html" not in menu:
        m=re.search(r'''<div\b[^>]*class=['"][^'"]*\bshop-layout\b[^'"]*['"][^>]*>''',menu)
        if not m or 'customer-food-grid' not in menu or 'addItem(' not in menu: raise ValueError('Menu layout or cart integration not found.')
        menu=menu[:m.start()]+"{% include 'recommendations_widget.html' %}\n"+menu[m.start():]
    compile(app,'app.py','exec');return app,base,menu

def main():
    root=Path(__file__).resolve().parent
    paths=[root/'app.py',root/'templates/base.html',root/'templates/menu.html']
    try:
        for name in ['recommendations.py','templates/recommendations_widget.html','templates/recommendations_admin.html','static/recommendations.js']:
            if not (root/name).is_file(): raise ValueError('Missing '+name)
        compile((root/'recommendations.py').read_text(encoding='utf-8'),'recommendations.py','exec')
        new=patch(*(p.read_text(encoding='utf-8') for p in paths))
        backup=root/('recommendations_backup_'+datetime.datetime.now().strftime('%Y%m%d_%H%M%S_%f'));backup.mkdir()
        for p in paths+[root/'restaurant.db']:
            if p.exists(): shutil.copy2(p,backup/p.name)
        try:
            for p,s in zip(paths,new): p.write_text(s,encoding='utf-8')
        except OSError:
            for p in paths: shutil.copy2(backup/p.name,p)
            raise
        print('AI food recommendation integration complete. Backup:',backup.name)
    except (OSError,ValueError,SyntaxError) as e: print('STOP:',e);return 1
    return 0
if __name__=='__main__': sys.exit(main())
