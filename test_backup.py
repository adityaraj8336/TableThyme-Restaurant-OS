import sqlite3, tempfile, unittest
from pathlib import Path
from contextlib import closing
from backup_service import create, locate, restore, list_backups
class BackupTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.db=Path(self.tmp.name)/'restaurant.db'
        with closing(sqlite3.connect(self.db)) as c, c:
            c.executescript('CREATE TABLE users(id); CREATE TABLE orders(id); CREATE TABLE order_items(id); CREATE TABLE menu_items(id); CREATE TABLE owner_credentials(id); CREATE TABLE staff_access(user_id,session_version); INSERT INTO staff_access VALUES(1,0); INSERT INTO orders VALUES(1);')
    def test_snapshot(self):
        p=create(self.db);self.assertEqual(len(list_backups(self.db)),1)
        with closing(sqlite3.connect(p)) as c, c:self.assertEqual(c.execute('SELECT * FROM orders').fetchall(),[(1,)])
    def test_daily_idempotent(self):self.assertEqual(create(self.db,'daily'),create(self.db,'daily'))
    def test_path(self):
        with self.assertRaises(ValueError):locate(self.db,'../restaurant.db')
    def test_restore(self):
        p=create(self.db)
        with closing(sqlite3.connect(self.db)) as c, c:c.execute('INSERT INTO orders VALUES(2)')
        saved=restore(self.db,p)
        with closing(sqlite3.connect(self.db)) as c, c:
            self.assertEqual(c.execute('SELECT * FROM orders').fetchall(),[(1,)])
            self.assertNotEqual(c.execute('SELECT session_version FROM staff_access').fetchone()[0],0)
        with closing(sqlite3.connect(saved)) as c, c:self.assertEqual(c.execute('SELECT COUNT(*) FROM orders').fetchone()[0],2)
    def test_wrong_schema(self):
        p=create(self.db)
        with closing(sqlite3.connect(self.db)) as c, c:c.execute('CREATE TABLE newer(x)')
        with self.assertRaises(ValueError):restore(self.db,p)
if __name__=='__main__':unittest.main()
