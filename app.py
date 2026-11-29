
import json
import urllib.request
import urllib.error
import os
import logging
import smtplib

from email.message import EmailMessage
from datetime import datetime, timezone

from flask import (
    Flask,
    render_template,
    request,
    redirect,
    url_for,
    flash,
    session
)

import mysql.connector
from mysql.connector import Error
from auth import install_auth


app = Flask(__name__)

secret_key = os.environ.get("SECRET_KEY")
if not secret_key:
    raise RuntimeError("Missing required SECRET_KEY environment variable.")

app.config.update(
    SECRET_KEY=secret_key,
    # Secure cookies on Render HTTPS; allow localhost HTTP during development.
    SESSION_COOKIE_SECURE=bool(os.environ.get("RENDER_EXTERNAL_URL")),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)

NOTIFICATION_EMAIL = "keerthanaishwarya482@gmail.com"

app.logger.setLevel(logging.INFO)


# =========================================
# TELEGRAM + EMAIL OWNER NOTIFICATIONS
# =========================================

def send_owner_notification(subject, details):
    """
    Send notifications to Telegram and Brevo email.

    Telegram and email are attempted separately.
    If one fails, the other can still work.
    """

    message_text = (
        "🔔 Student Achievement Website\n\n"
        f"📌 {subject}\n\n"
        f"{details}"
    )

    telegram_success = False
    email_success = False

    # -------------------------------------
    # TELEGRAM NOTIFICATION
    # -------------------------------------

    bot_token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")

    if not bot_token or not chat_id:
        app.logger.warning(
            "Telegram skipped: missing bot token or chat ID."
        )

    else:
        api_url = (
            f"https://api.telegram.org/bot{bot_token}/sendMessage"
        )

        payload = {
            "chat_id": chat_id,
            "text": message_text
        }

        try:
            request_data = json.dumps(payload).encode("utf-8")

            telegram_request = urllib.request.Request(
                api_url,
                data=request_data,
                headers={
                    "Content-Type": "application/json"
                },
                method="POST"
            )

            with urllib.request.urlopen(
                telegram_request,
                timeout=15
            ) as response:

                result = json.loads(
                    response.read().decode("utf-8")
                )

            if result.get("ok"):
                telegram_success = True

                app.logger.info(
                    "Telegram notification sent: %s",
                    subject
                )

            else:
                app.logger.error(
                    "Telegram rejected notification: %s",
                    result.get("description", "Unknown error")
                )

        except urllib.error.HTTPError as error:
            error_details = error.read().decode(
                "utf-8",
                errors="replace"
            )

            app.logger.error(
                "Telegram HTTP error %s: %s",
                error.code,
                error_details
            )

        except Exception:
            app.logger.exception(
                "Could not send Telegram notification"
            )

    # -------------------------------------
    # BREVO EMAIL NOTIFICATION
    # -------------------------------------

    brevo_api_key = os.environ.get("BREVO_API_KEY")
    sender_email = os.environ.get("SMTP_SENDER_EMAIL")

    if not brevo_api_key:
        app.logger.warning(
            "Email skipped: BREVO_API_KEY is missing."
        )

    elif not sender_email:
        app.logger.warning(
            "Email skipped: SMTP_SENDER_EMAIL is missing."
        )

    else:
        try:
            email_data = {
                "sender": {
                    "name": "Student Achievement Website",
                    "email": sender_email
                },
                "to": [
                    {
                        "email": NOTIFICATION_EMAIL
                    }
                ],
                "subject": (
                    f"Student Achievement Website - {subject}"
                ),
                "textContent": (
                    "Student Achievement Website Notification\n\n"
                    f"{subject}\n\n"
                    f"{details}\n\n"
                    "This is an automatic website notification."
                )
            }

            email_request = urllib.request.Request(
                "https://api.brevo.com/v3/smtp/email",
                data=json.dumps(email_data).encode("utf-8"),
                headers={
                    "accept": "application/json",
                    "api-key": brevo_api_key,
                    "content-type": "application/json"
                },
                method="POST"
            )

            with urllib.request.urlopen(
                email_request,
                timeout=20
            ) as response:
                response_body = response.read().decode("utf-8")

                if response.status in (200, 201, 202):
                    email_success = True
                    app.logger.info(
                        "Brevo email accepted successfully."
                    )
                else:
                    app.logger.error(
                        "Brevo email failed. Status: %s",
                        response.status
                    )

        except urllib.error.HTTPError as error:
            error_details = error.read().decode(
                "utf-8",
                errors="replace"
            )

            app.logger.error(
                "Brevo API error. Status: %s. Details: %s",
                error.code,
                error_details
            )

        except Exception:
            app.logger.exception(
                "Could not send email through Brevo API."
            )

    return telegram_success or email_success


