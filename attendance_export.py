"""Build a shareable Excel report using the active dashboard filters."""

from collections import defaultdict
from datetime import timedelta
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.worksheet.table import Table, TableStyleInfo
from sqlalchemy import func

from extensions import db
from models import Attendance, Employee


CATEGORY_LABELS = {
    "present": "Present",
    "absent": "Absent",
    "leave": "Leave",
    "unplanned": "Unplanned",
}
OFF_CODES = {"", "-", "WO", "HO"}


def build_attendance_workbook(start_date, end_date, department, plant, classify_status, classify_shift, employee_code=None):
    employee_query = Employee.query.filter(func.upper(Employee.status) == "ACTIVE")
    if department:
        employee_query = employee_query.filter(Employee.department == department)
    if plant:
        employee_query = employee_query.filter(Employee.branch == plant)
    if employee_code:
        employee_query = employee_query.filter(Employee.employee_code == employee_code)
    employees = employee_query.order_by(Employee.employee_code).all()
    employees_by_id = {employee.id: employee for employee in employees}
    employee_ids = list(employees_by_id)

    attendance_query = Attendance.query.join(Employee).filter(
        Attendance.attendance_date >= start_date,
        Attendance.attendance_date <= end_date,
        func.upper(Employee.status) == "ACTIVE",
    )
    if department:
        attendance_query = attendance_query.filter(Employee.department == department)
    if plant:
        attendance_query = attendance_query.filter(Employee.branch == plant)
    if employee_code:
        attendance_query = attendance_query.filter(Employee.employee_code == employee_code)
    records = attendance_query.order_by(
        Attendance.attendance_date,
        Attendance.employee_id,
        Attendance.imported_at,
        Attendance.id,
    ).all()

    # Aggregate one latest row per employee/day for consistent headcounts.
    latest_by_employee_day = {}
    for record in records:
        latest_by_employee_day[(record.employee_id, record.attendance_date)] = record

    shift_keys = ("day_present", "day_absent", "night_present", "night_absent")
    daily_counts = defaultdict(lambda: {key: 0 for key in (*CATEGORY_LABELS, "off", "unclassified", *shift_keys)})
    employee_counts = {
        employee_id: {key: 0 for key in (*CATEGORY_LABELS, "off", "unclassified", *shift_keys, "days")}
        for employee_id in employee_ids
    }
    for (employee_id, attendance_date), record in latest_by_employee_day.items():
        category = classify_status(record.attendance_status)
        if category in CATEGORY_LABELS:
            key = category
        elif category == "off":
            key = "off"
        else:
            key = "unclassified"
        daily_counts[attendance_date][key] += 1
        employee_counts[employee_id][key] += 1
        shift = classify_shift(record.shift_start)
        if shift and category in {"present", "absent"}:
            daily_counts[attendance_date][f"{shift}_{category}"] += 1
            employee_counts[employee_id][f"{shift}_{category}"] += 1
        employee_counts[employee_id]["days"] += 1

    category_totals = {
        key: sum(counts[key] for counts in daily_counts.values())
        for key in (*CATEGORY_LABELS, "off", "unclassified")
    }

    workbook = Workbook()
    summary = workbook.active
    summary.title = "Summary"
    summary.sheet_view.showGridLines = False
    summary.merge_cells("A1:F1")
    summary["A1"] = "Attendance Summary"
    summary["A1"].font = Font(name="Aptos Display", size=18, bold=True, color="FFFFFF")
    summary["A1"].fill = PatternFill("solid", fgColor="164E48")
    summary["A1"].alignment = Alignment(vertical="center")
    summary.row_dimensions[1].height = 34

    filters = [
        ("From", start_date),
        ("To", end_date),
        ("Department", department or "All departments"),
        ("Plant", plant or "All plants"),
        ("Employee code", employee_code or "All employees"),
    ]
    for row_number, (label, value) in enumerate(filters, start=3):
        summary.cell(row_number, 1, label).font = Font(bold=True, color="42565C")
        cell = summary.cell(row_number, 2, value)
        if row_number in (3, 4):
            cell.number_format = "dd mmm yyyy"

    summary["D3"] = "Active employees"
    summary["E3"] = len(employees)
    summary["D4"] = "Employees with attendance"
    summary["E4"] = len({employee_id for employee_id, _day in latest_by_employee_day})
    summary["D5"] = "Attendance detail rows"
    summary["E5"] = len(records)
    for row_number in range(3, 6):
        summary.cell(row_number, 4).font = Font(bold=True, color="42565C")
        summary.cell(row_number, 5).font = Font(bold=True, color="164E48")

    summary_headers = ["Status", "Employee-days"]
    summary.append([])
    summary.cell(8, 1, "Period totals")
    summary.cell(8, 1).font = Font(bold=True, size=12, color="164E48")
    for column, heading in enumerate(summary_headers, start=1):
        cell = summary.cell(9, column, heading)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="247A6C")
    status_rows = [
        (CATEGORY_LABELS[key], category_totals[key]) for key in CATEGORY_LABELS
    ] + [("Off / holiday", category_totals["off"]), ("Unclassified", category_totals["unclassified"])]
    for row_number, values in enumerate(status_rows, start=10):
        summary.cell(row_number, 1, values[0])
        summary.cell(row_number, 2, values[1])

    daily_header_row = 18
    daily_headers = ["Date", "Present", "Absent", "Leave", "Unplanned", "Off / holiday", "Unclassified",
                    "Day Present", "Day Absent", "Night Present", "Night Absent"]
    summary.cell(daily_header_row - 1, 1, "Daily totals")
    summary.cell(daily_header_row - 1, 1).font = Font(bold=True, size=12, color="164E48")
    for column, heading in enumerate(daily_headers, start=1):
        cell = summary.cell(daily_header_row, column, heading)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="247A6C")
    current_day = start_date
    while current_day <= end_date:
        values = daily_counts[current_day]
        row = [current_day] + [values[key] for key in (*CATEGORY_LABELS, "off", "unclassified", *shift_keys)]
        summary.append(row)
        summary.cell(summary.max_row, 1).number_format = "dd mmm yyyy"
        current_day += timedelta(days=1)

    monthly_sheet = workbook.create_sheet("Monthly Shift Summary")
    monthly_headers = ["Month", "Day Present", "Day Absent", "Night Present", "Night Absent",
                       "Present Total", "Absent Total", "Active Employees"]
    monthly_sheet.append(monthly_headers)
    monthly_values = defaultdict(lambda: {key: 0 for key in shift_keys})
    for attendance_day, values in daily_counts.items():
        month_label = attendance_day.strftime("%Y-%m")
        for key in shift_keys:
            monthly_values[month_label][key] += values[key]
    if not monthly_values:
        monthly_values[start_date.strftime("%Y-%m")] = {key: 0 for key in shift_keys}
    for month_label in sorted(monthly_values):
        values = monthly_values[month_label]
        monthly_sheet.append([month_label, values["day_present"], values["day_absent"],
                              values["night_present"], values["night_absent"],
                              values["day_present"] + values["night_present"],
                              values["day_absent"] + values["night_absent"], len(employees)])

    employee_sheet = workbook.create_sheet("Employee Summary")
    employee_headers = [
        "Employee Code", "Employee Name", "Designation", "Department", "Branch", "Joining Date", "Enroll No",
        "Present", "Absent", "Leave", "Unplanned", "Off / holiday", "Unclassified",
        "Day Present", "Day Absent", "Night Present", "Night Absent", "Days with records",
    ]
    employee_sheet.append(employee_headers)
    for employee in employees:
        counts = employee_counts[employee.id]
        employee_sheet.append([
            employee.employee_code,
            employee.employee_name,
            employee.designation,
            employee.department,
            employee.branch,
            employee.joining_date,
            employee.enroll_no,
            counts["present"], counts["absent"], counts["leave"], counts["unplanned"],
            counts["off"], counts["unclassified"], counts["day_present"], counts["day_absent"],
            counts["night_present"], counts["night_absent"], counts["days"],
        ])

    detail_sheet = workbook.create_sheet("Attendance Details")
    detail_headers = [
        "Source Serial", "Employee Code", "Employee Name", "Designation", "Department", "Branch", "Joining Date", "Enroll No",
        "Attendance Date", "Source Status", "Shift Class", "Shift Start", "Shift End", "Shift Duration (minutes)",
        "Actual In", "Actual Out", "Worked Duration (minutes)", "Late In (minutes)",
        "Late Out (minutes)", "Early In (minutes)", "Early Out (minutes)",
        "Less Work (minutes)", "More Work (minutes)", "Reason", "Source Row",
    ]
    detail_sheet.append(detail_headers)
    for record in records:
        employee = employees_by_id[record.employee_id]
        detail_sheet.append([
            record.source_serial, employee.employee_code, employee.employee_name,
            employee.designation, employee.department, employee.branch,
            employee.joining_date, employee.enroll_no,
            record.attendance_date, record.attendance_status,
            (classify_shift(record.shift_start) or "Unclassified").title(),
            record.shift_start, record.shift_end,
            record.shift_minutes, record.actual_in, record.actual_out, record.worked_minutes,
            record.late_minutes, record.late_out_minutes, record.early_in_minutes,
            record.early_exit_minutes, record.less_work_minutes, record.more_work_minutes,
            record.reason, record.source_row,
        ])

    header_fill = PatternFill("solid", fgColor="164E48")
    thin_bottom = Border(bottom=Side(style="thin", color="DCE5E2"))
    for worksheet in (employee_sheet, detail_sheet, monthly_sheet):
        worksheet.freeze_panes = "A2"
        worksheet.auto_filter.ref = worksheet.dimensions
        for cell in worksheet[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = header_fill
            cell.alignment = Alignment(vertical="center", wrap_text=True)
        worksheet.row_dimensions[1].height = 32
        for row in worksheet.iter_rows(min_row=2):
            for cell in row:
                cell.border = thin_bottom
                if cell.is_date:
                    if (worksheet is employee_sheet and cell.column == 6) or (
                        worksheet is detail_sheet and cell.column in {7, 9}
                    ):
                        cell.number_format = "dd mmm yyyy"
                    else:
                        cell.number_format = "h:mm AM/PM"
        if worksheet.max_row > 1:
            table = Table(displayName=f"{worksheet.title.replace(' ', '')}Table", ref=worksheet.dimensions)
            table.tableStyleInfo = TableStyleInfo(
                name="TableStyleMedium4", showFirstColumn=False, showLastColumn=False,
                showRowStripes=True, showColumnStripes=False,
            )
            worksheet.add_table(table)

    summary.freeze_panes = "A9"
    summary.column_dimensions["A"].width = 27
    summary.column_dimensions["B"].width = 22
    summary.column_dimensions["D"].width = 28
    summary.column_dimensions["E"].width = 22
    for column in range(1, len(daily_headers) + 1):
        summary.column_dimensions[chr(64 + column)].width = max(summary.column_dimensions[chr(64 + column)].width or 0, 16)
    for cell in summary[daily_header_row]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="247A6C")
    for sheet in (employee_sheet, detail_sheet):
        for column_cells in sheet.columns:
            column_letter = column_cells[0].column_letter
            header = str(column_cells[0].value or "")
            sheet.column_dimensions[column_letter].width = min(max(len(header) + 3, 14), 34)
        sheet.sheet_view.showGridLines = False
    detail_sheet.column_dimensions["X"].width = 36

    output = BytesIO()
    workbook.save(output)
    output.seek(0)
    return output.getvalue()
