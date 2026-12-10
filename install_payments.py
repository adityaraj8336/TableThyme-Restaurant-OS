"""Install test-only payments. Stop Flask first. Never replaces the database."""
from pathlib import Path
from datetime import datetime
import re, shutil, sys
ROOT=Path(__file__).resolve().parent

def patch(a,h):
    if 'register_payments(app, db, login_required)' not in a:
        if 'register_loyalty(app, db, login_required)' not in a: raise ValueError('Install Loyalty first.')
        m=list(re.finditer(r'''(?m)^if __name__\s*==\s*['"]__main__['"]\s*:''',a))
        if len(m)!=1: raise ValueError('Expected a single app.run entry point.')
        i=m[0].start();a=a[:i]+'from payments import register_payments, locked as online_payment_locked\nregister_payments(app, db, login_required)\n\n'+a[i:]
    if 'if online_payment_locked(c, oid)' not in a:
        old="def mark_payment(oid):\n    with db() as c:\n"
        if a.count(old)!=1: raise ValueError('Manual mark_payment route differs; no changes made.')
        a=a.replace(old,old+"        c.execute('BEGIN IMMEDIATE')\n        if online_payment_locked(c, oid): return error('Online payment pending. Verify or cancel the link in Online Payments first.',409)\n",1)
    if 'href="/payments"' not in h:
        old='<a class="pos-btn" href="/dashboard">← Dashboard</a>'
        if h.count(old)!=1: raise ValueError('Billing dashboard link differs; no changes made.')
        h=h.replace(old,old+' <a class="pos-btn" href="/payments">Online Payments (Test)</a>',1)
    compile(a,'app.py','exec');return a,h

def main():
    backup=None; written=[]; paths=[ROOT/'app.py',ROOT/'templates/billing.html']
    try:
        for f in ['payments.py','templates/payments.html']:
            if not (ROOT/f).is_file() or not (ROOT/f).stat().st_size: raise ValueError('Missing or empty '+f)
        compile((ROOT/'payments.py').read_text(encoding='utf-8'),'payments.py','exec')
        old=[p.read_text(encoding='utf-8') for p in paths];new=patch(*old)
        if list(new)==old: print('Already installed. No changes.');return 0
        backup=ROOT/('payments_backup_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f'));backup.mkdir()
        for p in paths:
            dest=backup/p.relative_to(ROOT);dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(p,dest)
        for p,s in zip(paths,new):
            written.append(p);p.write_text(s,encoding='utf-8')
        print('Test payment integration complete. Backup:',backup.name);return 0
    except (OSError,ValueError,SyntaxError) as e:
        if backup:
            for p in written: shutil.copy2(backup/p.relative_to(ROOT),p)
        print('STOP:',e);return 1
if __name__=='__main__': sys.exit(main())