# =========================================
# WEBSITE VISIT NOTIFICATION
# =========================================

@app.before_request
def notify_first_visit_in_session():

    # One visit notification per browser session.
    # Static files and health checks are excluded.

    if (
        request.method == "GET"
        and request.endpoint not in {
            "health",
            "robots",
            "sitemap",
            "static"
        }
        and not session.get("owner_visit_notified")
    ):

        session["owner_visit_notified"] = True

        now = datetime.now(
            timezone.utc
        ).astimezone().strftime(
            "%Y-%m-%d %H:%M:%S %Z"
        )

        details = (
            "A visitor opened your website.\n\n"
            f"Time: {now}\n"
            f"Page: {request.path}\n"
            f"Visitor IP: {request.remote_addr or 'Unavailable'}\n"
            f"Browser: {request.user_agent.string or 'Unavailable'}\n\n"
            "This is a basic visit alert, "
            "not verified identity information."
        )

        send_owner_notification(
            "New website visit",
            details
        )


# =========================================
# SUCCESSFUL FORM ACTION NOTIFICATION
# =========================================

@app.after_request
def notify_successful_form_action(response):

    # Alert after successful form submissions.

    if (
        request.method == "POST"
        and response.status_code < 400
    ):

        now = datetime.now(
            timezone.utc
        ).astimezone().strftime(
            "%Y-%m-%d %H:%M:%S %Z"
        )

        details = (
            "A visitor submitted information "
            "on your website.\n\n"
            f"Time: {now}\n"
            f"Action/page: {request.path}\n"
            f"Result: HTTP {response.status_code}\n"
            f"Visitor IP: {request.remote_addr or 'Unavailable'}\n\n"
            "For privacy, submitted field values "
            "and uploaded file contents are not "
            "included in this alert."
        )

        send_owner_notification(
            "Information submitted",
            details
        )

    # Browser security headers on every response.
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"

    return response


# =========================================
# DATABASE CONNECTION
# =========================================

def connect_database():

    required = (
        "DB_HOST",
        "DB_USER",
        "DB_PASSWORD",
        "DB_NAME"
    )

    missing = [
        name
        for name in required
        if not os.environ.get(name)
    ]

    if missing:
        raise RuntimeError(
            "Missing required database environment "
            "variables: " + ", ".join(missing)
        )

    return mysql.connector.connect(
        host=os.environ["DB_HOST"],
        port=int(os.environ.get("DB_PORT", "3306")),
        user=os.environ["DB_USER"],
        password=os.environ["DB_PASSWORD"],
        database=os.environ["DB_NAME"],
        ssl_disabled=False,
        connection_timeout=10,
    )


# =========================================
# FETCH DATABASE RECORDS
# =========================================

def fetch_all(sql, params=None):

    connection = connect_database()
    cursor = None

    try:
        cursor = connection.cursor(
            dictionary=True
        )

        cursor.execute(
            sql,
            params or ()
        )

        return cursor.fetchall()

    finally:
        if cursor is not None:
            cursor.close()

        connection.close()


# =========================================
# INSERT / UPDATE / DELETE DATABASE RECORDS
# =========================================

def run_change(sql, params):

    connection = connect_database()
    cursor = None

    try:
        cursor = connection.cursor()

        cursor.execute(
            sql,
            params
        )

        connection.commit()

    finally:
        if cursor is not None:
            cursor.close()

        connection.close()


