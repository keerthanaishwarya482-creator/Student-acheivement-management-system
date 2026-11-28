import csv
import io
import os
import logging
import smtplib
import time
from datetime import datetime, timezone
from email.message import EmailMessage

from flask import (
    Flask,
    render_template,
    request,
    redirect,
    url_for,
    flash,
    session,
    jsonify,
)

import mysql.connector
from mysql.connector import Error
from openai import OpenAI


app = Flask(__name__)

app.secret_key = os.environ.get("SECRET_KEY") or os.urandom(32)

NOTIFICATION_EMAIL = "keerthanaishwarya482@gmail.com"

app.logger.setLevel(logging.INFO)


# --------------------------------------------------
# EMAIL NOTIFICATIONS
# --------------------------------------------------

def send_owner_notification(subject, details):
    """Send owner alerts using SMTP credentials stored in Render."""

    smtp_host = os.environ.get("SMTP_HOST", "smtp.gmail.com")
    smtp_port = int(os.environ.get("SMTP_PORT", "587"))

    sender = os.environ.get("SMTP_EMAIL")
    app_password = os.environ.get("SMTP_APP_PASSWORD")

    if not sender or not app_password:
        app.logger.warning(
            "Email notification skipped: SMTP credentials are missing."
        )
        return False

    message = EmailMessage()
    message["Subject"] = f"Student Achievement Website: {subject}"
    message["From"] = sender
    message["To"] = NOTIFICATION_EMAIL
    message.set_content(details)

    try:
        with smtplib.SMTP(smtp_host, smtp_port, timeout=12) as server:
            server.starttls()
            server.login(sender, app_password)
            server.send_message(message)

        app.logger.info("Owner email notification sent: %s", subject)
        return True

    except Exception:
        app.logger.exception("Could not send owner email notification")
        return False


@app.before_request
def notify_first_visit_in_session():
    """Send one visit alert per browser session."""

    if (
        request.method == "GET"
        and request.endpoint not in {
            "health",
            "robots",
            "sitemap",
            "chat_api",
            "static",
        }
        and not session.get("owner_visit_notified")
    ):
        session["owner_visit_notified"] = True

        now = datetime.now(timezone.utc).astimezone().strftime(
            "%Y-%m-%d %H:%M:%S %Z"
        )

        details = (
            f"A visitor opened your website.\n\n"
            f"Time: {now}\n"
            f"Page: {request.path}\n"
            f"Visitor IP: {request.remote_addr or 'Unavailable'}\n"
            f"Browser: {request.user_agent.string or 'Unavailable'}\n\n"
            "This is a basic visit alert, not verified identity information."
        )

        send_owner_notification("New website visit", details)


@app.after_request
def notify_successful_form_action(response):
    """Send an alert after successful form submissions."""

    if request.method == "POST" and response.status_code < 400:
        now = datetime.now(timezone.utc).astimezone().strftime(
            "%Y-%m-%d %H:%M:%S %Z"
        )

        details = (
            f"A visitor submitted information on your website.\n\n"
            f"Time: {now}\n"
            f"Action/page: {request.path}\n"
            f"Result: HTTP {response.status_code}\n"
            f"Visitor IP: {request.remote_addr or 'Unavailable'}\n\n"
            "For privacy, submitted field values and uploaded file "
            "contents are not included in this alert."
        )

        send_owner_notification("Information submitted", details)

    return response


# --------------------------------------------------
# DATABASE
# --------------------------------------------------

