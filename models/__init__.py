
from datetime import datetime
from extensions import db
from flask_login import UserMixin


# 1. USERS TABLE
class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    full_name = db.Column(db.String(150), nullable=False)

    role = db.Column(db.String(30), nullable=False)
    is_active = db.Column(db.Boolean, default=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    __table_args__ = (
        db.CheckConstraint(
            "role IN ('ADMIN', 'HR', 'MANAGEMENT', 'DIRECTOR')",
            name="valid_user_role"
        ),
    )


# 2. EMPLOYEE MASTER TABLE
class Employee(db.Model):
    __tablename__ = "employees"

    id = db.Column(db.Integer, primary_key=True)
    employee_code = db.Column(db.String(50), unique=True, nullable=False)
    employee_name = db.Column(db.String(150), nullable=False)

    designation = db.Column(db.String(120))
    department = db.Column(db.String(120))
    branch = db.Column(db.String(120))
    joining_date = db.Column(db.Date)
    enroll_no = db.Column(db.String(50))

    employee_type = db.Column(db.String(50))
    status = db.Column(db.String(30), default="ACTIVE")

    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    attendance_records = db.relationship(
        "Attendance",
        back_populates="employee"
    )


# 3. ATTENDANCE TABLE
class Attendance(db.Model):
    __tablename__ = "attendance"

    id = db.Column(db.Integer, primary_key=True)

    employee_id = db.Column(
        db.Integer,
        db.ForeignKey("employees.id"),
        nullable=False
    )

    attendance_date = db.Column(db.Date, nullable=False)
    attendance_status = db.Column(db.String(30), nullable=False)
    source_serial = db.Column(db.Integer)

    shift_start = db.Column(db.Time)
    shift_end = db.Column(db.Time)
    shift_minutes = db.Column(db.Integer)

    actual_in = db.Column(db.Time)
    actual_out = db.Column(db.Time)

    worked_minutes = db.Column(db.Integer)
    late_minutes = db.Column(db.Integer, default=0)
    late_out_minutes = db.Column(db.Integer)
    early_in_minutes = db.Column(db.Integer)
    early_exit_minutes = db.Column(db.Integer, default=0)
    less_work_minutes = db.Column(db.Integer)
    more_work_minutes = db.Column(db.Integer)
    reason = db.Column(db.Text)

    source_file = db.Column(db.String(255), nullable=False)
    source_row = db.Column(db.Integer, nullable=False)

    imported_at = db.Column(db.DateTime, default=datetime.utcnow)

    employee = db.relationship(
        "Employee",
        back_populates="attendance_records"
    )

    __table_args__ = (
        db.UniqueConstraint(
            "source_file",
            "source_row",
            name="unique_imported_source_row"
        ),
    )


# 4. MONTHLY UPLOAD HISTORY
class UploadHistory(db.Model):
    __tablename__ = "upload_history"

    id = db.Column(db.Integer, primary_key=True)

    file_name = db.Column(db.String(255), nullable=False)
    file_hash = db.Column(db.String(64), unique=True, nullable=False)

    status = db.Column(db.String(30), default="PENDING")

    rows_read = db.Column(db.Integer, default=0)
    rows_imported = db.Column(db.Integer, default=0)
    rows_rejected = db.Column(db.Integer, default=0)

    processed_at = db.Column(db.DateTime)
    error_message = db.Column(db.Text)


class EmployeeMasterUpload(db.Model):
    __tablename__ = "employee_master_uploads"

    id = db.Column(db.Integer, primary_key=True)
    file_name = db.Column(db.String(255), nullable=False)
    file_hash = db.Column(db.String(64), unique=True, nullable=False)
    rows_read = db.Column(db.Integer, default=0)
    employees_active = db.Column(db.Integer, default=0)
    processed_at = db.Column(db.DateTime, default=datetime.utcnow)


# 5. IMPORT ERRORS
class ImportErrorLog(db.Model):
    __tablename__ = "import_errors"

    id = db.Column(db.Integer, primary_key=True)

    file_name = db.Column(db.String(255))
    employee_code = db.Column(db.String(50))
    row_number = db.Column(db.Integer)

    error_message = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
