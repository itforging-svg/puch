"""Import the attendance workbook format used by the HR report."""

from collections import Counter
from datetime import date, datetime, time, timedelta
from hashlib import sha256
from io import BytesIO
import re

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException
from psycopg2.extras import execute_values
from sqlalchemy import insert
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from extensions import db
from models import Attendance, Employee, UploadHistory, EmployeeMasterUpload


class WorkbookImportError(ValueError):
    """Raised when an attendance workbook cannot be safely imported."""


REQUIRED_HEADERS = {
    "ALPHA EMP CODE",
    "EMP FULL NAME",
    "ON DATE",
    "AB LEAVE",
}
ATTENDANCE_HEADER_ALIASES = {
    "ALPHA EMP CODE": {"ALPHA EMP CODE", "EMPLOYEE CODE", "EMP CODE", "EMPLOYEE ID", "EMP ID", "CODE"},
    "EMP FULL NAME": {"EMP FULL NAME", "EMPLOYEE FULL NAME", "EMPLOYEE NAME", "EMP NAME", "FULL NAME", "NAME"},
    "ON DATE": {"ON DATE", "ATTENDANCE DATE", "DATE", "WORK DATE"},
    "AB LEAVE": {"AB LEAVE", "ATTENDANCE STATUS", "STATUS", "DAILY STATUS", "LEAVE CODE"},
    "SR NO": {"SR NO", "SERIAL NO", "SOURCE SERIAL", "S NO"},
    "PLANT": {"PLANT", "PLANT NAME", "BRANCH", "BRANCH NAME", "LOCATION"},
    "DEPARTMENT": {"DEPARTMENT", "DEPT", "DEPARTMENT NAME"},
    "DESIG NAME": {"DESIG NAME", "DESIGNATION", "JOB TITLE"},
    "JOINING DATE": {"JOINING DATE", "DATE OF JOINING", "DOJ", "JOIN DATE"},
    "ENROLL NO": {"ENROLL NO", "ENROLL NUMBER", "ENROLLMENT NO", "ENROLLMENT NUMBER", "ENROLLMENT ID"},
    "SHIFT START TIME": {"SHIFT START TIME", "SHIFT START", "START TIME"},
    "SHIFT END TIME": {"SHIFT END TIME", "SHIFT END", "END TIME"},
    "SHIFT DUR": {"SHIFT DUR", "SHIFT DURATION", "SCHEDULED DURATION"},
    "ACTUAL IN TIME": {"ACTUAL IN TIME", "ACTUAL IN", "IN TIME", "PUNCH IN"},
    "ACTUAL OUT TIME": {"ACTUAL OUT TIME", "ACTUAL OUT", "OUT TIME", "PUNCH OUT"},
    "DURATION": {"DURATION", "WORKED DURATION", "WORK DURATION"},
    "LATE IN": {"LATE IN", "LATE IN TIME"},
    "LATE OUT": {"LATE OUT", "LATE OUT TIME"},
    "EARLY IN": {"EARLY IN", "EARLY IN TIME"},
    "EARLY OUT": {"EARLY OUT", "EARLY OUT TIME"},
    "LESS WORK": {"LESS WORK", "LESS WORK TIME"},
    "MORE WORK": {"MORE WORK", "MORE WORK TIME"},
    "REASON": {"REASON", "REMARK", "REMARKS"},
}


def _text(value):
    return "" if value is None else str(value).strip()


def _parse_date(value, row_number):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        for date_format in ("%d-%m-%Y", "%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y"):
            try:
                return datetime.strptime(value.strip(), date_format).date()
            except ValueError:
                continue
    raise WorkbookImportError(f"Row {row_number}: ON DATE is missing or invalid.")


def _parse_joining_date(value, row_number):
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    for date_format in ("%d-%m-%Y", "%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%d.%m.%Y"):
        try:
            return datetime.strptime(str(value).strip(), date_format).date()
        except ValueError:
            continue
    raise WorkbookImportError(f"Row {row_number}: JOINING DATE is invalid.")


