"""Run with python -m unittest -v test_app after installing requirements."""
import io, os, sqlite3, tempfile, unittest
from pathlib import Path
from contextlib import closing
import uuid
from PIL import Image

TEMP = tempfile.TemporaryDirectory()
DB_PATH = Path(TEMP.name) / 'test.db'
# Exercise migration from the original schema before importing Flask app.
with closing(sqlite3.connect(DB_PATH)) as conn, conn:
    conn.execute('CREATE TABLE categories(id INTEGER PRIMARY KEY, name TEXT UNIQUE)')
    conn.execute('CREATE TABLE menu_items(id INTEGER PRIMARY KEY, category_id INTEGER, name TEXT, description TEXT, price REAL, available INTEGER DEFAULT 1, FOREIGN KEY(category_id) REFERENCES categories(id))')
os.environ['TT_ENV'] = 'development'
os.environ['TT_PUBLIC_ORIGIN'] = 'http://localhost'
os.environ['RESTAURANT_DB'] = str(DB_PATH)
for user in ('admin', 'kitchen', 'waiter'):
    os.environ[user.upper()+'_PASSWORD'] = 'Integration-Test-'+user+'-123'
os.environ['FLASK_SECRET_KEY'] = 'local-integration-test-only'
import app as restaurant
restaurant.UPLOAD = Path(TEMP.name) / 'uploads'
restaurant.UPLOAD.mkdir()
restaurant.app.config.update(TESTING=True)

def photo(color='red'):
    stream=io.BytesIO(); Image.new('RGB',(32,32),color).save(stream,'PNG'); stream.seek(0); return stream

class IntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from staff_auth import setup_owner_credentials
        from werkzeug.security import generate_password_hash

        if Path(restaurant.DB).resolve() != DB_PATH.resolve():
            raise RuntimeError('Unsafe test database selection')

        with restaurant.db() as conn:
            owner = conn.execute(
                "SELECT id FROM users WHERE username='admin' AND role='owner'"
            ).fetchone()

            setup_owner_credentials(
                conn,
                owner['id'],
                'integrationowner',
                'integration-owner@example.com',
                'Integration Test Owner',
                generate_password_hash('Integration-Owner-2026!')
            )

    def client(self, user=None):
        c=restaurant.app.test_client()
        if user == 'admin':
            import re
            from html.parser import HTMLParser

            class Fields(HTMLParser):
                def __init__(self):
                    super().__init__()
                    self.inputs = []

                def handle_starttag(self, tag, attrs):
                    if tag == 'input':
                        self.inputs.append(dict(attrs))

            page = c.get('/owner/login')
            self.assertEqual(page.status_code, 200)

            forms = re.findall(
                r'<form\b[^>]*>.*?</form\s*>',
                page.get_data(as_text=True),
                re.I | re.S
            )

            fields = []
            for form in forms:
                parser = Fields()
                parser.feed(form)
                if any(x.get('type') == 'password'
                       for x in parser.inputs):
                    fields = [
                        x['name'] for x in parser.inputs
                        if x.get('name') and
                        x.get('type', 'text') in ('text', 'email')
                    ]
                    break

            self.assertEqual(len(fields), 1, fields)

            with c.session_transaction() as session:
                csrf = session['staff_auth_csrf']

            response = c.post('/owner/login', data={
                fields[0]: 'integration-owner@example.com',
                'password': 'Integration-Owner-2026!',
                'csrf': csrf
            })

            self.assertEqual(response.status_code, 302)
            with c.session_transaction() as session:
                self.assertEqual(session.get('role'), 'owner')

            return c

        if user:
            password=os.environ.get(user.upper()+'_PASSWORD',user+'123')
            self.assertEqual(c.get('/login').status_code,200)
            with c.session_transaction() as session:
                csrf=session['staff_auth_csrf']
            self.assertEqual(c.post('/login',data={'username':user,'password':password,'csrf':csrf}).status_code,302)
        return c

    def test_image_migration_and_menu(self):
        with closing(sqlite3.connect(DB_PATH)) as conn, conn:
            self.assertIn('image',[r[1] for r in conn.execute('PRAGMA table_info(menu_items)')])
        c=self.client('admin')
        self.assertEqual(c.get('/dashboard').status_code,200)
        cat=c.post('/api/categories',json={'name':'Chinese'}); self.assertEqual(cat.status_code,201)
        fields={'name':'Chilli Paneer','category_id':str(cat.json['id']),'price':'220','description':'Crispy paneer'}
        r=c.post('/api/menu',data={**fields,'image':(photo(),'paneer.png')}); self.assertEqual(r.status_code,201,r.get_data(as_text=True)); id=r.json['id']; old=r.json['image']
        self.assertTrue((restaurant.UPLOAD/old).is_file())
        self.assertIn(old,self.client().get('/').get_data(as_text=True))
        r=c.put(f'/api/menu/{id}',data={**fields,'image':(photo('blue'),'paneer.png')}); self.assertEqual(r.status_code,200); new=r.json['image']; self.assertNotEqual(old,new); self.assertFalse((restaurant.UPLOAD/old).exists()); self.assertTrue((restaurant.UPLOAD/new).is_file())
        r=c.put(f'/api/menu/{id}',data=fields); self.assertEqual(r.json['image'],new)
        self.assertEqual(c.put(f'/api/menu/{id}',data={**fields,'image':(io.BytesIO(b'bad'),'fake.png')}).status_code,400)
        self.assertEqual(c.delete(f'/api/menu/{id}').status_code,200); self.assertNotIn('Chilli Paneer',self.client().get('/').get_data(as_text=True))
        self.assertEqual(c.post(f'/api/menu/{id}/availability',json={'available':True}).status_code,200)
        self.assertIn(new,self.client().get('/').get_data(as_text=True))

    def test_orders_and_waiter(self):
        customer=self.client(); kitchen=self.client('kitchen'); waiter=self.client('waiter'); owner=self.client('admin')
        self.assertEqual(kitchen.get('/kitchen').status_code,200); self.assertEqual(waiter.get('/waiter').status_code,200)
        self.assertEqual(Path(restaurant.DB).resolve(), DB_PATH.resolve())
        with restaurant.db() as conn:
            conn.execute('UPDATE restaurant_settings SET restrict_orders=0 WHERE id=1')
        self.assertEqual(customer.get('/').status_code,200)
        with customer.session_transaction() as session:
            csrf=session['dining_csrf']
        self.assertEqual(customer.post('/dining/select',data={'table':'T01','csrf':csrf}).status_code,302)
        with customer.session_transaction() as session:
            csrf=session['dining_csrf']
        headers={'X-Dining-CSRF':csrf,'Idempotency-Key':uuid.uuid4().hex}
        item=customer.get('/api/menu').json[0]
        r=customer.post('/api/orders',headers=headers,json={'table':'T01','items':[{'id':item['id'],'quantity':2,'price':1}]}); self.assertEqual(r.status_code,200,r.get_data(as_text=True)); self.assertEqual(r.json['total'],round(2*item['price'],2)); oid=r.json['order_id']
        url=f'/api/orders/{oid}/status'
        self.assertEqual(waiter.post(url,json={'status':'PREPARING'}).status_code,403)
        self.assertEqual(kitchen.post(url,json={'status':'PREPARING'}).status_code,200)
        self.assertEqual(kitchen.post(url,json={'status':'READY'}).status_code,200)
        self.assertEqual(waiter.post(url,json={'status':'SERVED'}).status_code,200)
        self.assertEqual(owner.post(f'/api/orders/{oid}/payment').status_code,200)
        self.assertEqual(customer.post('/api/call',headers=headers,json={'table':'T01','type':'WAITER'}).status_code,200)
        calls=waiter.get('/api/calls').json; self.assertTrue(calls)
        self.assertEqual(waiter.post(f'/api/calls/{calls[0]["id"]}/resolve').status_code,200)
        self.assertEqual(owner.get('/reports.csv').status_code,200)

if __name__=='__main__': unittest.main()
