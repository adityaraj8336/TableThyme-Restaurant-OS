import sqlite3, unittest, os, json
from unittest.mock import patch
from cryptography.fernet import Fernet, InvalidToken
from email_verification import SCHEMA, binding, issue, consume, cipher
from email_recovery import env_smtp_config
from staff_auth import initialize_security, create_invite, redeem_invite
from jinja2 import Environment, FileSystemLoader
class VerificationTests(unittest.TestCase):
    def setUp(self):
        self.c=sqlite3.connect(':memory:');self.c.row_factory=sqlite3.Row
        self.c.execute('CREATE TABLE users(id INTEGER PRIMARY KEY,username TEXT UNIQUE,password TEXT,role TEXT)')
        initialize_security(self.c);self.c.executescript(SCHEMA);self.key=b'test-only';self.now=10000;self.target=binding('waiter','staff@example.com','invite-hash')
    def tearDown(self): self.c.close()
    def issue(self,now=None): return issue(self.c,'register',self.target,self.key,self.now if now is None else now)
    def check(self,cid,code,target=None,purpose='register',now=None):return consume(self.c,cid,purpose,target or self.target,code,self.key,self.now if now is None else now)
    def test_binding_and_replay(self):
        cid,code=self.issue();self.assertFalse(self.check(cid,code,binding('kitchen','staff@example.com','invite-hash')));self.assertFalse(self.check(cid,code,purpose='change'));self.assertTrue(self.check(cid,code));self.assertFalse(self.check(cid,code))
    def test_expiry(self):
        cid,code=self.issue();self.assertFalse(self.check(cid,code,now=self.now+600))
    def test_limit(self):
        cid,code=self.issue();bad='000000' if code!='000000' else '000001'
        for _ in range(5): self.assertFalse(self.check(cid,bad))
        self.assertFalse(self.check(cid,code))
    def test_cooldown(self):
        cid,code=self.issue();self.assertIsNone(self.issue(self.now+59));cid2,code2=self.issue(self.now+61);self.assertFalse(self.check(cid,code,now=self.now+62));self.assertTrue(self.check(cid2,code2,now=self.now+62))
    def test_hash_storage(self):
        cid,code=self.issue();self.assertNotEqual(self.c.execute('SELECT digest FROM email_verifications').fetchone()[0],code)
    def test_invite_still_pending(self):
        invite=create_invite(self.c,'staff@example.com','waiter','admin',self.now);target=binding('waiter','staff@example.com',__import__('staff_auth').code_digest(invite));cid,code=issue(self.c,'register',target,self.key,self.now);self.assertTrue(self.check(cid,code,target));redeem_invite(self.c,'staff@example.com','waiter',invite,'Staff Test','1234567890','hash',self.now);self.assertEqual(self.c.execute('SELECT state FROM staff_access').fetchone()[0],'pending')
    def test_cipher(self):
        key=Fernet.generate_key().decode()
        with patch.dict(os.environ,{'TT_SMTP_CONFIG_KEY':key}):
            secret='example-test-secret';blob=cipher().encrypt(json.dumps(['sender@example.com',secret]).encode());self.c.execute('INSERT INTO smtp_settings VALUES(1,?)',(blob,));stored=self.c.execute('SELECT encrypted FROM smtp_settings').fetchone()[0];self.assertNotIn(secret.encode(),stored);self.assertEqual(json.loads(cipher().decrypt(stored))[1],secret)
            with self.assertRaises(InvalidToken):Fernet(Fernet.generate_key()).decrypt(stored)
    def test_env_fallback(self):
        with patch.dict(os.environ,{'TT_SMTP_HOST':'smtp.gmail.com','TT_SMTP_PORT':'587','TT_SMTP_USER':'sender@example.com','TT_SMTP_PASSWORD':'fake','TT_SMTP_FROM':'sender@example.com'}): self.assertEqual(env_smtp_config(),('smtp.gmail.com',587,'sender@example.com','fake','sender@example.com'))
    def test_templates(self):
        env=Environment(loader=FileSystemLoader('templates'))
        for n in ('staff_account.html','owner_settings.html','staff_manage.html','staff_password.html','staff_email_change.html','owner_email_service.html'):env.get_template(n)
if __name__=='__main__': unittest.main()
