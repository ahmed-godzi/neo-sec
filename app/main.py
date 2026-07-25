import csv
import io
import json
import mimetypes
import re
from datetime import date, datetime
from pathlib import Path
from uuid import uuid4

from flask import (
    Blueprint, Response, abort, current_app, flash, jsonify, redirect, render_template,
    request, send_from_directory, session, url_for,
)
from flask_login import current_user, login_required
from openpyxl import Workbook, load_workbook
from sqlalchemy import func, or_
from werkzeug.utils import secure_filename

from .extensions import db
from .models import (
    Attendance, AuditLog, Building, BuildingAsset, CommunityCase, DailyOperationalSnapshot,
    Document, FinishingPermit, ImportJob, Notification, Permission, ProjectMilestone,
    Role, SecurityIncident, SecurityStaff, SecurityStrength, ServiceProvider, Unit,
    UnitContact, UnitEvent, User, Violation, VisitorRecord, Zone,
)
from .security import audit, permission_required


bp = Blueprint("main", __name__)
ALLOWED_EXTENSIONS = {"pdf", "png", "jpg", "jpeg", "doc", "docx", "xls", "xlsx"}


def parse_date(value):
    return datetime.strptime(value, "%Y-%m-%d").date() if value else None


def dashboard_counts():
    total = Unit.query.count()
    return {
        "total": total,
        "built": Unit.query.filter(Unit.construction_percentage == 100).count(),
        "construction": Unit.query.filter(Unit.construction_percentage < 100).count(),
        "ready": Unit.query.filter_by(handover_status="Ready for Handover").count(),
        "handed_over": Unit.query.filter_by(handover_status="Handed Over").count(),
        "occupied": Unit.query.filter_by(occupancy_status="Occupied").count(),
        "vacant": Unit.query.filter_by(occupancy_status="Vacant").count(),
        "maintenance": Unit.query.filter(Unit.maintenance_status != "No Open Work").count(),
        "violations": db.session.query(func.count(func.distinct(Violation.unit_id))).filter(Violation.status == "Open").scalar() or 0,
    }


@bp.route("/")
@login_required
@permission_required("dashboard.view")
def dashboard():
    counts = dashboard_counts()
    zone_rows = db.session.query(Zone.name, func.count(Unit.id)).outerjoin(Unit).group_by(Zone.id).all()
    construction_rows = db.session.query(Unit.construction_status, func.count(Unit.id)).group_by(Unit.construction_status).all()
    recent_events = UnitEvent.query.order_by(UnitEvent.occurred_at.desc()).limit(7).all()
    notifications = Notification.query.filter(or_(Notification.user_id.is_(None), Notification.user_id == current_user.id)).order_by(Notification.created_at.desc()).limit(5).all()
    attendance = Attendance.query.filter_by(attendance_date=date.today()).all()
    latest_snapshot_date = db.session.query(func.max(DailyOperationalSnapshot.report_date)).scalar()
    operational = DailyOperationalSnapshot.query.filter_by(report_date=latest_snapshot_date, status="Approved").all() if latest_snapshot_date else []
    strength_shortage = db.session.query(func.sum(SecurityStrength.shortage)).filter_by(report_date=latest_snapshot_date).scalar() or 0
    return render_template("dashboard.html", counts=counts, zone_rows=zone_rows, construction_rows=construction_rows, recent_events=recent_events, notifications=notifications, attendance=attendance, operational=operational, latest_snapshot_date=latest_snapshot_date, strength_shortage=strength_shortage)


@bp.get("/api/dashboard")
@login_required
def dashboard_api():
    return jsonify(dashboard_counts())


@bp.route("/units")
@login_required
@permission_required("units.view")
def units():
    query = Unit.query
    q = request.args.get("q", "").strip()
    zone_id = request.args.get("zone", type=int)
    construction = request.args.get("construction", "")
    occupancy = request.args.get("occupancy", "")
    if q:
        like = f"%{q}%"
        query = query.outerjoin(UnitContact).outerjoin(Building).filter(or_(Unit.unit_number.ilike(like), Unit.raw_address.ilike(like), Unit.notes.ilike(like), UnitContact.full_name.ilike(like), UnitContact.phone.ilike(like), Building.code.ilike(like), Building.design_building.ilike(like)))
    if zone_id:
        query = query.filter(Unit.zone_id == zone_id)
    if construction:
        query = query.filter(Unit.construction_status == construction)
    if occupancy:
        query = query.filter(Unit.occupancy_status == occupancy)
    page = query.distinct().order_by(Unit.unit_number).paginate(page=request.args.get("page", 1, type=int), per_page=15, error_out=False)
    return render_template("units/list.html", page=page, zones=Zone.query.order_by(Zone.name).all(), q=q)


