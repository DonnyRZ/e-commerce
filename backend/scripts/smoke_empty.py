"""Exercise the first CMS publication on a clean, disposable Compose stack."""

import io
import os
import unittest

import requests
from PIL import Image


class EmptyStoreTest(unittest.TestCase):
    def setUp(self):
        if os.environ.get("APP_ENV") != "test":
            self.fail("Only run against the isolated Compose test stack")
        self.admin = requests.Session()
        self.addCleanup(self.admin.close)
        self.request("POST", "/auth/login", json={
            "email": os.environ["SMOKE_ADMIN_EMAIL"],
            "password": os.environ["SMOKE_ADMIN_PASSWORD"],
        })
        self.admin.headers["X-CSRF-Token"] = self.admin.cookies["csrf_token"]

    def request(self, method, path, **kwargs):
        response = self.admin.request(method, "http://backend:8000/api/v1" + path, timeout=10, **kwargs)
        self.assertTrue(response.ok, f"{method} {path} {response.status_code} {response.text[:300]}")
        return response.json() if response.content else None

    def assert_empty(self):
        for path in ("tree", "departments", "categories"):
            self.assertEqual(self.request("GET", "/catalog/" + path), [])
        for path in ("catalog/products", "admin/products", "admin/cms/media", "admin/cms/content"):
            self.assertEqual(self.request("GET", "/" + path)["total"], 0)
        self.assertFalse(any(self.request("GET", "/cms/public/bundle").values()))

    def test_first_publication(self):
        self.assert_empty()
        self.assertEqual(self.request("GET", "/admin/settings")["store"], "AKSIKU")
        image = io.BytesIO()
        Image.new("RGB", (160, 100), "green").save(image, format="PNG")
        media = self.request("POST", "/admin/cms/media", files={
            "file": ("first.png", image.getvalue(), "image/png"),
        })

        def create_category(slug, kind, parent_id=None):
            return self.request("POST", "/admin/categories", json={
                "slug": slug, "kind": kind, "parent_id": parent_id,
                "department": "stationery", "is_active": True,
                "translations": {"en": {"name": slug.title()}},
            })

        department = create_category("stationery", "department")
        category = create_category("notebooks", "category", department["id"])
        product = self.request("POST", "/admin/products", json={
            "category_id": category["id"], "product_type": "general", "status": "active",
            "base_price": 12000, "translations": {"en": {"name": "Notebook"}},
            "variants": [{"sku": "AK-NB", "stock_quantity": 10}],
            "media": [{"media_id": media["id"], "url": media["url"]}],
        })
        self.assertEqual(self.request("GET", "/catalog/products")["items"][0]["id"], product["id"])
        picker = self.request("GET", "/admin/cms/catalog-products?q=Notebook")
        self.assertEqual(picker["items"][0]["id"], product["id"])
        self.assertEqual(picker["items"][0]["image_url"], media["url"])
        entries = []
        for kind, slug in (("hero", "home-hero"), ("department_visual", "stationery"),
                           ("homepage_section", "best_sellers")):
            endpoint = "/admin/cms/content" + ("?publish_immediately=true" if kind == "hero" else "")
            entry = self.request("POST", endpoint, json={
                "content_type": kind, "slug": slug, "internal_name": slug, "placement": "homepage",
                "translations": {"en": {"title": slug.title(), "alt_text": "Notebook"}},
                **({"payload": {"product_ids": [product["id"]]}} if kind == "homepage_section"
                   else {"media_id": media["id"]}),
            })
            path = "/admin/cms/content/" + entry["id"]
            entries.append(path)
            if kind != "hero":
                self.request("POST", path + "/status", json={"action": "publish"})

        bundle = self.request("GET", "/cms/public/bundle")
        self.assertEqual(bundle["hero"]["image_url"], media["url"])
        self.assertEqual(bundle["department_visuals"][0]["slug"], "stationery")
        self.assertEqual(bundle["sections"][0]["payload"]["product_ids"], [product["id"]])
        for path in entries:
            self.request("POST", path + "/status", json={"action": "archive"})
            self.request("DELETE", path)
        path = "/admin/products/" + product["id"]
        inactive = self.request("PATCH", path, json={"status": "inactive", "expected_revision": product["revision"]})
        self.request("DELETE", path, params={"expected_revision": inactive["revision"]})
        for row in (category, department):
            self.request("DELETE", "/admin/categories/" + row["id"])
        self.request("DELETE", "/admin/cms/media/" + media["id"])
        self.assert_empty()


if __name__ == "__main__":
    unittest.main()
