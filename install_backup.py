from pathlib import Path
from datetime import datetime
import ast, shutil
root=Path(__file__).resolve().parent
app=root/'app.py';base=root/'templates/base.html'
a=app.read_text(encoding='utf-8');b=base.read_text(encoding='utf-8')
marker='register_backups(app, db, login_required, DB)'
link="{{ staff_link('/owner/backups','Backup & Recovery','download',path == '/owner/backups') }}"
if marker in a and link in b: print('Stage 14.9 already installed.');raise SystemExit(0)
anchor='if __name__ == "__main__":'
nav="{{ staff_link('/restaurant/settings','Restaurant Settings','sliders',path == '/restaurant/settings') }}"
if a.count(anchor)!=1 or b.count(nav)!=1 or 'register_staff_auth(app, db, login_required)' not in a or 'DB = ' not in a: raise SystemExit('Source mismatch. No files changed. Share terminal output.')
if marker in a or link in b: raise SystemExit('Partial installation detected. No files changed.')
new_a=a.replace(anchor,'from backup_service import register_backups\n'+marker+'\n\n'+anchor)
new_b=b.replace(nav,nav+'\n    '+link)
ast.parse(new_a)
folder=root/'ui_backup'/('stage14_9_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f'))
(folder/'templates').mkdir(parents=True)
shutil.copy2(app,folder/'app.py');shutil.copy2(base,folder/'templates/base.html')
try:
    app.write_text(new_a,encoding='utf-8');base.write_text(new_b,encoding='utf-8')
except OSError:
    shutil.copy2(folder/'app.py',app);shutil.copy2(folder/'templates/base.html',base);raise
print('Stage 14.9 installed. Code backup:',folder)
