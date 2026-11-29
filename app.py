import json
import urllib.request
import urllib.error
import os
import logging
import smtplib
from datetime import datetime, timezone
from email.message import EmailMessage
from flask import Flask, render_template, request, redirect, url_for, flash, session
import mysql.connector
from mysql.connector import Error

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or os.urandom(32)
NOTIFICATION_EMAIL = "keerthanaishwarya482@gmail.com"
app.logger.setLevel(logging.INFO)


def send_owner_notification(subject, details):
    """
    Send owner notifications to Telegram.
    Telegram credentials must be stored in environment variables.
    """

    bot_token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")

    if not bot_token or not chat_id:
        app.logger.warning(
            "Telegram notification skipped: "
            "TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID is missing."
        )
        return False

    message_text = (
        f"🔔 Student Achievement Website\n\n"
        f"📌 {subject}\n\n"
        f"{details}"
    )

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
            app.logger.info(
                "Telegram notification sent: %s",
                subject
            )
            return True

        app.logger.error(
            "Telegram rejected the notification: %s",
            result.get("description", "Unknown error")
        )
        return False

    except Exception:
        app.logger.exception(
            "Could not send Telegram notification"
        )
        return False


@app.before_request
def notify_first_visit_in_session():
    # One visit alert per browser session; static assets do not trigger alerts.
    if request.method == "GET" and request.endpoint not in {"health", "robots", "sitemap", "static"} and not session.get("owner_visit_notified"):
        session["owner_visit_notified"] = True
        now = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")
        details = (
            f"A visitor opened your website.\n\nTime: {now}\nPage: {request.path}\n"
            f"Visitor IP: {request.remote_addr or 'Unavailable'}\n"
            f"Browser: {request.user_agent.string or 'Unavailable'}\n\n"
            "This is a basic visit alert, not verified identity information."
        )
        send_owner_notification("New website visit", details)


@app.after_request
def notify_successful_form_action(response):
    # Alert after successful form submissions (including future upload POST routes).
    if request.method == "POST" and response.status_code < 400:
        now = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")
        details = (
            f"A visitor submitted information on your website.\n\nTime: {now}\n"
            f"Action/page: {request.path}\nResult: HTTP {response.status_code}\n"
            f"Visitor IP: {request.remote_addr or 'Unavailable'}\n\n"
            "For privacy, submitted field values and uploaded file contents are not included in this alert."
        )
        send_owner_notification("Information submitted", details)
    return response


def connect_database():
    required = ("DB_HOST", "DB_USER", "DB_PASSWORD", "DB_NAME")
    missing = [name for name in required if not os.environ.get(name)]
    if missing:
        raise RuntimeError("Missing required database environment variables: " + ", ".join(missing))
    return mysql.connector.connect(
        host=os.environ["DB_HOST"],
        port=int(os.environ.get("DB_PORT", "3306")),
        user=os.environ["DB_USER"],
        password=os.environ["DB_PASSWORD"],
        database=os.environ["DB_NAME"],
        ssl_disabled=False,
        connection_timeout=10,
    )


def fetch_all(sql, params=None):
    connection = connect_database()
    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        cursor.execute(sql, params or ())
        return cursor.fetchall()
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


def run_change(sql, params):
    connection = connect_database()
    cursor = None
    try:
        cursor = connection.cursor()
        cursor.execute(sql, params)
        connection.commit()
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


@app.errorhandler(RuntimeError)
@app.errorhandler(Error)
def database_error(error):
    app.logger.exception("Application/database error")
    return render_template("error.html", error_message="The database could not be reached. Please check the Render database environment variables and database availability."), 503


@app.route("/")
def index():
    achievements = fetch_all("""
        SELECT achievement_id, student_name, achievement_name, category, achievement_year
        FROM achievements ORDER BY achievement_id DESC
    """)
    stats = {
        "total": len(achievements),
        "students": len({str(row.get("student_name", "")).strip().lower() for row in achievements if row.get("student_name")}),
        "categories": len({str(row.get("category", "")).strip() for row in achievements if row.get("category")}),
    }
    return render_template("index.html", achievements=achievements, stats=stats)


