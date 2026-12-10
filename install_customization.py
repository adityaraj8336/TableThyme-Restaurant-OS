from pathlib import Path
from datetime import datetime
import re, shutil, sys, sqlite3

ROOT=Path(__file__).resolve().parent

def once(s, old, new, name):
    if s.count(old)!=1: raise ValueError('Expected one matching section in '+name+': '+old[:80])
    return s.replace(old,new,1)

def patch(src):
    a=src['app.py']; b=src['templates/base.html']; m=src['templates/menu.html']; j=src['static/app.js']; r=src['recommendations.py']; rj=src['static/recommendations.js']; t=src['tracking.py']; th=src['templates/tracking.html']
    if 'register_customization(app, db, login_required)' in a:
        if all(x in y for x,y in [('def cartKey(',j.replace('function cartKey','def cartKey')),('href="/customizations"',b),('customization.js',m),('combined_needs(c, needs, extra_needs)',a),('selection(c,entry',r),('option_ids:option_ids',rj),('unit_price,notes',t),('i.notes',th)]): return src
        raise ValueError('Partial customization installation detected. Restore backup before retrying.')
    a=once(a,'valid=[]; total=0','valid=[]; total=0; extra_needs={}','app.py')
    a=once(a,"            valid.append((row['name'],qty,row['price'],str(x.get('notes',''))[:200])); total+=row['price']*qty\n        try: needs=order_requirements(c, items)\n        except ValueError as e: return error(str(e),409)",'''            try:
                unit_price, notes, extras = customized_line(c, id, row['price'], x)
            except ValueError as e: return error(str(e),400)
            valid.append((row['name'],qty,unit_price,notes)); total+=unit_price*qty
            for iid, amount in extras.items(): extra_needs[iid]=extra_needs.get(iid,0)+amount*qty
        try:
            needs=order_requirements(c, items)
            needs=combined_needs(c, needs, extra_needs)
        except ValueError as e: return error(str(e),409)''','app.py checkout')
    matches=list(re.finditer(r'''(?m)^if __name__\s*==\s*['"]__main__['"]\s*:''',a))
    if len(matches)!=1: raise ValueError('Expected exactly one server start block')
    i=matches[0].start();a=a[:i]+'from customization import register_customization, customized_line, combined_needs\nregister_customization(app, db, login_required)\n\n'+a[i:]
    # Match owner-only navigation block rather than adding a public financial link.
    owner=re.search(r'''{%\s*if\s+session\.get\(['"]role['"]\)\s*==\s*['"]owner['"]\s*%}(?:(?!{%\s*endif\s*%}).)*?<a\b[^>]*href=['"]/dashboard['"][^>]*>.*?</a>''',b,re.S)
    if not owner: raise ValueError('Owner navigation not found in base.html')
    i=owner.end(); b=b[:i]+' <a href="/customizations">Customize Studio</a>'+b[i:]
    if re.search(r'{%\s*block\s+scripts\s*%}',m): raise ValueError('Unexpected existing scripts block in menu.html; manual review needed')
    m+='\n{% block scripts %}{{ super() }}<script src="{{ url_for(\'static\',filename=\'customization.js\') }}"></script>{% endblock %}\n'
    # Existing public addItem signature retained for recommendation widget.
    pat=r'(?m)^function renderCart\(\).*\nfunction addItem\(id,name,price\).*\nfunction changeQty\(id,d\).*'
    replacement='''function cartKey(x){return JSON.stringify([Number(x.id),(x.option_ids||[]).slice().sort((a,b)=>a-b),x.notes||'']);}
function renderCart(){if(!$('cart'))return;$('bag-count').textContent=cart.reduce((s,x)=>s+x.quantity,0);$('cart-total').textContent=money(cart.reduce((s,x)=>s+x.price*x.quantity,0));$('cart').innerHTML=cart.map((x,index)=>`<div class="bag-line"><div><b>${esc(x.name)}</b><small>${money(x.price)} each</small>${x.details?`<small>${esc(x.details)}</small>`:''}${x.notes?`<small>Request: ${esc(x.notes)}</small>`:''}</div><div class="qty"><button type="button" onclick="changeQty(${index},-1)">−</button><b>${x.quantity}</b><button type="button" onclick="changeQty(${index},1)">＋</button></div></div>`).join('')||'Your delicious picks will appear here.';}
function addItem(id,name,price){const key=cartKey({id});const x=cart.find(i=>cartKey(i)===key);if(x){if(x.quantity>=20){say('message','Maximum 20 per selection.',true);return;}x.quantity++;}else cart.push({id,name,price,quantity:1});renderCart();}
function changeQty(index,d){const x=cart[index];if(!x)return;x.quantity=Math.min(20,x.quantity+d);cart=cart.filter(i=>i.quantity>0);renderCart();}'''
    j,n=re.subn(pat,lambda _:replacement,j); 
    if n!=1: raise ValueError('Cart functions not found in expected layout')
    r=once(r,'qty={}\n            for entry in cart:', 'qty={}\n            for entry in cart:','recommendations.py') # guard
    r=once(r,"or entry['id'] in qty: raise ValueError('Invalid cart')", ": raise ValueError('Invalid cart')",'recommendations.py')
    r=once(r,"qty[entry['id']]=entry['quantity']","qty[entry['id']]=qty.get(entry['id'],0)+entry['quantity']",'recommendations.py')
    r=once(r,"            remaining=budget-sum(rows_by_id[i]['price_cents']*q for i,q in qty.items())",'''            from customization import selection
            try:
                spent=sum(selection(c,entry['id'],rows_by_id[entry['id']]['price'],entry.get('option_ids',[]))[0]*entry['quantity'] for entry in cart)
            except ValueError as e: return jsonify(error=str(e)),409
            remaining=budget-spent''','recommendations.py')
    rj=once(rj,'cart.map(({id,quantity})=>({id,quantity}))','cart.map(({id,quantity,option_ids})=>({id,quantity,option_ids:option_ids||[]}))','recommendations.js')
    t=once(t,'SELECT item_name,quantity,unit_price\n','SELECT item_name,quantity,unit_price,notes\n','tracking.py')
    th=once(th,"i.quantity+' × '+i.item_name)","i.quantity+' × '+i.item_name+(i.notes?' · '+i.notes:''))",'tracking.html')
    return dict(zip(src.keys(),[a,b,m,j,r,rj,t,th]))

