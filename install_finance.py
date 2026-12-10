from pathlib import Path
from datetime import datetime
import ast, re, shutil
root=Path(__file__).resolve().parent
paths=[root/'app.py',root/'templates/base.html',root/'templates/dashboard.html']
a,b,d=[p.read_text(encoding='utf-8') for p in paths]
marker='register_finance(app, db, login_required)'; link="{{ staff_link('/owner/finance','Financial Reports','chart',path.startswith('/owner/finance')) }}"; include="{% include 'finance_overview.html' %}"
flags=[marker in a,link in b,include in d]
if all(flags): print('Stage 14.10 already installed.');raise SystemExit(0)
if any(flags): raise SystemExit('Partial installation. No files changed.')
anchor='if __name__ == "__main__":'; nav="{{ staff_link('/analytics','Analytics','chart',path.startswith('/analytics')) }}"
pattern=r'<div class="kpis">(?:(?!</div>).)*</div>'
matches=list(re.finditer(pattern,d,re.S))
if a.count(anchor)!=1 or b.count(nav)!=1 or len(matches)!=1 or 'register_staff_auth(app, db, login_required)' not in a or not all('id="'+i+'"' in matches[0].group() for i in ('count','sales','pending','paid-sales')): raise SystemExit('Source mismatch. No files changed. Share installer output.')
new_a=a.replace(anchor,'from financial_reports import register_finance\n'+marker+'\n\n'+anchor)
new_b=b.replace(nav,nav+'\n    '+link)
m=matches[0];new_d=d[:m.start()]+include+'<div hidden style="display:none" aria-hidden="true">'+m.group()+'</div>'+d[m.end():]
ast.parse(new_a)
from jinja2 import Environment
for s in (new_b,new_d): Environment().parse(s)
for name in ('finance_overview.html','owner_finance.html','finance_print.html'): Environment().parse((root/'templates'/name).read_text(encoding='utf-8'))
backup=root/'ui_backup'/('stage14_10_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f'))
(backup/'templates').mkdir(parents=True)
for p in paths: shutil.copy2(p,backup/p.relative_to(root))
try:
    for p,s in zip(paths,(new_a,new_b,new_d)): p.write_text(s,encoding='utf-8')
except OSError:
    for p in paths: shutil.copy2(backup/p.relative_to(root),p)
    raise
print('Stage 14.10 installed. Code backup:',backup)
print('Restart Flask to create finance tables. Existing records are unchanged.')
