"""Initialize the production database before the web workers start."""

from app import app, db, ensure_admin_role_allowed, ensure_attendance_columns, ensure_employee_columns


def main():
    with app.app_context():
        db.create_all()
        ensure_admin_role_allowed()
        ensure_attendance_columns()
        ensure_employee_columns()
        print("Attendance database schema is ready.")


if __name__ == "__main__":
    main()
