import io
import json
import re
import unittest
from unittest.mock import patch

from werkzeug.datastructures import FileStorage

import app as website


class FakeCursor:
    def __init__(self, dictionary=False):
        self.dictionary = dictionary
        self.result = None
        self.rows = []
        self.executed = []
        self.batch = []
        self.rowcount = 1

    def execute(self, query, params=None):
        self.executed.append((query, params))
        if "FROM admins" in query:
            self.result = (
                {"id": 7, "username": "test-admin"}
                if self.dictionary
                else (7, "test-admin")
            )
        elif "FROM apartments WHERE id=%s" in query:
            self.result = (42,)
        elif "FROM apartment_images WHERE id=%s" in query:
            if "apartment_id FROM apartment_images" in query:
                self.result = (
                    "uploads/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.jpg",
                    "old-public-id",
                    42,
                )
            else:
                self.result = (
                    "https://res.cloudinary.com/test-cloud/image/upload/old.jpg",
                    "old-public-id",
                )
        elif "SELECT setting_key, setting_value FROM site_settings WHERE" in query:
            self.rows = [
                (
                    "logo_image_path",
                    "https://res.cloudinary.com/test-cloud/image/upload/logo.png",
                ),
                ("logo_public_id", "lisa-apartments/logo/current"),
            ]
        elif "SELECT setting_key, setting_value FROM site_settings" in query:
            self.rows = []
        elif "SELECT id, question, answer FROM faqs" in query:
            self.rows = []
        elif "SELECT id, image_path, sort_order FROM site_images" in query:
            self.rows = []
        elif "SELECT * FROM apartments" in query or "SELECT id, name, capacity FROM apartments" in query:
            self.rows = []
        elif "SELECT id, apartment_id, image_path, sort_order" in query:
            self.rows = []
        elif "COALESCE(MAX(sort_order)" in query:
            self.result = (0,)

    def executemany(self, query, rows):
        self.executed.append((query, None))
        self.batch.extend(rows)

    def fetchone(self):
        return self.result

    def fetchall(self):
        return self.rows

    def close(self):
        pass


class FakeConnection:
    def __init__(self):
        self.cursor_instance = FakeCursor()
        self.cursors = []
        self.committed = False

    def cursor(self, **_kwargs):
        self.cursor_instance = FakeCursor(
            dictionary=_kwargs.get("dictionary", False)
        )
        self.cursors.append(self.cursor_instance)
        return self.cursor_instance

    def commit(self):
        self.committed = True

    def rollback(self):
        pass

    def close(self):
        pass


