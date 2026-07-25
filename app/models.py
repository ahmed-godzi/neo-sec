from datetime import date, datetime, timezone
from uuid import uuid4

from flask_login import UserMixin
from werkzeug.security import check_password_hash, generate_password_hash

from .extensions import db


def utcnow():
    return datetime.now(timezone.utc)


role_permissions = db.Table(
    "role_permissions",
    db.Column("role_id", db.Integer, db.ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True),
    db.Column("permission_id", db.Integer, db.ForeignKey("permissions.id", ondelete="CASCADE"), primary_key=True),
)


class TimestampMixin:
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at = db.Column(db.DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)


class Permission(db.Model):
    __tablename__ = "permissions"
    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(80), unique=True, nullable=False, index=True)
    label = db.Column(db.String(120), nullable=False)


class Role(db.Model):
    __tablename__ = "roles"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(50), unique=True, nullable=False)
    description = db.Column(db.String(200))
    permissions = db.relationship("Permission", secondary=role_permissions, lazy="selectin")


class User(UserMixin, TimestampMixin, db.Model):
    __tablename__ = "users"
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False, index=True)
    email = db.Column(db.String(255), unique=True, nullable=False, index=True)
    full_name = db.Column(db.String(160), nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    role_id = db.Column(db.Integer, db.ForeignKey("roles.id"), nullable=False)
    last_login_at = db.Column(db.DateTime(timezone=True))
    last_login_ip = db.Column(db.String(64))
    role = db.relationship("Role", lazy="joined")

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    def can(self, permission_code):
        return self.role.name == "Administrator" or any(p.code == permission_code for p in self.role.permissions)


class LoginEvent(db.Model):
    __tablename__ = "login_events"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    username_attempted = db.Column(db.String(80))
    success = db.Column(db.Boolean, nullable=False)
    ip_address = db.Column(db.String(64))
    user_agent = db.Column(db.String(300))
    occurred_at = db.Column(db.DateTime(timezone=True), default=utcnow, nullable=False)


class Zone(TimestampMixin, db.Model):
    __tablename__ = "zones"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(80), unique=True, nullable=False)
    code = db.Column(db.String(20), unique=True, nullable=False)
    description = db.Column(db.String(250))
    site_name = db.Column(db.String(100), default="Neopolis", nullable=False)
    status = db.Column(db.String(40), default="Operational", nullable=False)
    planned_units = db.Column(db.Integer, default=0, nullable=False)
    buildings = db.relationship("Building", back_populates="zone", cascade="all, delete-orphan")


class Building(TimestampMixin, db.Model):
    __tablename__ = "buildings"
    id = db.Column(db.Integer, primary_key=True)
    zone_id = db.Column(db.Integer, db.ForeignKey("zones.id"), nullable=False, index=True)
    name = db.Column(db.String(80), nullable=False)
    code = db.Column(db.String(20), nullable=False)
    design_building = db.Column(db.String(120), default="", nullable=False, index=True)
    status = db.Column(db.String(40), default="Operational", nullable=False)
    zone = db.relationship("Zone", back_populates="buildings")
    __table_args__ = (db.UniqueConstraint("zone_id", "code", "design_building", name="uq_building_identity"),)


class Unit(TimestampMixin, db.Model):
    __tablename__ = "units"
    id = db.Column(db.Integer, primary_key=True)
    uuid = db.Column(db.String(36), unique=True, default=lambda: str(uuid4()), nullable=False)
    unit_number = db.Column(db.String(80), nullable=False, index=True)
    zone_id = db.Column(db.Integer, db.ForeignKey("zones.id"), nullable=False, index=True)
    building_id = db.Column(db.Integer, db.ForeignKey("buildings.id"), nullable=True, index=True)
    floor = db.Column(db.String(30))
    unit_type = db.Column(db.String(50), default="Residential")
    area_sqm = db.Column(db.Float)
    garden_area_sqm = db.Column(db.Float)
    parking_status = db.Column(db.String(50), default="Not recorded")
    raw_address = db.Column(db.String(300))
    electricity_meter = db.Column(db.Boolean, default=False, nullable=False)
    water_meter = db.Column(db.Boolean, default=False, nullable=False)
    construction_status = db.Column(db.String(50), default="Under Construction", nullable=False, index=True)
    construction_percentage = db.Column(db.Integer, default=0, nullable=False)
    handover_status = db.Column(db.String(50), default="Not Ready", nullable=False, index=True)
    handover_date = db.Column(db.Date)
    occupancy_status = db.Column(db.String(50), default="Vacant", nullable=False, index=True)
    security_status = db.Column(db.String(50), default="Clear", nullable=False)
    maintenance_status = db.Column(db.String(50), default="No Open Work", nullable=False)
    notes = db.Column(db.Text)
    zone = db.relationship("Zone", lazy="joined")
    building = db.relationship("Building", lazy="joined")
    contacts = db.relationship("UnitContact", back_populates="unit", cascade="all, delete-orphan")
    documents = db.relationship("Document", back_populates="unit", cascade="all, delete-orphan")
    events = db.relationship("UnitEvent", back_populates="unit", cascade="all, delete-orphan", order_by="desc(UnitEvent.occurred_at)")
    __table_args__ = (db.UniqueConstraint("building_id", "unit_number", name="uq_unit_building_number"),)


