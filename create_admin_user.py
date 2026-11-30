"""Create the first administrator interactively on the dashboard host."""

from getpass import getpass

from werkzeug.security import generate_password_hash

from app import app, db, ensure_admin_role_allowed
from models import User


def main():
    with app.app_context():
        db.create_all()
        ensure_admin_role_allowed()
        if User.query.filter_by(role="ADMIN").first():
            print("An administrator account already exists; no new account was created.")
            return

        username = input("Admin username: ").strip()
        full_name = input("Admin full name: ").strip()
        if not username or not full_name:
            raise SystemExit("Username and full name are required.")
        if User.query.filter_by(username=username).first():
            raise SystemExit("That username already exists. Choose a different username.")
        password = getpass("Admin password (at least 12 characters): ")
        confirmation = getpass("Confirm admin password: ")
        if len(password) < 12 or password != confirmation:
            raise SystemExit("Passwords must match and be at least 12 characters.")

        db.session.add(User(
            username=username,
            full_name=full_name,
            role="ADMIN",
            password_hash=generate_password_hash(password),
            is_active=True,
        ))
        db.session.commit()
        print("Admin account created. Sign in at /login and open /admin.")


if __name__ == "__main__":
    main()
