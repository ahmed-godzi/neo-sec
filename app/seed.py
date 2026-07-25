import os
from datetime import date, timedelta

from .extensions import db
from .models import (
    Attendance, Building, DailyOperationalSnapshot, Notification, Permission, ProjectMilestone,
    Role, SecurityStaff, SecurityStrength, ServiceProvider, Unit, UnitContact, UnitEvent,
    User, Violation, Zone,
)


PERMISSIONS = {
    "dashboard.view": "View dashboard",
    "units.view": "View units",
    "units.create": "Create units",
    "units.edit": "Edit units",
    "units.delete": "Delete units",
    "documents.manage": "Manage documents",
    "security.view": "View security operations",
    "security.manage": "Manage security operations",
    "imports.manage": "Import data",
    "reports.view": "View and export reports",
    "analytics.view": "View analytics and KPIs",
    "operations.view": "View daily operational data",
    "operations.manage": "Enter and correct operational data",
    "projects.view": "View project management",
    "projects.manage": "Manage project milestones",
    "community.view": "View community operations",
    "community.manage": "Manage complaints, visitors and requests",
    "documents.view": "View document center",
    "admin.manage": "Manage users and settings",
}


ROLE_PERMISSIONS = {
    "Supervisor": list(PERMISSIONS),
    "Data Entry": ["dashboard.view", "units.view", "units.create", "units.edit", "documents.manage", "documents.view", "imports.manage", "operations.view", "operations.manage", "community.view", "community.manage"],
    "Security Officer": ["dashboard.view", "units.view", "security.view", "security.manage", "operations.view", "operations.manage"],
    "Viewer": ["dashboard.view", "units.view", "security.view", "reports.view", "analytics.view", "operations.view", "projects.view", "community.view", "documents.view"],
}


