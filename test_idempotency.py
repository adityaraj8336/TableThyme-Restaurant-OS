import concurrent.futures
import contextlib
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from order_idempotency import init_order_idempotency,valid_key,lookup_order,remember_order

class IdempotencyTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/'test.db'
        with self.db() as c:
            c.executescript('CREATE TABLE orders(id INTEGER PRIMARY KEY, total REAL); CREATE TABLE stock(qty INTEGER); INSERT INTO stock VALUES(20);')
        init_order_idempotency(self.db)
        self.key='a'*32;self.scope='test-dining-session';self.payload={'items':[{'id':1,'quantity':1}],'table':'T01'}
    @contextlib.contextmanager
    def db(self):
        c=sqlite3.connect(self.path,timeout=10);c.execute('PRAGMA foreign_keys=ON')
        try:
            with c:yield c
        finally:c.close()
    def submit(self,key=None,scope=None,payload=None,fail=False):
        key=key or self.key;scope=scope or self.scope;payload=payload or self.payload
        with self.db() as c:
            c.execute('BEGIN IMMEDIATE');old=lookup_order(c,key,scope,payload)
            if old:return old['order_id']
            oid=c.execute('INSERT INTO orders(total) VALUES(249)').lastrowid
            c.execute('UPDATE stock SET qty=qty-1')
            remember_order(c,key,scope,payload,oid,249)
            if fail:raise RuntimeError('rollback')
            return oid
    def counts(self):
        with self.db() as c:return (c.execute('SELECT COUNT(*) FROM orders').fetchone()[0],c.execute('SELECT qty FROM stock').fetchone()[0],c.execute('SELECT COUNT(*) FROM order_request_keys').fetchone()[0])
    def test_key_validation(self):
        self.assertTrue(valid_key(self.key))
        for k in (None,'','a'*31,'z'*32,'a'*33,123):self.assertFalse(valid_key(k))
    def test_sequential(self):
        self.assertEqual(self.submit(),self.submit());self.assertEqual(self.counts(),(1,19,1))
    def test_parallel(self):
        gate=threading.Barrier(12)
        def run(i):gate.wait();return self.submit()
        with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:ids=list(pool.map(run,range(12)))
        self.assertEqual(len(set(ids)),1);self.assertEqual(self.counts(),(1,19,1))
    def test_new_checkout(self):
        self.assertNotEqual(self.submit(),self.submit(key='b'*32));self.assertEqual(self.counts(),(2,18,2))
    def test_payload_conflict(self):
        self.submit()
        with self.assertRaises(ValueError):self.submit(payload={'table':'T01','items':[{'id':1,'quantity':2}]})
        self.assertEqual(self.counts(),(1,19,1))
    def test_scope_conflict(self):
        self.submit()
        with self.assertRaises(ValueError):self.submit(scope='other')
        self.assertEqual(self.counts(),(1,19,1))
    def test_rollback(self):
        with self.assertRaises(RuntimeError):self.submit(fail=True)
        self.assertEqual(self.counts(),(0,20,0));self.submit();self.assertEqual(self.counts(),(1,19,1))
    def test_canonical_json(self):
        a=self.submit();b=self.submit(payload={'table':'T01','items':[{'quantity':1,'id':1}]});self.assertEqual(a,b)
    def test_migration_preserves_existing_order(self):
        with self.db() as c:c.execute('INSERT INTO orders(total) VALUES(99)')
        init_order_idempotency(self.db);self.assertEqual(self.counts(),(1,20,0))

if __name__=='__main__':unittest.main()