@bp.route("/units/new", methods=["GET", "POST"])
@login_required
@permission_required("units.create")
def unit_new():
    if request.method == "POST":
        unit = Unit()
        if save_unit_form(unit):
            audit("create", "unit", unit.id, f"Created {unit.unit_number}")
            db.session.commit()
            flash(f"Unit {unit.unit_number} created.", "success")
            return redirect(url_for("main.unit_detail", unit_id=unit.id))
    return render_template("units/form.html", unit=None, zones=Zone.query.order_by(Zone.name).all(), buildings=Building.query.order_by(Building.name).all())


@bp.route("/units/<int:unit_id>")
@login_required
@permission_required("units.view")
def unit_detail(unit_id):
    unit = db.get_or_404(Unit, unit_id)
    return render_template("units/detail.html", unit=unit, providers=ServiceProvider.query.filter_by(status="Active").order_by(ServiceProvider.name).all())


@bp.route("/units/<int:unit_id>/edit", methods=["GET", "POST"])
@login_required
@permission_required("units.edit")
def unit_edit(unit_id):
    unit = db.get_or_404(Unit, unit_id)
    if request.method == "POST" and save_unit_form(unit):
        audit("update", "unit", unit.id, f"Updated {unit.unit_number}")
        db.session.add(UnitEvent(unit=unit, event_type="Unit", title="Unit record updated", description="Profile and status information updated", created_by_id=current_user.id))
        db.session.commit()
        flash("Unit information updated.", "success")
        return redirect(url_for("main.unit_detail", unit_id=unit.id))
    return render_template("units/form.html", unit=unit, zones=Zone.query.order_by(Zone.name).all(), buildings=Building.query.order_by(Building.name).all())


def save_unit_form(unit):
    unit_number = request.form.get("unit_number", "").strip().upper()
    zone_id = request.form.get("zone_id", type=int)
    if not unit_number or not zone_id:
        flash("Unit number and zone are required.", "danger")
        return False
    building_id = request.form.get("building_id", type=int)
    if not building_id:
        flash("Building is required because unit numbers repeat across buildings.", "danger")
        return False
    duplicate = Unit.query.filter_by(building_id=building_id, unit_number=unit_number).filter(Unit.id != unit.id).first()
    if duplicate:
        flash("This unit number already exists in the selected zone.", "danger")
        return False
    unit.unit_number = unit_number
    unit.zone_id = zone_id
    unit.building_id = building_id
    unit.floor = request.form.get("floor", "").strip()
    unit.unit_type = request.form.get("unit_type", "Residential")
    unit.area_sqm = request.form.get("area_sqm", type=float)
    unit.garden_area_sqm = request.form.get("garden_area_sqm", type=float)
    unit.parking_status = request.form.get("parking_status", "Not recorded")
    unit.raw_address = request.form.get("raw_address", "").strip()
    unit.electricity_meter = bool(request.form.get("electricity_meter"))
    unit.water_meter = bool(request.form.get("water_meter"))
    unit.construction_status = request.form.get("construction_status", "Under Construction")
    unit.construction_percentage = max(0, min(100, request.form.get("construction_percentage", 0, type=int)))
    unit.handover_status = request.form.get("handover_status", "Not Ready")
    unit.handover_date = parse_date(request.form.get("handover_date"))
    unit.occupancy_status = request.form.get("occupancy_status", "Vacant")
    unit.security_status = request.form.get("security_status", "Clear")
    unit.maintenance_status = request.form.get("maintenance_status", "No Open Work")
    unit.notes = request.form.get("notes", "").strip()
    db.session.add(unit)
    db.session.flush()
    return True


