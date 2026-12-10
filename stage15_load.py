"""Local Flask concurrency test; never point at a deployed service."""
import argparse
import concurrent.futures as cf
import math
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parent


def burst(jobs, action):
    """One worker per job, synchronized start; return duration and results."""
    gate = threading.Barrier(len(jobs) + 1, timeout=60)
    def task(job):
        gate.wait()
        started = time.perf_counter()
        try:
            result = action(job)
        except Exception as exc:
            result = (False, type(exc).__name__ + ': ' + str(exc), None)
        return time.perf_counter() - started, result
    with cf.ThreadPoolExecutor(max_workers=len(jobs)) as pool:
        futures = [pool.submit(task, job) for job in jobs]
        started = time.perf_counter()
        gate.wait()
        results = [f.result() for f in futures]
    return time.perf_counter() - started, results


def summarize(label, elapsed, results):
    times = sorted(t * 1000 for t, _ in results)
    ok = sum(bool(r[0]) for _, r in results)
    print(f'{label}: {ok}/{len(results)} successful | p50={times[math.ceil(len(times)*.5)-1]:.1f} ms | p95={times[math.ceil(len(times)*.95)-1]:.1f} ms | max={times[-1]:.1f} ms | {len(results)/max(elapsed, .000001):.1f} req/s', flush=True)
    errors = {}
    for _, (success, detail, _) in results:
        if not success: errors[detail] = errors.get(detail, 0) + 1
    for detail, count in list(errors.items())[:10]:
        print(f'  FAIL x{count}: {detail}', flush=True)
    return ok == len(results)


def isolate():
    import socket
    import sqlite3
    def deny(*args, **kwargs):
        raise OSError('External network blocked in load test')
    socket.socket.connect = deny
    socket.socket.connect_ex = deny
    socket.create_connection = deny
    socket.getaddrinfo = deny
    original_connect = sqlite3.connect
    target = Path(os.environ['RESTAURANT_DB']).resolve()
    if target.parent != ROOT or target.name != 'load_test.sqlite3':
        raise RuntimeError('Unsafe test database path')
    def guarded_connect(database, *args, **kwargs):
        if str(database) != ':memory:' and Path(database).resolve() != target:
            raise RuntimeError('SQLite access outside dedicated test DB blocked')
        return original_connect(database, *args, **kwargs)
    sqlite3.connect = guarded_connect


