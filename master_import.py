"""Import an authoritative employee master workbook."""

from datetime import date, datetime
from hashlib import sha256
from io import BytesIO
import re

from openpyxl import load_workbook
from openpyxl.utils.datetime import from_excel
from openpyxl.utils.exceptions import InvalidFileException
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from extensions import db
from models import Employee, EmployeeMasterUpload
from workbook_import import WorkbookImportError


HEADER_ALIASES = {
    "employee_code": {"ALPHA EMP CODE", "EMPLOYEE CODE", "EMP CODE", "EMP CODE NO", "EMP ID", "EMPLOYEE ID", "CODE"},
    "employee_name": {"EMP FULL NAME", "EMPLOYEE FULL NAME", "EMPLOYEE NAME", "EMP NAME", "FULL NAME", "NAME"},
    "designation": {"DESIG NAME", "DESIGNATION", "JOB TITLE"},
    "department": {"DEPARTMENT", "DEPT", "DEPARTMENT NAME"},
    "plant": {"PLANT", "BRANCH", "BRANCH NAME", "LOCATION", "PLANT NAME"},
    "joining_date": {"JOINING DATE", "DATE OF JOINING", "DOJ", "JOIN DATE"},
    "enroll_no": {"ENROLL NO", "ENROLL NUMBER", "ENROLLMENT NO", "ENROLLMENT NUMBER", "ENROLLMENT ID"},
    "status": {"STATUS", "EMPLOYEE STATUS", "EMP STATUS", "ACTIVE STATUS"},
}
ACTIVE_STATUSES = {"", "ACTIVE", "A", "YES", "Y", "1", "CURRENT", "WORKING", "EMPLOYED"}
INACTIVE_STATUSES = {"INACTIVE", "I", "NO", "N", "0", "LEFT", "RESIGNED", "TERMINATED", "EXITED"}
ATTENDANCE_DATE_HEADERS = {"ON DATE", "ATTENDANCE DATE", "DATE", "WORK DATE"}
ATTENDANCE_STATUS_HEADERS = {"AB LEAVE", "ATTENDANCE STATUS", "STATUS", "DAILY STATUS", "LEAVE CODE"}


def _text(value):
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return "" if value is None else str(value).strip()


def _parse_joining_date(value):
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, (int, float)):
        try:
            converted = from_excel(value)
            if isinstance(converted, datetime):
                return converted.date()
            if isinstance(converted, date):
                return converted
            raise ValueError("invalid date")
        except (OverflowError, TypeError, ValueError):
            raise ValueError("invalid date")
    for date_format in ("%d-%m-%Y", "%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%d.%m.%Y"):
        try:
            return datetime.strptime(str(value).strip(), date_format).date()
        except ValueError:
            continue
    raise ValueError("invalid date")


def is_employee_master_workbook(file_bytes):
    """Recognize roster uploads so they can be routed from a general upload box."""
    try:
        workbook = load_workbook(BytesIO(file_bytes), read_only=True, data_only=True)
    except (InvalidFileException, OSError, ValueError):
        return False
    try:
        header_row = next(workbook.active.iter_rows(min_row=1, max_row=1, values_only=True), None) or ()
        headers = {re.sub(r"\s+", " ", _text(value).upper()) for value in header_row if value is not None}
        code_headers = HEADER_ALIASES["employee_code"]
        name_headers = HEADER_ALIASES["employee_name"]
        has_attendance_date = bool(headers & ATTENDANCE_DATE_HEADERS)
        has_attendance_status = bool(headers & ATTENDANCE_STATUS_HEADERS)
        return bool(headers & code_headers) and bool(headers & name_headers) and not (
            has_attendance_date and has_attendance_status
        )
    finally:
        workbook.close()