@bp.post("/units/<int:unit_id>/contacts")
@login_required
@permission_required("units.edit")
def contact_add(unit_id):
    unit = db.get_or_404(Unit, unit_id)
    full_name = request.form.get("full_name", "").strip()
    if not full_name:
        flash("Contact name is required.", "danger")
    else:
        contact = UnitContact(unit=unit, contact_type=request.form.get("contact_type", "Owner"), full_name=full_name, phone=request.form.get("phone"), email=request.form.get("email"), document_number=request.form.get("document_number"), is_primary=bool(request.form.get("is_primary")))
        db.session.add(contact)
        db.session.add(UnitEvent(unit=unit, event_type="Community", title=f"{contact.contact_type} added", description=contact.full_name, created_by_id=current_user.id))
        audit("create", "unit_contact", summary=f"Added {full_name} to {unit.unit_number}")
        db.session.commit()
        flash("Contact added.", "success")
    return redirect(url_for("main.unit_detail", unit_id=unit.id) + "#contacts")


@bp.post("/units/<int:unit_id>/documents")
@login_required
@permission_required("documents.manage")
def document_upload(unit_id):
    unit = db.get_or_404(Unit, unit_id)
    file = request.files.get("file")
    if not file or not file.filename:
        flash("Choose a file to upload.", "danger")
        return redirect(url_for("main.unit_detail", unit_id=unit.id) + "#documents")
    extension = file.filename.rsplit(".", 1)[-1].lower() if "." in file.filename else ""
    if extension not in ALLOWED_EXTENSIONS:
        flash("Unsupported file type.", "danger")
        return redirect(url_for("main.unit_detail", unit_id=unit.id) + "#documents")
    original = secure_filename(file.filename)
    stored = f"{uuid4().hex}.{extension}"
    target = Path(current_app.config["UPLOAD_FOLDER"]) / stored
    file.save(target)
    document = Document(unit=unit, category=request.form.get("category", "Additional Document"), title=request.form.get("title", "").strip() or original, stored_name=stored, original_name=original, mime_type=mimetypes.guess_type(original)[0], size_bytes=target.stat().st_size, uploaded_by_id=current_user.id)
    db.session.add(document)
    db.session.add(UnitEvent(unit=unit, event_type="Document", title="Document uploaded", description=document.title, created_by_id=current_user.id))
    audit("upload", "document", summary=f"Uploaded {original} to {unit.unit_number}")
    db.session.commit()
    flash("Document uploaded securely.", "success")
    return redirect(url_for("main.unit_detail", unit_id=unit.id) + "#documents")


@bp.get("/documents/<int:document_id>/download")
@login_required
@permission_required("units.view")
def document_download(document_id):
    document = db.get_or_404(Document, document_id)
    return send_from_directory(current_app.config["UPLOAD_FOLDER"], document.stored_name, as_attachment=True, download_name=document.original_name)


@bp.route("/security", methods=["GET", "POST"])
@login_required
@permission_required("security.view")
def security_center():
    selected_date = parse_date(request.args.get("date")) or date.today()
    if request.method == "POST":
        if not current_user.can("security.manage"):
            abort(403)
        staff_id = request.form.get("staff_id", type=int)
        roll_call = request.form.get("roll_call", "Morning")
        record = Attendance.query.filter_by(staff_id=staff_id, attendance_date=selected_date, roll_call=roll_call).first()
        if not record:
            record = Attendance(staff_id=staff_id, attendance_date=selected_date, roll_call=roll_call, recorded_by_id=current_user.id)
        record.status = request.form.get("status", "Present")
        record.notes = request.form.get("notes", "")
        db.session.add(record)
        audit("record", "attendance", staff_id, f"{roll_call}: {record.status}")
        db.session.commit()
        flash("Attendance recorded.", "success")
        return redirect(url_for("main.security_center", date=selected_date.isoformat()))
    staff = SecurityStaff.query.filter_by(status="Active").order_by(SecurityStaff.shift, SecurityStaff.full_name).all()
    records = Attendance.query.filter_by(attendance_date=selected_date).all()
    record_map = {(r.staff_id, r.roll_call): r for r in records}
    return render_template("security/index.html", staff=staff, records=records, record_map=record_map, selected_date=selected_date)