# =========================================
# DATABASE ERROR HANDLER
# =========================================

@app.errorhandler(RuntimeError)
@app.errorhandler(Error)
def database_error(error):

    app.logger.exception(
        "Application/database error"
    )

    return render_template(
        "error.html",
        error_message=(
            "The database could not be reached. "
            "Please check the Render database "
            "environment variables and database availability."
        )
    ), 503


install_auth(app, connect_database, fetch_all, send_owner_notification)


# =========================================
# HOME PAGE
# =========================================

@app.route("/")
def index():

    achievements = fetch_all("""
        SELECT
            achievement_id,
            student_name,
            achievement_name,
            category,
            achievement_year
        FROM achievements
        ORDER BY achievement_id DESC
    """)

    stats = {
        "total": len(achievements),

        "students": len({
            str(row.get("student_name", "")).strip().lower()
            for row in achievements
            if row.get("student_name")
        }),

        "categories": len({
            str(row.get("category", "")).strip()
            for row in achievements
            if row.get("category")
        }),
    }

    return render_template(
        "index.html",
        achievements=achievements,
        stats=stats
    )


# =========================================
# ADD ACHIEVEMENT
# =========================================

@app.route("/add", methods=["GET", "POST"])
def add():

    students = fetch_all(
        "SELECT user_id, full_name, email FROM users WHERE role='student' ORDER BY full_name"
    )

    if request.method == "POST":

        student_name = request.form.get(
            "student_name", ""
        ).strip()

        # Students can submit only under their own account identity.
        role = session.get("user_role")
        user_id = session.get("user_id") if role == "student" else None
        if role == "student":
            student_name = session.get("user_name", "").strip()
        elif role == "admin":
            selected_user_text = request.form.get("user_id", "").strip()
            if selected_user_text:
                try:
                    user_id = int(selected_user_text)
                except ValueError:
                    flash("Choose a valid student account.", "error")
                    return render_template("add.html", form=request.form, students=students), 400
                linked_students = fetch_all(
                    "SELECT user_id, full_name FROM users WHERE user_id=%s AND role='student'",
                    (user_id,)
                )
                if not linked_students:
                    flash("That student account was not found.", "error")
                    return render_template("add.html", form=request.form, students=students), 400
                student_name = linked_students[0]["full_name"]

        achievement_name = request.form.get(
            "achievement_name", ""
        ).strip()

        category = request.form.get(
            "category", ""
        ).strip()

        year_text = request.form.get(
            "achievement_year", ""
        ).strip()

        try:
            year = int(year_text)

            if (
                not student_name
                or not achievement_name
                or not category
                or year < 1900
                or year > 2200
            ):
                raise ValueError

        except ValueError:

            flash(
                "Please complete all fields and "
                "enter a valid achievement year.",
                "error"
            )

            return render_template(
                "add.html",
                form=request.form,
                students=students
            ), 400

        run_change(
            """
            INSERT INTO achievements
            (
                student_name,
                achievement_name,
                category,
                achievement_year,
                user_id
            )
            VALUES (%s, %s, %s, %s, %s)
            """,
            (
                student_name,
                achievement_name,
                category,
                year,
                user_id
            )
        )

        flash(
            "Achievement saved successfully.",
            "success"
        )

        return redirect(
            url_for("index")
        )

    return render_template(
        "add.html",
        form={},
        students=students
    )


# =========================================
# SEARCH ACHIEVEMENTS
# =========================================

@app.route("/search", methods=["GET", "POST"])
def search():

    keyword = request.values.get(
        "keyword", ""
    ).strip()

    achievements = []

    if keyword:

        pattern = "%" + keyword + "%"

        achievements = fetch_all(
            """
            SELECT
                achievement_id,
                student_name,
                achievement_name,
                category,
                achievement_year
            FROM achievements
            WHERE
                student_name LIKE %s
                OR achievement_name LIKE %s
                OR category LIKE %s
            ORDER BY achievement_id DESC
            """,
            (
                pattern,
                pattern,
                pattern
            )
        )

    return render_template(
        "search.html",
        achievements=achievements,
        keyword=keyword
    )


