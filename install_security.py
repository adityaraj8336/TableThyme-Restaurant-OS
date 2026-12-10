"""Guarded Stage 15B patch; stop server first."""
from pathlib import Path
from datetime import datetime
import ast, re, shutil, os, tempfile
ROOT=Path(__file__).resolve().parent
TAG='# Stage 15B security baseline'

def replace_once(text, old, new):
    if text.count(old)!=1: raise ValueError('Source mismatch: '+old[:80]+'; no files changed.')
    return text.replace(old,new,1)

def patch(text):
    if TAG in text:
        if all(x in text for x in ('configure_security(app, ROOT)','register_security(app, db)','debug=False', 'secrets.token_urlsafe(32)')): return text
        raise ValueError('Partial Stage 15B installation; inspect source first.')
    if 'register_staff_auth(app, db, login_required)' not in text: raise ValueError('Staff authentication missing; no files changed.')
    text=replace_once(text,"app.secret_key = os.environ.get('FLASK_SECRET_KEY') or os.urandom(32)", TAG+'\nfrom security_hardening import configure_security, register_security\nconfigure_security(app, ROOT)')
    text=replace_once(text,"password = os.environ.get(username.upper()+'_PASSWORD', username+'123')", "password = os.environ.get(username.upper()+'_PASSWORD') or secrets.token_urlsafe(32)")
    text=replace_once(text,'if __name__ == "__main__":','register_security(app, db)\n\nif __name__ == "__main__":')
    text,n=re.subn(r'\bdebug\s*=\s*True\b','debug=False',text)
    if n!=1: raise ValueError('Expected one development debug=True setting; no files changed.')
    ast.parse(text)
    return text

def main():
    path=ROOT/'app.py'
    if not (ROOT/'security_hardening.py').is_file(): raise ValueError('Extract all ZIP files first.')
    old=path.read_text(encoding='utf-8-sig'); new=patch(old)
    if old==new: print('Stage 15B already installed. No changes.');return
    backup=ROOT/'ui_backup'/('stage15b_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f'))
    backup.mkdir(parents=True);shutil.copy2(path, backup/'app.py')
    fd,tmp=tempfile.mkstemp(dir=ROOT,prefix='.tt15b-')
    try:
        with os.fdopen(fd,'w',encoding='utf-8',newline='\n') as f:f.write(new)
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
    print('Stage 15B installed. Code backup:',backup)
    print('No database or existing account changed. Run setup-key, security-review and tests before starting Flask.')

if __name__=='__main__':
    try: main()
    except Exception as exc: raise SystemExit('INSTALL ERROR: '+str(exc))
