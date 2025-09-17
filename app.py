import requests

from flask import Flask, request, jsonify, render_template, session, redirect, url_for
from flask_cors import CORS
from werkzeug.security import generate_password_hash, check_password_hash
from xgboost import XGBClassifier
import numpy as np
import MySQLdb.cursors

from extensions import mysql   # MySQL initialization


# --- Flask app setup ---
app = Flask(__name__)
app.secret_key = "supersecretkey"
CORS(app)

# MySQL Config (adjust as needed)
app.config['MYSQL_HOST'] = 'localhost'
app.config['MYSQL_USER'] = 'root'
app.config['MYSQL_PASSWORD'] = ''
app.config['MYSQL_DB'] = 'fraud_db'

# Init MySQL
mysql.init_app(app)


@app.route('/gemini-chat', methods=['POST'])
def gemini_chat():
    """Send a message to Gemini Generative Language API using a few payload shapes
    (tries multiple variants to be tolerant of API surface differences during dev).
    Returns JSON {reply: str} on success or {error:..., details:...} on failure.
    """
    data = request.get_json(silent=True) or {}
    user_message = (data.get('message') or '').strip()
    if not user_message:
        return jsonify({'error': 'Please send a message.'}), 400

    # Temporary: hard-coded Gemini key (development only)
    GEMINI_API_KEY = "AIzaSyAhqTCLVf4J4MDvVwJcSU0bAjvSTBfvarI"
    if not GEMINI_API_KEY:
        return jsonify({'error': 'Server not configured with GEMINI_API_KEY.'}), 500

    base = 'https://generativelanguage.googleapis.com/v1beta/models/gemini-1.5-pro'

    # list of (url, payload) attempts
    attempts = [
        (f"{base}:generateContent?key={GEMINI_API_KEY}", {
            'prompt': {'messages': [{'content': {'text': user_message}}]},
            'temperature': 0.2,
            'maxOutputTokens': 256
        }),
        (f"{base}:generateText?key={GEMINI_API_KEY}", {
            'input': user_message,
            'temperature': 0.2,
            'maxOutputTokens': 256
        }),
        (f"{base}:generateText?key={GEMINI_API_KEY}", {
            'instances': [{'content': user_message}]
        }),
        (f"{base}:generateContent?key={GEMINI_API_KEY}", {
            'input': {'text': user_message}
        })
    ]

    def extract_text(j, text_fallback=None):
        if not j:
            return text_fallback or ''
        # try common shapes
        try:
            if isinstance(j, dict):
                if 'candidates' in j and isinstance(j['candidates'], list) and j['candidates']:
                    cand = j['candidates'][0]
                    # common nested paths
                    for path in (('output','content',0,'text'), ('content',0,'text')):
                        try:
                            v = cand
                            for p in path:
                                v = v[p]
                            if isinstance(v, str) and v.strip():
                                return v
                        except Exception:
                            continue
                v = j.get('output', {}).get('content', [{}])[0].get('text')
                if v:
                    return v
        except Exception:
            pass

        # deep search for first 'text' value
        def find_text(o):
            if isinstance(o, dict):
                for k, v in o.items():
                    if k == 'text' and isinstance(v, str):
                        return v
                    r = find_text(v)
                    if r:
                        return r
            elif isinstance(o, list):
                for it in o:
                    r = find_text(it)
                    if r:
                        return r
            return None

        res = find_text(j)
        return res or (text_fallback or '')

    last_error = None
    for url, payload in attempts:
        try:
            resp = requests.post(url, json=payload, timeout=12)
        except requests.exceptions.RequestException as e:
            last_error = f'Request error to {url}: {e}'
            print(last_error)
            continue

        if resp.status_code >= 400:
            body = resp.text if resp is not None else '<no body>'
            last_error = f'Upstream {url} returned {resp.status_code}: {body}'
            print('Gemini API error status=', resp.status_code, 'body=', body)
            continue

        j = None
        try:
            j = resp.json()
        except Exception:
            j = None

        reply = extract_text(j, resp.text if resp is not None else '')
        if reply:
            return jsonify({'reply': reply})
        last_error = f'No textual reply extracted from {url}; raw: {resp.text}'
        print(last_error)

    return jsonify({'error': 'All Gemini request attempts failed', 'details': last_error}), 502

