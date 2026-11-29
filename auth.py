import os
import re
import secrets
from functools import wraps
from datetime import datetime, timezone

from flask import (
    Blueprint, render_template, request, redirect, url_for,
    flash, session, abort
)
from werkzeug.security import generate_password_hash, check_password_hash

auth_bp = Blueprint("auth", __name__)


def install_auth(app, connect_database, fetch_all, send_owner_notification):
    """Install role-based authentication on the existing Flask app."""

    auth_ready = {"value": False}

    def initialize_auth_database():
        if auth_ready["value"]:
            return

        connection = connect_database()
        cursor = connection.cursor()
        try:
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    user_id INT AUTO_INCREMENT PRIMARY KEY,
                    full_name VARCHAR(150) NOT NULL,
                    email VARCHAR(254) NOT NULL UNIQUE,
                    password_hash VARCHAR(255) NOT NULL,
                    role ENUM('admin','student') NOT NULL DEFAULT 'student',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)

            # Safe, additive migration: old achievement rows remain unassigned.
            cursor.execute("""
                SELECT COUNT(*) FROM information_schema.COLUMNS
                WHERE TABLE_SCHEMA = DATABASE()
                  AND TABLE_NAME = 'achievements'
                  AND COLUMN_NAME = 'user_id'
            """)
            if cursor.fetchone()[0] == 0:
                cursor.execute(
                    "ALTER TABLE achievements ADD COLUMN user_id INT NULL"
                )
            cursor.execute("""
                SELECT COUNT(*) FROM information_schema.STATISTICS
                WHERE TABLE_SCHEMA = DATABASE()
                  AND TABLE_NAME = 'achievements'
                  AND INDEX_NAME = 'idx_achievements_user_id'
            """)
            if cursor.fetchone()[0] == 0:
                cursor.execute(
                    "CREATE INDEX idx_achievements_user_id ON achievements(user_id)"
                )

            admin_email = os.environ.get("ADMIN_EMAIL", "").strip().lower()
            admin_password = os.environ.get("ADMIN_PASSWORD", "")
            admin_name = os.environ.get("ADMIN_NAME", "AchievementHub Admin").strip()

            if admin_email and admin_password:
                cursor.execute(
                    "SELECT user_id, role FROM users WHERE email = %s",
                    (admin_email,)
                )
                existing = cursor.fetchone()

                if existing:
                    if existing[1] != "admin":
                        raise RuntimeError(
                            "ADMIN_EMAIL belongs to a student account. "
                            "Use a separate admin email or securely migrate "
                            "that account before enabling admin access."
                        )
                    cursor.execute(
                        """
                        UPDATE users
                        SET full_name=%s, password_hash=%s
                        WHERE email=%s AND role='admin'
                        """,
                        (
                            admin_name,
                            generate_password_hash(admin_password),
                            admin_email
                        )
                    )
                else:
                    cursor.execute(
                        """
                        INSERT INTO users (full_name, email, password_hash, role)
                        VALUES (%s, %s, %s, 'admin')
                        """,
                        (admin_name, admin_email,
                         generate_password_hash(admin_password))
                    )

            connection.commit()
            auth_ready["value"] = True
        finally:
            cursor.close()
            connection.close()

    def client_details():
        now = datetime.now(timezone.utc).astimezone().strftime(
            "%Y-%m-%d %H:%M:%S %Z"
        )
        return (
            f"Time: {now}\n"
            f"Page: {request.path}\n"
            f"IP address: {request.remote_addr or 'Unavailable'}\n"
            f"Browser/device: {request.user_agent.string or 'Unavailable'}\n"
        )

    # Replace the original basic visitor alert with an alert that can
    # include the signed-in account email when the visitor has logged in.
    existing_hooks = app.before_request_funcs.get(None, [])
    app.before_request_funcs[None] = [
        hook for hook in existing_hooks
        if hook.__name__ != "notify_first_visit_in_session"
    ]

    @app.context_processor
    def provide_csrf_token():
        def csrf_token():
            token = session.get("_csrf_token")
            if not token:
                token = secrets.token_urlsafe(32)
                session["_csrf_token"] = token
            return token
        return {"csrf_token": csrf_token}

    @app.before_request
    def initialize_auth_and_protect_routes():
        # CSRF check for every state-changing form submission.
        if request.method == "POST":
            expected_token = session.get("_csrf_token", "")
            submitted_token = request.form.get("_csrf_token", "")
            if (
                not expected_token
                or not submitted_token
                or not secrets.compare_digest(expected_token, submitted_token)
            ):
                abort(400, description="Invalid or missing CSRF token.")

        initialize_auth_database()

        endpoint = request.endpoint or ""
        role = session.get("user_role")

        admin_endpoints = {"edit", "delete", "auth.admin_dashboard"}
        if endpoint in admin_endpoints and role != "admin":
            flash("Only the administrator can edit or delete achievements.", "error")
            if role == "student":
                return redirect(url_for("auth.student_dashboard"))
            return redirect(url_for("auth.admin_login"))

        if endpoint == "add" and role not in {"admin", "student"}:
            flash("Please sign in to add an achievement.", "error")
            return redirect(url_for("auth.student_login"))

        if endpoint == "auth.student_dashboard" and role != "student":
            flash("Please sign in with your student account.", "error")
            return redirect(url_for("auth.student_login"))

    @app.before_request
    def notify_first_visit_with_available_details():
        if (
            request.method == "GET"
            and request.endpoint not in {"health", "robots", "sitemap", "static"}
            and not session.get("owner_visit_notified")
        ):
            session["owner_visit_notified"] = True
            details = "A visitor opened your website.\n\n" + client_details()

            if session.get("user_email"):
                details += (
                    f"Signed-in email: {session.get('user_email')}\n"
                    f"Account name: {session.get('user_name', 'Unavailable')}\n"
                    f"Account role: {session.get('user_role', 'Unavailable')}\n"
                )
            else:
                details += (
                    "Email: Not available because this visitor has not "
                    "registered or signed in.\n"
                )

            send_owner_notification("New website visit", details)

    @auth_bp.route("/register", methods=["GET", "POST"])
    def student_register():
        if request.method == "POST":
            full_name = request.form.get("full_name", "").strip()
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")

            if len(full_name) < 2:
                flash("Enter your full name.", "error")
                return render_template("register.html"), 400

            if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
                flash("Enter a valid email address.", "error")
                return render_template("register.html"), 400

            if len(password) < 8:
                flash("Password must contain at least 8 characters.", "error")
                return render_template("register.html"), 400

            connection = connect_database()
            cursor = connection.cursor()
            try:
                cursor.execute(
                    "SELECT user_id FROM users WHERE email=%s",
                    (email,)
                )
                if cursor.fetchone():
                    flash("This email is already registered. Please sign in.", "error")
                    return render_template("register.html"), 409

                cursor.execute(
                    """
                    INSERT INTO users (full_name, email, password_hash, role)
                    VALUES (%s, %s, %s, 'student')
                    """,
                    (full_name, email, generate_password_hash(password))
                )
                new_user_id = cursor.lastrowid
                connection.commit()
            finally:
                cursor.close()
                connection.close()

            session.clear()
            session["user_id"] = new_user_id
            session["user_name"] = full_name
            session["user_email"] = email
            session["user_role"] = "student"

            send_owner_notification(
                "New student registration",
                "A student created an account.\n\n"
                f"Name: {full_name}\nEmail: {email}\nRole: Student\n"
                + client_details()
            )
            flash("Your student account has been created.", "success")
            return redirect(url_for("auth.student_dashboard"))

        return render_template("register.html")

    @auth_bp.route("/login", methods=["GET", "POST"])
    def student_login():
        if request.method == "POST":
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")

            users = fetch_all(
                """
                SELECT user_id, full_name, email, password_hash, role
                FROM users WHERE email=%s LIMIT 1
                """,
                (email,)
            )

            user = users[0] if users else None
            if (
                not user
                or user.get("role") != "student"
                or not check_password_hash(user["password_hash"], password)
            ):
                flash("Incorrect student email or password.", "error")
                return render_template("login.html"), 401

            session.clear()
            session["user_id"] = user["user_id"]
            session["user_name"] = user["full_name"]
            session["user_email"] = user["email"]
            session["user_role"] = "student"

            send_owner_notification(
                "Student login",
                f"Student signed in.\nName: {user['full_name']}\n"
                f"Email: {user['email']}\nRole: Student\n"
                + client_details()
            )
            flash("Welcome back!", "success")
            return redirect(url_for("auth.student_dashboard"))

        return render_template("login.html")

    @auth_bp.route("/admin/login", methods=["GET", "POST"])
    def admin_login():
        if request.method == "POST":
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")

            users = fetch_all(
                """
                SELECT user_id, full_name, email, password_hash, role
                FROM users WHERE email=%s LIMIT 1
                """,
                (email,)
            )

            user = users[0] if users else None
            if (
                not user
                or user.get("role") != "admin"
                or not check_password_hash(user["password_hash"], password)
            ):
                flash("Incorrect administrator email or password.", "error")
                return render_template("admin_login.html"), 401

            session.clear()
            session["user_id"] = user["user_id"]
            session["user_name"] = user["full_name"]
            session["user_email"] = user["email"]
            session["user_role"] = "admin"

            send_owner_notification(
                "Administrator login",
                f"Administrator signed in.\nEmail: {user['email']}\n"
                + client_details()
            )
            flash("Administrator login successful.", "success")
            return redirect(url_for("auth.admin_dashboard"))

        return render_template("admin_login.html")

    @auth_bp.route("/student/dashboard")
    def student_dashboard():
        user_name = session.get("user_name", "")

        # Show only records submitted by this authenticated student.
        achievements = fetch_all(
            """
            SELECT achievement_id, student_name, achievement_name,
                   category, achievement_year
            FROM achievements
            WHERE user_id = %s
            ORDER BY achievement_id DESC
            """,
            (session.get("user_id"),)
        )

        return render_template(
            "student_dashboard.html",
            user_name=user_name,
            achievements=achievements
        )

    @auth_bp.route("/admin/dashboard")
    def admin_dashboard():
        students = fetch_all(
            """
            SELECT user_id, full_name, email, created_at
            FROM users WHERE role='student'
            ORDER BY user_id DESC
            """
        )
        achievements = fetch_all(
            "SELECT COUNT(*) AS total FROM achievements"
        )
        return render_template(
            "admin_dashboard.html",
            students=students,
            total_achievements=(achievements[0]["total"] if achievements else 0)
        )

    @auth_bp.route("/logout", methods=["POST"])
    def logout():
        old_email = session.get("user_email", "")
        old_role = session.get("user_role", "")
        session.clear()
        flash("You have been signed out.", "success")
        if old_email:
            send_owner_notification(
                "User logout",
                f"Account: {old_email}\nRole: {old_role}\n" + client_details()
            )
        return redirect(url_for("index"))

    app.register_blueprint(auth_bp)