@bp.route("/imports", methods=["GET", "POST"])
@login_required
@permission_required("imports.manage")
def imports():
    preview = session.get("import_preview")
    if request.method == "POST":
        file = request.files.get("file")
        if not file or not file.filename:
            flash("Choose an Excel or CSV file.", "danger")
        else:
            try:
                rows = read_import_rows(file)
                default_zone = request.form.get("default_zone", "").strip()
                if default_zone:
                    for row in rows:
                        row.setdefault("Zone", default_zone)
                normalized, errors = validate_import_rows(rows)
                session["import_preview"] = {"filename": secure_filename(file.filename), "rows": normalized, "errors": errors}
                flash(f"Preview prepared: {len(normalized)} valid rows and {len(errors)} issues.", "success" if not errors else "warning")
                return redirect(url_for("main.imports"))
            except Exception as exc:
                flash(f"Could not read the file: {exc}", "danger")
    return render_template("imports/index.html", preview=preview, jobs=ImportJob.query.order_by(ImportJob.created_at.desc()).limit(10).all(), zones=Zone.query.order_by(Zone.name).all())


def read_import_rows(file):
    extension = file.filename.rsplit(".", 1)[-1].lower()
    if extension == "csv":
        content = file.stream.read().decode("utf-8-sig")
        return list(csv.DictReader(io.StringIO(content)))
    if extension == "xlsx":
        workbook = load_workbook(file.stream, read_only=True, data_only=True)
        sheet = workbook.active
        values = list(sheet.iter_rows(values_only=True))
        if not values:
            return []
        first = values[0]
        headers = [str(value).strip() if value is not None else "" for value in first]
        known = {"unit number", "unit_number", "zone", "owner name", "owner_name", "building"}
        if not any(h.lower() in known for h in headers) and len(first) >= 2:
            # Legacy owner/address sheets have no header row. Preserve both values.
            return [{"Owner Name": row[0], "Raw Address": row[1]} for row in values if len(row) >= 2 and any(value is not None for value in row)]
        return [dict(zip(headers, row)) for row in values[1:] if any(value is not None for value in row)]
    raise ValueError("Only .xlsx and .csv files are supported")


def validate_import_rows(rows):
    aliases = {
        "unit_number": ["unit_number", "unit number", "unit", "number"],
        "zone": ["zone", "zone_code", "zone code"],
        "building": ["building", "building_code", "building code"],
        "design_building": ["design_building", "design building", "building design"],
        "raw_address": ["raw_address", "raw address", "address", "unit address"],
        "owner_name": ["owner_name", "owner name", "owner"],
        "phone": ["phone", "phone number", "mobile"],
        "construction_status": ["construction_status", "construction status", "stage"],
        "construction_percentage": ["construction_percentage", "construction percentage", "progress"],
        "handover_status": ["handover_status", "handover status"],
        "occupancy_status": ["occupancy_status", "occupancy status", "occupancy"],
    }
    normalized, errors = [], []
    for row_number, row in enumerate(rows, 2):
        lower = {str(k).strip().lower(): v for k, v in row.items()}
        data = {}
        for target, names in aliases.items():
            data[target] = next((lower[name] for name in names if name in lower and lower[name] is not None), "")
        data = {k: str(v).strip() for k, v in data.items()}
        if data["raw_address"] and not data["unit_number"]:
            parsed = parse_legacy_address(data["raw_address"])
            data.update({key: value for key, value in parsed.items() if value})
        if not data["unit_number"] or not data["zone"]:
            errors.append({"row": row_number, "error": "Unit Number and Zone are required; choose a default zone for legacy files"})
            continue
        zone = Zone.query.filter(func.lower(Zone.code) == data["zone"].lower()).first()
        building = None
        if zone and data["building"]:
            building = Building.query.filter_by(zone_id=zone.id, code=data["building"]).filter(func.lower(Building.design_building) == data["design_building"].lower()).first()
        existing = Unit.query.filter_by(building_id=building.id, unit_number=data["unit_number"].upper()).first() if building else None
        data["action"] = "Update" if existing else "Insert"
        data["row"] = row_number
        normalized.append(data)
    return normalized, errors


def parse_legacy_address(raw):
    """Parse `53 - 141 A/142 A/105 - Neopolis` without losing source text."""
    parts = [part.strip() for part in re.split(r"\s+-\s+", raw) if part.strip()]
    if len(parts) < 2:
        return {}
    building_match = re.match(r"^(\d+)\s*(.*)$", parts[1])
    return {
        "unit_number": parts[0],
        "building": building_match.group(1) if building_match else "",
        "design_building": building_match.group(2).strip() if building_match else "",
        "raw_address": raw,
    }