def seed_database(with_demo=True):
    permissions = {}
    for code, label in PERMISSIONS.items():
        permission = Permission.query.filter_by(code=code).first() or Permission(code=code, label=label)
        db.session.add(permission)
        permissions[code] = permission

    roles = {}
    for name in ["Administrator", "Supervisor", "Data Entry", "Security Officer", "Viewer"]:
        role = Role.query.filter_by(name=name).first() or Role(name=name, description=f"{name} access profile")
        if name != "Administrator":
            role.permissions = [permissions[code] for code in ROLE_PERMISSIONS[name]]
        db.session.add(role)
        roles[name] = role
    db.session.flush()

    if not User.query.filter_by(username="admin").first():
        admin = User(username="admin", email="admin@neosec.local", full_name="System Administrator", role=roles["Administrator"])
        admin.set_password(os.getenv("NEO_SEC_ADMIN_PASSWORD", "ChangeMe123!"))
        db.session.add(admin)
    db.session.flush()

    if with_demo and not Zone.query.first():
        zones = []
        for code, name, status, planned in [("E", "Neo Gardens", "Operational", 1631), ("B", "Neo Lakes", "Operational", 639), ("P", "Neo Park", "Under Construction", 0)]:
            zone = Zone(code=code, name=name, site_name="Neopolis", status=status, planned_units=planned, description=f"Neopolis · {name}")
            db.session.add(zone)
            zones.append(zone)
        db.session.flush()
        buildings = [
            Building(zone=zones[0], code="141", name="Building 141", design_building="A/142 A/105"),
            Building(zone=zones[0], code="94", name="Building 94", design_building="94A/99"),
            Building(zone=zones[1], code="45", name="Building 45", design_building="45D/50"),
            Building(zone=zones[1], code="40", name="Building 40", design_building="B/40"),
        ]
        db.session.add_all(buildings)
        db.session.flush()

        statuses = [
            ("Completed", 100, "Handed Over", "Occupied"),
            ("Finishing", 82, "Ready for Handover", "Vacant"),
            ("Structure", 55, "Not Ready", "Vacant"),
            ("Under Construction", 30, "Not Ready", "Vacant"),
        ]
        for idx in range(1, 25):
            building = buildings[(idx - 1) % len(buildings)]
            zone = building.zone
            status = statuses[(idx - 1) % len(statuses)]
            unit = Unit(
                unit_number=str(53 if idx == 1 else idx), zone=zone, building=building,
                floor=str((idx - 1) % 6), unit_type="Villa" if idx % 5 == 0 else "Apartment",
                area_sqm=145 + idx * 3, construction_status=status[0], construction_percentage=status[1],
                handover_status=status[2], occupancy_status=status[3],
                raw_address=f"{53 if idx == 1 else idx} - {building.code} {building.design_building} - Neopolis",
                security_status="Attention" if idx % 9 == 0 else "Clear",
                maintenance_status="Open Work" if idx % 7 == 0 else "No Open Work",
            )
            db.session.add(unit)
            db.session.flush()
            db.session.add(UnitContact(unit=unit, contact_type="Owner", full_name=f"Owner {idx:02d}", phone=f"0100{idx:07d}", is_primary=True))
            db.session.add(UnitEvent(unit=unit, event_type="Project", title="Status updated", description=f"Construction marked {status[0]}"))
            if idx % 9 == 0:
                db.session.add(Violation(unit=unit, category="Site compliance", severity="Medium", description="Review required"))

        admin = User.query.filter_by(username="admin").first()
        for idx, (name, shift) in enumerate([("Omar Hassan", "Morning"), ("Karim Ali", "Morning"), ("Mahmoud Adel", "Evening"), ("Ahmed Sami", "Evening")], 1):
            staff = SecurityStaff(employee_number=f"SEC-{idx:03d}", full_name=name, shift=shift, zone=zones[(idx - 1) % 2], gate_assignment=f"Gate {idx}")
            db.session.add(staff)
            db.session.flush()
            db.session.add(Attendance(staff=staff, attendance_date=date.today(), roll_call=shift, status="Present" if idx != 3 else "Late", recorded_by=admin))

        db.session.add(Notification(title="Handover review", message="Six units are approaching handover readiness.", category="Handover", severity="Warning"))
        db.session.add(Notification(title="Daily roll call recorded", message="Morning security attendance has been submitted.", category="Security", severity="Success"))
        db.session.add_all([ServiceProvider(name="SWAT", provider_type="Security"), ServiceProvider(name="INSH", provider_type="Finishing")])
        report_day = date(2026, 7, 22)
        db.session.add_all([
            DailyOperationalSnapshot(report_date=report_day, zone=zones[0], total_units=1631, handed_over=863, finishing_permits=234, finishing_started=165, occupied_units=32, electricity_meters=144, client_cars=42, visitor_cars=12, finishing_completed=44, entered_by=admin),
            DailyOperationalSnapshot(report_date=report_day, zone=zones[1], total_units=639, handed_over=332, finishing_permits=98, finishing_started=74, occupied_units=10, electricity_meters=10, client_cars=16, visitor_cars=14, finishing_completed=12, entered_by=admin),
            ProjectMilestone(zone=zones[2], title="Infrastructure package", stage="Infrastructure", progress=38, status="In Progress"),
        ])
        for shift, sector, role, required, present, shortage in [
            ("Day", "Operations", "Security Supervisor", 2, 2, 0), ("Day", "Operations", "Security Officer", 15, 15, 0),
            ("Day", "Construction", "General Supervisor", 1, 0, 1), ("Day", "Construction", "Security Supervisor", 5, 3, 2),
            ("Day", "Construction", "Security Officer", 50, 28, 22), ("Night", "Construction", "General Supervisor", 1, 1, 0),
            ("Night", "Construction", "Security Supervisor", 5, 2, 3), ("Night", "Construction", "Security Officer", 50, 30, 20),
        ]:
            db.session.add(SecurityStrength(report_date=report_day, provider="SWAT", shift=shift, sector=sector, role_title=role, required_strength=required, present_strength=present, shortage=shortage, entered_by=admin))
    db.session.commit()