def connect_database():
    required = (
        "DB_HOST",
        "DB_USER",
        "DB_PASSWORD",
        "DB_NAME",
    )

    missing = [
        name for name in required
        if not os.environ.get(name)
    ]

    if missing:
        raise RuntimeError(
            "Missing required database environment variables: "
            + ", ".join(missing)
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


# --------------------------------------------------
# ERROR HANDLING
# --------------------------------------------------

@app.errorhandler(RuntimeError)
@app.errorhandler(Error)
def database_error(error):
    app.logger.exception("Application/database error")

    return render_template(
        "error.html",
        error_message=(
            "The database could not be reached. "
            "Please check the Render database environment "
            "variables and database availability."
        ),
    ), 503


# --------------------------------------------------
# HOME PAGE
# --------------------------------------------------

@app.route("/")
def index():
    achievements = fetch_all("""
        SELECT achievement_id,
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
        stats=stats,
    )

# --------------------------------------------------
# ACHIEVEMENTS PAGE
# --------------------------------------------------

@app.route("/achievements")
def achievements_page():
    achievements = fetch_all("""
        SELECT achievement_id,
               student_name,
               achievement_name,
               category,
               achievement_year
        FROM achievements
        ORDER BY achievement_id DESC
    """)

    return render_template(
        "achievements.html",
        achievements=achievements,
    )
# --------------------------------------------------
# ADD ACHIEVEMENT
# --------------------------------------------------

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
                "Please complete all fields and enter a valid achievement year.",
                "error",
            )

            return render_template(
                "add.html",
                form=request.form,
            ), 400

        run_change(
            """
            INSERT INTO achievements
            (student_name, achievement_name, category, achievement_year)
            VALUES (%s, %s, %s, %s)
            """,
            (
                student_name,
                achievement_name,
                category,
                year,
            ),
        )

        flash("Achievement saved successfully.", "success")

        return redirect(url_for("index"))

    return render_template("add.html", form={})


# --------------------------------------------------
# SEARCH ACHIEVEMENTS
# --------------------------------------------------

@app.route("/search", methods=["GET", "POST"])
def search():
    keyword = request.values.get("keyword", "").strip()

    achievements = []

    if keyword:
        pattern = "%" + keyword + "%"

        achievements = fetch_all(
            """
            SELECT achievement_id,
                   student_name,
                   achievement_name,
                   category,
                   achievement_year
            FROM achievements
            WHERE student_name LIKE %s
               OR achievement_name LIKE %s
               OR category LIKE %s
            ORDER BY achievement_id DESC
            """,
            (pattern, pattern, pattern),
        )

    return render_template(
        "search.html",
        achievements=achievements,
        keyword=keyword,
    )


# --------------------------------------------------
# EDIT ACHIEVEMENT
# --------------------------------------------------

@app.route("/edit/<int:id>", methods=["GET", "POST"])
def edit(id):
    achievement_rows = fetch_all(
        """
        SELECT achievement_id,
               student_name,
               achievement_name,
               category,
               achievement_year
        FROM achievements
        WHERE achievement_id = %s
        """,
        (id,),
    )

    achievement = (
        achievement_rows[0]
        if achievement_rows
        else None
    )

    if achievement is None:
        flash("That achievement record was not found.", "error")
        return redirect(url_for("index")), 404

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
                "Please complete all fields and enter a valid achievement year.",
                "error",
            )

            achievement = dict(achievement)
            achievement.update(request.form)

            return render_template(
                "edit.html",
                achievement=achievement,
            ), 400

        run_change(
            """
            UPDATE achievements
            SET student_name = %s,
                achievement_name = %s,
                category = %s,
                achievement_year = %s
            WHERE achievement_id = %s
            """,
            (
                student_name,
                achievement_name,
                category,
                year,
                id,
            ),
        )

        flash("Achievement updated successfully.", "success")

        return redirect(url_for("index"))

    return render_template(
        "edit.html",
        achievement=achievement,
    )


# --------------------------------------------------
# DELETE ACHIEVEMENT
# --------------------------------------------------

@app.route("/delete/<int:id>", methods=["POST"])
def delete(id):
    run_change(
        "DELETE FROM achievements WHERE achievement_id = %s",
        (id,),
    )

    flash("Achievement record deleted.", "success")

    return redirect(url_for("index"))

 # --------------------------------------------------
# EXPORT ACHIEVEMENTS AS CSV
# --------------------------------------------------

@app.route("/export")
def export_achievements():
    achievements = fetch_all("""
        SELECT achievement_id,
               student_name,
               achievement_name,
               category,
               achievement_year
        FROM achievements
        ORDER BY achievement_id DESC
    """)

    output = io.StringIO()
    writer = csv.writer(output)

    writer.writerow([
        "Achievement ID",
        "Student Name",
        "Achievement",
        "Category",
        "Year"
    ])

    for achievement in achievements:
        writer.writerow([
            achievement["achievement_id"],
            achievement["student_name"],
            achievement["achievement_name"],
            achievement["category"],
            achievement["achievement_year"]
        ])

    response = app.response_class(
        output.getvalue(),
        mimetype="text/csv"
    )

    response.headers["Content-Disposition"] = (
        "attachment; filename=student_achievements.csv"
    )

    return response
# --------------------------------------------------
# AI CHATBOT API
# --------------------------------------------------

@app.route("/api/chat", methods=["POST"])
def chat_api():
    """
    Receives chatbot messages from the website and
    returns an AI-generated answer.
    """

    api_key = os.environ.get("OPENAI_API_KEY")

    if not api_key:
        return jsonify({
            "error": (
                "The AI chatbot is not configured yet. "
                "Please contact the website administrator."
            )
        }), 503

    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return jsonify({
            "error": "Please send a valid chat message."
        }), 400

    messages = data.get("messages")

    if not isinstance(messages, list) or not messages:
        return jsonify({
            "error": "Please enter a message."
        }), 400

    # Keep only the latest messages to limit API usage.
    messages = messages[-8:]

    safe_messages = []

    for message in messages:
        if not isinstance(message, dict):
            continue

        role = message.get("role")

        if role not in ("user", "assistant"):
            continue

        content = message.get("content")

        if not isinstance(content, str):
            continue

        content = content.strip()

        if not content:
            continue

        # Limit each message length.
        content = content[:1500]

        safe_messages.append({
            "role": role,
            "content": content,
        })

    if not safe_messages or safe_messages[-1]["role"] != "user":
        return jsonify({
            "error": "Please enter a valid question."
        }), 400

    # Basic per-browser request limit:
    # 8 chatbot requests per 60 seconds.
    now = time.time()

    previous_requests = session.get(
        "chat_request_times", []
    )

    previous_requests = [
        timestamp
        for timestamp in previous_requests
        if isinstance(timestamp, (int, float))
        and now - timestamp < 60
    ]

    if len(previous_requests) >= 8:
        return jsonify({
            "error": (
                "You have sent several messages. "
                "Please wait a minute and try again."
            )
        }), 429

    previous_requests.append(now)

    session["chat_request_times"] = previous_requests

    instructions = """
You are the helpful AI assistant for the
Student Achievement Management System website.

Your responsibilities:
- Help students understand how to use the website.
- Explain student achievements and academic activities.
- Give general study and career guidance.
- Answer in simple, friendly English.
- Keep answers clear and reasonably short.
- If a user asks how to add an achievement, explain that
  they can use the Add Achievement page.
- If a user asks how to find achievements, explain that
  they can use the Search page.

Important limitations:
- You do not have direct access to the website's MySQL database.
- You cannot view, change, add, or delete actual student records.
- Never claim that you have saved or changed a record.
- Do not invent student names, achievement records, or statistics.
- If asked for private student information, explain that you
  cannot access or disclose it.
- Do not ask users to share passwords, API keys, or sensitive data.
- If you do not know an answer, say so honestly.
"""

    try:
        client = OpenAI(api_key=api_key)

        response = client.responses.create(
            model=os.environ.get(
                "OPENAI_MODEL",
                "gpt-5.5",
            ),
            instructions=instructions,
            input=safe_messages,
            max_output_tokens=500,
        )

        answer = response.output_text.strip()

        if not answer:
            answer = (
                "Sorry, I could not create an answer. "
                "Please try asking in another way."
            )

        return jsonify({
            "reply": answer
        }), 200

    except Exception:
        app.logger.exception("AI chatbot request failed")

        return jsonify({
            "error": (
                "Sorry, the AI chatbot is temporarily unavailable. "
                "Please try again later."
            )
        }), 502


# --------------------------------------------------
# ROBOTS.TXT
# --------------------------------------------------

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
        mimetype="text/plain",
    )


# --------------------------------------------------
# SITEMAP
# --------------------------------------------------

@app.route("/sitemap.xml")
def sitemap():
    xml = """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url>
    <loc>https://student-acheivement-management-system.onrender.com/</loc>
  </url>
</urlset>
"""

    return app.response_class(
        response=xml,
        status=200,
        mimetype="application/xml",
    )


# --------------------------------------------------
# HEALTH CHECK
# --------------------------------------------------

@app.route("/health")
def health():
    return {"status": "ok"}, 200


# --------------------------------------------------
# START APPLICATION
# --------------------------------------------------

if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=int(os.environ.get("PORT", "5000")),
        debug=False,
    )
