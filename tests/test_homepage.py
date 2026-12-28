from django.test import SimpleTestCase
from django.urls import reverse


class PublicHomepageTests(SimpleTestCase):
    def test_homepage_renders_real_connect_landing_page(self):
        response = self.client.get(reverse("home"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Connection,")
        self.assertContains(response, "with intention.")
        self.assertContains(response, "Discover with depth")
        self.assertContains(response, "/api/docs/")

    def test_api_documentation_remains_available(self):
        response = self.client.get("/api/docs/")

        self.assertEqual(response.status_code, 200)
