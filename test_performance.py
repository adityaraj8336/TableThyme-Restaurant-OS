import sqlite3, unittest
from contextlib import contextmanager
from performance import recent_orders, init_performance

class PerformanceTests(unittest.TestCase):
    def setUp(self):
        self.c=sqlite3.connect(':memory:');self.c.row_factory=sqlite3.Row
        self.c.executescript('''CREATE TABLE orders(id INTEGER PRIMARY KEY, table_label TEXT,status TEXT,payment_status TEXT,total REAL);
CREATE TABLE order_items(id INTEGER PRIMARY KEY,order_id INTEGER,item_name TEXT,quantity INTEGER);
CREATE TABLE table_calls(id INTEGER PRIMARY KEY,table_label TEXT,call_type TEXT,status TEXT);''')
        @contextmanager
        def db():yield self.c
        self.db=db
    def tearDown(self):self.c.close()
    def seed(self):
        self.c.executemany('INSERT INTO orders VALUES(?,?,?,?,?)',[(i,'T01','NEW','UNPAID',100) for i in range(1,126)])
        self.c.executemany('INSERT INTO order_items VALUES(?,?,?,?)',[(i*2+j,i,'Pizza',j+1) for i in range(1,126) for j in range(2)])
    def test_empty(self):self.assertEqual(recent_orders(self.c),[])
    def test_same_response_and_query_count(self):
        self.seed();old=[]
        for row in self.c.execute('SELECT * FROM orders ORDER BY id DESC LIMIT 100').fetchall():
            d=dict(row);d['items']=[dict(x) for x in self.c.execute('SELECT * FROM order_items WHERE order_id=?',(row['id'],))];old.append(d)
        seen=[];self.c.set_trace_callback(seen.append);new=recent_orders(self.c);self.c.set_trace_callback(None)
        self.assertEqual(old,new);self.assertEqual(len(seen),2)
    def test_indexes_idempotent(self):
        self.seed();init_performance(self.db);init_performance(self.db)
        self.assertEqual(self.c.execute('SELECT count(*) FROM orders').fetchone()[0],125)
        self.assertEqual(self.c.execute("SELECT count(*) FROM sqlite_master WHERE type='index' AND name LIKE 'tt_perf_%'").fetchone()[0],5)
        plan=str([tuple(x) for x in self.c.execute('EXPLAIN QUERY PLAN SELECT * FROM order_items WHERE order_id=2')]);self.assertIn('tt_perf_items_order',plan)
    def test_order_without_items(self):
        self.c.execute("INSERT INTO orders VALUES(1,'T01','NEW','UNPAID',0)");self.assertEqual(recent_orders(self.c)[0]['items'],[])

if __name__=='__main__':unittest.main()