# Load XGBoost model
model = XGBClassifier()
model.load_model("fraud_detection_model_123.json")

FEATURES = [
    "step", "amount", "oldbalanceOrg", "newbalanceOrig",
    "oldbalanceDest", "newbalanceDest", "isFlaggedFraud",
    "diffOrg", "diffDest", "CASH_IN", "CASH_OUT",
    "DEBIT", "PAYMENT", "TRANSFER"
]

@app.route("/")
def home():
    if "user_id" not in session:
        return redirect(url_for("login"))
    return render_template("index.html", user_email=session.get("user_email"))

@app.route("/about")
def about():
    if "user_id" not in session:
        return redirect(url_for("login"))
    return render_template("about.html", user_email=session.get("user_email"))

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form["name"]
        email = request.form["email"]
        password = generate_password_hash(request.form["password"])

        cursor = mysql.connection.cursor()
        try:
            cursor.execute("INSERT INTO users (name, email, password) VALUES (%s, %s, %s)",
                           (name, email, password))
            mysql.connection.commit()
            cursor.close()
            return redirect(url_for("login"))
        except Exception:
            return render_template("register.html", error="Email already exists")
    return render_template("register.html")

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form["email"]
        password = request.form["password"]
        cursor = mysql.connection.cursor(MySQLdb.cursors.DictCursor)
        cursor.execute("SELECT * FROM users WHERE email=%s", (email,))
        user = cursor.fetchone()
        cursor.close()
        if user and check_password_hash(user["password"], password):
            session["user_id"] = user["id"]
            session["user_email"] = user["email"]
            return redirect(url_for("home"))
        else:
            return render_template("login.html", error="Invalid credentials")

    return render_template("login.html")  # GET request

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))

@app.route("/history")
def history():
    if "user_id" not in session:
        return redirect(url_for("login"))

    cursor = mysql.connection.cursor(MySQLdb.cursors.DictCursor)
    cursor.execute("""
        SELECT id, step, amount, oldbalanceOrg, newbalanceOrig,
               oldbalanceDest, newbalanceDest, isFlaggedFraud,
               diffOrg, diffDest, CASH_IN, CASH_OUT, DEBIT, PAYMENT, TRANSFER,
               prediction, probability, transaction_type, created_at
        FROM user_transactions 
        WHERE user_id=%s 
        ORDER BY created_at DESC
    """, (session["user_id"],))
    transactions = cursor.fetchall()
    cursor.close()

    fraud_count = sum(1 for t in transactions if t["prediction"] == 1)
    safe_count = sum(1 for t in transactions if t["prediction"] == 0)

    return render_template(
        "history.html",
        transactions=transactions,
        fraud_count=fraud_count,
        safe_count=safe_count,
        user_email=session.get('user_email')
    )


@app.route('/export-history')
def export_history():
    # Streams the logged-in user's transactions as CSV. Supports optional ?start=ISO&end=ISO
    if 'user_id' not in session:
        return redirect(url_for('login'))

    start = request.args.get('start')
    end = request.args.get('end')

    cursor = mysql.connection.cursor(MySQLdb.cursors.DictCursor)
    query = "SELECT id, step, amount, transaction_type, prediction, probability, created_at FROM user_transactions WHERE user_id=%s"
    params = [session['user_id']]
    if start:
        query += " AND created_at >= %s"
        params.append(start)
    if end:
        query += " AND created_at <= %s"
        params.append(end)
    query += " ORDER BY created_at DESC"

    cursor.execute(query, tuple(params))
    rows = cursor.fetchall()
    cursor.close()

    # Build CSV
    from io import StringIO
    import csv

    def generate():
        si = StringIO()
        writer = csv.writer(si)
        # header
        writer.writerow(['id', 'created_at', 'step', 'amount', 'transaction_type', 'prediction', 'probability'])
        yield si.getvalue()
        si.seek(0)
        si.truncate(0)

        for r in rows:
            created = r.get('created_at')
            if hasattr(created, 'isoformat'):
                created = created.isoformat()
            writer.writerow([r.get('id'), created, r.get('step'), r.get('amount'), r.get('transaction_type'), r.get('prediction'), r.get('probability')])
            yield si.getvalue()
            si.seek(0)
            si.truncate(0)

    headers = {
        'Content-Disposition': 'attachment; filename="transactions.csv"',
        'Content-Type': 'text/csv; charset=utf-8'
    }
    return app.response_class(generate(), headers=headers)


