"""Stage 14.9: private SQLite snapshots and offline recovery."""
import argparse
import os
import re
import secrets
import sqlite3
import tempfile
import time
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
NAME = re.compile(r'(?:daily-\d{4}-\d{2}-\d{2}|manual-\d{8}T\d{6}Z-[a-f0-9]{8}|before-restore-\d{8}T\d{6}Z-[a-f0-9]{8})\.sqlite3\Z')
REQUIRED = {'users','orders','order_items','menu_items','owner_credentials','staff_access'}

def private_dir(database):
    if os.environ.get('TT_BACKUPS_ENABLED') != '1':
        raise ValueError('Backup service is disabled.')
    project = Path(__file__).resolve().parent
    database_dir = Path(database).resolve().parent
    if database_dir == project or project in database_dir.parents:
        database_dir = Path.home() / '.tablethyme-data' / 'backups'
    p = database_dir / ('private_backups_' + Path(database).name)
    p.mkdir(mode=0o700, parents=True, exist_ok=True)
    if p.is_symlink(): raise ValueError('Backup directory must not be a symlink.')
    ignore = p / '.gitignore'
    if not ignore.exists(): ignore.write_text('*\n', encoding='utf-8')
    return p

def read_only(path):
    return sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro', uri=True, timeout=10)

def schema(c):
    names = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
    if not REQUIRED <= names: raise ValueError('Not a compatible restaurant database.')
    return {n: tuple(r[1:3] for r in c.execute('PRAGMA table_info("'+n.replace('"','""')+'")')) for n in names}

def verify(c):
    if c.execute('PRAGMA quick_check').fetchall() != [('ok',)]: raise ValueError('SQLite integrity check failed.')
    return schema(c)

def snapshot(source, dest):
    source, dest = Path(source).resolve(), Path(dest)
    if not source.is_file() or source == dest.resolve(): raise ValueError('Invalid source or destination.')
    fd, tmp = tempfile.mkstemp(prefix='.snapshot-',suffix='.tmp',dir=dest.parent)
    os.close(fd)
    try:
        with closing(read_only(source)) as src, closing(sqlite3.connect(tmp)) as out:
            src.backup(out, pages=128, sleep=.05)
            verify(out)
        os.replace(tmp, dest)
    finally:
        Path(tmp).unlink(missing_ok=True)
    return dest

def create(database, kind='manual'):
    folder = private_dir(database)
    now = datetime.now(timezone.utc)
    if kind=='daily':
        dest=folder / ('daily-'+now.strftime('%Y-%m-%d')+'.sqlite3')
        if dest.is_file():
            if dest.is_symlink(): raise ValueError('Invalid backup path.')
            with closing(read_only(dest)) as c: verify(c)
            return dest
    elif kind in ('manual','before-restore'):
        dest=folder / (kind+'-'+now.strftime('%Y%m%dT%H%M%SZ')+'-'+secrets.token_hex(4)+'.sqlite3')
    else: raise ValueError('Invalid backup kind.')
    return snapshot(database,dest)

def list_backups(database):
    return sorted([(p.name,p.stat().st_size,datetime.fromtimestamp(p.stat().st_mtime,timezone.utc).strftime('%Y-%m-%d %H:%M UTC')) for p in private_dir(database).iterdir() if NAME.fullmatch(p.name) and p.is_file() and not p.is_symlink()],key=lambda x:x[2],reverse=True)

def locate(database,name):
    if not NAME.fullmatch(name): raise ValueError('Invalid backup name.')
    p=private_dir(database)/name
    if p.is_symlink() or not p.is_file(): raise ValueError('Backup not found.')
    return p

def restore(database, source):
    """Offline only. Caller must stop every process that uses this DB."""
    database, source=Path(database).resolve(),Path(source).resolve()
    if database==source or not database.is_file() or not source.is_file(): raise ValueError('Invalid restore paths.')
    for suffix in ('-wal','-shm','-journal'):
        if Path(str(database)+suffix).exists(): raise ValueError('SQLite sidecar exists. Stop all database users; do not delete sidecars manually.')
    with closing(read_only(database)) as current, closing(read_only(source)) as saved:
        if verify(current)!=verify(saved): raise ValueError('Database schema differs. Restore only a backup from the same installed version.')
    previous=create(database,'before-restore')
    fd,tmp=tempfile.mkstemp(prefix='.restore-',suffix='.tmp',dir=database.parent);os.close(fd)
    try:
        snapshot(source,Path(tmp))
        with closing(sqlite3.connect(tmp)) as c:
            with c:
                # Random versions prevent pre-restore login cookies being accepted.
                for (uid,) in c.execute('SELECT user_id FROM staff_access').fetchall():
                    c.execute('UPDATE staff_access SET session_version=? WHERE user_id=?',(secrets.randbelow(2**60)+1,uid))
                tables=schema(c)
                if 'staff_invites' in tables: c.execute('UPDATE staff_invites SET revoked=1 WHERE used_at IS NULL')
                for table in ('staff_recovery','email_verifications'):
                    if table in tables: c.execute('DELETE FROM '+table)
            verify(c)
        os.replace(tmp,database)
    finally: Path(tmp).unlink(missing_ok=True)
    return previous

