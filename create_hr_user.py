"""Create a local dashboard login without storing a plaintext password."""

from getpass import getpass

from werkzeug.security import generate_password_hash

from app import app, db
from models import User


def main():
    with app.app_context():
        # The LAN launcher can invoke this on first run before app.py starts.
        # Create the users table if this is a fresh database.
        db.create_all()
        if User.query.count():
            print("Dashboard login already exists; no new account was created.")
            return

        username = input("Username: ").strip()
        full_name = input("Full name: ").strip()
        if not username or not full_name:
            raise SystemExit("Username and full name are required.")
        if User.query.filter_by(username=username).first():
            raise SystemExit("That username already exists.")
        role = input("Role (HR/MANAGEMENT/DIRECTOR) [HR]: ").strip().upper() or "HR"
        if role not in {"HR", "MANAGEMENT", "DIRECTOR"}:
            raise SystemExit("Role must be HR, MANAGEMENT, or DIRECTOR.")
        password = getpass("Password (at least 12 characters): ")
        confirmation = getpass("Confirm password: ")
        if len(password) < 12 or password != confirmation:
            raise SystemExit("Passwords must match and be at least 12 characters.")
        db.session.add(User(
            username=username,
            full_name=full_name,
            role=role,
            password_hash=generate_password_hash(password),
            is_active=True,
        ))
        db.session.commit()
        print(f"Created {role} dashboard login for {username}.")


if __name__ == "__main__":
    main()