class CloudinaryImageWorkflowTests(unittest.TestCase):
    def set_admin_session(self, client):
        with client.session_transaction() as session:
            session["admin_id"] = 7
            session["admin_verified"] = True
            session["_csrf_token"] = "test-token"

    def test_admin_upload_saves_cloudinary_url_and_public_id(self):
        connections = [FakeConnection(), FakeConnection(), FakeConnection()]
        with patch.dict(
            "os.environ",
            {
                "CLOUDINARY_CLOUD_NAME": "test-cloud",
                "CLOUDINARY_API_KEY": "test-api-key",
                "CLOUDINARY_API_SECRET": "test-api-secret",
            },
        ), patch.object(
            website.cloudinary.uploader,
            "upload",
            return_value={
                "image_path": (
                    "https://res.cloudinary.com/test-cloud/image/upload/"
                    "lisa-apartments/rooms/42/photo.jpg"
                ),
                "secure_url": (
                    "https://res.cloudinary.com/test-cloud/image/upload/"
                    "lisa-apartments/rooms/42/photo.jpg"
                ),
                "public_id": "lisa-apartments/rooms/42/photo",
            },
        ) as cloudinary_upload, patch.object(
            website, "db", side_effect=connections
        ):
            client = website.app.test_client()
            self.set_admin_session(client)

            response = client.post(
                "/admin/apartment/42/images",
                data={
                    "csrf_token": "test-token",
                    "images": (io.BytesIO(b"\xff\xd8\xffimage-data"), "photo.jpg"),
                },
                content_type="multipart/form-data",
            )

        self.assertEqual(response.status_code, 302)
        cloudinary_upload.assert_called_once()
        self.assertEqual(
            cloudinary_upload.call_args.kwargs["folder"],
            "lisa-apartments/rooms/42",
        )
        inserted = next(
            cursor.batch
            for cursor in connections[2].cursors
            if cursor.batch
        )
        self.assertEqual(
            inserted[0][1:3],
            (
                "https://res.cloudinary.com/test-cloud/image/upload/"
                "lisa-apartments/rooms/42/photo.jpg",
                "lisa-apartments/rooms/42/photo",
            ),
        )
        self.assertTrue(connections[2].committed)

    def test_admin_upload_shows_missing_cloudinary_configuration(self):
        connection = FakeConnection()
        with patch.object(website, "db", return_value=connection), patch.object(
            website,
            "store_uploaded_images",
            side_effect=RuntimeError(
                "Set CLOUDINARY_CLOUD_NAME, CLOUDINARY_API_KEY and "
                "CLOUDINARY_API_SECRET to enable image uploads."
            ),
        ):
            client = website.app.test_client()
            self.set_admin_session(client)
            response = client.post(
                "/admin/apartment/42/images",
                data={
                    "csrf_token": "test-token",
                    "images": (io.BytesIO(b"\xff\xd8\xffimage-data"), "photo.jpg"),
                },
                content_type="multipart/form-data",
            )

        self.assertEqual(response.status_code, 302)
        with client.session_transaction() as session:
            messages = [
                message
                for _category, message in session["_admin_flash_messages"]
            ]
        self.assertIn("CLOUDINARY_CLOUD_NAME", messages[0])
        self.assertIn("CLOUDINARY_API_KEY", messages[0])
        self.assertIn("CLOUDINARY_API_SECRET", messages[0])

    def test_admin_replace_updates_record_then_removes_old_asset(self):
        connections = [FakeConnection(), FakeConnection(), FakeConnection()]
        with patch.object(website, "db", side_effect=connections), patch.object(
            website,
            "upload_cloudinary_image",
            return_value={
                "image_path": (
                    "https://res.cloudinary.com/test-cloud/image/upload/"
                    "lisa-apartments/rooms/42/new.jpg"
                ),
                "public_id": "lisa-apartments/rooms/42/new",
            },
        ), patch.object(website, "remove_uploaded_image") as remove_old:
            client = website.app.test_client()
            self.set_admin_session(client)
            response = client.post(
                "/admin/image/apartment/9/replace",
                data={
                    "csrf_token": "test-token",
                    "image": (io.BytesIO(b"\xff\xd8\xffreplacement"), "new.jpg"),
                },
                content_type="multipart/form-data",
            )

        self.assertEqual(response.status_code, 302)
        executed_queries = [
            query
            for cursor in connections[2].cursors
            for query, _params in cursor.executed
        ]
        self.assertTrue(
            any("UPDATE `apartment_images`" in query for query in executed_queries)
        )
        self.assertTrue(connections[2].committed)
        remove_old.assert_called_once_with(
            "uploads/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.jpg",
            "old-public-id",
        )

    def test_failed_cloudinary_delete_keeps_image_record(self):
        connections = [FakeConnection(), FakeConnection()]
        with patch.object(website, "db", side_effect=connections), patch.object(
            website,
            "destroy_cloudinary_image",
            side_effect=RuntimeError("Cloudinary unavailable"),
        ):
            client = website.app.test_client()
            self.set_admin_session(client)
            response = client.post(
                "/admin/apartment-image/9/delete",
                data={"csrf_token": "test-token"},
            )

        self.assertEqual(response.status_code, 302)
        self.assertFalse(
            any(
                query.startswith("DELETE")
                for query, _params in connections[1].cursor_instance.executed
            )
        )
        self.assertFalse(connections[1].committed)

    def test_admin_can_delete_cloudinary_logo(self):
        connections = [FakeConnection(), FakeConnection()]
        with patch.object(website, "db", side_effect=connections), patch.object(
            website, "destroy_cloudinary_image"
        ) as destroy:
            client = website.app.test_client()
            self.set_admin_session(client)
            response = client.post(
                "/admin/brand-assets/logo/delete",
                data={"csrf_token": "test-token"},
            )

        self.assertEqual(response.status_code, 302)
        destroy.assert_called_once_with("lisa-apartments/logo/current")
        delete_query = connections[1].cursor_instance.executed[-1][0]
        self.assertIn("DELETE FROM site_settings", delete_query)
        self.assertTrue(connections[1].committed)

    def test_apartment_template_renders_cloudinary_image_and_fallback(self):
        image_url = (
            "https://res.cloudinary.com/example/image/upload/"
            "lisa-apartments/rooms/42/photo.jpg"
        )
        apartment = {
            "id": 42,
            "name": "Garden Suite",
            "images": [{"image_path": image_url}],
            "price_per_night": 0,
            "description": "",
            "amenities": "",
            "capacity": 2,
        }

        with website.app.test_request_context():
            rendered = website.app.jinja_env.get_template(
                "_apartment_card.html"
            ).render(a=apartment)

        self.assertIn(
            "https://res.cloudinary.com/example/image/upload/"
            "f_auto,q_auto,w_960,h_640,c_fill/lisa-apartments/rooms/42/photo.jpg",
            rendered,
        )
        self.assertIn('width="960" height="640"', rendered)
        self.assertIn('alt="Garden Suite apartment in Tenwek, Bomet County', rendered)
        self.assertIn("/static/images/image-fallback.svg", rendered)

    def test_public_pages_have_unique_metadata_and_crawlable_canonicals(self):
        routes = ("/", "/apartments?search=studio", "/book", "/contact")
        rendered_pages = []
        with patch.dict("os.environ", {"PUBLIC_SITE_URL": "https://lisa.example"}), patch.object(
            website,
            "db",
            side_effect=lambda: FakeConnection(),
        ):
            client = website.app.test_client()
            for route in routes:
                response = client.get(route)
                self.assertEqual(response.status_code, 200)
                rendered_pages.append(response.get_data(as_text=True))
                response.close()

        titles = [
            re.search(r"<title>(.*?)</title>", page, re.S).group(1).strip()
            for page in rendered_pages
        ]
        self.assertEqual(len(titles), len(set(titles)))
        for page, canonical_path in zip(
            rendered_pages,
            ("/", "/apartments", "/book", "/contact"),
        ):
            self.assertRegex(page, r'<meta name="description" content="[^"]+">')
            self.assertIn(
                f'<link rel="canonical" href="https://lisa.example{canonical_path}">',
                page,
            )
            self.assertIn('name="robots" content="index,follow"', page)
            self.assertIn('property="og:image"', page)
            json_ld = re.search(
                r'<script type="application/ld\+json">(.*?)</script>',
                page,
                re.S,
            ).group(1)
            data = json.loads(json_ld)
            schema_types = [item["@type"] for item in data["@graph"]]
            self.assertIn("LodgingBusiness", schema_types)
            self.assertIn("Organization", schema_types)
            self.assertIn("WebSite", schema_types)
            self.assertIn("BreadcrumbList", schema_types)
            self.assertNotIn("BedAndBreakfast", schema_types)

        apartment_listing = rendered_pages[1]
        item_list = re.findall(
            r'<script type="application/ld\+json">(.*?)</script>',
            apartment_listing,
            re.S,
        )
        self.assertEqual(len(item_list), 2)
        self.assertEqual(json.loads(item_list[1])["@type"], "ItemList")

    def test_robots_and_sitemap_list_only_public_pages(self):
        with patch.dict("os.environ", {"PUBLIC_SITE_URL": "https://lisa.example"}):
            client = website.app.test_client()
            robots_response = client.get("/robots.txt")
            sitemap_response = client.get("/sitemap.xml")

        self.assertEqual(robots_response.status_code, 200)
        self.assertIn("Disallow: /admin", robots_response.get_data(as_text=True))
        self.assertIn("Disallow: /api/", robots_response.get_data(as_text=True))
        self.assertIn(
            "Sitemap: https://lisa.example/sitemap.xml",
            robots_response.get_data(as_text=True),
        )
        self.assertEqual(sitemap_response.status_code, 200)
        self.assertEqual(sitemap_response.mimetype, "application/xml")
        sitemap_xml = sitemap_response.get_data(as_text=True)
        self.assertIn("https://lisa.example/apartments", sitemap_xml)
        self.assertNotIn("/admin", sitemap_xml)
        robots_response.close()
        sitemap_response.close()

    def test_admin_pages_are_not_indexed_and_api_has_noindex_header(self):
        with patch.object(website, "db", side_effect=lambda: FakeConnection()):
            client = website.app.test_client()
            admin_login = client.get("/admin/login")
            admin_dashboard = client.get("/admin")
            availability = client.get("/api/availability")

        self.assertEqual(admin_login.status_code, 200)
        self.assertIn(
            'name="robots" content="noindex,nofollow,noarchive"',
            admin_login.get_data(as_text=True),
        )
        self.assertEqual(admin_dashboard.status_code, 302)
        self.assertEqual(
            admin_dashboard.headers.get("X-Robots-Tag"),
            "noindex, nofollow, noarchive",
        )
        self.assertEqual(availability.status_code, 400)
        self.assertEqual(
            availability.headers.get("X-Robots-Tag"),
            "noindex, nofollow, noarchive",
        )
        admin_login.close()
        admin_dashboard.close()
        availability.close()

    def test_apartment_schema_uses_only_saved_listing_details(self):
        image_url = (
            "https://res.cloudinary.com/test-cloud/image/upload/"
            "lisa-apartments/rooms/42/room.jpg"
        )
        schema = website.build_apartment_list_schema(
            [
                {
                    "name": "Garden Suite",
                    "description": "A calm apartment in Tenwek.",
                    "capacity": 3,
                    "amenities": "Wi-Fi, Kitchen",
                    "price_per_night": 4500,
                    "images": [{"image_path": image_url}],
                }
            ]
        )

        apartment = schema["itemListElement"][0]["item"]
        self.assertEqual(apartment["@type"], "Apartment")
        self.assertEqual(apartment["occupancy"]["maxValue"], 3)
        self.assertEqual(
            [amenity["name"] for amenity in apartment["amenityFeature"]],
            ["Wi-Fi", "Kitchen"],
        )
        self.assertNotIn("offers", apartment)
        self.assertIn("f_auto,q_auto,w_1200", apartment["image"][0])

    def test_upload_rejects_mismatched_file_signature(self):
        upload = FileStorage(
            stream=io.BytesIO(b"not-a-jpeg"),
            filename="not-really.jpg",
        )
        with self.assertRaisesRegex(ValueError, "valid JPEG"):
            website.store_uploaded_images(
                [upload],
                "lisa-apartments/rooms/42",
            )

    def test_fallback_image_is_served(self):
        response = website.app.test_client().get("/static/images/image-fallback.svg")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"#f8f0df", response.data)
        response.close()

    def test_google_verification_file_is_available_at_domain_root(self):
        response = website.app.test_client().get(
            "/google054f86b6793087f9.html"
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.get_data(as_text=True).strip(),
            "google-site-verification: google054f86b6793087f9.html",
        )
        self.assertEqual(response.mimetype, "text/html")
        response.close()


if __name__ == "__main__":
    unittest.main()