@app.route('/analytics')
def analytics():
    if 'user_id' not in session:
        return redirect(url_for('login'))
    return render_template('analytics.html', user_email=session.get('user_email'))


@app.route('/analytics-data')
def analytics_data():
    if 'user_id' not in session:
        return jsonify({'error': 'Unauthorized'}), 401

    cursor = mysql.connection.cursor(MySQLdb.cursors.DictCursor)
    cursor.execute("SELECT id, probability, prediction, transaction_type, created_at FROM user_transactions WHERE user_id=%s ORDER BY created_at ASC LIMIT 200", (session['user_id'],))
    rows = cursor.fetchall()
    cursor.close()

    # normalize timestamps to string if necessary
    for r in rows:
        if hasattr(r['created_at'], 'isoformat'):
            r['created_at'] = r['created_at'].isoformat()

    return jsonify({'transactions': rows})

@app.route("/predict", methods=["POST"])
def predict():
    if "user_id" not in session:
        return jsonify({"error": "Unauthorized"}), 401

    try:
        data = request.get_json()

        step = float(data.get("step", 0))
        amount = float(data.get("amount", 0))
        oldbalanceOrg = float(data.get("oldbalanceOrg", 0))
        newbalanceOrig = float(data.get("newbalanceOrig", 0))
        oldbalanceDest = float(data.get("oldbalanceDest", 0))
        newbalanceDest = float(data.get("newbalanceDest", 0))
        isFlaggedFraud = int(data.get("isFlaggedFraud", 0))

        diffOrg = oldbalanceOrg - newbalanceOrig
        diffDest = newbalanceDest - oldbalanceDest

        trans_type = data.get("transactionType", "").upper()
        cash_in = 1 if trans_type == "CASH_IN" else 0
        cash_out = 1 if trans_type == "CASH_OUT" else 0
        debit = 1 if trans_type == "DEBIT" else 0
        payment = 1 if trans_type == "PAYMENT" else 0
        transfer = 1 if trans_type == "TRANSFER" else 0

        input_data = [
            step, amount, oldbalanceOrg, newbalanceOrig,
            oldbalanceDest, newbalanceDest, isFlaggedFraud,
            diffOrg, diffDest, cash_in, cash_out,
            debit, payment, transfer
        ]
        input_array = np.array(input_data).reshape(1, -1)

        prediction = int(model.predict(input_array)[0])
        probability = float(model.predict_proba(input_array)[0][1])

        cursor = mysql.connection.cursor()
        cursor.execute("""
            INSERT INTO user_transactions 
            (user_id, step, amount, oldbalanceOrg, newbalanceOrig,
             oldbalanceDest, newbalanceDest, isFlaggedFraud, diffOrg, diffDest,
             CASH_IN, CASH_OUT, DEBIT, PAYMENT, TRANSFER, prediction, probability, transaction_type)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """, (
            session["user_id"], step, amount, oldbalanceOrg, newbalanceOrig,
            oldbalanceDest, newbalanceDest, isFlaggedFraud, diffOrg, diffDest,
            cash_in, cash_out, debit, payment, transfer, prediction, probability, trans_type
        ))
        mysql.connection.commit()
        cursor.close()

        return jsonify({
            "prediction": prediction,
            "probability": probability
        })

    except Exception as e:
        return jsonify({"error": str(e)}), 400

# admin blueprint removed (not used)

if __name__ == "__main__":
    app.run(debug=True)

# ------------------ Notes: setting GEMINI_API_KEY ------------------
# For security, set your API key as an environment variable instead of hardcoding.
# In PowerShell (current session):
#   $env:GEMINI_API_KEY = "YOUR_KEY"
# Persistently for your user (PowerShell):
#   setx GEMINI_API_KEY "YOUR_KEY"
# Install requests if missing:
#   pip install requests
