"""Replace only the old pizza hero illustration. Stop Flask before running."""
from pathlib import Path
from datetime import datetime
import os, tempfile, shutil
ROOT = Path(__file__).resolve().parent
OLD = '<div class="hero-art"><div class="orbit"></div><div class="food-hero" aria-hidden="true">🍕</div><span class="float-note">Your table, your favourites </span></div>'
NEW = '<div class="hero-art tt-chef-art">{% include \'tt_chef_mascot.html\' %}</div>'
def main():
    target = ROOT / 'templates/menu.html'
    asset = ROOT / 'templates/tt_chef_mascot.html'
    if not asset.is_file(): raise ValueError('Extract the ZIP into the main project folder first.')
    source = target.read_text(encoding='utf-8-sig')
    if NEW in source:
        print('Chef mascot already installed. No changes.'); return
    if source.count(OLD) != 1:
        raise ValueError('Hero source mismatch. No files changed. Send templates/menu.html for a tailored fix.')
    updated = source.replace(OLD, NEW, 1)
    from jinja2 import Environment
    env = Environment()
    env.parse(updated); env.parse(asset.read_text(encoding='utf-8'))
    backup = ROOT / 'ui_backup' / ('chef_hero_' + datetime.now().strftime('%Y%m%d_%H%M%S_%f')) / 'templates'
    backup.mkdir(parents=True)
    shutil.copy2(target, backup / target.name)
    fd, temp = tempfile.mkstemp(dir=target.parent, prefix='.chef-')
    try:
        with os.fdopen(fd,'w',encoding='utf-8',newline='') as f: f.write(updated)
        os.replace(temp,target)
    finally:
        if os.path.exists(temp): os.unlink(temp)
    print('Chef hero installed successfully.')
    print('Backup:',backup / target.name)
    print('Only hero artwork changed. No database, checkout or backend changes.')
if __name__ == '__main__':
    try: main()
    except Exception as exc: raise SystemExit('INSTALL ERROR: '+str(exc))
