
from datetime import date, datetime, timedelta
import base64
import binascii
import os
import re

import plotly.graph_objects as go
from dash import Dash, Input, Output, State, ctx, dcc, html, no_update
from flask import Flask, jsonify, redirect, request, render_template_string, url_for
from flask_login import LoginManager, current_user, login_user, logout_user
from sqlalchemy import func, inspect, text
from sqlalchemy.exc import SQLAlchemyError
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash

from attendance_export import build_attendance_workbook
from config import Config
from extensions import db

# Import models so SQLAlchemy registers all tables
from models import (
    User,
    Employee,
    Attendance,
    UploadHistory,
    ImportErrorLog,
    EmployeeMasterUpload,
)
from workbook_import import WorkbookImportError, import_attendance_workbook
from master_import import import_employee_master, is_employee_master_workbook

app = Flask(__name__)
app.config.from_object(Config)
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)
if os.getenv("APP_ENV", "development").lower() == "production":
    if not app.config.get("SECRET_KEY") or len(app.config["SECRET_KEY"]) < 32:
        raise RuntimeError("Production requires a SECRET_KEY with at least 32 characters.")

# Initialize database
db.init_app(app)
login_manager = LoginManager(app)
login_manager.login_view = "login"


@login_manager.user_loader
def load_user(user_id):
    try:
        return db.session.get(User, int(user_id))
    except (TypeError, ValueError):
        return None


@app.after_request
def add_security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    if app.config.get("SESSION_COOKIE_SECURE"):
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    return response


@app.before_request
def require_dashboard_login():
    protected = request.path.startswith(("/dashboard", "/api/", "/db-check", "/admin", "/portal"))
    if protected and not current_user.is_authenticated:
        if request.path.startswith("/api/"):
            return jsonify({"error": "Login required."}), 401
        return redirect("/login")
    if request.path.startswith("/admin") and current_user.is_authenticated and current_user.role != "ADMIN":
        return redirect("/portal")


@app.get("/health")
def health_check():
    return {"status": "ok"}, 200


@app.route("/login", methods=["GET", "POST"])
def login():
    error = ""
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        user = User.query.filter_by(username=username, is_active=True).first()
        if user and check_password_hash(user.password_hash, password):
            login_user(user, remember=True, fresh=True)
            return redirect("/admin" if user.role == "ADMIN" else "/portal")
        error = "Username or password is incorrect."
    return render_template_string("""
        <!doctype html><html lang="en"><head><meta charset="utf-8">
        <meta name="viewport" content="width=device-width,initial-scale=1">
        <title>Attendance Dashboard Login</title>
        <style>
          *{box-sizing:border-box}body{margin:0;min-height:100vh;display:grid;place-items:center;
          background:#f2f6f4;color:#203b38;font:15px Segoe UI,Arial,sans-serif}
          main{width:min(420px,calc(100% - 32px));padding:34px;background:#fff;border:1px solid #dfe8e4;
          border-radius:16px;box-shadow:0 18px 50px #193f3512}h1{margin:0 0 8px;font-size:24px}
          p{margin:0 0 24px;color:#71817c;font-size:13px}label{display:block;margin:16px 0 6px;font-size:12px;font-weight:650}
          input{width:100%;padding:12px;border:1px solid #ccd9d4;border-radius:8px;font:inherit}
          button{width:100%;margin-top:22px;padding:12px;border:0;border-radius:8px;background:#17695c;color:white;
          font-weight:700;cursor:pointer}.error{margin:14px 0 0;color:#b6383d;font-size:12px}
        </style></head><body><main><h1>Attendance Dashboard</h1>
        <p>Sign in to continue to your attendance portal.</p>
        <form method="post"><label for="username">Username</label>
        <input id="username" name="username" autocomplete="username" required autofocus>
        <label for="password">Password</label>
        <input id="password" name="password" type="password" autocomplete="current-password" required>
        <button type="submit">Sign in</button></form>
        {% if error %}<div class="error">{{ error }}</div>{% endif %}</main></body></html>
    """, error=error)


@app.route("/logout", methods=["POST"])
def logout():
    logout_user()
    return redirect("/")


@app.route("/")
def home():
    if current_user.is_authenticated:
        return redirect("/admin" if current_user.role == "ADMIN" else "/portal")
    return render_template_string("""
      <!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
      <title>Attendance portals</title><style>
      *{box-sizing:border-box}body{margin:0;background:#f2f6f4;color:#203b38;font:15px Segoe UI,Arial,sans-serif;min-height:100vh;display:grid;place-items:center}
      main{width:min(900px,calc(100% - 32px));padding:42px 0}h1{margin:0;font-size:32px}.sub{color:#71817c;margin:8px 0 30px}
      .grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:18px}.card{background:white;border:1px solid #dfe8e4;border-radius:16px;padding:25px;box-shadow:0 18px 50px #193f3512}
      h2{margin:0 0 8px;font-size:20px}.card p{color:#71817c;min-height:40px}.card a{display:inline-block;margin-top:8px;padding:11px 16px;background:#17695c;color:white;text-decoration:none;border-radius:8px;font-weight:700}
      </style></head><body><main><h1>Attendance Dashboard</h1><p class="sub">Choose the portal for your account.</p><section class="grid">
      <article class="card"><h2>User portal</h2><p>Open attendance reports, filters, and workbook uploads.</p><a href="/login">Sign in to user portal</a></article>
      <article class="card"><h2>Admin portal</h2><p>Manage user accounts and access to the attendance system.</p><a href="/login">Admin sign in</a></article>
      </section></main></body></html>
    """)


@app.route("/healthz")
def healthz_check():
    try:
        db.session.execute(text("SELECT 1"))
        return jsonify({"status": "ok"})
    except SQLAlchemyError:
        db.session.rollback()
        return jsonify({"status": "unavailable"}), 503


@app.route("/portal")
def user_portal():
    return render_template_string("""
      <!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
      <title>User portal</title><style>
      *{box-sizing:border-box}body{margin:0;background:#f2f6f4;color:#203b38;font:15px Segoe UI,Arial,sans-serif;min-height:100vh;display:grid;place-items:center}
      main{width:min(700px,calc(100% - 32px));padding:36px;background:white;border:1px solid #dfe8e4;border-radius:16px;box-shadow:0 18px 50px #193f3512}
      h1{margin:0 0 8px}.muted{color:#71817c}.actions{display:flex;gap:12px;flex-wrap:wrap;margin-top:26px}.actions a,.actions button{padding:11px 15px;border-radius:8px;border:1px solid #17695c;background:#17695c;color:white;text-decoration:none;font-weight:700;cursor:pointer}
      .actions .secondary{background:#fff;color:#17695c}.actions form{margin:0}
      </style></head><body><main><h1>User portal</h1><p>Welcome, {{ name }}. Open the dashboard to view attendance and upload approved workbook data.</p>
      <div class="actions"><a href="/dashboard/">Open attendance dashboard</a>{% if is_admin %}<a class="secondary" href="/admin">Admin portal</a>{% endif %}
      <form action="/logout" method="post"><button class="secondary" type="submit">Sign out</button></form></div></main></body></html>
    """, name=current_user.full_name, is_admin=current_user.role == "ADMIN")