def import_employee_master(file_bytes, filename):
    if not file_bytes:
        raise WorkbookImportError("The master workbook is empty.")
    if len(file_bytes) > 25 * 1024 * 1024:
        raise WorkbookImportError("The workbook exceeds the 25 MB upload limit.")
    if not (filename or "").lower().endswith(".xlsx"):
        raise WorkbookImportError("Upload an .xlsx employee master workbook.")

    file_hash = sha256(file_bytes).hexdigest()
    previous = EmployeeMasterUpload.query.filter_by(file_hash=file_hash).first()

    try:
        workbook = load_workbook(BytesIO(file_bytes), read_only=True, data_only=True)
    except (InvalidFileException, OSError, ValueError) as exc:
        raise WorkbookImportError("The file could not be opened as a valid .xlsx workbook.") from exc

    try:
        sheet = workbook.active
        header_row = next(sheet.iter_rows(min_row=1, max_row=1, values_only=True), None)
        normalized_headers = {
            re.sub(r"\s+", " ", _text(value).upper()): index
            for index, value in enumerate(header_row or ()) if value is not None
        }
        indexes = {}
        for field, aliases in HEADER_ALIASES.items():
            indexes[field] = next((normalized_headers[name] for name in aliases if name in normalized_headers), None)
        missing = [field for field in ("employee_code", "employee_name") if indexes[field] is None]
        if missing:
            raise WorkbookImportError(
                "Could not identify the required employee code and name columns. "
                "Use headers such as EMP CODE and EMP FULL NAME."
            )

        people = {}
        errors = []
        for row_number, row in enumerate(sheet.iter_rows(min_row=2, values_only=True), start=2):
            if not any(value is not None and value != "" for value in row):
                continue
            code = _text(row[indexes["employee_code"]])
            name = _text(row[indexes["employee_name"]])
            if not code or not name:
                errors.append(f"Row {row_number}: employee code or name is missing.")
            elif len(code) > 50 or len(name) > 150:
                errors.append(f"Row {row_number}: employee code or name exceeds the allowed length.")
            elif code in people:
                errors.append(f"Row {row_number}: duplicate employee code in master file.")
            else:
                status_value = _text(row[indexes["status"]]).upper() if indexes["status"] is not None else ""
                if status_value in ACTIVE_STATUSES:
                    active = True
                elif status_value in INACTIVE_STATUSES:
                    active = False
                else:
                    errors.append(f"Row {row_number}: unrecognized employee status.")
                    continue
                def field_value(field, limit):
                    idx = indexes[field]
                    value = _text(row[idx]) if idx is not None else ""
                    return value[:limit] or None
                try:
                    joining_date = _parse_joining_date(
                        row[indexes["joining_date"]] if indexes["joining_date"] is not None else None
                    )
                except ValueError:
                    errors.append(f"Row {row_number}: joining date is not a recognized date.")
                    continue
                people[code] = {
                    "name": name,
                    "designation": field_value("designation", 120),
                    "department": field_value("department", 120),
                    "plant": field_value("plant", 120),
                    "joining_date": joining_date,
                    "enroll_no": field_value("enroll_no", 50),
                    "status": "ACTIVE" if active else "INACTIVE",
                }
            if len(errors) >= 8:
                break

        if errors:
            raise WorkbookImportError("Master workbook validation failed:\n" + "\n".join(errors))
        if not people:
            raise WorkbookImportError("No employee rows were found in the master workbook.")

        clean_filename = (filename or "employee_master.xlsx").replace("\\", "/").rsplit("/", 1)[-1][:255]
        existing = {employee.employee_code: employee for employee in Employee.query.all()}
        # This file is explicitly an authoritative roster: employees missing
        # from it become inactive, while their historical attendance remains.
        # Synchronize loaded Employee objects too. Without this, objects that
        # were ACTIVE in memory can appear unchanged after the bulk update and
        # SQLAlchemy may skip writing their ACTIVE status back to PostgreSQL.
        Employee.query.update({Employee.status: "INACTIVE"}, synchronize_session="fetch")
        added = updated = 0
        active_count = 0
        for code, item in people.items():
            employee = existing.get(code)
            if employee is None:
                employee = Employee(employee_code=code)
                db.session.add(employee)
                added += 1
            else:
                updated += 1
            employee.employee_name = item["name"]
            employee.designation = item["designation"]
            employee.department = item["department"]
            employee.branch = item["plant"]
            employee.joining_date = item["joining_date"]
            employee.enroll_no = item["enroll_no"]
            employee.status = item["status"]
            active_count += item["status"] == "ACTIVE"

        upload = previous or EmployeeMasterUpload(file_name=clean_filename, file_hash=file_hash)
        upload.file_name = clean_filename
        upload.rows_read = len(people)
        upload.employees_active = active_count
        upload.processed_at = datetime.utcnow()
        db.session.add(upload)
        db.session.commit()
        return {"already_imported": False, "reapplied": previous is not None, "file_name": clean_filename,
                "rows_read": len(people), "employees_active": active_count,
                "employees_added": added, "employees_updated": updated}
    except WorkbookImportError:
        db.session.rollback()
        raise
    except (IntegrityError, SQLAlchemyError) as exc:
        db.session.rollback()
        raise WorkbookImportError("The master roster could not be saved to the database.") from exc
    finally:
        workbook.close()
