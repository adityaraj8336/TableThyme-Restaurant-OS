import sqlite3
import unittest
from email_recovery import SCHEMA, issue, consume, otp_digest
from staff_auth import initialize_security, ACCOUNT_QUERY, audit, setup_owner_credentials, save_owner_identity, change_access
from jinja2 import Environment, FileSystemLoader

class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.c=sqlite3.connect(':memory:'); self.c.row_factory=sqlite3.Row
        self.c.execute('PRAGMA foreign_keys=ON')
        self.c.execute('CREATE TABLE users(id INTEGER PRIMARY KEY, username TEXT UNIQUE,password TEXT,role TEXT)')
        self.c.executemany('INSERT INTO users VALUES(?,?,?,?)',[(1,'admin','old','owner'),(2,'waiter-test','staff-old','waiter')])
        initialize_security(self.c); self.c.executescript(SCHEMA)
        setup_owner_credentials(self.c,1,'owner-test','owner@example.com','Owner Test','owner-old')
        self.c.execute("INSERT INTO staff_profiles VALUES(2,'staff@example.com','Staff Test','1234567890',1,1)")
        self.key=b'test-only-key'; self.now=100000
    def tearDown(self): self.c.close()
    def lookup(self,c,role,email):
        if role=='owner': return c.execute(ACCOUNT_QUERY+" JOIN owner_credentials oc ON oc.user_id=u.id WHERE u.role='owner' AND oc.email=?",(email,)).fetchone()
        return c.execute(ACCOUNT_QUERY+' WHERE u.role=? AND p.email=?',(role,email)).fetchone()
    def create(self,role='owner',email='owner@example.com',now=None):
        return issue(self.c,self.lookup(self.c,role,email),email,self.key,self.now if now is None else now)
    def reset(self,challenge,code,role='owner',now=None):
        return consume(self.c,challenge,role,code,self.key,self.now if now is None else now,self.lookup,'new-hash',audit)
    def test_reset_and_replay(self):
        before=self.lookup(self.c,'owner','owner@example.com')['session_version']; id,otp=self.create()
        r=self.c.execute('SELECT * FROM staff_recovery').fetchone(); self.assertNotEqual(r['digest'],otp); self.assertEqual(r['digest'],otp_digest(self.key,id,otp))
        self.assertTrue(self.reset(id,otp)); u=self.lookup(self.c,'owner','owner@example.com'); self.assertEqual(u['password'],'new-hash'); self.assertEqual(u['session_version'],before+1); self.assertFalse(self.reset(id,otp))
    def test_wrong_limit(self):
        id,otp=self.create(); bad='000000' if otp!='000000' else '000001'
        for _ in range(5): self.assertFalse(self.reset(id,bad))
        self.assertFalse(self.reset(id,otp)); self.assertEqual(self.lookup(self.c,'owner','owner@example.com')['password'],'owner-old')
    def test_expiry(self):
        id,otp=self.create(); self.assertFalse(self.reset(id,otp,now=self.now+600))
    def test_new_code_and_cooldown(self):
        id,otp=self.create(); self.assertIsNone(self.create(now=self.now+30)); id2,otp2=self.create(now=self.now+61); self.assertFalse(self.reset(id,otp,now=self.now+62)); self.assertTrue(self.reset(id2,otp2,now=self.now+62))
    def test_role_and_suspension(self):
        id,otp=self.create('waiter','staff@example.com'); self.assertFalse(self.reset(id,otp)); change_access(self.c,2,'suspend','admin'); self.assertFalse(self.reset(id,otp,'waiter'))
    def test_owner_email_change(self):
        id,otp=self.create(); save_owner_identity(self.c,self.lookup(self.c,'owner','owner@example.com'),'owner-test','other@example.com','Owner Test'); self.assertFalse(self.reset(id,otp))
    def test_staff_recovery(self):
        id,otp=self.create('waiter','staff@example.com'); self.assertTrue(self.reset(id,otp,'waiter')); self.assertEqual(self.lookup(self.c,'waiter','staff@example.com')['password'],'new-hash')
    def test_template_parse(self):
        env=Environment(loader=FileSystemLoader('templates'))
        for name in ('staff_account.html','staff_recovery.html'): env.get_template(name)

if __name__=='__main__': unittest.main(verbosity=2)