@app.route("/admin", methods=["GET", "POST"])
def admin_portal():
    message = ""
    error = ""
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        full_name = (request.form.get("full_name") or "").strip()
        role = (request.form.get("role") or "HR").strip().upper()
        password = request.form.get("password") or ""
        if not username or not full_name or role not in {"ADMIN", "HR", "MANAGEMENT", "DIRECTOR"}:
            error = "Enter a username, full name, and valid role."
        elif len(password) < 12:
            error = "Password must be at least 12 characters."
        elif User.query.filter_by(username=username).first():
            error = "That username already exists."
        else:
            db.session.add(User(username=username, full_name=full_name, role=role,
                                password_hash=generate_password_hash(password), is_active=True))
            db.session.commit()
            message = f"Created {role} user {username}."

    users = User.query.order_by(User.created_at.desc(), User.username.asc()).all()
    return render_template_string("""
      <!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
      <title>Admin portal</title><style>
      *{box-sizing:border-box}body{margin:0;background:#f2f6f4;color:#203b38;font:14px Segoe UI,Arial,sans-serif;padding:28px}
      main{max-width:1050px;margin:auto}.head{display:flex;justify-content:space-between;align-items:center;gap:16px;flex-wrap:wrap}.head h1{margin:0}.muted{color:#71817c}
      .panel{margin-top:22px;padding:24px;background:#fff;border:1px solid #dfe8e4;border-radius:14px}.form-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:14px;align-items:end}
      label{display:block;margin-bottom:6px;font-size:12px;font-weight:700}input,select{width:100%;padding:11px;border:1px solid #ccd9d4;border-radius:8px;font:inherit}
      button,.link{padding:11px 15px;border:0;border-radius:8px;background:#17695c;color:white;text-decoration:none;font-weight:700;cursor:pointer}.actions{display:flex;gap:10px;align-items:center}
      table{width:100%;border-collapse:collapse;margin-top:12px}th,td{text-align:left;padding:12px 9px;border-bottom:1px solid #e5ece9}th{font-size:11px;color:#71817c;text-transform:uppercase}
      .status{font-weight:700}.ok{color:#16856b}.off{color:#b6383d}.notice{margin:12px 0;color:#17695c}.error{margin:12px 0;color:#b6383d}
      </style></head><body><main><div class="head"><div><h1>Admin portal</h1><p class="muted">Manage who can sign in to the attendance system.</p></div>
      <div class="actions"><a class="link" href="/portal">User portal</a><form action="/logout" method="post"><button type="submit">Sign out</button></form></div></div>
      <div style="margin-top:12px"><a class="link" href="/admin/data">Edit employee and attendance data</a></div>
      <section class="panel"><h2>Create a user</h2><p class="muted">Each user gets a separate username and password.</p>
      <form method="post"><div class="form-grid"><div><label for="username">Username</label><input id="username" name="username" required></div>
      <div><label for="full_name">Full name</label><input id="full_name" name="full_name" required></div>
      <div><label for="role">Role</label><select id="role" name="role"><option>HR</option><option>MANAGEMENT</option><option>DIRECTOR</option><option>ADMIN</option></select></div>
      <div><label for="password">Temporary password (12+ characters)</label><input id="password" name="password" type="password" minlength="12" required></div>
      <div><button type="submit">Create account</button></div></div></form>
      {% if message %}<p class="notice">{{ message }}</p>{% endif %}{% if error %}<p class="error">{{ error }}</p>{% endif %}</section>
      <section class="panel"><h2>Accounts</h2><table><thead><tr><th>Name</th><th>Username</th><th>Role</th><th>Status</th><th>Created</th><th>Access</th></tr></thead><tbody>
      {% for user in users %}<tr><td>{{ user.full_name }}</td><td>{{ user.username }}</td><td>{{ user.role }}</td><td class="status {{ 'ok' if user.is_active else 'off' }}">{{ 'Active' if user.is_active else 'Disabled' }}</td><td>{{ user.created_at.strftime('%Y-%m-%d') if user.created_at else '' }}</td>
      <td>{% if user.id != current_user.id %}<form action="/admin/users/{{ user.id }}/toggle" method="post"><button type="submit">{{ 'Disable' if user.is_active else 'Enable' }}</button></form>{% else %}Current account{% endif %}</td></tr>{% endfor %}
      </tbody></table></section></main></body></html>
    """, users=users, message=message, error=error)


@app.route("/admin/data", methods=["GET"])
def admin_data_editor():
    code = (request.args.get("code") or "").strip().upper()
    selected_day = (request.args.get("date") or "").strip()
    employee = Employee.query.filter(func.upper(Employee.employee_code) == code).first() if code else None
    records = []
    if employee:
        query = Attendance.query.filter_by(employee_id=employee.id)
        if selected_day:
            try:
                query = query.filter(Attendance.attendance_date == date.fromisoformat(selected_day))
            except ValueError:
                selected_day = ""
        records = query.order_by(Attendance.attendance_date.desc(), Attendance.id.desc()).limit(100).all()
    return render_template_string("""
      <!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
      <title>Admin data editor</title><style>
      *{box-sizing:border-box}body{margin:0;background:#f2f6f4;color:#203b38;font:14px Segoe UI,Arial,sans-serif;padding:26px}
      main{max-width:1200px;margin:auto}.head{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap}.panel{margin-top:18px;padding:22px;background:#fff;border:1px solid #dfe8e4;border-radius:14px}
      .muted{color:#71817c}label{display:block;margin:0 0 6px;font-size:12px;font-weight:700}input{padding:9px;border:1px solid #ccd9d4;border-radius:7px;font:inherit;min-width:120px}
      button,.link{padding:10px 14px;border:0;border-radius:7px;background:#17695c;color:#fff;text-decoration:none;font-weight:700;cursor:pointer}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px;align-items:end}
      .scroll{overflow:auto}table{width:100%;min-width:900px;border-collapse:collapse}th,td{text-align:left;vertical-align:top;padding:10px 8px;border-bottom:1px solid #e5ece9}th{font-size:11px;color:#71817c;text-transform:uppercase}
      .rowform{display:flex;gap:8px;align-items:center}.rowform input[name=reason]{min-width:180px}.notice{color:#17695c;font-weight:650}
      </style></head><body><main><div class="head"><div><h1>Admin data editor</h1><p class="muted">Correct employee master details and imported attendance rows.</p></div>
      <div><a class="link" href="/admin">Admin portal</a> <a class="link" href="/dashboard/">Dashboard</a></div></div>
      {% if message %}<p class="notice">{{ message }}</p>{% endif %}
      <section class="panel"><form method="get" class="grid"><div><label for="code">Employee code</label><input id="code" name="code" value="{{ code }}" required></div>
      <div><label for="date">Attendance date (optional)</label><input id="date" name="date" type="date" value="{{ selected_day }}"></div><div><button type="submit">Find records</button></div></form></section>
      {% if code and not employee %}<section class="panel">No employee found with code {{ code }}.</section>{% endif %}
      {% if employee %}<section class="panel"><h2>Employee master data · {{ employee.employee_code }}</h2>
      <form action="/admin/data/employee/{{ employee.id }}" method="post" class="grid">
      <div><label>Full name</label><input name="employee_name" value="{{ employee.employee_name }}" required></div>
      <div><label>Department</label><input name="department" value="{{ employee.department or '' }}"></div>
      <div><label>Plant / branch</label><input name="branch" value="{{ employee.branch or '' }}"></div>
      <div><label>Designation</label><input name="designation" value="{{ employee.designation or '' }}"></div>
      <div><label>Joining date</label><input name="joining_date" type="date" value="{{ employee.joining_date.isoformat() if employee.joining_date else '' }}"></div>
      <div><button type="submit">Save employee changes</button></div></form></section>
      <section class="panel"><h2>Attendance rows (latest 100)</h2><div class="scroll"><table><thead><tr><th>Date</th><th>Status</th><th>Shift start</th><th>Shift end</th><th>Actual in</th><th>Actual out</th><th>Reason</th><th>Save</th></tr></thead><tbody>
      {% for row in records %}<tr>
      <td><input form="edit-{{ row.id }}" name="attendance_date" type="date" value="{{ row.attendance_date.isoformat() }}" required></td>
      <td><input form="edit-{{ row.id }}" name="attendance_status" value="{{ row.attendance_status }}" maxlength="30" required></td>
      <td><input form="edit-{{ row.id }}" name="shift_start" type="time" value="{{ row.shift_start.strftime('%H:%M') if row.shift_start else '' }}"></td>
      <td><input form="edit-{{ row.id }}" name="shift_end" type="time" value="{{ row.shift_end.strftime('%H:%M') if row.shift_end else '' }}"></td>
      <td><input form="edit-{{ row.id }}" name="actual_in" type="time" value="{{ row.actual_in.strftime('%H:%M') if row.actual_in else '' }}"></td>
      <td><input form="edit-{{ row.id }}" name="actual_out" type="time" value="{{ row.actual_out.strftime('%H:%M') if row.actual_out else '' }}"></td>
      <td><input form="edit-{{ row.id }}" name="reason" value="{{ row.reason or '' }}"></td><td><form id="edit-{{ row.id }}" action="/admin/data/attendance/{{ row.id }}" method="post"><button type="submit">Save row</button></form></td></tr>{% endfor %}
      </tbody></table></div>{% if not records %}<p class="muted">No attendance rows match this employee and date.</p>{% endif %}</section>{% endif %}
      </main></body></html>
    """, code=code, selected_day=selected_day, employee=employee, records=records,
        message=request.args.get("message", ""))