@bp.post("/imports/confirm")
@login_required
@permission_required("imports.manage")
def import_confirm():
    preview = session.get("import_preview")
    if not preview:
        flash("No import preview is available.", "danger")
        return redirect(url_for("main.imports"))
    inserted = updated = skipped = 0
    for data in preview["rows"]:
        zone = Zone.query.filter(func.lower(Zone.code) == data["zone"].lower()).first()
        if not zone:
            skipped += 1
            continue
        building = None
        if data["building"]:
            building = Building.query.filter_by(zone_id=zone.id, code=data["building"], design_building=data["design_building"]).first()
            if not building:
                building = Building(zone=zone, code=data["building"], name=f"Building {data['building']}", design_building=data["design_building"])
                db.session.add(building)
                db.session.flush()
        unit = Unit.query.filter_by(building_id=building.id, unit_number=data["unit_number"].upper()).first() if building else None
        if unit:
            updated += 1
        else:
            unit = Unit(zone=zone, unit_number=data["unit_number"].upper())
            db.session.add(unit)
            db.session.flush()
            inserted += 1
        unit.building = building or unit.building
        unit.raw_address = data["raw_address"] or unit.raw_address
        unit.construction_status = data["construction_status"] or unit.construction_status
        if data["construction_percentage"]:
            try:
                unit.construction_percentage = max(0, min(100, int(float(data["construction_percentage"]))))
            except ValueError:
                pass
        unit.handover_status = data["handover_status"] or unit.handover_status
        unit.occupancy_status = data["occupancy_status"] or unit.occupancy_status
        if data["owner_name"] and not any(c.full_name.lower() == data["owner_name"].lower() for c in unit.contacts):
            db.session.add(UnitContact(unit=unit, contact_type="Owner", full_name=data["owner_name"], phone=data["phone"], is_primary=True))
    job = ImportJob(filename=preview["filename"], inserted_count=inserted, updated_count=updated, skipped_count=skipped, error_count=len(preview["errors"]), imported_by_id=current_user.id)
    db.session.add(job)
    audit("import", "units", summary=f"{inserted} inserted, {updated} updated")
    db.session.commit()
    session.pop("import_preview", None)
    flash(f"Import complete: {inserted} inserted, {updated} updated, {skipped} skipped.", "success")
    return redirect(url_for("main.imports"))


@bp.get("/imports/template")
@login_required
def import_template():
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Units"
    sheet.append(["Unit Number", "Zone", "Building", "Design Building", "Raw Address", "Owner Name", "Phone", "Construction Status", "Construction Percentage", "Handover Status", "Occupancy Status"])
    sheet.append(["53", "E", "141", "A/142 A/105", "53 - 141 A/142 A/105 - Neopolis", "Example Owner", "01000000000", "Finishing", 85, "Ready for Handover", "Vacant"])
    stream = io.BytesIO()
    workbook.save(stream)
    stream.seek(0)
    return Response(stream.getvalue(), mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers={"Content-Disposition": "attachment; filename=neo_sec_unit_import_template.xlsx"})


@bp.route("/reports")
@login_required
@permission_required("reports.view")
def reports():
    return render_template("reports/index.html", counts=dashboard_counts(), zones=Zone.query.order_by(Zone.name).all())


@bp.get("/reports/units.csv")
@login_required
@permission_required("reports.view")
def units_csv():
    stream = io.StringIO()
    writer = csv.writer(stream)
    writer.writerow(["Unit Number", "Zone", "Building", "Construction", "Progress", "Handover", "Occupancy", "Security", "Maintenance", "Owner"])
    for unit in Unit.query.order_by(Unit.unit_number):
        owner = next((c.full_name for c in unit.contacts if c.contact_type == "Owner"), "")
        writer.writerow([unit.unit_number, unit.zone.code, unit.building.code if unit.building else "", unit.construction_status, unit.construction_percentage, unit.handover_status, unit.occupancy_status, unit.security_status, unit.maintenance_status, owner])
    return Response(stream.getvalue(), mimetype="text/csv", headers={"Content-Disposition": "attachment; filename=neo_sec_units.csv"})


