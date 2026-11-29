# Student Achievement Management System — Professional Update

This Flask application keeps the existing MySQL database and column names used by the current GitHub project.

## Local setup
1. Install Python 3.10 or newer.
2. Run `python -m pip install -r requirements.txt`.
3. Set `DB_HOST`, `DB_PORT`, `DB_USER`, `DB_PASSWORD`, `DB_NAME`, and `SECRET_KEY` as environment variables.
4. Run `python app.py` and open `http://127.0.0.1:5000`.

## Render
Build command: `pip install -r requirements.txt`
Start command: `gunicorn app:app`

Keep the existing Render MySQL environment variables. Do not put database passwords or `SECRET_KEY` in GitHub. The database table is expected to contain `achievement_id`, `student_name`, `achievement_name`, `category`, and `achievement_year`.


## Owner email notifications

The app can email the owner at `keerthanaishwarya482@gmail.com` for the first page visit in a browser session and for successful form submissions (including future upload POST routes). Visit alerts include time, page, IP address, and browser user-agent; these can be personal data. Form alerts do not include submitted field values or file contents. Add a short privacy notice to your website and configure notifications responsibly.

### Render environment variables

Set these under Render → your Web Service → Environment:

- `SECRET_KEY`: a long random secret
- `SMTP_EMAIL`: your Gmail address used to send the alert
- `SMTP_APP_PASSWORD`: a Gmail App Password (not your normal Gmail password)
- `SMTP_HOST`: `smtp.gmail.com`
- `SMTP_PORT`: `587`

Enable 2-Step Verification on the sender Gmail account and create an App Password. Keep all SMTP values in Render Environment; never commit them to GitHub. Notifications will be skipped until SMTP is configured. Gmail may rate-limit high volumes; repeated visits within the same browser session produce one visit alert, while each successful form POST produces an alert.