@app.route("/admin/data/employee/<int:employee_id>", methods=["POST"])
def update_employee_master(employee_id):
    employee = db.session.get(Employee, employee_id)
    if employee is None:
        return "Employee not found.", 404
    name = (request.form.get("employee_name") or "").strip()
    if not name:
        return "Employee name is required.", 400
    joining_date = (request.form.get("joining_date") or "").strip()
    try:
        employee.joining_date = date.fromisoformat(joining_date) if joining_date else None
    except ValueError:
        return "Joining date must be a valid date.", 400
    employee.employee_name = name[:150]
    employee.department = (request.form.get("department") or "").strip()[:120] or None
    employee.branch = (request.form.get("branch") or "").strip()[:120] or None
    employee.designation = (request.form.get("designation") or "").strip()[:120] or None
    db.session.commit()
    return redirect(url_for("admin_data_editor", code=employee.employee_code, message="Employee details saved."))


@app.route("/admin/data/attendance/<int:attendance_id>", methods=["POST"])
def update_attendance_row(attendance_id):
    row = db.session.get(Attendance, attendance_id)
    if row is None:
        return "Attendance row not found.", 404
    status = (request.form.get("attendance_status") or "").strip()
    try:
        row.attendance_date = date.fromisoformat(request.form.get("attendance_date", ""))
        for field in ("shift_start", "shift_end", "actual_in", "actual_out"):
            raw = (request.form.get(field) or "").strip()
            setattr(row, field, datetime.strptime(raw, "%H:%M").time() if raw else None)
    except ValueError:
        return "Enter a valid date and times in 24-hour format.", 400
    if not status or len(status) > 30:
        return "Attendance status is required and must be 30 characters or fewer.", 400
    row.attendance_status = status
    row.reason = (request.form.get("reason") or "").strip() or None
    if row.shift_start and row.shift_end:
        shift_start = datetime.combine(row.attendance_date, row.shift_start)
        shift_end = datetime.combine(row.attendance_date, row.shift_end)
        if shift_end < shift_start:
            shift_end += timedelta(days=1)
        row.shift_minutes = int((shift_end - shift_start).total_seconds() // 60)
    if row.actual_in and row.actual_out:
        start = datetime.combine(row.attendance_date, row.actual_in)
        end = datetime.combine(row.attendance_date, row.actual_out)
        if end < start:
            end += timedelta(days=1)
        row.worked_minutes = int((end - start).total_seconds() // 60)
    else:
        row.worked_minutes = None
    db.session.commit()
    employee_code = row.employee.employee_code
    return redirect(url_for("admin_data_editor", code=employee_code, date=row.attendance_date.isoformat(), message="Attendance row saved."))


@app.route("/admin/users/<int:user_id>/toggle", methods=["POST"])
def toggle_user_access(user_id):
    user = db.session.get(User, user_id)
    if user is None:
        return "User not found.", 404
    if user.id == current_user.id:
        return "You cannot disable your own account.", 400
    if user.is_active and user.role == "ADMIN":
        active_admins = User.query.filter_by(role="ADMIN", is_active=True).count()
        if active_admins <= 1:
            return "Keep at least one active administrator account.", 400
    user.is_active = not user.is_active
    db.session.commit()
    return redirect("/admin")


@app.route("/db-check")
def db_check():
    try:
        result = db.session.execute(
            text("SELECT current_database(), current_user")
        ).fetchone()

        return jsonify({
            "status": "Connected Successfully",
            "database": result[0],
            "username": result[1]
        })

    except SQLAlchemyError:
        db.session.rollback()
        app.logger.exception("Database connection check failed")

        return jsonify({
            "status": "Connection Failed",
            "error": "The database connection could not be completed. Check the application logs for details."
        }), 500


STATUS_ALIASES = {
    "present": {"PRESENT", "P", "PR", "ON TIME", "LATE", "HALF DAY", "HALFDAY"},
    "absent": {"ABSENT", "A", "AB", "UNAUTHORIZED ABSENCE"},
    "leave": {
        "LEAVE", "L", "CL", "EL", "SL", "PL", "ML", "CASUAL LEAVE",
        "SICK LEAVE", "EARNED LEAVE", "PAID LEAVE", "ANNUAL LEAVE"
    },
    "unplanned": {
        "UNPLANNED", "UNPLANNED ABSENT", "UNPLANNED ABSENCE", "UA",
        "UNPLANNED LEAVE", "NO SHOW", "NO CALL NO SHOW", "NCNS"
    },
}


def classify_shift(value):
    """Return day/night from the scheduled start; missing starts stay unclassified."""
    if value is None:
        return None
    hour = value.hour if hasattr(value, "hour") else None
    if hour is None:
        return None
    return "night" if hour >= 18 or hour < 6 else "day"


def classify_status(value):
    raw = (value or "").strip().upper()
    if raw in {"", "-", "WO", "HO"}:
        return "off"
    normalized = re.sub(r"[^A-Z0-9]+", " ", (value or "").strip().upper()).strip()
    for category, aliases in STATUS_ALIASES.items():
        if normalized in aliases:
            return category
    if normalized in {"OD", "HF"}:
        return "present"
    if normalized in {"LWP", "COMP", "FH CL", "FH EL", "FH SL", "FH LWP", "FH COMP", "SH CL", "SH EL", "SH SL", "SH LWP", "SH COMP"}:
        return "leave"
    if "UNPLANNED" in normalized or normalized in {"NCNS", "NO SHOW"}:
        return "unplanned"
    if "LEAVE" in normalized:
        return "leave"
    if normalized.startswith("ABSENT") or normalized == "ABSENCE":
        return "absent"
    if normalized.startswith("PRESENT"):
        return "present"
    return None


def parse_date_arg(name):
    value = request.args.get(name)
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError as exc:
        raise ValueError(f"{name} must use YYYY-MM-DD format.") from exc


def month_bounds(value):
    start = value.replace(day=1)
    next_month = start.replace(year=start.year + 1, month=1) if start.month == 12 else start.replace(month=start.month + 1)
    return start, next_month - timedelta(days=1)


def load_dashboard_data(
    selected_date=None,
    start_date=None,
    end_date=None,
    department=None,
    plant=None,
    employee_code=None,
):
    if selected_date and (start_date or end_date):
        raise ValueError("Choose a single date or a date range, not both.")
    if bool(start_date) != bool(end_date):
        raise ValueError("Select both a start date and an end date.")

    if start_date and end_date:
        if start_date > end_date:
            raise ValueError("The start date must be on or before the end date.")
        if (end_date - start_date).days > 365:
            raise ValueError("Select a date range of 366 days or less.")
        period_start, period_end = start_date, end_date
        mode = "range"
    else:
        if selected_date is None:
            selected_date = db.session.query(func.max(Attendance.attendance_date)).scalar()
            selected_date = selected_date or date.today()
        period_start = period_end = selected_date
        mode = "single"

    department = selected_value(department, ALL_DEPARTMENTS)
    plant = selected_value(plant, ALL_PLANTS)
    employee_filter = [func.upper(Employee.status) == "ACTIVE"]
    if department:
        employee_filter.append(Employee.department == department)
    if plant:
        employee_filter.append(Employee.branch == plant)
    if employee_code:
        employee_filter.append(Employee.employee_code == employee_code)

    matching_employee_count = db.session.query(func.count(Employee.id)).filter(
        *employee_filter
    ).scalar() or 0
    latest_master_upload = EmployeeMasterUpload.query.order_by(
        EmployeeMasterUpload.processed_at.desc(), EmployeeMasterUpload.id.desc()
    ).first()
    if latest_master_upload and not any((department, plant, employee_code)):
        total_employee_count = latest_master_upload.rows_read or 0
        headcount_source = "uploaded employee master"
    else:
        total_employee_count = matching_employee_count
        headcount_source = "employee master records"

    attendance_rows = (
        db.session.query(
            Attendance.attendance_date,
            Attendance.employee_id,
            Attendance.attendance_status,
            Attendance.shift_start,
            Attendance.actual_in,
            Attendance.imported_at,
            Attendance.id,
            Employee.employee_code,
            Employee.employee_name,
            Employee.department,
            Employee.branch,
        )
        .join(Employee, Employee.id == Attendance.employee_id)
        .filter(
            Attendance.attendance_date >= period_start,
            Attendance.attendance_date <= period_end,
            *employee_filter,
        )
        .order_by(
            Attendance.attendance_date,
            Attendance.employee_id,
            Attendance.imported_at,
            Attendance.id,
        )
        .all()
    )

    # Latest imported row wins when an employee has duplicate rows for a day.
    employee_day_status = {}
    for row in attendance_rows:
        employee_day_status[(row.attendance_date, row.employee_id)] = (
            classify_status(row.attendance_status), classify_shift(row.shift_start), row.actual_in,
            row.employee_code, row.employee_name, row.department, row.branch,
        )

    categories = tuple(STATUS_ALIASES)
    daily_counts = {}
    unknown_count = 0
    actual_in_employee_days = 0
    shift_keys = ("day_present", "day_absent", "night_present", "night_absent")
    breakdowns = {key: {} for key in ("employee_code", "employee_name", "department", "plant")}
    for (attendance_day, _employee_id), (category, shift, actual_in, code, name, dept, branch) in employee_day_status.items():
        # A captured punch-in is direct evidence of attendance. It takes
        # precedence over the status code from the same row.
        if actual_in is not None:
            category = "present"
        daily = daily_counts.setdefault(
            attendance_day, {name: 0 for name in (*categories, *shift_keys)}
        )
        if actual_in is not None:
            actual_in_employee_days += 1
        if category in categories:
            daily[category] += 1
            if shift and category in {"present", "absent"}:
                daily[f"{shift}_{category}"] += 1
            if category in {"present", "absent", "leave"}:
                for dimension, label in (("employee_code", code), ("employee_name", name),
                                         ("department", dept), ("plant", branch)):
                    group_name = label or "Not set"
                    group = breakdowns[dimension].setdefault(
                        group_name, {"present": 0, "absent": 0, "leave": 0}
                    )
                    group[category] += 1
        elif category == "off":
            continue
        else:
            unknown_count += 1

    daily = []
    current_day = period_start
    while current_day <= period_end:
        values = daily_counts.get(current_day, {name: 0 for name in (*categories, *shift_keys)})
        daily.append({"date": current_day.isoformat(), **values})
        current_day += timedelta(days=1)

    totals = {
        category: sum(day[category] for day in daily)
        for category in categories
    }
    monthly = {}
    for day in daily:
        month = day["date"][:7]
        bucket = monthly.setdefault(month, {key: 0 for key in (*categories, *shift_keys)})
        for key in bucket:
            bucket[key] += day[key]
    return {
        "mode": mode,
        "start_date": period_start.isoformat(),
        "end_date": period_end.isoformat(),
        "resolved_date": period_start.isoformat(),
        "total_employees": total_employee_count,
        "headcount_source": headcount_source,
        "totals": totals,
        "daily": daily,
        "shift_totals": {key: sum(day[key] for day in daily) for key in shift_keys},
        "actual_in_employee_days": actual_in_employee_days,
        "breakdowns": breakdowns,
        "monthly": monthly,
        "unclassified_employee_days": unknown_count,
    }


@app.route("/api/dashboard")
def dashboard_data():
    try:
        data = load_dashboard_data(
            selected_date=parse_date_arg("date"),
            start_date=parse_date_arg("start_date"),
            end_date=parse_date_arg("end_date"),
            department=request.args.get("department") or None,
            plant=request.args.get("plant") or None,
            employee_code=request.args.get("employee_code") or None,
        )
        return jsonify(data)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except SQLAlchemyError:
        db.session.rollback()
        app.logger.exception("Dashboard data query failed")
        return jsonify({"error": "Dashboard data is temporarily unavailable."}), 500


dash_app = Dash(
    __name__,
    server=app,
    url_base_pathname="/dashboard/",
    title="Attendance Dashboard",
    update_title="Updating attendance…",
)

COLORS = {
    "present": "#16856b",
    "absent": "#d45455",
    "leave": "#e1a52d",
}
LABELS = {
    "present": "Present",
    "absent": "Absent",
    "leave": "Leave",
    "unplanned": "Unplanned",
}
ALL_DEPARTMENTS = "__ALL_DEPARTMENTS__"
ALL_PLANTS = "__ALL_PLANTS__"


def selected_value(value, all_value):
    return None if value in (None, "", all_value) else value

dash_app.layout = html.Div(
    className="dashboard-shell",
    children=[
        dcc.Store(id="data-refresh", data=0),
        dcc.Download(id="excel-download"),
        html.Header(className="topbar", children=[
            html.Div(className="brand", children=[
                html.Div("CS", className="brand-mark"),
                html.Div([
                    html.Div("CHANDAN STEEL", className="brand-name"),
                    html.Div("PEOPLE OPERATIONS", className="brand-caption"),
                ]),
            ]),
            html.Div(className="topbar-right", children=[
                html.Span("ATTENDANCE OVERVIEW", className="topbar-tag"),
                html.A("Database status", href="/db-check", className="db-link"),
                html.Form(html.Button("Sign out", type="submit", className="logout-button"),
                          action="/logout", method="post", className="logout-form"),
            ]),
        ]),
        html.Main(className="main-content", children=[
            html.Div(className="page-heading", children=[
                html.Div([
                    html.P("WORKFORCE · DAILY OPERATIONS", className="eyebrow"),
                    html.H1("Attendance dashboard"),
                    html.P("A clear view of attendance across your workforce.", className="page-subtitle"),
                ]),
                html.Div(id="period-caption", className="period-caption"),
            ]),
            html.Section(id="upload-panel", className="upload-panel", children=[
                html.Div(className="upload-copy", children=[
                    html.Div(className="upload-icon", children="↑"),
                    html.Div([
                        html.H2("Upload Excel data"),
                        html.P("Choose one or more .xlsx files. The app detects employee master and daily/monthly attendance files, imports the master first, then refreshes dashboard charts and counts."),
                    ]),
                ]),
                dcc.Upload(
                    id="xlsx-upload",
                    className="upload-dropzone",
                    multiple=True,
                    children=html.Div([html.Strong("Choose .xlsx file(s)"), html.Span(" or drop them here")]),
                ),
                html.Div(id="upload-result", className="upload-result", role="status"),
                html.Div(className="upload-refresh-row", children=[
                    html.Button("Refresh dashboard", id="refresh-dashboard-button", n_clicks=0,
                                className="download-button"),
                    html.Span(id="manual-refresh-result", className="report-download-status", role="status"),
                ]),
            ]),
            html.Section(className="filter-panel", children=[
                html.Div(className="filter-heading", children=[
                    html.Div([
                        html.H2("Reporting period"),
                        html.P("View a single day, an entire month, or a custom date range."),
                    ]),
                    html.Div("LIVE FILTER", className="filter-badge"),
                ]),
                html.Div(className="filter-controls", children=[
                    html.Div(className="mode-control", children=[
                        html.Label("View", htmlFor="date-mode"),
                        dcc.RadioItems(
                            id="date-mode",
                            options=[
                                {"label": "Single day", "value": "single"},
                                {"label": "Full month", "value": "month"},
                                {"label": "Custom range", "value": "range"},
                            ],
                            value="single",
                            inline=True,
                            className="mode-options",
                        ),
                    ]),
                    html.Div(id="single-date-wrap", className="date-control", children=[
                        html.Label("Select a day or a date in the month", htmlFor="single-date"),
                        dcc.DatePickerSingle(
                            id="single-date",
                            date=None,
                            display_format="DD MMM YYYY",
                            first_day_of_week=1,
                            className="date-picker",
                            placeholder="Select a date",
                        ),
                    ]),
                    html.Div(id="range-date-wrap", className="date-control range-control", style={"display": "none"}, children=[
                        html.Label("From and to", htmlFor="range-date"),
                        dcc.DatePickerRange(
                            id="range-date",
                            start_date=date.today().isoformat(),
                            end_date=date.today().isoformat(),
                            display_format="DD MMM YYYY",
                            first_day_of_week=1,
                            minimum_nights=0,
                            className="date-picker",
                        ),
                    ]),
                ]),
                html.Div(className="filters-secondary", children=[
                    html.Div(className="select-control", children=[
                        html.Label("Department", htmlFor="department-filter"),
                        dcc.Dropdown(
                            id="department-filter",
                            options=[],
                            value=None,
                            placeholder="All departments",
                            clearable=True,
                            searchable=True,
                            className="dashboard-dropdown",
                        ),
                    ]),
                    html.Div(className="select-control", children=[
                        html.Label("Plant", htmlFor="plant-filter"),
                        dcc.Dropdown(
                            id="plant-filter",
                            options=[],
                            value=None,
                            placeholder="All plants",
                            clearable=True,
                            searchable=True,
                            className="dashboard-dropdown",
                        ),
                    ]),
                    html.Div(className="select-control", children=[
                        html.Label("Employee Name", htmlFor="employee-name-filter"),
                        dcc.Dropdown(
                            id="employee-name-filter", options=[], value=None,
                            placeholder="All employees", clearable=True, searchable=True,
                            className="dashboard-dropdown",
                        ),
                    ]),
                    html.Div(className="select-control", children=[
                        html.Label("Alpha Code", htmlFor="employee-code-filter"),
                        dcc.Dropdown(
                            id="employee-code-filter", options=[], value=None,
                            placeholder="All alpha codes", clearable=True, searchable=True,
                            className="dashboard-dropdown",
                        ),
                    ]),
                ]),
                html.Div(className="report-download-row", children=[
                    html.Button("Download filtered Excel", id="download-report-button", n_clicks=0, className="download-button"),
                    html.Span(id="report-download-status", className="report-download-status", role="status"),
                ]),
                html.Div(id="status-message", className="status-message", role="status"),
            ]),
            html.Div(id="data-note", className="data-note"),
            html.Section(id="metric-cards", className="metric-grid", **{"aria-live": "polite"}),
            html.Section(className="breakdown-panel", children=[
                html.Div(className="panel-heading", children=[
                    html.Div([html.H2("Counts by employee or organization"),
                              html.P("Present, absent, and leave counts for the selected period and filters.", className="panel-subtitle")]),
                ]),
                html.Div(className="breakdown-filter", children=[
                    html.Label("Group counts by", className="breakdown-filter-label"),
                    dcc.RadioItems(
                        id="count-group-by",
                        options=[
                            {"label": "Alpha Code", "value": "employee_code"},
                            {"label": "Employee Name", "value": "employee_name"},
                            {"label": "Department", "value": "department"},
                            {"label": "Plant", "value": "plant"},
                        ],
                        value="department", inline=True,
                        className="breakdown-group-options",
                    ),
                ]),
                html.Div(id="breakdown-table", className="breakdown-table-wrap"),
            ]),
            html.Section(className="employee-panel", children=[
                html.Div(className="panel-heading employee-panel-heading", children=[
                    html.Div([
                        html.H2("Employee attendance lookup"),
                        html.P("Use the Employee Name or Alpha Code filters above, or enter a code here to view records.", className="panel-subtitle"),
                    ]),
                ]),
                dcc.Input(
                    id="employee-code-search",
                    type="search",
                    value="",
                    debounce=True,
                    placeholder="Enter employee code, e.g. CHBBD00001",
                    className="employee-code-input",
                    maxLength=50,
                ),
                html.Div(id="employee-detail", className="employee-detail"),
            ]),
            html.Section(className="shift-summary-panel", children=[
                html.Div(className="panel-heading", children=[
                    html.Div([html.H2("Day & night attendance"),
                              html.P("Daily present and absent by shift. Starts from 6:00 AM to 5:59 PM count as day; 6:00 PM to 5:59 AM count as night.", className="panel-subtitle")]),
                    html.Span("SHIFT", className="panel-chip"),
                ]),
                html.Section(id="shift-total-cards", className="metric-grid shift-total-grid"),
                dcc.Loading(dcc.Graph(id="shift-bar", config={"displayModeBar": False}, className="chart shift-chart"), type="circle"),
            ]),
            html.Section(className="chart-grid", children=[
                html.Div(className="chart-panel bar-panel", children=[
                    html.Div(className="panel-heading", children=[
                        html.Div([
                            html.H2("Attendance by day"),
                            html.P("Present, absent, and leave records", className="panel-subtitle"),
                        ]),
                        html.Span("DAILY", className="panel-chip"),
                    ]),
                    dcc.Loading(dcc.Graph(id="attendance-bar", config={"displayModeBar": False}, className="chart"), type="circle"),
                ]),
                html.Div(className="chart-panel pie-panel", children=[
                    html.Div(className="panel-heading", children=[
                        html.Div([
                            html.H2("Status distribution"),
                            html.P("Share of recorded attendance", className="panel-subtitle"),
                        ]),
                        html.Span("MIX", className="panel-chip"),
                    ]),
                    dcc.Loading(dcc.Graph(id="attendance-pie", config={"displayModeBar": False}, className="chart"), type="circle"),
                ]),
            ]),
            html.Footer("Counts are based on attendance records in the selected period. Range totals represent employee-days.", className="page-footer"),
        ]),
    ],
)


@dash_app.callback(
    Output("upload-panel", "style"),
    Input("data-refresh", "data"),
)
def show_upload_panel_for_allowed_roles(_refresh_token):
    if current_user.is_authenticated and current_user.role in {"ADMIN", "HR"}:
        return {}
    return {"display": "none"}


def make_bar_figure(data):
    figure = go.Figure()
    for category, color in COLORS.items():
        figure.add_bar(
            name=LABELS[category],
            x=[item["date"] for item in data["daily"]],
            y=[item[category] for item in data["daily"]],
            marker_color=color,
            hovertemplate=f"%{{x|%d %b %Y}}<br>{LABELS[category]}: %{{y}}<extra></extra>",
        )
    figure.update_layout(
        barmode="group" if data["mode"] == "single" else "stack",
        template="plotly_white",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        margin={"l": 40, "r": 12, "t": 18, "b": 44},
        legend={"orientation": "h", "y": 1.15, "x": 0, "font": {"size": 11}},
        font={"family": "Inter, Segoe UI, sans-serif", "color": "#53616d", "size": 11},
        xaxis={"title": None, "type": "date", "showgrid": False, "tickformat": "%d %b", "automargin": True},
        yaxis={"title": "Employees", "rangemode": "tozero", "gridcolor": "#edf0f2", "zeroline": False},
        bargap=0.38 if data["mode"] == "single" else 0.22,
    )
    return figure


def make_pie_figure(data):
    values = [data["totals"][key] for key in COLORS]
    count_label = "employees" if data["mode"] == "single" else "employee-days"
    center_text = (
        f"{sum(values):,}<br><span style='font-size:11px'>{count_label}</span>"
        if sum(values)
        else "No<br>records"
    )
    figure = go.Figure(go.Pie(
        labels=[LABELS[key] for key in COLORS],
        values=values,
        hole=0.68,
        sort=False,
        marker={"colors": list(COLORS.values()), "line": {"color": "#ffffff", "width": 3}},
        textinfo="percent",
        textposition="inside",
        insidetextfont={"color": "white", "size": 12},
        hovertemplate=f"%{{label}}<br>%{{value}} {count_label}<br>%{{percent}}<extra></extra>",
    ))
    figure.update_layout(
        template="plotly_white",
        paper_bgcolor="rgba(0,0,0,0)",
        margin={"l": 10, "r": 10, "t": 8, "b": 8},
        showlegend=True,
        legend={"orientation": "h", "y": -0.03, "x": 0.5, "xanchor": "center", "font": {"size": 11}},
        font={"family": "Inter, Segoe UI, sans-serif", "color": "#53616d"},
        annotations=[{"text": center_text, "x": 0.5, "y": 0.55, "showarrow": False, "font": {"size": 20, "color": "#1d3038"}}],
    )
    if not sum(values):
        figure.update_traces(hole=0.68, textinfo="none")
    return figure


def make_shift_figure(data):
    figure = go.Figure()
    for key, label, color in (
        ("day_present", "Day present", "#16856b"),
        ("day_absent", "Day absent", "#d45455"),
        ("night_present", "Night present", "#3976b9"),
        ("night_absent", "Night absent", "#a94868"),
    ):
        figure.add_bar(name=label,
                       x=[item["date"] for item in data.get("daily", [])],
                       y=[item.get(key, 0) for item in data.get("daily", [])],
                       marker_color=color,
                       hovertemplate=f"%{{x|%d %b %Y}}<br>{label}: %{{y}}<extra></extra>")
    figure.update_layout(
        barmode="group", template="plotly_white", paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)", margin={"l": 40, "r": 18, "t": 12, "b": 32},
        legend={"orientation": "h", "y": 1.12, "x": 0, "font": {"size": 11}},
        font={"family": "Inter, Segoe UI, sans-serif", "color": "#53616d", "size": 11},
        xaxis={"title": None, "type": "date", "showgrid": False, "tickformat": "%d %b", "automargin": True},
        yaxis={"title": "Employees", "rangemode": "tozero", "gridcolor": "#edf0f2"},
        bargap=0.36,
    )
    return figure


def metric_card(title, value, category=None, description=""):
    card_class = "metric-card" + (f" metric-{category}" if category else " metric-total")
    return html.Div(className=card_class, children=[
        html.Div(className="metric-topline", children=[
            html.Span(className="metric-dot"),
            html.Span(title, className="metric-label"),
        ]),
        html.Div(f"{value:,}", className="metric-value"),
        html.Div(description, className="metric-description"),
    ])


def make_breakdown_table(data, dimension):
    labels = {"employee_code": "Alpha Code", "employee_name": "Employee Name",
              "department": "Department", "plant": "Plant"}
    entries = data.get("breakdowns", {}).get(dimension, {})
    sorted_entries = sorted(entries.items(), key=lambda item: (-sum(item[1].values()), item[0].casefold()))
    if not sorted_entries:
        return html.Div("No grouped attendance records for this selection.", className="employee-empty")
    rows = [html.Tr([
        html.Td(name), html.Td(counts["present"]), html.Td(counts["absent"]), html.Td(counts["leave"]),
        html.Td(sum(counts.values())),
    ]) for name, counts in sorted_entries]
    return html.Div(html.Table([
        html.Thead(html.Tr([html.Th(labels[dimension]), html.Th("Present"), html.Th("Absent"),
                            html.Th("Leave"), html.Th("Total")])),
        html.Tbody(rows),
    ], className="employee-table"), className="employee-table-wrap")


@dash_app.callback(
    Output("department-filter", "options"),
    Output("plant-filter", "options"),
    Output("plant-filter", "value"),
    Input("department-filter", "value"),
    State("plant-filter", "value"),
)
def update_department_plant_options(department, selected_plant):
    try:
        department_values = [value for (value,) in db.session.query(Employee.department)
                             .filter(func.upper(Employee.status) == "ACTIVE",
                                     Employee.department.isnot(None), Employee.department != "")
                             .distinct().order_by(Employee.department).all()]
        plant_query = db.session.query(Employee.branch).filter(
            func.upper(Employee.status) == "ACTIVE",
            Employee.branch.isnot(None), Employee.branch != ""
        )
        department = selected_value(department, ALL_DEPARTMENTS)
        if department:
            plant_query = plant_query.filter(Employee.department == department)
        plant_values = [value for (value,) in plant_query.distinct().order_by(Employee.branch).all()]
        department_options = [{"label": "All departments", "value": ALL_DEPARTMENTS}]
        department_options.extend({"label": value, "value": value} for value in department_values)
        plant_options = [{"label": "All plants", "value": ALL_PLANTS}]
        plant_options.extend({"label": value, "value": value} for value in plant_values)
        plant_value = selected_plant if selected_plant == ALL_PLANTS or selected_plant in plant_values else ALL_PLANTS
        return department_options, plant_options, plant_value
    except SQLAlchemyError:
        db.session.rollback()
        app.logger.exception("Could not load department and plant filters")
        return [], [], None


@dash_app.callback(
    Output("employee-name-filter", "options"),
    Output("employee-code-filter", "options"),
    Output("employee-name-filter", "value"),
    Output("employee-code-filter", "value"),
    Input("department-filter", "value"),
    Input("plant-filter", "value"),
    Input("employee-name-filter", "value"),
    Input("employee-code-filter", "value"),
)
def update_employee_filter_options(department, plant, selected_name_code, selected_code):
    try:
        department = selected_value(department, ALL_DEPARTMENTS)
        plant = selected_value(plant, ALL_PLANTS)
        query = Employee.query.filter(func.upper(Employee.status) == "ACTIVE")
        if department:
            query = query.filter(Employee.department == department)
        if plant:
            query = query.filter(Employee.branch == plant)
        employees = query.order_by(Employee.employee_name, Employee.employee_code).all()
        code_values = {employee.employee_code for employee in employees}
        options_by_name = [
            {"label": f"{employee.employee_name} · {employee.employee_code}", "value": employee.employee_code}
            for employee in employees
        ]
        options_by_code = [
            {"label": employee.employee_code, "value": employee.employee_code}
            for employee in employees
        ]
        if ctx.triggered_id == "employee-name-filter":
            selected = selected_name_code
        elif ctx.triggered_id == "employee-code-filter":
            selected = selected_code
        else:
            selected = selected_code or selected_name_code
        if selected not in code_values:
            selected = None
        return options_by_name, options_by_code, selected, selected
    except SQLAlchemyError:
        db.session.rollback()
        app.logger.exception("Could not load employee filters")
        return [], [], None, None


def format_minutes(value):
    if value is None:
        return "—"
    return f"{value // 60}h {value % 60:02d}m"


def format_time(value):
    return value.strftime("%I:%M %p").lstrip("0") if value else "—"


def ensure_attendance_columns():
    """Apply additive columns for fields present in current HR workbooks."""
    additions = {
        "source_serial": "INTEGER",
        "shift_minutes": "INTEGER",
        "late_out_minutes": "INTEGER",
        "early_in_minutes": "INTEGER",
        "less_work_minutes": "INTEGER",
        "more_work_minutes": "INTEGER",
        "reason": "TEXT",
    }
    existing = {col["name"] for col in inspect(db.engine).get_columns("attendance")}
    missing = {col: sql_type for col, sql_type in additions.items() if col not in existing}
    if not missing:
        return
    with db.engine.begin() as connection:
        for column, sql_type in missing.items():
            connection.execute(text(
                f"ALTER TABLE attendance ADD COLUMN IF NOT EXISTS {column} {sql_type}"
            ))


def ensure_employee_columns():
    """Add employee master fields to existing PostgreSQL installations."""
    additions = {
        "joining_date": "DATE",
        "enroll_no": "VARCHAR(50)",
    }
    existing = {col["name"] for col in inspect(db.engine).get_columns("employees")}
    missing = {col: sql_type for col, sql_type in additions.items() if col not in existing}
    if not missing:
        return
    with db.engine.begin() as connection:
        for column, sql_type in missing.items():
            connection.execute(text(
                f"ALTER TABLE employees ADD COLUMN IF NOT EXISTS {column} {sql_type}"
            ))


def ensure_admin_role_allowed():
    """Upgrade the existing users role check constraint to include ADMIN."""
    definition = db.session.execute(text("""
        SELECT pg_get_constraintdef(oid)
        FROM pg_constraint
        WHERE conrelid = 'users'::regclass AND conname = 'valid_user_role'
    """)).scalar()
    if definition and "ADMIN" in definition:
        return
    db.session.execute(text("ALTER TABLE users DROP CONSTRAINT IF EXISTS valid_user_role"))
    db.session.execute(text("""
        ALTER TABLE users ADD CONSTRAINT valid_user_role
        CHECK (role IN ('ADMIN', 'HR', 'MANAGEMENT', 'DIRECTOR'))
    """))
    db.session.commit()


@dash_app.callback(
    Output("employee-detail", "children"),
    Input("employee-code-search", "value"),
    Input("date-mode", "value"),
    Input("single-date", "date"),
    Input("range-date", "start_date"),
    Input("range-date", "end_date"),
    Input("department-filter", "value"),
    Input("plant-filter", "value"),
    Input("employee-code-filter", "value"),
    Input("data-refresh", "data"),
)
def show_employee_attendance(employee_code, mode, selected_date, start_date, end_date,
                             department, plant, selected_employee_code, refresh_token):
    employee_code = (employee_code or selected_employee_code or "").strip().upper()
    if not employee_code:
        return html.Div("Select an employee code to see attendance details.", className="employee-empty")
    try:
        if mode == "range":
            if not start_date or not end_date:
                return html.Div("Choose a complete date range.", className="employee-empty")
            period_start = date.fromisoformat(start_date[:10])
            period_end = date.fromisoformat(end_date[:10])
        elif mode == "month":
            selected = date.fromisoformat(selected_date[:10]) if selected_date else None
            if selected is None or (ctx.triggered_id == "data-refresh" and refresh_token):
                selected = db.session.query(func.max(Attendance.attendance_date)).scalar() or date.today()
            period_start, period_end = month_bounds(selected)
        else:
            if ctx.triggered_id == "data-refresh" and refresh_token:
                resolved = db.session.query(func.max(Attendance.attendance_date)).scalar()
                period_start = period_end = resolved or date.today()
            else:
                selected = date.fromisoformat(selected_date[:10]) if selected_date else None
                if selected is None:
                    selected = db.session.query(func.max(Attendance.attendance_date)).scalar()
                period_start = period_end = selected or date.today()

        department = selected_value(department, ALL_DEPARTMENTS)
        plant = selected_value(plant, ALL_PLANTS)
        query = Employee.query.filter(
            Employee.employee_code == employee_code,
            func.upper(Employee.status) == "ACTIVE",
        )
        if department:
            query = query.filter(Employee.department == department)
        if plant:
            query = query.filter(Employee.branch == plant)
        if selected_employee_code:
            query = query.filter(Employee.employee_code == selected_employee_code)
        employee = query.first()
        if employee is None:
            return html.Div("No active employee with that code matches the selected filters.", className="employee-empty")

        records = Attendance.query.filter(
            Attendance.employee_id == employee.id,
            Attendance.attendance_date >= period_start,
            Attendance.attendance_date <= period_end,
        ).order_by(Attendance.attendance_date).all()
        profile = html.Div(className="employee-profile", children=[
            html.Div([
                html.H3(employee.employee_name),
                html.P(f"{employee.employee_code} · {employee.department or 'Department not set'} · {employee.branch or 'Branch not set'}"),
                html.P(f"Joined {employee.joining_date.strftime('%d %b %Y') if employee.joining_date else 'date not set'} · Enroll No {employee.enroll_no or 'not set'}"),
            ]),
            html.Span(f"{len(records):,} attendance rows", className="employee-record-count"),
        ])
        if not records:
            return html.Div([profile, html.Div("No attendance rows in this period.", className="employee-empty")])

        headings = ["Date", "Source status", "Dashboard status", "Shift", "In", "Out", "Worked", "Late in", "Early out"]
        table_rows = []
        for record in records:
            category = classify_status(record.attendance_status)
            status_label = LABELS.get(category, "Off / not classified" if category == "off" else "Unclassified")
            shift = f"{format_time(record.shift_start)} – {format_time(record.shift_end)}"
            table_rows.append(html.Tr([
                html.Td(record.attendance_date.strftime("%d %b %Y")),
                html.Td(record.attendance_status),
                html.Td(status_label),
                html.Td(shift),
                html.Td(format_time(record.actual_in)),
                html.Td(format_time(record.actual_out)),
                html.Td(format_minutes(record.worked_minutes)),
                html.Td(format_minutes(record.late_minutes)),
                html.Td(format_minutes(record.early_exit_minutes)),
            ]))
        table = html.Div(className="employee-table-wrap", children=html.Table([
            html.Thead(html.Tr([html.Th(heading) for heading in headings])),
            html.Tbody(table_rows),
        ], className="employee-table"))
        return html.Div([profile, table])
    except (ValueError, SQLAlchemyError):
        db.session.rollback()
        app.logger.exception("Could not load employee attendance detail")
        return html.Div("Employee attendance is temporarily unavailable.", className="employee-empty")


@dash_app.callback(
    Output("single-date-wrap", "style"),
    Output("range-date-wrap", "style"),
    Output("single-date", "date"),
    Output("metric-cards", "children"),
    Output("shift-total-cards", "children"),
    Output("breakdown-table", "children"),
    Output("attendance-bar", "figure"),
    Output("attendance-pie", "figure"),
    Output("shift-bar", "figure"),
    Output("period-caption", "children"),
    Output("data-note", "children"),
    Output("status-message", "children"),
    Input("date-mode", "value"),
    Input("single-date", "date"),
    Input("range-date", "start_date"),
    Input("range-date", "end_date"),
    Input("data-refresh", "data"),
    Input("department-filter", "value"),
    Input("plant-filter", "value"),
    Input("employee-code-filter", "value"),
    Input("count-group-by", "value"),
)
def update_dashboard(mode, selected_date, start_date, end_date, refresh_token, department, plant, employee_code, group_by):
    single_style = {"display": "block"} if mode in {"single", "month"} else {"display": "none"}
    range_style = {"display": "block"} if mode == "range" else {"display": "none"}
    try:
        if mode == "range":
            if not start_date or not end_date:
                raise ValueError("Choose both dates to view the custom range.")
            data = load_dashboard_data(
                start_date=date.fromisoformat(start_date[:10]),
                end_date=date.fromisoformat(end_date[:10]),
                department=department,
                plant=plant,
                employee_code=employee_code,
            )
            resolved_date = selected_date
            period_text = f"{data['start_date']} — {data['end_date']}"
            count_description = "employee-days in range"
        elif mode == "month":
            refresh_was_triggered = ctx.triggered_id == "data-refresh" and refresh_token
            selected = None if refresh_was_triggered else (date.fromisoformat(selected_date[:10]) if selected_date else None)
            if selected is None:
                selected = db.session.query(func.max(Attendance.attendance_date)).scalar() or date.today()
            month_start, month_end = month_bounds(selected)
            data = load_dashboard_data(start_date=month_start, end_date=month_end,
                                       department=department, plant=plant, employee_code=employee_code)
            resolved_date = month_start.isoformat()
            period_text = month_start.strftime("%B %Y")
            count_description = "employee-days this month"
        else:
            refresh_was_triggered = ctx.triggered_id == "data-refresh" and refresh_token
            selected = (
                None
                if refresh_was_triggered
                else date.fromisoformat(selected_date[:10]) if selected_date else None
            )
            data = load_dashboard_data(selected_date=selected, department=department, plant=plant,
                                       employee_code=employee_code)
            resolved_date = data["resolved_date"]
            period_text = datetime.strptime(resolved_date, "%Y-%m-%d").strftime("%A, %d %B %Y")
            count_description = "employees on this day"

        totals = data["totals"]
        cards = [metric_card("Total number of employees", data["total_employees"],
                             description=data.get("headcount_source", "employee master records"))]
        cards.extend(
            metric_card(f"{LABELS[key]} employees" if key in {"present", "absent"} else LABELS[key],
                        totals[key], key, count_description)
            for key in COLORS
        )
        cards.append(metric_card("Actual IN employees", data["actual_in_employee_days"],
                                 "present", count_description))
        period_description = "employee-days in selection" if data["mode"] == "range" else count_description
        shift_cards = [
            metric_card("Day shift present", data["shift_totals"]["day_present"], "present", period_description),
            metric_card("Day shift absent", data["shift_totals"]["day_absent"], "absent", period_description),
            metric_card("Night shift present", data["shift_totals"]["night_present"], "present", period_description),
            metric_card("Night shift absent", data["shift_totals"]["night_absent"], "absent", period_description),
        ]
        if data["unclassified_employee_days"]:
            note = f"{data['unclassified_employee_days']:,} employee-day record(s) use a status the dashboard does not recognize."
        elif not any(totals[key] for key in COLORS):
            note = "No attendance records found for this selection."
        else:
            note = "Counts use the latest row per employee/day. A recorded Actual In Time counts as present and takes precedence over that row's status code."
        return (
            single_style,
            range_style,
            resolved_date,
            cards,
            shift_cards,
            make_breakdown_table(data, group_by or "department"),
            make_bar_figure(data),
            make_pie_figure(data),
            make_shift_figure(data),
            period_text,
            note,
            "",
        )
    except (ValueError, SQLAlchemyError) as exc:
        if isinstance(exc, SQLAlchemyError):
            db.session.rollback()
            app.logger.exception("Dashboard page update failed")
            message = "Dashboard data is temporarily unavailable. Check the database connection and try again."
        else:
            message = str(exc)
        empty = {"mode": "single", "daily": [], "totals": {key: 0 for key in COLORS}}
        cards = [metric_card("Total number of employees", 0, description="current workforce")]
        cards.extend(metric_card(f"{LABELS[key]} employees" if key in {"present", "absent"} else LABELS[key],
                                 0, key, "no data") for key in COLORS)
        cards.append(metric_card("Actual IN employees", 0, "present", "no data"))
        shift_cards = [metric_card(label, 0, category, "no data") for label, category in (
            ("Day shift present", "present"), ("Day shift absent", "absent"),
            ("Night shift present", "present"), ("Night shift absent", "absent"),
        )]
        return (
            single_style,
            range_style,
            selected_date,
            cards,
            shift_cards,
            make_breakdown_table(empty, group_by or "department"),
            make_bar_figure(empty),
            make_pie_figure(empty),
            make_shift_figure(empty),
            "",
            "",
            message,
        )


@dash_app.callback(
    Output("data-refresh", "data", allow_duplicate=True),
    Output("manual-refresh-result", "children"),
    Input("refresh-dashboard-button", "n_clicks"),
    State("data-refresh", "data"),
    prevent_initial_call=True,
)
def refresh_dashboard_now(n_clicks, refresh_token):
    return (refresh_token or 0) + 1, "Dashboard refreshed from saved data."


@dash_app.callback(
    Output("upload-result", "children"),
    Output("data-refresh", "data"),
    Input("xlsx-upload", "contents"),
    State("xlsx-upload", "filename"),
    State("data-refresh", "data"),
    prevent_initial_call=True,
)
def upload_attendance_workbook(contents, filename, refresh_token):
    if not current_user.is_authenticated or current_user.role not in {"ADMIN", "HR"}:
        return html.Div("Only HR and administrators can upload workbooks.", className="upload-error"), no_update
    if not contents:
        return no_update, no_update
    file_contents = contents if isinstance(contents, list) else [contents]
    filenames = filename if isinstance(filename, list) else [filename]
    uploads = list(zip(file_contents, filenames))
    processed_any = False
    try:
        decoded = []
        for contents_item, filename_item in uploads:
            _content_type, encoded = contents_item.split(",", 1)
            file_bytes = base64.b64decode(encoded, validate=True)
            decoded.append((filename_item or "attendance.xlsx", file_bytes,
                            is_employee_master_workbook(file_bytes)))
        masters = [item for item in decoded if item[2]]
        attendance_files = [item for item in decoded if not item[2]]
        if len(masters) > 1:
            raise WorkbookImportError("Upload one employee master file and any number of attendance files at a time.")

        messages = []
        for name, file_bytes, _ in masters:
            result = import_employee_master(file_bytes, name)
            processed_any = True
            action = "already imported" if result["already_imported"] else "synced"
            messages.append(f"Master {action}: {result['employees_active']:,} active employees")
        for name, file_bytes, _ in attendance_files:
            result = import_attendance_workbook(file_bytes, name)
            processed_any = True
            messages.append(f"Attendance {'already imported' if result['already_imported'] else 'imported'}: {result['rows_imported']:,} rows")
        messages.append("Dashboard charts and counts refreshed.")
        return html.Div(" · ".join(messages), className="upload-success"), (refresh_token or 0) + 1
    except (ValueError, binascii.Error) as exc:
        return html.Div(str(exc), className="upload-error"), (refresh_token or 0) + 1 if processed_any else no_update
    except SQLAlchemyError:
        db.session.rollback()
        app.logger.exception("Attendance workbook upload failed")
        return html.Div(
            "The workbook could not be saved to the database. Check the app logs and try again.",
            className="upload-error",
        ), (refresh_token or 0) + 1 if processed_any else no_update


@dash_app.callback(
    Output("excel-download", "data"),
    Output("report-download-status", "children"),
    Input("download-report-button", "n_clicks"),
    State("date-mode", "value"),
    State("single-date", "date"),
    State("range-date", "start_date"),
    State("range-date", "end_date"),
    State("department-filter", "value"),
    State("plant-filter", "value"),
    State("employee-code-filter", "value"),
    prevent_initial_call=True,
)
def download_filtered_report(n_clicks, mode, selected_date, start_date, end_date, department, plant, employee_code):
    try:
        department = selected_value(department, ALL_DEPARTMENTS)
        plant = selected_value(plant, ALL_PLANTS)
        if mode == "range":
            if not start_date or not end_date:
                raise ValueError("Choose both dates before downloading the report.")
            report_start = date.fromisoformat(start_date[:10])
            report_end = date.fromisoformat(end_date[:10])
            if report_start > report_end:
                raise ValueError("The start date must be on or before the end date.")
            if (report_end - report_start).days > 365:
                raise ValueError("Select a date range of 366 days or less.")
        elif mode == "month":
            selected = date.fromisoformat(selected_date[:10]) if selected_date else None
            if selected is None:
                selected = db.session.query(func.max(Attendance.attendance_date)).scalar() or date.today()
            report_start, report_end = month_bounds(selected)
        else:
            report_start = report_end = date.fromisoformat(selected_date[:10]) if selected_date else date.today()

        workbook_bytes = build_attendance_workbook(
            report_start, report_end, department, plant, classify_status, classify_shift, employee_code
        )
        period_name = report_start.strftime("%Y%m%d")
        if report_end != report_start:
            period_name += "_to_" + report_end.strftime("%Y%m%d")
        parts = ["attendance", period_name]
        if department:
            parts.append(re.sub(r"[^A-Za-z0-9]+", "_", department).strip("_")[:30])
        if plant:
            parts.append(re.sub(r"[^A-Za-z0-9]+", "_", plant).strip("_")[:30])
        if employee_code:
            parts.append(re.sub(r"[^A-Za-z0-9]+", "_", employee_code).strip("_")[:30])
        filename = "_".join(parts) + ".xlsx"
        return dcc.send_bytes(workbook_bytes, filename), "Excel report downloaded."
    except ValueError as exc:
        return no_update, str(exc)
    except SQLAlchemyError:
        db.session.rollback()
        app.logger.exception("Excel report generation failed")
        return no_update, "The report could not be generated. Check the database connection and try again."


if __name__ == "__main__":
    # Keep schema creation out of imports (for example, when a WSGI server
    # loads this module). `create_all` creates missing tables; it does not
    # apply schema changes to existing tables.
    with app.app_context():
        db.create_all()
        ensure_admin_role_allowed()
        ensure_attendance_columns()
        ensure_employee_columns()
        app.logger.info("Attendance database tables are ready")

    app.run(
        host=os.getenv("APP_HOST", "127.0.0.1"),
        port=int(os.getenv("APP_PORT", "5000")),
        debug=app.config["DEBUG"],
        threaded=True,
    )