@bp.route("/analytics")
@login_required
@permission_required("analytics.view")
def analytics():
    rows = DailyOperationalSnapshot.query.filter_by(status="Approved").order_by(DailyOperationalSnapshot.report_date).all()
    dates = sorted({row.report_date for row in rows})
    latest = dates[-1] if dates else None
    latest_rows = [row for row in rows if row.report_date == latest]
    totals = {field: sum(getattr(row, field) for row in latest_rows) for field in (
        "total_units", "handed_over", "finishing_permits", "finishing_started", "occupied_units",
        "electricity_meters", "visitor_cars", "finishing_completed",
    )}
    strength = SecurityStrength.query.filter_by(report_date=latest).all() if latest else []
    return render_template("analytics/index.html", rows=rows, dates=dates, latest=latest, latest_rows=latest_rows, totals=totals, strength=strength)


@bp.route("/operations", methods=["GET", "POST"])
@login_required
@permission_required("operations.view")
def operations():
    selected = parse_date(request.args.get("date")) or date.today()
    if request.method == "POST":
        if not current_user.can("operations.manage"):
            abort(403)
        report_date = parse_date(request.form.get("report_date")) or selected
        if request.form.get("entry_type") == "strength":
            required = max(0, request.form.get("required_strength", 0, type=int))
            present = max(0, request.form.get("present_strength", 0, type=int))
            shortage = max(0, request.form.get("shortage", 0, type=int))
            if required != present + shortage:
                flash("Validation rule: required strength must equal present plus shortage.", "danger")
                return redirect(url_for("main.operations", date=report_date.isoformat()))
            record = SecurityStrength(report_date=report_date, provider=request.form.get("provider", "").strip(), shift=request.form.get("shift"), sector=request.form.get("sector"), role_title=request.form.get("role_title"), assignment=request.form.get("assignment"), required_strength=required, present_strength=present, shortage=shortage, leave_count=max(0, request.form.get("leave_count", 0, type=int)), mission_count=max(0, request.form.get("mission_count", 0, type=int)), entered_by_id=current_user.id)
            db.session.add(record)
            audit("create", "security_strength", summary=f"{record.provider} · {record.shift}")
        else:
            zone = db.get_or_404(Zone, request.form.get("zone_id", type=int))
            existing = DailyOperationalSnapshot.query.filter_by(report_date=report_date, zone_id=zone.id, status="Approved").order_by(DailyOperationalSnapshot.version.desc()).first()
            if existing:
                existing.status = "Superseded"
            record = DailyOperationalSnapshot(report_date=report_date, zone=zone, version=(existing.version + 1 if existing else 1), supersedes_id=(existing.id if existing else None), entered_by_id=current_user.id)
            for field in ("total_units", "handed_over", "finishing_permits", "finishing_started", "occupied_units", "electricity_meters", "water_meters", "client_cars", "visitor_cars", "rental_units", "finishing_completed"):
                setattr(record, field, max(0, request.form.get(field, 0, type=int)))
            if record.finishing_completed > record.finishing_permits or record.occupied_units > record.handed_over:
                flash("Validation failed: completed finishing cannot exceed permits, and occupied units cannot exceed handed-over units.", "danger")
                return redirect(url_for("main.operations", date=report_date.isoformat()))
            db.session.add(record)
            audit("create", "daily_snapshot", summary=f"{zone.name} · v{record.version}")
        db.session.commit()
        flash("Daily operational data validated and saved.", "success")
        return redirect(url_for("main.operations", date=report_date.isoformat()))
    snapshots = DailyOperationalSnapshot.query.filter_by(report_date=selected, status="Approved").all()
    strength = SecurityStrength.query.filter_by(report_date=selected).order_by(SecurityStrength.provider, SecurityStrength.shift).all()
    return render_template("operations/index.html", selected=selected, snapshots=snapshots, strength=strength, zones=Zone.query.order_by(Zone.name).all())


@bp.route("/projects")
@login_required
@permission_required("projects.view")
def projects():
    milestones = ProjectMilestone.query.order_by(ProjectMilestone.target_date).all()
    return render_template("projects/index.html", zones=Zone.query.order_by(Zone.name).all(), milestones=milestones)


