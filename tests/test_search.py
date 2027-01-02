import html
import json
import os
import re
import unittest


@unittest.skipUnless(os.environ.get("DATABASE_URL"), "needs a PostgreSQL test database")
class SearchTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import app
        cls.c = app.app.test_client()

    def get(self, path, host="rtstudio.store"):
        return self.c.get(path, base_url="https://" + host)

    def test_flex_page(self):
        page = self.get("/products/flex").get_data(as_text=True)
        self.assertIn("برنامج إدارة مغاسل ودراي كلين", re.search(r"<title>(.*?)</title>", page)[1])
        self.assertEqual(len(re.findall(r"<h1", page)), 1)
        description = html.unescape(re.search(r'name="description" content="([^"]*)', page)[1])
        self.assertLessEqual(len(description), 165)
        data = json.loads(re.search(r'application/ld\+json">(.*?)</script>', page)[1])
        self.assertEqual(data["@type"], "SoftwareApplication")
        for path in re.findall(r'src="(/static/assets/[^"]+)', page):
            self.assertEqual(self.get(path).status_code, 200, path)

    def test_every_sitemap_page_opens_and_names_itself(self):
        for url in re.findall(r"<loc>(.*?)</loc>", self.get("/sitemap.xml").get_data(as_text=True)):
            reply = self.get(url.replace("https://rtstudio.store", ""))
            self.assertTrue(url.startswith("https://rtstudio.store/"), url)  # www redirects here, so Google must see this one
            self.assertEqual(reply.status_code, 200, url)
            self.assertIn(f'rel="canonical" href="{url}"', reply.get_data(as_text=True))

    def test_the_site_never_redirects_between_addresses(self):
        # Render already sends www to rtstudio.store. A redirect back from here makes an endless loop.
        for host in ("rtstudio.store", "www.rtstudio.store"):
            for path in ("/", "/products/flex", "/kids-world", "/links", "/flex/login"):
                self.assertEqual(self.get(path, host).status_code, 200, host + path)