def main():
    names=['app.py','templates/base.html','templates/menu.html','static/app.js','recommendations.py','static/recommendations.js','tracking.py','templates/tracking.html']
    backup=None; written=[]
    try:
        for name in ['customization.py','templates/customization_admin.html','static/customization.js']:
            if not (ROOT/name).is_file(): raise ValueError('Missing '+name)
        compile((ROOT/'customization.py').read_text(encoding='utf-8'),'customization.py','exec')
        src={n:(ROOT/n).read_text(encoding='utf-8') for n in names}; new=patch(src)
        for n in names:
            if n.endswith('.py'): compile(new[n],n,'exec')
        if new==src: print('Already installed. No changes.');return 0
        backup=ROOT/('customization_backup_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f'));backup.mkdir()
        for n in names:
            dst=backup/n;dst.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(ROOT/n,dst)
        if (ROOT/'restaurant.db').exists():
            with sqlite3.connect(ROOT/'restaurant.db') as srcdb, sqlite3.connect(backup/'restaurant.db') as dstdb: srcdb.backup(dstdb)
        for n in names:
            written.append(n);(ROOT/n).write_text(new[n],encoding='utf-8')
        print('Smart customization integration complete. Backup:',backup.name);return 0
    except (OSError,ValueError,SyntaxError,sqlite3.Error) as e:
        if backup:
            for n in written: shutil.copy2(backup/n,ROOT/n)
        print('STOP:',e);return 1
if __name__=='__main__': sys.exit(main())
