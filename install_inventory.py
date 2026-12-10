"""Conservative installer for the previously supplied Restaurant OS source."""
from pathlib import Path
import re, shutil, sys
from datetime import datetime

def patch_app(src):
    if 'register_inventory(app, db, login_required)' in src:
        raise ValueError('Inventory is already registered; no changes made.')
    def replace(old,new):
        nonlocal src
        if src.count(old)!=1: raise ValueError('Expected app.py code not found exactly: '+old[:110])
        src=src.replace(old,new,1)
    # Limit edits to the known routes; don't blindly modify another similar block.
    match=re.search(r'(?m)^if __name__\s*==\s*[\'\"]__main__[\'\"]\s*:',src)
    if not match or len(re.findall(r'(?m)^if __name__\s*==',src))!=1: raise ValueError('Expected one final __main__ block.')
    src=src[:match.start()]+"from inventory import register_inventory, order_requirements, deduct_order_stock, restore_new_cancel, AVAILABLE_SQL\nregister_inventory(app, db, login_required)\n\n"+src[match.start():]
    replace("    with db() as c:\n        if not c.execute('SELECT 1 FROM tables WHERE label=? AND active=1',(table,)).fetchone(): return error('Invalid table')\n        valid=[]; total=0", "    with db() as c:\n        c.execute('BEGIN IMMEDIATE')\n        if not c.execute('SELECT 1 FROM tables WHERE label=? AND active=1',(table,)).fetchone(): return error('Invalid table')\n        valid=[]; total=0")
    replace("        total=round(total,2)\n        oid=", "        try: needs=order_requirements(c, items)\n        except ValueError as e: return error(str(e),409)\n        total=round(total,2)\n        oid=")
    replace("        c.executemany('INSERT INTO order_items(order_id,item_name,quantity,unit_price,notes) VALUES(?,?,?,?,?)',[(oid,*v) for v in valid])", "        c.executemany('INSERT INTO order_items(order_id,item_name,quantity,unit_price,notes) VALUES(?,?,?,?,?)',[(oid,*v) for v in valid])\n        deduct_order_stock(c, oid, needs)")
    replace("    with db() as c:\n        row=c.execute('SELECT status FROM orders WHERE id=?',(oid,)).fetchone()", "    with db() as c:\n        c.execute('BEGIN IMMEDIATE')\n        row=c.execute('SELECT status FROM orders WHERE id=?',(oid,)).fetchone()")
    replace("        c.execute('UPDATE orders SET status=? WHERE id=?',(status,oid))", "        c.execute('UPDATE orders SET status=? WHERE id=?',(status,oid))\n        if status=='CANCELLED' and row['status']=='NEW': restore_new_cancel(c, oid)")
    replace("WHERE m.available=1 ORDER BY c.name,m.name').fetchall()", "WHERE m.available=1'+AVAILABLE_SQL+' ORDER BY c.name,m.name').fetchall()")
    replace("if session.get('role')!='owner': sql+=' WHERE m.available=1'", "if session.get('role')!='owner': sql+=' WHERE m.available=1'+AVAILABLE_SQL")
    compile(src,'app.py','exec')
    return src

def patch_base(src):
    if re.search(r'href=[\'\"]/inventory[\'\"]',src): return src
    match=re.search(r'<a\b[^>]*href=[\'\"]/analytics[\'\"][^>]*>.*?</a>',src,re.I|re.S)
    if not match: raise ValueError('Analytics navigation link not found in base.html.')
    return src[:match.end()]+'\n    <a href="/inventory">Inventory</a>'+src[match.end():]

def main():
    root=Path(__file__).resolve().parent; app=root/'app.py'; base=root/'templates'/'base.html'
    try:
        for p in (root/'inventory.py',root/'templates'/'inventory.html',app,base):
            if not p.is_file(): raise ValueError('Missing file: '+str(p))
        compile((root/'inventory.py').read_text(encoding='utf-8'),'inventory.py','exec')
        new_app=patch_app(app.read_text(encoding='utf-8')); new_base=patch_base(base.read_text(encoding='utf-8'))
        backup=root/('inventory_backup_'+datetime.now().strftime('%Y%m%d_%H%M%S')); backup.mkdir()
        for p in (app,base,root/'restaurant.db'):
            if p.exists(): shutil.copy2(p,backup/p.name)
        try:
            app.write_text(new_app,encoding='utf-8'); base.write_text(new_base,encoding='utf-8')
        except OSError:
            shutil.copy2(backup/'app.py',app); shutil.copy2(backup/'base.html',base); raise
        print('Inventory integration complete. Backups:',backup.name)
    except (ValueError,OSError,SyntaxError) as e:
        print('STOP:',e); print('Do not edit app.py manually yet. Share this output.'); return 1
    return 0
if __name__=='__main__': sys.exit(main())
