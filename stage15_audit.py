"""Stage 15A: local, isolated release-readiness audit. No production DB access."""
import ast
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent
TESTS = ('test_recovery', 'test_verification', 'test_performance', 'test_backup', 'test_finance')

# Executed in a disposable project directory, not in the original project.
WORKER = r'''
import os, socket, sys, unittest, pathlib, importlib, traceback
from pathlib import Path

def no_network(*args, **kwargs):
    raise OSError('Network disabled during isolated Stage 15 audit')
socket.socket.connect = no_network
socket.socket.connect_ex = no_network
socket.create_connection = no_network
socket.getaddrinfo = no_network

failures = 0

def check(label, fn):
    global failures
    try:
        assert fn(), 'unexpected result'
        print('PASS | ' + label, flush=True)
    except Exception as exc:
        failures += 1
        print('FAIL | ' + label + ' | ' + type(exc).__name__ + ': ' + str(exc), flush=True)

for module in ('test_recovery','test_verification','test_performance','test_backup','test_finance'):
    if not Path(module+'.py').is_file():
        print('SKIP | '+module+' not present', flush=True)
        continue
    suite = unittest.defaultTestLoader.loadTestsFromName(module)
    result = unittest.TextTestRunner(verbosity=1, stream=sys.stdout).run(suite)
    check(module, lambda: result.wasSuccessful() and result.testsRun > 0)

try:
    import app as project
    app = project.app
    app.config.update(TESTING=True, PROPAGATE_EXCEPTIONS=False)
except Exception:
    print('FAIL | Flask app import (isolated environment)')
    traceback.print_exc()
    sys.exit(1)

routes = {r.rule for r in app.url_map.iter_rules()}
required = ['/','/dashboard','/owner/settings','/staff/manage','/owner/email-service','/staff/email','/restaurant/settings','/owner/backups','/owner/finance','/owner/finance/export','/api/orders','/api/menu','/kitchen','/waiter','/cashier']
for path in required:
    check('route exists '+path, lambda p=path: p in routes)

from staff_auth import ACCOUNT_QUERY, setup_owner_credentials, bump_session
from werkzeug.security import generate_password_hash
with project.db() as c:
    owner = c.execute("SELECT id FROM users WHERE role='owner' ORDER BY id LIMIT 1").fetchone()
    setup_owner_credentials(c,owner['id'],'audit-owner','owner@example.invalid','Audit Owner',generate_password_hash('Isolated-audit-password-2026!'))

def client_for(role):
    client = app.test_client()
    with project.db() as c:
        row=c.execute(ACCOUNT_QUERY+' WHERE u.role=? AND COALESCE(a.state,\'active\')=\'active\' ORDER BY u.id LIMIT 1',(role,)).fetchone()
        if not row:
            # Synthetic user only in disposable DB. Staff session check needs active row.
            cur=c.execute('INSERT INTO users(username,password,role) VALUES(?,?,?)',('audit-'+role,generate_password_hash('Isolated-audit-password-2026!'),role))
            row=c.execute(ACCOUNT_QUERY+' WHERE u.id=?',(cur.lastrowid,)).fetchone()
        identity=dict(row)
    with client.session_transaction() as sess:
        sess.update(user=identity['username'],role=role,staff_session_version=identity['session_version'])
    return client, identity

protected=['/dashboard','/owner/settings','/staff/manage','/owner/email-service','/restaurant/settings','/owner/backups','/owner/finance']
visitor=app.test_client()
for path in protected:
    check('anonymous denied '+path,lambda p=path: visitor.get(p).status_code in (302,303,401,403))
for role in ('kitchen','waiter','cashier'):
    client,identity=client_for(role)
    for path in protected:
        check(role+' denied '+path,lambda p=path,cl=client: cl.get(p).status_code==403)
    own='/'+role
    check(role+' own dashboard',lambda cl=client,p=own: cl.get(p).status_code==200)
owner_client,identity=client_for('owner')
for path in protected:
    check('owner page '+path,lambda p=path: owner_client.get(p).status_code==200)
for path in ('/owner/email-service','/staff/email','/staff/manage','/restaurant/settings','/owner/backups','/owner/finance'):
    check('missing CSRF rejected '+path,lambda p=path: owner_client.post(p,data={}).status_code in (400,403))
with project.db() as c:
    bump_session(c,identity['id'])
check('revoked owner session denied',lambda: owner_client.get('/dashboard').status_code in (302,303,401,403))
check('public menu API',lambda: visitor.get('/api/menu').status_code==200)
check('public menu page',lambda: visitor.get('/').status_code==200)
check('anonymous order without dining token rejected',lambda: visitor.post('/api/orders',json={}).status_code in (400,401,403,409,422,423))
print('Integration result: '+('PASS' if not failures else str(failures)+' failed checks'))
sys.exit(bool(failures))
'''