class ServiceProvider(TimestampMixin, db.Model):
    __tablename__ = "service_providers"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(160), unique=True, nullable=False)
    provider_type = db.Column(db.String(60), nullable=False)
    contact_name = db.Column(db.String(120))
    phone = db.Column(db.String(40))
    status = db.Column(db.String(30), default="Active", nullable=False)


class FinishingPermit(TimestampMixin, db.Model):
    __tablename__ = "finishing_permits"
    id = db.Column(db.Integer, primary_key=True)
    unit_id = db.Column(db.Integer, db.ForeignKey("units.id"), nullable=False, index=True)
    provider_id = db.Column(db.Integer, db.ForeignKey("service_providers.id"))
    permit_number = db.Column(db.String(60), unique=True)
    status = db.Column(db.String(40), default="Draft", nullable=False, index=True)
    valid_from = db.Column(db.Date)
    valid_to = db.Column(db.Date)
    start_date = db.Column(db.Date)
    completion_date = db.Column(db.Date)
    progress = db.Column(db.Integer, default=0, nullable=False)
    contractor_name = db.Column(db.String(160))
    contractor_phone = db.Column(db.String(40))
    deposit_amount = db.Column(db.Numeric(12, 2))
    cheque_number = db.Column(db.String(80))
    bank_name = db.Column(db.String(120))
    notes = db.Column(db.Text)
    unit = db.relationship("Unit", backref="finishing_permits")
    provider = db.relationship("ServiceProvider")


class ProjectMilestone(TimestampMixin, db.Model):
    __tablename__ = "project_milestones"
    id = db.Column(db.Integer, primary_key=True)
    zone_id = db.Column(db.Integer, db.ForeignKey("zones.id"), nullable=False, index=True)
    title = db.Column(db.String(160), nullable=False)
    stage = db.Column(db.String(60), nullable=False)
    progress = db.Column(db.Integer, default=0, nullable=False)
    target_date = db.Column(db.Date)
    completed_date = db.Column(db.Date)
    status = db.Column(db.String(40), default="Planned", nullable=False)
    zone = db.relationship("Zone")


class DailyOperationalSnapshot(TimestampMixin, db.Model):
    __tablename__ = "daily_operational_snapshots"
    id = db.Column(db.Integer, primary_key=True)
    report_date = db.Column(db.Date, nullable=False, index=True)
    zone_id = db.Column(db.Integer, db.ForeignKey("zones.id"), nullable=False, index=True)
    total_units = db.Column(db.Integer, default=0, nullable=False)
    handed_over = db.Column(db.Integer, default=0, nullable=False)
    finishing_permits = db.Column(db.Integer, default=0, nullable=False)
    finishing_started = db.Column(db.Integer, default=0, nullable=False)
    occupied_units = db.Column(db.Integer, default=0, nullable=False)
    electricity_meters = db.Column(db.Integer, default=0, nullable=False)
    water_meters = db.Column(db.Integer, default=0, nullable=False)
    client_cars = db.Column(db.Integer, default=0, nullable=False)
    visitor_cars = db.Column(db.Integer, default=0, nullable=False)
    rental_units = db.Column(db.Integer, default=0, nullable=False)
    finishing_completed = db.Column(db.Integer, default=0, nullable=False)
    version = db.Column(db.Integer, default=1, nullable=False)
    status = db.Column(db.String(30), default="Approved", nullable=False)
    supersedes_id = db.Column(db.Integer, db.ForeignKey("daily_operational_snapshots.id"))
    entered_by_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    zone = db.relationship("Zone")
    entered_by = db.relationship("User")
    __table_args__ = (db.UniqueConstraint("report_date", "zone_id", "version", name="uq_daily_zone_version"),)


class SecurityStrength(TimestampMixin, db.Model):
    __tablename__ = "security_strength"
    id = db.Column(db.Integer, primary_key=True)
    report_date = db.Column(db.Date, nullable=False, index=True)
    provider = db.Column(db.String(120), nullable=False, index=True)
    shift = db.Column(db.String(30), nullable=False)
    sector = db.Column(db.String(50), nullable=False)
    role_title = db.Column(db.String(80), nullable=False)
    assignment = db.Column(db.String(120))
    required_strength = db.Column(db.Integer, default=0, nullable=False)
    present_strength = db.Column(db.Integer, default=0, nullable=False)
    shortage = db.Column(db.Integer, default=0, nullable=False)
    leave_count = db.Column(db.Integer, default=0, nullable=False)
    mission_count = db.Column(db.Integer, default=0, nullable=False)
    version = db.Column(db.Integer, default=1, nullable=False)
    entered_by_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    entered_by = db.relationship("User")