@bp.route("/community", methods=["GET", "POST"])
@login_required
@permission_required("community.view")
def community():
    if request.method == "POST":
        if not current_user.can("community.manage"):
            abort(403)
        unit = db.get_or_404(Unit, request.form.get("unit_id", type=int))
        if request.form.get("entry_type") == "visitor":
            record = VisitorRecord(unit=unit, visitor_name=request.form.get("visitor_name"), phone=request.form.get("phone"), vehicle_number=request.form.get("vehicle_number"), visit_date=parse_date(request.form.get("visit_date")) or date.today())
            db.session.add(record)
        else:
            record = CommunityCase(reference=f"COM-{uuid4().hex[:8].upper()}", unit=unit, case_type=request.form.get("case_type"), subject=request.form.get("subject"), description=request.form.get("description"), priority=request.form.get("priority", "Normal"))
            db.session.add(record)
        audit("create", "community", summary=f"Unit {unit.unit_number}")
        db.session.commit()
        flash("Community record created.", "success")
        return redirect(url_for("main.community"))
    return render_template("community/index.html", cases=CommunityCase.query.order_by(CommunityCase.created_at.desc()).limit(25).all(), visitors=VisitorRecord.query.order_by(VisitorRecord.visit_date.desc()).limit(25).all(), units=Unit.query.order_by(Unit.unit_number).all())


@bp.route("/documents")
@login_required
@permission_required("documents.view")
def documents_center():
    q = request.args.get("q", "").strip()
    query = Document.query.join(Unit)
    if q:
        like = f"%{q}%"
        query = query.filter(or_(Document.title.ilike(like), Document.category.ilike(like), Unit.unit_number.ilike(like)))
    documents = query.order_by(Document.created_at.desc()).limit(100).all()
    return render_template("documents/index.html", documents=documents, q=q)


@bp.post("/units/<int:unit_id>/finishing-permits")
@login_required
@permission_required("units.edit")
def finishing_permit_add(unit_id):
    unit = db.get_or_404(Unit, unit_id)
    permit = FinishingPermit(unit=unit, permit_number=request.form.get("permit_number") or f"FIN-{uuid4().hex[:8].upper()}", status=request.form.get("status", "Draft"), provider_id=request.form.get("provider_id", type=int), valid_from=parse_date(request.form.get("valid_from")), valid_to=parse_date(request.form.get("valid_to")), contractor_name=request.form.get("contractor_name"), deposit_amount=request.form.get("deposit_amount", type=float), progress=max(0, min(100, request.form.get("progress", 0, type=int))))
    db.session.add(permit)
    db.session.add(UnitEvent(unit=unit, event_type="Finishing", title="Finishing permit created", description=permit.permit_number, created_by_id=current_user.id))
    audit("create", "finishing_permit", summary=permit.permit_number)
    db.session.commit()
    flash("Finishing permit created.", "success")
    return redirect(url_for("main.unit_detail", unit_id=unit.id))


@bp.route("/admin", methods=["GET", "POST"])
@login_required
@permission_required("admin.manage")
def admin():
    if request.method == "POST":
        username = request.form.get("username", "").strip().lower()
        email = request.form.get("email", "").strip().lower()
        if User.query.filter(or_(User.username == username, User.email == email)).first():
            flash("Username or email already exists.", "danger")
        else:
            user = User(username=username, email=email, full_name=request.form.get("full_name", "").strip(), role_id=request.form.get("role_id", type=int))
            user.set_password(request.form.get("password", ""))
            db.session.add(user)
            audit("create", "user", summary=f"Created {username}")
            db.session.commit()
            flash("User created.", "success")
            return redirect(url_for("main.admin"))
    return render_template("admin/index.html", users=User.query.order_by(User.full_name).all(), roles=Role.query.order_by(Role.name).all(), audit_logs=AuditLog.query.order_by(AuditLog.occurred_at.desc()).limit(20).all())


@bp.post("/notifications/<int:notification_id>/read")
@login_required
def notification_read(notification_id):
    notification = db.get_or_404(Notification, notification_id)
    if notification.user_id not in (None, current_user.id):
        abort(403)
    notification.is_read = True
    db.session.commit()
    return redirect(request.referrer or url_for("main.dashboard"))


@bp.get("/manifest.webmanifest")
def manifest():
    return current_app.send_static_file("manifest.webmanifest")


@bp.get("/service-worker.js")
def service_worker():
    response = current_app.send_static_file("service-worker.js")
    response.headers["Service-Worker-Allowed"] = "/"
    return response