def worker(levels):
    if os.environ.get('TT_LOAD_WORKER') != 'isolated' or not (ROOT / '.tt_load_worker').is_file():
        raise RuntimeError('Use normal launcher, not --worker')
    isolate()
    import app as project
    from staff_auth import ACCOUNT_QUERY
    app = project.app
    app.config.update(TESTING=True, PROPAGATE_EXCEPTIONS=False, DEBUG=False)
    if Path(project.DB).resolve() != Path(os.environ['RESTAURANT_DB']).resolve():
        raise RuntimeError('App did not select disposable DB')
    with project.db() as c:
        tables = [r['label'] for r in c.execute('SELECT label FROM tables WHERE active=1 ORDER BY id')]
        if c.execute('SELECT COUNT(*) FROM orders').fetchone()[0]:
            raise RuntimeError('Test database must start empty')
    if not tables: raise RuntimeError('No active seed tables')
    print('Temporary fresh database verified. No live SMTP, payment gateway or HTTP traffic.', flush=True)
    with app.test_client() as client:
        resp = client.get('/api/menu')
        if resp.status_code != 200: raise RuntimeError(f'Menu setup HTTP {resp.status_code}')
        items = resp.get_json()
        if not isinstance(items, list) or not items: raise RuntimeError('No seeded available menu items')
        item = items[0]
    price = float(item['price'])
    print(f'Seed test menu item: id={item["id"]}; unit price={price:.2f}; {len(tables)} active tables', flush=True)
    def customer(i, marker):
        cl = app.test_client()
        r = cl.get('/')
        if r.status_code != 200: raise RuntimeError(f'Customer home HTTP {r.status_code}')
        with cl.session_transaction() as sess: csrf = sess.get('dining_csrf')
        if not csrf: raise RuntimeError('Missing dining CSRF from home')
        table = tables[i % len(tables)]
        r = cl.post('/dining/select', data={'csrf':csrf, 'table':table}, headers={'Origin':'http://localhost'})
        if r.status_code not in (302,303): raise RuntimeError(f'Dining select HTTP {r.status_code}')
        with cl.session_transaction() as sess:
            csrf = sess.get('dining_csrf')
            selection = sess.get('dining_selection')
        if not csrf or not selection: raise RuntimeError('Dining selection missing')
        return cl, csrf, {'table':table,'customer':marker,'items':[{'id':item['id'],'quantity':1}], '_test_key':secrets.token_hex(16)}
    def menu(job):
        r = job[0].get('/api/menu')
        data = r.get_json(silent=True)
        ok = r.status_code == 200 and isinstance(data,list) and any(x.get('id') == item['id'] for x in data if isinstance(x,dict))
        return ok, f'HTTP {r.status_code} / menu shape', None
    def order(job):
        cl, csrf, data = job
        r = cl.post('/api/orders', json={k:v for k,v in data.items() if k!='_test_key'}, headers={'X-Dining-CSRF':csrf,'Origin':'http://localhost','Idempotency-Key':data['_test_key']})
        body = r.get_json(silent=True) or {}
        ok = r.status_code in (200,201) and body.get('ok') is True and isinstance(body.get('order_id'), int) and math.isclose(float(body.get('total',-1)),price,abs_tol=.005)
        return ok, f'HTTP {r.status_code}: {str(body.get("error", "invalid order response"))[:150]}', body.get('order_id')
    failures = 0
    all_ids = []
    for level in levels:
        print(f'\n--- {level} concurrent simulated customers ---', flush=True)
        jobs = [customer(i, f'TTLOAD-{level}-{i:03d}') for i in range(level)]
        elapsed, results = burst(jobs, menu)
        failures += not summarize('Menu API (read)', elapsed, results)
        elapsed, results = burst(jobs, order)
        failures += not summarize('Order API (write)', elapsed, results)
        ids = [r[2] for _,r in results if r[0]]
        all_ids.extend(ids)
        with project.db() as c:
            rows = c.execute('SELECT id,customer_name,total,status,payment_status,table_label FROM orders WHERE customer_name LIKE ?', (f'TTLOAD-{level}-%',)).fetchall()
            expected = {j[2]['customer']:j[2]['table'] for j in jobs}
            valid = len(rows)==level and len(ids)==level and len(set(ids))==level and set(ids)=={r['id'] for r in rows} and set(expected)=={r['customer_name'] for r in rows}
            for r in rows:
                lines = c.execute('SELECT quantity,unit_price FROM order_items WHERE order_id=?',(r['id'],)).fetchall()
                valid = valid and r['table_label']==expected.get(r['customer_name']) and r['status']=='NEW' and r['payment_status']=='UNPAID' and math.isclose(float(r['total']),price,abs_tol=.005) and len(lines)==1 and lines[0]['quantity']==1 and math.isclose(float(lines[0]['unit_price']),price,abs_tol=.005)
        print(('PASS' if valid else 'FAIL') + ' | persisted order count, unique IDs, tables, quantities, totals and unpaid state',flush=True)
        failures += not valid
        if not valid:
            print('Stopping escalation after inconsistent/failed orders.',flush=True)
            break
    with project.db() as c:
        integrity = c.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
        fk = not c.execute('PRAGMA foreign_key_check').fetchall()
    print(('PASS' if integrity and fk else 'FAIL')+' | SQLite integrity and foreign keys',flush=True)
    failures += not (integrity and fk)
    if all_ids and not failures:
        def staff_client(role):
            cl=app.test_client()
            with project.db() as c:
                r=c.execute(ACCOUNT_QUERY+" WHERE u.role=? AND COALESCE(a.state,'active')='active' ORDER BY u.id LIMIT 1",(role,)).fetchone()
            if r is None: raise RuntimeError(f'No seeded {role} role')
            with cl.session_transaction() as sess:
                sess.update(user=r['username'],role=role,staff_session_version=r['session_version'])
            return cl
        oid=all_ids[0]
        kitchen=staff_client('kitchen'); waiter=staff_client('waiter')
        visible=kitchen.get('/api/orders')
        # The live feed has a 100-order cap, so use newest order for lifecycle.
        oid=all_ids[-1]
        ok=visible.status_code==200 and any(r.get('id')==oid for r in (visible.get_json(silent=True) or []) if isinstance(r,dict))
        for cl,status in [(kitchen,'PREPARING'),(kitchen,'READY'),(waiter,'SERVED')]:
            r=cl.post(f'/api/orders/{oid}/status',json={'status':status},headers={'Origin':'http://localhost'})
            ok=ok and r.status_code==200
        with project.db() as c: ok=ok and c.execute('SELECT status FROM orders WHERE id=?',(oid,)).fetchone()[0]=='SERVED'
        print(('PASS' if ok else 'FAIL')+' | kitchen feed and one NEW -> PREPARING -> READY -> SERVED lifecycle (synthetic staff sessions)',flush=True)
        failures += not ok
        # TT15D-REPLAY: same authenticated dining session and stable key.
        replay=customer(0,'TTLOAD-REPLAY')
        a=order(replay); b=order(replay)
        with project.db() as c:
            count=c.execute("SELECT COUNT(*) FROM orders WHERE customer_name='TTLOAD-REPLAY'").fetchone()[0]
        ok=a[0] and b[0] and a[2]==b[2] and count==1
        print(('PASS' if ok else 'FAIL')+' | same request key returned same order ID and persisted exactly one order',flush=True)
        failures += not ok
        # Concurrent replay from clients with the same signed dining session.
        parallel=customer(0,'TTLOAD-PARALLEL-REPLAY')
        with parallel[0].session_transaction() as sess: shared=dict(sess)
        clones=[]
        for _ in range(8):
            cl=app.test_client()
            with cl.session_transaction() as sess: sess.update(shared)
            clones.append((cl,parallel[1],dict(parallel[2])))
        _, results=burst(clones,order)
        ids=[r[2] for _,r in results if r[0]]
        with project.db() as c:
            count=c.execute("SELECT COUNT(*) FROM orders WHERE customer_name='TTLOAD-PARALLEL-REPLAY'").fetchone()[0]
        ok=len(ids)==8 and len(set(ids))==1 and count==1
        print(('PASS' if ok else 'FAIL')+' | 8 parallel retries persisted exactly one order',flush=True)
        failures += not ok
        # A distinct checkout with identical contents is legitimate.
        replay[2]['_test_key']=secrets.token_hex(16)
        second=order(replay)
        ok=second[0] and second[2]!=a[2]
        print(('PASS' if ok else 'FAIL')+' | new request key permits intentional reorder',flush=True)
        failures += not ok
    print('\nNOT TESTED: tracked ingredient stock depletion, payment/invoice reconciliation, real browser/network, OTP, production hosting, long-duration traffic, backup restore.',flush=True)
    print('RESULT | '+('ACTION REQUIRED' if failures else 'BURST CHECKS PASSED — see review and not-tested items'),flush=True)
    return int(bool(failures))