class SecurityIncident(TimestampMixin, db.Model):
    __tablename__ = "security_incidents"
    id = db.Column(db.Integer, primary_key=True)
    reference = db.Column(db.String(40), unique=True, nullable=False)
    occurred_at = db.Column(db.DateTime(timezone=True), default=utcnow, nullable=False)
    zone_id = db.Column(db.Integer, db.ForeignKey("zones.id"), nullable=False)
    building_id = db.Column(db.Integer, db.ForeignKey("buildings.id"))
    unit_id = db.Column(db.Integer, db.ForeignKey("units.id"))
    category = db.Column(db.String(80), nullable=False)
    severity = db.Column(db.String(30), default="Medium", nullable=False)
    description = db.Column(db.Text, nullable=False)
    action_taken = db.Column(db.Text)
    status = db.Column(db.String(30), default="Open", nullable=False)
    zone = db.relationship("Zone")
    building = db.relationship("Building")
    unit = db.relationship("Unit")


class CommunityCase(TimestampMixin, db.Model):
    __tablename__ = "community_cases"
    id = db.Column(db.Integer, primary_key=True)
    reference = db.Column(db.String(40), unique=True, nullable=False)
    unit_id = db.Column(db.Integer, db.ForeignKey("units.id"), nullable=False, index=True)
    case_type = db.Column(db.String(50), nullable=False)
    subject = db.Column(db.String(180), nullable=False)
    description = db.Column(db.Text)
    priority = db.Column(db.String(30), default="Normal")
    status = db.Column(db.String(30), default="Open")
    due_date = db.Column(db.Date)
    unit = db.relationship("Unit")


class VisitorRecord(TimestampMixin, db.Model):
    __tablename__ = "visitor_records"
    id = db.Column(db.Integer, primary_key=True)
    unit_id = db.Column(db.Integer, db.ForeignKey("units.id"), nullable=False, index=True)
    visitor_name = db.Column(db.String(160), nullable=False)
    phone = db.Column(db.String(40))
    vehicle_number = db.Column(db.String(40))
    visit_date = db.Column(db.Date, default=date.today, nullable=False)
    access_status = db.Column(db.String(30), default="Approved")
    unit = db.relationship("Unit")


class BuildingAsset(TimestampMixin, db.Model):
    __tablename__ = "building_assets"
    id = db.Column(db.Integer, primary_key=True)
    building_id = db.Column(db.Integer, db.ForeignKey("buildings.id"), nullable=False, index=True)
    asset_type = db.Column(db.String(60), nullable=False)
    asset_code = db.Column(db.String(80))
    location_description = db.Column(db.String(200))
    status = db.Column(db.String(40), default="Operational")
    last_inspection_date = db.Column(db.Date)
    notes = db.Column(db.Text)
    building = db.relationship("Building")


class UnitContact(TimestampMixin, db.Model):
    __tablename__ = "unit_contacts"
    id = db.Column(db.Integer, primary_key=True)
    unit_id = db.Column(db.Integer, db.ForeignKey("units.id", ondelete="CASCADE"), nullable=False, index=True)
    contact_type = db.Column(db.String(30), nullable=False)  # Owner or Resident
    full_name = db.Column(db.String(160), nullable=False)
    phone = db.Column(db.String(40), index=True)
    email = db.Column(db.String(255))
    document_number = db.Column(db.String(80), index=True)
    is_primary = db.Column(db.Boolean, default=False, nullable=False)
    start_date = db.Column(db.Date)
    end_date = db.Column(db.Date)
    unit = db.relationship("Unit", back_populates="contacts")


class UnitEvent(db.Model):
    __tablename__ = "unit_events"
    id = db.Column(db.Integer, primary_key=True)
    unit_id = db.Column(db.Integer, db.ForeignKey("units.id", ondelete="CASCADE"), nullable=False, index=True)
    event_type = db.Column(db.String(60), nullable=False)
    title = db.Column(db.String(160), nullable=False)
    description = db.Column(db.Text)
    occurred_at = db.Column(db.DateTime(timezone=True), default=utcnow, nullable=False, index=True)
    created_by_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    unit = db.relationship("Unit", back_populates="events")
    created_by = db.relationship("User")


