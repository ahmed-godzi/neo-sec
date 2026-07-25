import io
import unittest

from app import create_app
from app.extensions import db
from app.models import Building, Role, Unit, User, Zone
from app.seed import seed_database


class NeoSecTestCase(unittest.TestCase):
    def setUp(self):
        self.app = create_app("testing")
        self.ctx = self.app.app_context()
        self.ctx.push()
        db.create_all()
        seed_database(with_demo=False)
        self.client = self.app.test_client()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.ctx.pop()

    def login(self):
        return self.client.post("/auth/login", data={"identity": "admin", "password": "ChangeMe123!"}, follow_redirects=True)

    def test_login_and_dashboard(self):
        response = self.login()
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Command Center", response.data)

    def test_create_and_search_unit(self):
        self.login()
        zone = Zone(code="E", name="Lake View")
        db.session.add(zone)
        building = Building(zone=zone, code="141", name="Building 141", design_building="A/142 A/105")
        db.session.add(building)
        db.session.commit()
        response = self.client.post("/units/new", data={
            "unit_number": "53", "zone_id": zone.id, "building_id": building.id, "unit_type": "Apartment",
            "construction_status": "Finishing", "construction_percentage": "85",
            "handover_status": "Ready for Handover", "occupancy_status": "Vacant",
            "security_status": "Clear", "maintenance_status": "No Open Work",
        }, follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"53", response.data)
        self.assertEqual(Unit.query.count(), 1)
        search = self.client.get("/units?q=A%2F142")
        self.assertIn(b"53", search.data)

    def test_import_preview_requires_confirmation(self):
        self.login()
        db.session.add(Zone(code="E", name="Lake View"))
        db.session.commit()
        csv_data = b"Unit Number,Zone,Building,Design Building,Owner Name\n53,E,141,A/142 A/105,Owner One\n"
        response = self.client.post("/imports", data={"file": (io.BytesIO(csv_data), "units.csv")}, content_type="multipart/form-data", follow_redirects=True)
        self.assertIn(b"CONFIRM CHANGES", response.data)
        self.assertEqual(Unit.query.count(), 0)
        confirmed = self.client.post("/imports/confirm", follow_redirects=True)
        self.assertIn(b"Import complete", confirmed.data)
        self.assertEqual(Unit.query.count(), 1)

    def test_analytics_and_operations_render(self):
        self.login()
        self.assertEqual(self.client.get("/analytics").status_code, 200)
        self.assertEqual(self.client.get("/operations").status_code, 200)

    def test_viewer_cannot_open_admin(self):
        viewer_role = Role.query.filter_by(name="Viewer").first()
        viewer = User(username="viewer", email="viewer@example.com", full_name="Viewer", role=viewer_role)
        viewer.set_password("ViewerPass123!")
        db.session.add(viewer)
        db.session.commit()
        self.client.post("/auth/login", data={"identity": "viewer", "password": "ViewerPass123!"})
        self.assertEqual(self.client.get("/admin").status_code, 403)


if __name__ == "__main__":
    unittest.main()
