"""Run in Restaurant_OS_Premium after stopping Flask. Guarded source patch."""
from pathlib import Path
from datetime import datetime
import shutil, sys, ast, os, tempfile, re
ROOT = Path(__file__).resolve().parent
TAG = 'Stage 14.8 performance'

def replace_once(text, old, new, name):
    if text.count(old) != 1:
        raise ValueError(f'Unexpected {name}: source differs; no changes made. Send that file to support.')
    return text.replace(old,new,1)

def build(root):
    a=(root/'app.py').read_text(encoding='utf-8-sig')
    j=(root/'static/app.js').read_text(encoding='utf-8-sig')
    b=(root/'templates/base.html').read_text(encoding='utf-8-sig')
    if TAG in a or TAG in j or 'v=14.8' in b:
        if TAG in a and TAG in j and 'v=14.8' in b:
            return {}
        raise ValueError('Partial prior installation detected. No files changed; restore backup or inspect first.')
    a=replace_once(a,'c = sqlite3.connect(DB)','c = sqlite3.connect(DB, timeout=10.0)', 'database connection')
    a=replace_once(a,'\ninit_db()\n','\ninit_db()\n\n# Stage 14.8 performance\nfrom performance import init_performance, recent_orders, register_performance\ninit_performance(db)\nregister_performance(app)\n','database initialization')
    old="""        out=[]
        for row in c.execute('SELECT * FROM orders ORDER BY id DESC LIMIT 100').fetchall():
            d=dict(row); d['items']=[dict(x) for x in c.execute('SELECT * FROM order_items WHERE order_id=?',(row['id'],))]; out.append(d)"""
    a=replace_once(a,old,"        c.execute('BEGIN')  # consistent read snapshot\n        out=recent_orders(c)",'orders API')
    a=replace_once(a,'im.thumbnail((1600,1600))','im.thumbnail((1200,1200))','image resize')
    a=replace_once(a,"save(path,'WEBP',quality=88)","save(path,'WEBP',quality=82)",'image quality')
    j=replace_once(j,"let role='owner',ordersTimer,callsTimer,ordersLoading=false,callsLoading=false;", """// Stage 14.8 performance
let role='owner',ordersTimer,callsTimer,ordersLoading=false,callsLoading=false;
const ttBoardHtml=new WeakMap();
function ttSetBoard(el,html){if(el&&ttBoardHtml.get(el)!==html){el.innerHTML=html;ttBoardHtml.set(el,html);}}
// Keep the visible four-second cadence; avoid hidden-tab polling.
function ttPollOrders(){if(!document.hidden)refreshOrders();}
function ttPollCalls(){if(!document.hidden)refreshCalls();}
document.addEventListener('visibilitychange',()=>{if(!document.hidden){if(ordersTimer)refreshOrders();if(callsTimer)refreshCalls();}});""",'board declarations')
    j=replace_once(j,'setInterval(refreshOrders,4000)','setInterval(ttPollOrders,4000)','order poll')
    j=replace_once(j,'setInterval(refreshCalls,4000)','setInterval(ttPollCalls,4000)','call poll')
    for old,new in [
      ("$('orders').innerHTML=a.map(o=>orderCard(o,role)).join('')||'No orders yet.'", "ttSetBoard($('orders'),a.map(o=>orderCard(o,role)).join('')||'No orders yet.')"),
      ("$('col-'+s).innerHTML=a.filter(o=>o.status===s).map(o=>orderCard(o,role)).join('')||'All clear ✨'", "ttSetBoard($('col-'+s),a.filter(o=>o.status===s).map(o=>orderCard(o,role)).join('')||'All clear ✨')"),
      ("$('orders').innerHTML=a.filter(o=>['READY','SERVED'].includes(o.status)).map(o=>orderCard(o,role)).join('')||'Nothing waiting to be served.'", "ttSetBoard($('orders'),a.filter(o=>['READY','SERVED'].includes(o.status)).map(o=>orderCard(o,role)).join('')||'Nothing waiting to be served.')"),
      ("$('calls').innerHTML=a.map(c=>", "ttSetBoard($('calls'),a.map(c=>"),
      (".join('')||'No open calls.';", ".join('')||'No open calls.');"),
      ('class="admin-menu-thumb" onerror=', 'class="admin-menu-thumb" loading="lazy" decoding="async" onerror=')]:
        j=replace_once(j,old,new,'board update / image')
    b=replace_once(b,"filename='app.js') }}?v=14.5c", "filename='app.js') }}?v=14.8",'app.js version')
    ast.parse(a)
    return {'app.py':a,'static/app.js':j,'templates/base.html':b}

def main():
    if not (ROOT/'performance.py').is_file():
        raise ValueError('Extract performance.py alongside this installer first.')
    changes=build(ROOT)
    if not changes:
        print('Stage 14.8 already installed. No changes.');return
    backup=ROOT/'ui_backup'/('stage14_8_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f'))
    for name in changes:
        dest=backup/name;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(ROOT/name,dest)
    try:
        for name,content in changes.items():
            target=ROOT/name
            fd,tmp=tempfile.mkstemp(dir=target.parent,prefix='.tt148-')
            try:
                with os.fdopen(fd,'w',encoding='utf-8',newline='\n') as f:f.write(content)
                os.replace(tmp,target)
            finally:
                if os.path.exists(tmp):os.unlink(tmp)
    except Exception:
        for name in changes:shutil.copy2(backup/name,ROOT/name)
        raise
    print('Stage 14.8 installed. Backup:',backup)
    print('Start Flask to create indexes automatically. Existing database rows and credentials are unchanged.')

if __name__=='__main__':
    try:main()
    except Exception as exc:print('INSTALL ERROR:',exc,file=sys.stderr);sys.exit(1)