@app.route("/add", methods=["GET", "POST"])
def add():
    if request.method == "POST":
        student_name = request.form.get("student_name", "").strip()
        achievement_name = request.form.get("achievement_name", "").strip()
        category = request.form.get("category", "").strip()
        year_text = request.form.get("achievement_year", "").strip()
        try:
            year = int(year_text)
            if not student_name or not achievement_name or not category or year < 1900 or year > 2200:
                raise ValueError
        except ValueError:
            flash("Please complete all fields and enter a valid achievement year.", "error")
            return render_template("add.html", form=request.form), 400
        run_change("INSERT INTO achievements (student_name, achievement_name, category, achievement_year) VALUES (%s, %s, %s, %s)",
                   (student_name, achievement_name, category, year))
        flash("Achievement saved successfully.", "success")
        return redirect(url_for("index"))
    return render_template("add.html", form={})


@app.route("/search", methods=["GET", "POST"])
def search():
    keyword = request.values.get("keyword", "").strip()
    achievements = []
    if keyword:
        pattern = "%" + keyword + "%"
        achievements = fetch_all("""
            SELECT achievement_id, student_name, achievement_name, category, achievement_year
            FROM achievements
            WHERE student_name LIKE %s OR achievement_name LIKE %s OR category LIKE %s
            ORDER BY achievement_id DESC
        """, (pattern, pattern, pattern))
    return render_template("search.html", achievements=achievements, keyword=keyword)


@app.route("/edit/<int:id>", methods=["GET", "POST"])
def edit(id):
    achievement_rows = fetch_all("""
        SELECT achievement_id, student_name, achievement_name, category, achievement_year
        FROM achievements WHERE achievement_id = %s
    """, (id,))
    achievement = achievement_rows[0] if achievement_rows else None
    if achievement is None:
        flash("That achievement record was not found.", "error")
        return redirect(url_for("index")), 404
    if request.method == "POST":
        student_name = request.form.get("student_name", "").strip()
        achievement_name = request.form.get("achievement_name", "").strip()
        category = request.form.get("category", "").strip()
        year_text = request.form.get("achievement_year", "").strip()
        try:
            year = int(year_text)
            if not student_name or not achievement_name or not category or year < 1900 or year > 2200:
                raise ValueError
        except ValueError:
            flash("Please complete all fields and enter a valid achievement year.", "error")
            achievement = dict(achievement)
            achievement.update(request.form)
            return render_template("edit.html", achievement=achievement), 400
        run_change("UPDATE achievements SET student_name=%s, achievement_name=%s, category=%s, achievement_year=%s WHERE achievement_id=%s",
                   (student_name, achievement_name, category, year, id))
        flash("Achievement updated successfully.", "success")
        return redirect(url_for("index"))
    return render_template("edit.html", achievement=achievement)


@app.route("/delete/<int:id>", methods=["POST"])
def delete(id):
    run_change("DELETE FROM achievements WHERE achievement_id = %s", (id,))
    flash("Achievement record deleted.", "success")
    return redirect(url_for("index"))


@app.route("/robots.txt")
def robots():
    text = "User-agent: *\nAllow: /\nSitemap: https://student-acheivement-management-system.onrender.com/sitemap.xml\n"
    return app.response_class(response=text, status=200, mimetype="text/plain")


@app.route("/sitemap.xml")
def sitemap():
    xml = """<?xml version=\"1.0\" encoding=\"UTF-8\"?>\\n<urlset xmlns=\"http://www.sitemaps.org/schemas/sitemap/0.9\">\\n  <url><loc>https://student-acheivement-management-system.onrender.com/</loc></url>\\n</urlset>"""
    return app.response_class(response=xml, status=200, mimetype="application/xml")


@app.route("/health")
def health():
    return {"status": "ok"}, 200


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "5000")), debug=False)