def _parse_time(value):
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.time()
    if isinstance(value, time):
        return value.replace(tzinfo=None)
    if isinstance(value, timedelta):
        minutes = int(value.total_seconds() // 60) % (24 * 60)
        return time(minutes // 60, minutes % 60)
    if isinstance(value, (int, float)):
        minutes = int(round(float(value) * 24 * 60)) % (24 * 60)
        return time(minutes // 60, minutes % 60)
    if isinstance(value, str):
        value = value.strip()
        for time_format in ("%H:%M:%S", "%H:%M", "%I:%M:%S %p", "%I:%M %p"):
            try:
                return datetime.strptime(value, time_format).time()
            except ValueError:
                continue
    return None


def _duration_minutes(value):
    if value is None or value == "":
        return None
    if isinstance(value, timedelta):
        return max(0, int(round(value.total_seconds() / 60)))
    if isinstance(value, datetime):
        value = value.time()
    if isinstance(value, time):
        return value.hour * 60 + value.minute
    if isinstance(value, (int, float)):
        return max(0, int(round(float(value) * 24 * 60)))
    if isinstance(value, str):
        match = re.fullmatch(r"\s*(\d{1,3}):(\d{2})(?::(\d{2}))?\s*", value)
        if match:
            hours, minutes, seconds = (int(part or 0) for part in match.groups())
            return hours * 60 + minutes + (1 if seconds >= 30 else 0)
        parsed = _parse_time(value)
        if parsed:
            return parsed.hour * 60 + parsed.minute
    return None


def _minutes_cell(row, header_indexes, header):
    index = header_indexes.get(header)
    return _duration_minutes(row[index]) if index is not None else None


def _value(row, header_indexes, header):
    index = header_indexes.get(header)
    return row[index] if index is not None else None


def import_attendance_workbook(file_bytes, filename, reprocess=False):
    if not file_bytes:
        raise WorkbookImportError("The uploaded workbook is empty.")
    if len(file_bytes) > 25 * 1024 * 1024:
        raise WorkbookImportError("The workbook exceeds the 25 MB upload limit.")
    if not (filename or "").lower().endswith(".xlsx"):
        raise WorkbookImportError("Upload an .xlsx workbook.")

    file_hash = sha256(file_bytes).hexdigest()
    previous = UploadHistory.query.filter_by(file_hash=file_hash).first()
    if previous and not reprocess:
        return {
            "already_imported": True,
            "file_name": previous.file_name,
            "rows_imported": previous.rows_imported or 0,
            "employees_added": 0,
            "employees_updated": 0,
            "status_counts": {},
        }

    try:
        workbook = load_workbook(BytesIO(file_bytes), read_only=True, data_only=True)
    except (InvalidFileException, OSError, ValueError) as exc:
        raise WorkbookImportError("The file could not be opened as a valid .xlsx workbook.") from exc

    try:
        sheet = workbook.active
        header_row = next(sheet.iter_rows(min_row=1, max_row=1, values_only=True), None)
        if not header_row:
            raise WorkbookImportError("The workbook has no header row.")
        source_headers = {
            re.sub(r"\s+", " ", _text(label).upper()): index
            for index, label in enumerate(header_row)
            if label is not None
        }
        headers = {
            canonical: next((source_headers[alias] for alias in aliases if alias in source_headers), None)
            for canonical, aliases in ATTENDANCE_HEADER_ALIASES.items()
        }
        headers = {canonical: index for canonical, index in headers.items() if index is not None}
        missing = sorted(REQUIRED_HEADERS - set(headers))
        if missing:
            raise WorkbookImportError(
                "Required columns are missing: " + ", ".join(missing)
            )

        parsed_rows = []
        employee_source = {}
        seen_days = set()
        status_counts = Counter()
        validation_errors = []

        for row_number, row in enumerate(
            sheet.iter_rows(min_row=2, values_only=True), start=2
        ):
            if not any(value is not None and value != "" for value in row):
                continue
            employee_code = _text(_value(row, headers, "ALPHA EMP CODE"))
            employee_name = _text(_value(row, headers, "EMP FULL NAME"))
            if not employee_code or not employee_name:
                validation_errors.append(f"Row {row_number}: employee code or name is missing.")
                if len(validation_errors) >= 8:
                    break
                continue
            if len(employee_code) > 50 or len(employee_name) > 150:
                validation_errors.append(f"Row {row_number}: employee code or name is too long.")
                if len(validation_errors) >= 8:
                    break
                continue

            try:
                attendance_date = _parse_date(_value(row, headers, "ON DATE"), row_number)
            except WorkbookImportError as exc:
                validation_errors.append(str(exc))
                if len(validation_errors) >= 8:
                    break
                continue

            key = (employee_code, attendance_date)
            if key in seen_days:
                validation_errors.append(
                    f"Row {row_number}: employee has more than one attendance row for the same date."
                )
                if len(validation_errors) >= 8:
                    break
                continue
            seen_days.add(key)

            designation = _text(_value(row, headers, "DESIG NAME")) or None
            department = _text(_value(row, headers, "DEPARTMENT")) or None
            branch = _text(_value(row, headers, "PLANT")) or None
            joining_date = _parse_joining_date(_value(row, headers, "JOINING DATE"), row_number)
            enroll_no = _text(_value(row, headers, "ENROLL NO")) or None
            employee_values = (employee_name, designation, department, branch, joining_date,
                               enroll_no[:50] if enroll_no else None)
            previous_values = employee_source.get(employee_code)
            if previous_values and previous_values[0] != employee_values[0]:
                validation_errors.append(
                    f"Row {row_number}: employee code is associated with conflicting names."
                )
                if len(validation_errors) >= 8:
                    break
                continue
            employee_source[employee_code] = employee_values

            raw_status = _text(_value(row, headers, "AB LEAVE")) or "-"
            status_counts[raw_status.upper()] += 1
            raw_serial = _value(row, headers, "SR NO")
            try:
                source_serial = int(raw_serial) if raw_serial is not None else None
            except (TypeError, ValueError):
                source_serial = None
            parsed_rows.append({
                "employee_code": employee_code,
                "attendance_date": attendance_date,
                "attendance_status": raw_status[:30],
                "source_serial": source_serial,
                "shift_start": _parse_time(_value(row, headers, "SHIFT START TIME")),
                "shift_end": _parse_time(_value(row, headers, "SHIFT END TIME")),
                "shift_minutes": _minutes_cell(row, headers, "SHIFT DUR"),
                "actual_in": _parse_time(_value(row, headers, "ACTUAL IN TIME")),
                "actual_out": _parse_time(_value(row, headers, "ACTUAL OUT TIME")),
                "worked_minutes": _minutes_cell(row, headers, "DURATION"),
                "late_minutes": _minutes_cell(row, headers, "LATE IN"),
                "late_out_minutes": _minutes_cell(row, headers, "LATE OUT"),
                "early_in_minutes": _minutes_cell(row, headers, "EARLY IN"),
                "early_exit_minutes": _minutes_cell(row, headers, "EARLY OUT"),
                "less_work_minutes": _minutes_cell(row, headers, "LESS WORK"),
                "more_work_minutes": _minutes_cell(row, headers, "MORE WORK"),
                "reason": _text(_value(row, headers, "REASON")) or None,
                "source_row": row_number,
            })

        if validation_errors:
            details = "\n".join(validation_errors)
            more = "\nFurther row errors omitted." if len(validation_errors) >= 8 else ""
            raise WorkbookImportError(f"Workbook validation failed:\n{details}{more}")
        if not parsed_rows:
            raise WorkbookImportError("No attendance rows were found below the headers.")

        clean_filename = (filename or "attendance.xlsx").replace("\\", "/").rsplit("/", 1)[-1][:255]
        employees = Employee.query.filter(
            Employee.employee_code.in_(employee_source.keys())
        ).all()
        employee_by_code = {employee.employee_code: employee for employee in employees}
        employees_added = 0
        employees_updated = 0
        authoritative_master_exists = EmployeeMasterUpload.query.first() is not None
        for employee_code, (employee_name, designation, department, branch, joining_date, enroll_no) in employee_source.items():
            employee = employee_by_code.get(employee_code)
            created_here = employee is None
            if employee is None:
                employee = Employee(employee_code=employee_code,
                                    status="INACTIVE" if authoritative_master_exists else "ACTIVE")
                db.session.add(employee)
                employee_by_code[employee_code] = employee
                employees_added += 1
            else:
                employees_updated += 1
            # After a master roster is uploaded, only that roster controls
            # employee profile/status. Attendance workbooks then only add history.
            if not authoritative_master_exists or created_here:
                employee.employee_name = employee_name
                employee.designation = designation
                employee.department = department
                employee.branch = branch
                employee.joining_date = joining_date
                employee.enroll_no = enroll_no
            if not authoritative_master_exists:
                employee.status = "ACTIVE"

        db.session.flush()
        employee_ids = [employee.id for employee in employee_by_code.values()]
        date_start = min(item["attendance_date"] for item in parsed_rows)
        date_end = max(item["attendance_date"] for item in parsed_rows)
        existing_records = db.session.query(
            Attendance.id,
            Attendance.employee_id,
            Attendance.attendance_date,
        ).filter(
            Attendance.employee_id.in_(employee_ids),
            Attendance.attendance_date >= date_start,
            Attendance.attendance_date <= date_end,
        ).all()
        existing_id_by_key = {
            (employee_id, attendance_date): attendance_id
            for attendance_id, employee_id, attendance_date in existing_records
        }

        now_utc = datetime.utcnow()
        insert_rows = []
        update_rows = []
        for item in parsed_rows:
            employee = employee_by_code[item.pop("employee_code")]
            key = (employee.id, item["attendance_date"])
            item["employee_id"] = employee.id
            item["source_file"] = file_hash
            item["imported_at"] = now_utc
            existing_id = existing_id_by_key.get(key)
            if existing_id is None:
                insert_rows.append(item)
            else:
                item["id"] = existing_id
                update_rows.append(item)

        batch_size = 1000
        for start in range(0, len(insert_rows), batch_size):
            db.session.execute(insert(Attendance).values(insert_rows[start:start + batch_size]))

        if update_rows:
            conn = db.session.connection()
            if conn.dialect.name == "postgresql":
                update_sql = """
                    UPDATE attendance AS a SET
                        employee_id = v.employee_id,
                        attendance_date = v.attendance_date,
                        attendance_status = v.attendance_status,
                        source_serial = v.source_serial,
                        shift_start = v.shift_start,
                        shift_end = v.shift_end,
                        shift_minutes = v.shift_minutes,
                        actual_in = v.actual_in,
                        actual_out = v.actual_out,
                        worked_minutes = v.worked_minutes,
                        late_minutes = v.late_minutes,
                        late_out_minutes = v.late_out_minutes,
                        early_in_minutes = v.early_in_minutes,
                        early_exit_minutes = v.early_exit_minutes,
                        less_work_minutes = v.less_work_minutes,
                        more_work_minutes = v.more_work_minutes,
                        reason = v.reason,
                        source_file = v.source_file,
                        source_row = v.source_row,
                        imported_at = v.imported_at
                    FROM (VALUES %s) AS v(
                        id, employee_id, attendance_date, attendance_status, source_serial,
                        shift_start, shift_end, shift_minutes, actual_in, actual_out,
                        worked_minutes, late_minutes, late_out_minutes, early_in_minutes,
                        early_exit_minutes, less_work_minutes, more_work_minutes,
                        reason, source_file, source_row, imported_at
                    )
                    WHERE a.id = v.id
                """
                template = (
                    "(%s::integer, %s::integer, %s::date, %s::varchar, %s::integer, "
                    "%s::time, %s::time, %s::integer, %s::time, %s::time, "
                    "%s::integer, %s::integer, %s::integer, %s::integer, "
                    "%s::integer, %s::integer, %s::integer, "
                    "%s::text, %s::varchar, %s::integer, %s::timestamp)"
                )
                tuples = [
                    (
                        r["id"], r["employee_id"], r["attendance_date"], r["attendance_status"], r["source_serial"],
                        r["shift_start"], r["shift_end"], r["shift_minutes"], r["actual_in"], r["actual_out"],
                        r["worked_minutes"], r["late_minutes"], r["late_out_minutes"], r["early_in_minutes"],
                        r["early_exit_minutes"], r["less_work_minutes"], r["more_work_minutes"],
                        r["reason"], r["source_file"], r["source_row"], r["imported_at"],
                    )
                    for r in update_rows
                ]
                with conn.connection.cursor() as cursor:
                    execute_values(cursor, update_sql, tuples, template=template, page_size=batch_size)
            else:
                db.session.bulk_update_mappings(Attendance, update_rows)

        history = previous or UploadHistory(file_name=clean_filename, file_hash=file_hash)
        history.file_name = clean_filename
        history.status = "COMPLETED"
        history.rows_read = len(parsed_rows)
        history.rows_imported = len(parsed_rows)
        history.rows_rejected = 0
        history.processed_at = datetime.utcnow()
        db.session.add(history)
        db.session.commit()
        return {
            "already_imported": False,
            "file_name": clean_filename,
            "rows_imported": len(parsed_rows),
            "employees_added": employees_added,
            "employees_updated": employees_updated,
            "status_counts": dict(status_counts),
        }
    except WorkbookImportError:
        db.session.rollback()
        raise
    except (IntegrityError, SQLAlchemyError) as exc:
        db.session.rollback()
        raise WorkbookImportError(
            "The workbook could not be saved. Check for duplicate employee/date records and try again."
        ) from exc
    finally:
        workbook.close()