# =========================================
# EDIT ACHIEVEMENT
# =========================================

@app.route("/edit/<int:id>", methods=["GET", "POST"])
def edit(id):

    achievement_rows = fetch_all(
        """
        SELECT
            achievement_id,
            student_name,
            achievement_name,
            category,
            achievement_year,
            user_id
        FROM achievements
        WHERE achievement_id = %s
        """,
        (id,)
    )

    achievement = (
        achievement_rows[0]
        if achievement_rows
        else None
    )

    if achievement is None:

        flash(
            "That achievement record was not found.",
            "error"
        )

        return redirect(
            url_for("index")
        ), 404

    students = fetch_all(
        "SELECT user_id, full_name, email FROM users WHERE role='student' ORDER BY full_name"
    )

    if request.method == "POST":

        student_name = request.form.get(
            "student_name", ""
        ).strip()

        achievement_name = request.form.get(
            "achievement_name", ""
        ).strip()

        category = request.form.get(
            "category", ""
        ).strip()

        year_text = request.form.get(
            "achievement_year", ""
        ).strip()

        try:
            year = int(year_text)

            if (
                not student_name
                or not achievement_name
                or not category
                or year < 1900
                or year > 2200
            ):
                raise ValueError

        except ValueError:

            flash(
                "Please complete all fields and "
                "enter a valid achievement year.",
                "error"
            )

            achievement = dict(achievement)
            achievement.update(request.form)

            return render_template(
                "edit.html",
                achievement=achievement,
                students=students
            ), 400

        selected_user_text = request.form.get("user_id", "").strip()
        selected_user_id = None
        if selected_user_text:
            try:
                selected_user_id = int(selected_user_text)
            except ValueError:
                flash("Choose a valid student account.", "error")
                return redirect(url_for("edit", id=id))

            linked_students = fetch_all(
                "SELECT user_id, full_name FROM users WHERE user_id=%s AND role='student'",
                (selected_user_id,)
            )
            if not linked_students:
                flash("That student account was not found.", "error")
                return redirect(url_for("edit", id=id))
            student_name = linked_students[0]["full_name"]

        run_change(
            """
            UPDATE achievements
            SET
                student_name=%s,
                achievement_name=%s,
                category=%s,
                achievement_year=%s,
                user_id=%s
            WHERE achievement_id=%s
            """,
            (
                student_name,
                achievement_name,
                category,
                year,
                selected_user_id,
                id
            )
        )

        flash(
            "Achievement updated successfully.",
            "success"
        )

        return redirect(
            url_for("index")
        )

    return render_template(
        "edit.html",
        achievement=achievement,
        students=students
    )


# =========================================
# DELETE ACHIEVEMENT
# =========================================

@app.route("/delete/<int:id>", methods=["POST"])
def delete(id):

    run_change(
        "DELETE FROM achievements WHERE achievement_id = %s",
        (id,)
    )

    flash(
        "Achievement record deleted.",
        "success"
    )

    return redirect(
        url_for("index")
    )


# =========================================
# ROBOTS.TXT
# =========================================

@app.route("/robots.txt")
def robots():

    text = (
        "User-agent: *\n"
        "Allow: /\n"
        "Sitemap: https://student-acheivement-management-system.onrender.com/sitemap.xml\n"
    )

    return app.response_class(
        response=text,
        status=200,
        mimetype="text/plain"
    )


# =========================================
# SITEMAP.XML
# =========================================

@app.route("/sitemap.xml")
def sitemap():

    xml = """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url>
    <loc>https://student-acheivement-management-system.onrender.com/</loc>
  </url>
</urlset>"""

    return app.response_class(
        response=xml,
        status=200,
        mimetype="application/xml"
    )


# =========================================
# HEALTH CHECK
# =========================================

@app.route("/health")
def health():

    return {
        "status": "ok"
    }, 200


# =========================================
# START FLASK APP
# =========================================

if __name__ == "__main__":

    app.run(
        host="0.0.0.0",
        port=int(
            os.environ.get("PORT", "5000")
        ),
        debug=False
    )