def register_backups(app, db, login_required, database):
    from flask import abort, render_template, request, session, send_file, redirect, url_for
    from werkzeug.security import check_password_hash
    import click
    database=Path(database).resolve()
    app.config['TT_BACKUPS_ENABLED'] = (
        os.environ.get('TT_BACKUPS_ENABLED') == '1'
    )
    @app.route('/owner/backups',methods=['GET','POST'])
    @login_required('owner')
    def owner_backups():
        if not app.config.get('TT_BACKUPS_ENABLED'):
            abort(404)
        if not session.get('backup_csrf'): session['backup_csrf']=secrets.token_urlsafe(32)
        error=None
        if request.method=='POST':
            if not secrets.compare_digest(session['backup_csrf'].encode(),request.form.get('csrf','').encode()): abort(403)
            # Verify configured owner, not merely a role string.
            with db() as c:
                u=c.execute('SELECT u.password FROM users u JOIN owner_credentials o ON o.user_id=u.id JOIN staff_access a ON a.user_id=u.id WHERE o.slot=1 AND u.username=? AND u.role=\'owner\' AND a.state=\'active\'',(session.get('user'),)).fetchone()
            if time.time()-session.get('backup_last_attempt',0)<2: abort(429)
            session['backup_last_attempt']=time.time()
            password=request.form.get('password','')
            if not u or len(password)>128 or not check_password_hash(u['password'],password): error='Current owner password is incorrect.'
            else:
                try:
                    action=request.form.get('action')
                    if action=='create':
                        if time.time()-session.get('backup_last_created',0)<60: raise ValueError('Wait one minute before creating another backup.')
                        create(database);session['backup_last_created']=time.time()
                        return redirect(url_for('owner_backups',saved='1'),code=303)
                    if action=='download':
                        response=send_file(locate(database,request.form.get('name','')),as_attachment=True,conditional=False,max_age=0)
                        response.headers['Cache-Control']='no-store, private'
                        return response
                    abort(400)
                except (OSError,sqlite3.Error,ValueError):
                    app.logger.warning('Backup operation failed',exc_info=True)
                    error='Backup operation failed. Check server logs, disk space and permissions.'
        try: entries=list_backups(database)
        except OSError: entries=[];error='Backup storage is unavailable.'
        response=app.make_response(render_template('owner_backups.html',entries=entries,token=session['backup_csrf'],error=error))
        response.headers['Cache-Control']='no-store, private'
        return response
    @app.cli.command('backup-database')
    @click.option('--daily',is_flag=True,help='One snapshot per UTC day.')
    def backup_database(daily):
        try: click.echo(str(create(database,'daily' if daily else 'manual')))
        except (ValueError,OSError,sqlite3.Error) as e: raise click.ClickException(str(e)) from e

def main():
    parser=argparse.ArgumentParser(description='Restaurant database backup / offline restore')
    parser.add_argument('--database',default=str(ROOT/'restaurant.db'))
    sub=parser.add_subparsers(dest='command',required=True)
    sub.add_parser('daily');sub.add_parser('backup')
    p=sub.add_parser('restore');p.add_argument('source')
    a=parser.parse_args()
    try:
        if a.command=='restore':
            print('STOP ALL Flask / database processes first. This rolls back orders, accounts, credentials and settings. Images are not restored.')
            if input('Type RESTORE to confirm server is stopped and accept data rollback: ')!='RESTORE': raise SystemExit('Cancelled.')
            print('Restored. Pre-restore snapshot:',restore(a.database,a.source))
        else: print('Backup:',create(a.database,'daily' if a.command=='daily' else 'manual'))
    except (OSError,sqlite3.Error,ValueError) as e: raise SystemExit('Failed: '+str(e))
if __name__=='__main__': main()
