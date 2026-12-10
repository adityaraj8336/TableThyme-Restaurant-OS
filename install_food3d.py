from pathlib import Path
import re, shutil, sys, datetime

def patch(app,base,menu):
    if 'register_food3d(app, db, login_required)' not in app:
        blocks=list(re.finditer(r'(?m)^if __name__\s*==\s*[\'\"]__main__[\'\"]\s*:',app))
        if len(blocks)!=1: raise ValueError('Expected exactly one __main__ block in app.py.')
        i=blocks[0].start();app=app[:i]+'from food3d import register_food3d\nregister_food3d(app, db, login_required)\n\n'+app[i:]
    if 'href="/food3d"' not in base:
        m=re.search(r'<a\b[^>]*href=[\'\"]/dashboard[\'\"][^>]*>.*?</a>',base,re.S|re.I)
        if not m: raise ValueError('Admin link not found in base.html.')
        base=base[:m.end()]+' <a href="/food3d">3D / AR Studio</a>'+base[m.end():]
    if 'food3d_ids' not in menu:
        matches=list(re.finditer(r'<button\b[^>]*class=[\'\"][^\'\"]*\badd-btn\b[^\'\"]*[\'\"][^>]*>',menu,re.S))
        if len(matches)!=1 or '{% for x in items' not in menu: raise ValueError('Expected menu card loop and add-btn not found; no changes made.')
        i=matches[0].start();menu=menu[:i]+'''{% if x.id in food3d_ids|default([]) %}<a href="{{ url_for('food3d_view',item_id=x.id,table=table) }}" style="display:block;text-align:center;margin:8px 0;padding:9px;border:1px solid #214c3b;border-radius:10px;color:#214c3b;text-decoration:none;font-weight:600">◇ View in 3D / AR</a>{% endif %}'''+menu[i:]
    compile(app,'app.py','exec');return app,base,menu

def main():
    root=Path(__file__).resolve().parent
    try:
        paths=[root/'app.py',root/'templates/base.html',root/'templates/menu.html']
        for name in ['food3d.py','templates/food3d_admin.html','templates/food3d_view.html','static/food3d/samples/fries.glb']:
            if not (root/name).is_file(): raise ValueError('Missing '+name)
        compile((root/'food3d.py').read_text(encoding='utf-8'),'food3d.py','exec')
        new=patch(*(p.read_text(encoding='utf-8') for p in paths))
        backup=root/('food3d_backup_'+datetime.datetime.now().strftime('%Y%m%d_%H%M%S_%f'));backup.mkdir()
        for p in paths+[root/'restaurant.db']:
            if p.exists(): shutil.copy2(p,backup/p.name)
        try:
            for p,s in zip(paths,new): p.write_text(s,encoding='utf-8')
        except OSError:
            for p in paths: shutil.copy2(backup/p.name,p)
            raise
        print('3D / AR integration complete. Backup:',backup.name)
    except (OSError,ValueError,SyntaxError) as e: print('STOP:',e);return 1
    return 0
if __name__=='__main__': sys.exit(main())
