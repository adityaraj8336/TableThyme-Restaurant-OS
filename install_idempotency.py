"""Guarded Stage 15D patch. Stop Flask before running."""
from pathlib import Path
from datetime import datetime
import ast, os, re, shutil, tempfile
ROOT=Path(__file__).resolve().parent
TAG='Stage 15D duplicate order protection'

def once(s, a, b):
    if s.count(a)!=1: raise ValueError('Source mismatch: '+a[:100])
    return s.replace(a,b,1)

def build(root, js_patch=None):
    names=['app.py','static/app.js','templates/base.html','templates/menu.html','stage15_load.py','static/customization.js']
    a,j,b,m,l,u=[(root/n).read_text(encoding='utf-8-sig') for n in names]
    flags=[TAG in a,TAG in j,'v=15d' in b,'tt15dUpdateCheckout(closed)' in m,'TT15D-REPLAY' in l,'tt15dCartLocked' in u]
    if all(flags):return {}
    if any(flags):raise ValueError('Partial Stage 15D installation. Inspect before continuing.')
    if 'register_security(app, db)' not in a:raise ValueError('Stage 15B not detected')
    a=once(a,'\ninit_db()\n','\ninit_db()\n\n# '+TAG+'\nfrom order_idempotency import init_order_idempotency, valid_key, lookup_order, remember_order\ninit_order_idempotency(db)\n')
    start=a.index("@app.post('/api/orders')\ndef create_order():")
    end=a.index("@app.get('/api/orders')",start)
    f=a[start:end]
    f=once(f,"    if not isinstance(items,list) or not 1<=len(items)<=100: return error('Cart is empty or invalid')\n",'')
    f=once(f,'        if invalid: return invalid\n', '''        if invalid: return invalid
        key=request.headers.get('Idempotency-Key','')
        scope=session.get('dining_cart')
        if not valid_key(key) or not isinstance(scope,str) or not scope:
            return error('Missing or invalid order key. Refresh the menu before ordering.',400)
        try:
            previous=lookup_order(c,key,scope,d)
        except ValueError as exc:
            return error(str(exc),409)
        if previous is not None:
            return jsonify(previous)
        def reject(message, code=400):
            return jsonify(error=message,order_not_created=True),code
        if not isinstance(items,list) or not 1<=len(items)<=100: return reject('Cart is empty or invalid')
''')
    # Business validation occurs only after authorized replay check; no order committed on rejection.
    i=f.index('        if not orders_allowed(c)')
    f=f[:i]+f[i:].replace('return error(', 'return reject(')
    f=once(f,'        deduct_order_stock(c, oid, needs)\n','        deduct_order_stock(c, oid, needs)\n        remember_order(c,key,scope,d,oid,total)\n')
    a=a[:start]+f+a[end:]
    if js_patch is None:js_patch=(root/'checkout_patch.js').read_text(encoding='utf-8')
    pat=r'let ordering=false;\s*async function placeOrder\(\)\{[^\n]*\}\s*(?=async function callStaff)'
    j,n=re.subn(pat,lambda _:js_patch+'\n',j)
    if n!=1:raise ValueError('Source mismatch: placeOrder function')
    j=once(j,'function addItem(id,name,price){','function addItem(id,name,price){if(tt15dCartLocked())return;')
    j=once(j,'function changeQty(index,d){','function changeQty(index,d){if(tt15dCartLocked())return;')
    j=once(j,"if(ordering){e.preventDefault();say('message','Order is being placed. Try again shortly.',true);return;}","if(ordering||tt15dPending){e.preventDefault();say('message','Confirm your previous order before changing tables.',true);return;}")
    b,n=re.subn(r"(filename='app\.js'\) \}\}\?v=)[\w.]+",r'\g<1>15d',b)
    if n!=1:raise ValueError('Source mismatch: app.js cache version')
    m=once(m,'if(checkout)checkout.disabled=closed;',"if(checkout){if(typeof tt15dUpdateCheckout==='function')tt15dUpdateCheckout(closed);else checkout.disabled=closed;}")
    u=once(u,'add.onclick=()=>{const options=selected();', 'add.onclick=()=>{if(typeof tt15dCartLocked==="function"&&tt15dCartLocked()){feedback.textContent="Confirm your previous order first.";return;}const options=selected();')
    m,n=re.subn(r"(filename='customization\.js'\) \}\})(?:\?v=[\w.]+)?",r'\g<1>?v=15d',m)
    if n!=1:raise ValueError('Source mismatch: customization script reference')
    l=once(l,"'items':[{'id':item['id'],'quantity':1}]}","'items':[{'id':item['id'],'quantity':1}], '_test_key':secrets.token_hex(16)}")
    l=once(l,"r = cl.post('/api/orders', json=data, headers={'X-Dining-CSRF':csrf,'Origin':'http://localhost'})", "r = cl.post('/api/orders', json={k:v for k,v in data.items() if k!='_test_key'}, headers={'X-Dining-CSRF':csrf,'Origin':'http://localhost','Idempotency-Key':data['_test_key']})")
    i=l.index('        # Replay identical submission once,');k=l.index("    print('\\nNOT TESTED:",i)
    l=l[:i]+'''        # TT15D-REPLAY: same authenticated dining session and stable key.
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
'''+l[k:]
    ast.parse(a);ast.parse(l)
    return dict(zip(names,[a,j,b,m,l,u]))

def main():
    for n in ['order_idempotency.py','checkout_patch.js']:
        if not (ROOT/n).is_file():raise ValueError('Extract all ZIP files first')
    changes=build(ROOT)
    if not changes:print('Stage 15D already installed. No changes.');return
    backup=ROOT/'ui_backup'/('stage15d_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f'))
    for n in changes:
        target=backup/n;target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(ROOT/n,target)
    try:
        for n,content in changes.items():
            p=ROOT/n;fd,tmp=tempfile.mkstemp(dir=p.parent,prefix='.tt15d-')
            try:
                with os.fdopen(fd,'w',encoding='utf-8',newline='\n') as f:f.write(content)
                os.replace(tmp,p)
            finally:
                if os.path.exists(tmp):os.unlink(tmp)
    except Exception:
        for n in changes:shutil.copy2(backup/n,ROOT/n)
        raise
    print('Stage 15D installed. Code backup:',backup)
    print('Existing database rows and credentials unchanged. Start Flask to add request-key table.')

if __name__=='__main__':
    try:main()
    except Exception as exc:raise SystemExit('INSTALL ERROR: '+str(exc))