class Document(TimestampMixin, db.Model):
    __tablename__ = "documents"
    id = db.Column(db.Integer, primary_key=True)
    unit_id = db.Column(db.Integer, db.ForeignKey("units.id", ondelete="CASCADE"), nullable=False, index=True)
    category = db.Column(db.String(60), nullable=False)
    title = db.Column(db.String(180), nullable=False)
    stored_name = db.Column(db.String(255), nullable=False)
    original_name = db.Column(db.String(255), nullable=False)
    mime_type = db.Column(db.String(120))
    size_bytes = db.Column(db.Integer)
    version = db.Column(db.Integer, default=1, nullable=False)
    uploaded_by_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    unit = db.relationship("Unit", back_populates="documents")
    uploaded_by = db.relationship("User")


class SecurityStaff(TimestampMixin, db.Model):
    __tablename__ = "security_staff"
    id = db.Column(db.Integer, primary_key=True)
    employee_number = db.Column(db.String(50), unique=True, nullable=False, index=True)
    full_name = db.Column(db.String(160), nullable=False, index=True)
    provider = db.Column(db.String(120), default="Internal Security")
    phone = db.Column(db.String(40))
    role_title = db.Column(db.String(80), default="Security Officer")
    shift = db.Column(db.String(40), default="Morning")
    gate_assignment = db.Column(db.String(80))
    zone_id = db.Column(db.Integer, db.ForeignKey("zones.id"))
    status = db.Column(db.String(30), default="Active", nullable=False)
    zone = db.relationship("Zone")


class Attendance(TimestampMixin, db.Model):
    __tablename__ = "attendance"
    id = db.Column(db.Integer, primary_key=True)
    staff_id = db.Column(db.Integer, db.ForeignKey("security_staff.id"), nullable=False, index=True)
    attendance_date = db.Column(db.Date, default=date.today, nullable=False, index=True)
    roll_call = db.Column(db.String(20), default="Morning", nullable=False)
    status = db.Column(db.String(30), default="Present", nullable=False)
    check_in_at = db.Column(db.Time)
    notes = db.Column(db.String(250))
    recorded_by_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    staff = db.relationship("SecurityStaff", lazy="joined")
    recorded_by = db.relationship("User")
    __table_args__ = (db.UniqueConstraint("staff_id", "attendance_date", "roll_call", name="uq_staff_rollcall"),)


class MaintenanceRequest(TimestampMixin, db.Model):
    __tablename__ = "maintenance_requests"
    id = db.Column(db.Integer, primary_key=True)
    unit_id = db.Column(db.Integer, db.ForeignKey("units.id"), nullable=False, index=True)
    reference = db.Column(db.String(40), unique=True, nullable=False)
    title = db.Column(db.String(160), nullable=False)
    priority = db.Column(db.String(20), default="Normal")
    status = db.Column(db.String(30), default="Open")
    description = db.Column(db.Text)
    unit = db.relationship("Unit")


class Violation(TimestampMixin, db.Model):
    __tablename__ = "violations"
    id = db.Column(db.Integer, primary_key=True)
    unit_id = db.Column(db.Integer, db.ForeignKey("units.id"), nullable=False, index=True)
    category = db.Column(db.String(80), nullable=False)
    severity = db.Column(db.String(20), default="Medium")
    status = db.Column(db.String(30), default="Open")
    description = db.Column(db.Text)
    unit = db.relationship("Unit")


class Notification(TimestampMixin, db.Model):
    __tablename__ = "notifications"
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(160), nullable=False)
    message = db.Column(db.String(300), nullable=False)
    category = db.Column(db.String(40), default="System")
    severity = db.Column(db.String(20), default="Info")
    is_read = db.Column(db.Boolean, default=False, nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    unit_id = db.Column(db.Integer, db.ForeignKey("units.id"), nullable=True)


class AuditLog(db.Model):
    __tablename__ = "audit_logs"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True, index=True)
    action = db.Column(db.String(80), nullable=False, index=True)
    entity_type = db.Column(db.String(80), nullable=False)
    entity_id = db.Column(db.String(80))
    summary = db.Column(db.String(300))
    ip_address = db.Column(db.String(64))
    occurred_at = db.Column(db.DateTime(timezone=True), default=utcnow, nullable=False, index=True)
    user = db.relationship("User")


class ImportJob(db.Model):
    __tablename__ = "import_jobs"
    id = db.Column(db.Integer, primary_key=True)
    filename = db.Column(db.String(255), nullable=False)
    status = db.Column(db.String(30), default="Completed", nullable=False)
    inserted_count = db.Column(db.Integer, default=0)
    updated_count = db.Column(db.Integer, default=0)
    skipped_count = db.Column(db.Integer, default=0)
    error_count = db.Column(db.Integer, default=0)
    imported_by_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow, nullable=False)
    imported_by = db.relationship("User")
