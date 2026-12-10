"""Run with python -m unittest -v test_app after installing requirements."""
import io, os, sqlite3, tempfile, unittest
from pathlib import Path
from PIL import Image

TEMP = tempfile.TemporaryDirectory()
DB_PATH = Path(TEMP.name) / 'test.db'
# Exercise migration from the original schema before importing Flask app.
with sqlite3.connect(DB_PATH) as conn:
    conn.execute('CREATE TABLE categories(id INTEGER PRIMARY KEY, name TEXT UNIQUE)')
    conn.execute('CREATE TABLE menu_items(id INTEGER PRIMARY KEY, category_id INTEGER, name TEXT, description TEXT, price REAL, available INTEGER DEFAULT 1, FOREIGN KEY(category_id) REFERENCES categories(id))')
os.environ['RESTAURANT_DB'] = str(DB_PATH)
os.environ['FLASK_SECRET_KEY'] = 'local-integration-test-only'
import app as restaurant
restaurant.UPLOAD = Path(TEMP.name) / 'uploads'
restaurant.UPLOAD.mkdir()
restaurant.app.config.update(TESTING=True)

def photo(color='red'):
    stream=io.BytesIO(); Image.new('RGB',(32,32),color).save(stream,'PNG'); stream.seek(0); return stream

class IntegrationTests(unittest.TestCase):
    def client(self, user=None):
        c=restaurant.app.test_client()
        if user:
            password=os.environ.get(user.upper()+'_PASSWORD',user+'123')
            self.assertEqual(c.post('/login',data={'username':user,'password':password}).status_code,302)
        return c

    def test_image_migration_and_menu(self):
        with sqlite3.connect(DB_PATH) as conn:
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
        item=customer.get('/api/menu').json[0]
        r=customer.post('/api/orders',json={'table':'T01','items':[{'id':item['id'],'quantity':2,'price':1}]}); self.assertEqual(r.status_code,200); self.assertEqual(r.json['total'],round(2*item['price'],2)); oid=r.json['order_id']
        url=f'/api/orders/{oid}/status'
        self.assertEqual(waiter.post(url,json={'status':'PREPARING'}).status_code,403)
        self.assertEqual(kitchen.post(url,json={'status':'PREPARING'}).status_code,200)
        self.assertEqual(kitchen.post(url,json={'status':'READY'}).status_code,200)
        self.assertEqual(waiter.post(url,json={'status':'SERVED'}).status_code,200)
        self.assertEqual(owner.post(f'/api/orders/{oid}/payment').status_code,200)
        self.assertEqual(customer.post('/api/call',json={'table':'T01','type':'WAITER'}).status_code,200)
        calls=waiter.get('/api/calls').json; self.assertTrue(calls)
        self.assertEqual(waiter.post(f'/api/calls/{calls[0]["id"]}/resolve').status_code,200)
        self.assertEqual(owner.get('/reports.csv').status_code,200)

if __name__=='__main__': unittest.main()
