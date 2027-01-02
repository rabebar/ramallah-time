import os
import re
import unittest

from flask import Flask, render_template

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class LinksPageTest(unittest.TestCase):
    def page(self, tiktok):
        app = Flask(__name__, template_folder=os.path.join(ROOT, "templates"))
        with app.test_request_context():
            return re.findall(r'<a [^>]*href="([^"]+)"', render_template("links.html", tiktok=tiktok, facebook="https://fb.test/x"))

    def test_buttons(self):
        fixed = ["/products/flex", "/products/debtflex", "/products/lajnaflex", "/", "https://fb.test/x", "https://mizanpolitical.site", "https://wa.me/970592776784"]
        self.assertEqual(self.page(""), fixed)
        self.assertEqual(self.page("https://www.tiktok.com/@x"), fixed[:4] + ["https://www.tiktok.com/@x"] + fixed[4:])
