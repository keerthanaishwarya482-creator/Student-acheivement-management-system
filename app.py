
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

# Use a persistent secret from the hosting environment so sessions remain
# valid across worker restarts. Do not generate a new secret on each start.
secret_key = os.environ.get("SECRET_KEY")
if not secret_key:
    raise RuntimeError("Missing required SECRET_KEY environment variable.")

app.config.update(
    SECRET_KEY=secret_key,
    SESSION_COOKIE_SECURE=True,       # Render serves the site over HTTPS
    SESSION_COOKIE_HTTPONLY=True,     # JavaScript cannot read the session cookie
    SESSION_COOKIE_SAMESITE="Lax",   # Reduce cross-site request risks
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

    smtp_host = os.environ.get(
        "SMTP_HOST",
        "smtp-relay.brevo.com"
    )

    smtp_port = int(
        os.environ.get("SMTP_PORT", "587")
    )

    smtp_login = os.environ.get("SMTP_EMAIL")
    smtp_password = os.environ.get("SMTP_APP_PASSWORD")
    sender_email = os.environ.get("SMTP_SENDER_EMAIL")

    if not smtp_login or not smtp_password or not sender_email:
        app.logger.warning(
            "Email skipped: missing SMTP_EMAIL, "
            "SMTP_APP_PASSWORD, or SMTP_SENDER_EMAIL."
        )

    else:
        try:
            email_message = EmailMessage()

            email_message["Subject"] = (
                f"Student Achievement Website - {subject}"
            )

            email_message["From"] = sender_email
            email_message["To"] = NOTIFICATION_EMAIL

            email_message.set_content(
                "Student Achievement Website Notification\n\n"
                f"{subject}\n\n"
                f"{details}\n\n"
                "This is an automatic website notification."
            )

            with smtplib.SMTP(
                smtp_host,
                smtp_port,
                timeout=25
            ) as server:

                server.ehlo()
                server.starttls()
                server.ehlo()

                server.login(
                    smtp_login,
                    smtp_password
                )

                server.send_message(email_message)

            email_success = True

            app.logger.info(
                "Email notification sent: %s",
                subject
            )

        except Exception:
            app.logger.exception(
                "Could not send email notification"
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

            return render_template(
                "add.html",
                form=request.form
            ), 400

        run_change(
            """
            INSERT INTO achievements
            (
                student_name,
                achievement_name,
                category,
                achievement_year
            )
            VALUES (%s, %s, %s, %s)
            """,
            (
                student_name,
                achievement_name,
                category,
                year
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
        form={}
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
            achievement_year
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
                achievement=achievement
            ), 400

        run_change(
            """
            UPDATE achievements
            SET
                student_name=%s,
                achievement_name=%s,
                category=%s,
                achievement_year=%s
            WHERE achievement_id=%s
            """,
            (
                student_name,
                achievement_name,
                category,
                year,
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
        achievement=achievement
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