def main():
    if not (ROOT/'app.py').is_file():
        print('Place this file next to app.py and run it again.')
        return 2
    lines=[]
    def emit(line):
        print(line,flush=True);lines.append(line)
    emit('TABLE & THYME | Stage 15A security and regression audit')
    emit('Original database and .env are not copied or opened by this script.')
    failed=False
    files=sorted(ROOT.glob('*.py'))
    for f in files:
        try: ast.parse(f.read_text(encoding='utf-8-sig'), filename=f.name)
        except Exception as exc: emit('FAIL | Python syntax '+f.name+' | '+str(exc));failed=True
    emit('Python syntax checked: '+str(len(files))+' files')
    try:
        from jinja2 import Environment
        env=Environment()
        for f in sorted((ROOT/'templates').rglob('*.html')):
            try: env.parse(f.read_text(encoding='utf-8-sig'))
            except Exception as exc: emit('FAIL | Jinja syntax '+f.name+' | '+str(exc));failed=True
        emit('Jinja template parse completed (not a visual test).')
    except ImportError: emit('SKIP | Jinja2 missing');failed=True
    app_source=(ROOT/'app.py').read_text(encoding='utf-8-sig')
    if 'debug=True' in app_source.replace(' ',''): emit('REVIEW | development debug=True found; disable before hosting.')
    if 'username+\'123\'' in app_source.replace(' ','') or 'username+"123"' in app_source.replace(' ',''): emit('REVIEW | predictable seed passwords found; rotate/disable legacy staff before hosting.')
    emit('REVIEW | verify persistent secret, HTTPS cookies, CSRF for all writes, login limits, payment verification, backup retention and dependency security before production.')
    if not failed:
        with tempfile.TemporaryDirectory(prefix='tt15-audit-') as td:
            dest=pathlib.Path(td)
            for f in files:
                if f.name!='stage15_audit.py': shutil.copy2(f,dest/f.name)
            shutil.copytree(ROOT/'templates',dest/'templates',ignore=shutil.ignore_patterns('__pycache__'),dirs_exist_ok=True)
            static=ROOT/'static'
            if static.exists():
                for f in static.rglob('*'):
                    if f.is_file() and f.suffix.lower() in ('.js','.css') and not any(x.lower() in ('uploads','backups') for x in f.relative_to(static).parts):
                        target=dest/'static'/f.relative_to(static);target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(f,target)
            (dest/'audit_worker.py').write_text(WORKER,encoding='utf-8')
            # Keep normal Windows/Python runtime environment, exclude application credentials.
            allowed={'PATH','SYSTEMROOT','WINDIR','TEMP','TMP','COMSPEC','PATHEXT','SYSTEMDRIVE','USERPROFILE','HOME','APPDATA','LOCALAPPDATA','LANG','LC_ALL','VIRTUAL_ENV'}
            env={k:v for k,v in os.environ.items() if k.upper() in allowed}
            env.update(RESTAURANT_DB=str(dest/'audit.sqlite3'),FLASK_SECRET_KEY='isolated-test-only-key-not-for-production',PYTHONIOENCODING='utf-8',PYTHONUNBUFFERED='1')
            try:
                r=subprocess.run([sys.executable,'audit_worker.py'],cwd=dest,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8',errors='replace',timeout=180)
                for line in r.stdout.splitlines(): emit(line)
                failed=r.returncode!=0
            except subprocess.TimeoutExpired:
                emit('FAIL | isolated tests timed out');failed=True
    emit('RESULT | '+('ACTION REQUIRED' if failed else 'CHECKS PASSED — production review still required'))
    emit('Manual checks still required: actual login and OTP delivery, invitation approval, complete order/payment flow, mobile layout, live load, restore drill and hosting settings.')
    (ROOT/'stage15_audit_report.txt').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    print('Report saved: stage15_audit_report.txt')
    return int(failed)

if __name__=='__main__': sys.exit(main())