def main(levels):
    if not (ROOT/'app.py').is_file():
        print('Place stage15_load.py next to app.py.'); return 2
    report=ROOT/'stage15_load_report.txt'
    print('TABLE & THYME | Stage 15C isolated local load test',flush=True)
    print('Only Python sources, HTML templates and JS/CSS copied. No .env, live database or uploads copied.',flush=True)
    lines=[]
    with tempfile.TemporaryDirectory(prefix='tt15-load-') as temp:
        dest=Path(temp)
        for f in ROOT.glob('*.py'):
            if f.is_file() and not f.is_symlink(): shutil.copy2(f,dest/f.name)
        for folder,extensions in [('templates',{'.html'}),('static',{'.css','.js'})]:
            source=ROOT/folder
            if source.exists():
                for f in source.rglob('*'):
                    rel=f.relative_to(source)
                    if f.is_file() and not f.is_symlink() and f.suffix.lower() in extensions and not any(p.lower() in ('uploads','backups','__pycache__') for p in rel.parts):
                        target=dest/folder/rel; target.parent.mkdir(parents=True,exist_ok=True); shutil.copy2(f,target)
        (dest/'.tt_load_worker').touch()
        allowed={'PATH','SYSTEMROOT','WINDIR','TEMP','TMP','COMSPEC','PATHEXT','SYSTEMDRIVE','USERPROFILE','HOME','APPDATA','LOCALAPPDATA','LANG','LC_ALL','VIRTUAL_ENV'}
        env={k:v for k,v in os.environ.items() if k.upper() in allowed}
        env.update(RESTAURANT_DB=str(dest/'load_test.sqlite3'),FLASK_SECRET_KEY=secrets.token_hex(32),TT_ENV='development',TT_LOAD_WORKER='isolated',PYTHONIOENCODING='utf-8',PYTHONUNBUFFERED='1')
        try:
            proc=subprocess.run([sys.executable,'stage15_load.py','--worker','--levels',*[str(x) for x in levels]],cwd=dest,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8',errors='replace',timeout=300)
            lines.append(proc.stdout); code=proc.returncode
        except subprocess.TimeoutExpired as exc:
            raw=exc.stdout or b''
            lines.append(raw.decode('utf-8','replace') if isinstance(raw,bytes) else raw)
            lines.append('\nFAIL | Test timed out after 300 seconds.'); code=1
    text='TABLE & THYME | Stage 15C isolated load test\n'+ '\n'.join(lines)
    print(text,flush=True)
    report.write_text(text,encoding='utf-8')
    print('Report saved:',report.name,flush=True)
    return code

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--levels',nargs='+',type=int,default=[10,25,50,100])
    parser.add_argument('--worker',action='store_true',help=argparse.SUPPRESS)
    args=parser.parse_args()
    if not args.levels or sorted(set(args.levels))!=args.levels or any(n<1 or n>100 for n in args.levels): parser.error('Use unique ascending levels between 1 and 100')
    sys.exit(worker(args.levels) if args.worker else main(args.levels))
