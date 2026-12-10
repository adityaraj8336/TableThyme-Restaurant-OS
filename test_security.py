import unittest
from security_hardening import canonical_origin, configured_origin, browser_write_allowed, strong_secret
from install_security import patch

class SecurityTests(unittest.TestCase):
    def setUp(self): self.origin=canonical_origin('http://127.0.0.1:5000')
    def test_same_origin(self): self.assertTrue(browser_write_allowed(self.origin,'http://127.0.0.1:5000',fetch_site='same-origin'))
    def test_cross_site(self): self.assertFalse(browser_write_allowed(self.origin,'https://evil.example',fetch_site='cross-site'))
    def test_other_port(self): self.assertFalse(browser_write_allowed(self.origin,'http://127.0.0.1:5001'))
    def test_null(self): self.assertFalse(browser_write_allowed(self.origin,'null'))
    def test_referer(self): self.assertFalse(browser_write_allowed(self.origin,referer='https://evil.example/x'))
    def test_compatibility(self): self.assertTrue(browser_write_allowed(self.origin))
    def test_same_site_subdomain(self): self.assertFalse(browser_write_allowed(self.origin,fetch_site='same-site'))
    def test_origin_path(self):
        with self.assertRaises(ValueError): configured_origin('https://example.com/path')
        self.assertFalse(browser_write_allowed(self.origin,'http://127.0.0.1:5000/path'))
    def test_key(self):
        self.assertFalse(strong_secret('dev-only-change-this-secret'))
        self.assertTrue(strong_secret('0123456789abcdef'*4))
    def test_patch(self):
        source="""app.secret_key = os.environ.get('FLASK_SECRET_KEY') or os.urandom(32)
password = os.environ.get(username.upper()+'_PASSWORD', username+'123')
register_staff_auth(app, db, login_required)
if __name__ == "__main__":
    app.run(debug=True)
"""
        result=patch(source)
        self.assertIn('debug=False',result)
        self.assertEqual(result,patch(result))
        with self.assertRaises(ValueError): patch(source.replace('debug=True','debug=False'))
if __name__=='__main__': unittest.main()
