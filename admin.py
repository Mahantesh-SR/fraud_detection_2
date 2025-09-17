from flask import Blueprint, render_template, request, session, redirect, url_for, send_file
import pandas as pd
import MySQLdb.cursors
from extensions import mysql  # ✅ import from extensions.py

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")

# ------------------ ADMIN REGISTRATION ------------------
@admin_bp.route("/register", methods=["GET", "POST"])
def register():
    if not session.get("is_admin"):
        return redirect(url_for("login"))  # redirect to main login page

    if request.method == "POST":
        email = request.form["email"]
        password = request.form["password"]

        hashed_pw = generate_password_hash(password)

        cursor = mysql.connection.cursor()
        try:
            cursor.execute("INSERT INTO admins (email, password) VALUES (%s, %s)", (email, hashed_pw))
            mysql.connection.commit()
            cursor.close()
            return redirect(url_for("admin.users"))
        except Exception:
            return render_template("admin/register.html", error="Email already exists")

    return render_template("admin/register.html")


# ------------------ ADMIN DASHBOARD ------------------
@admin_bp.route("/dashboard")
def dashboard():
    if not session.get("is_admin"):
        return redirect(url_for("login"))  # main login page

    cursor = mysql.connection.cursor(MySQLdb.cursors.DictCursor)

    cursor.execute("SELECT COUNT(*) AS total_users FROM users")
    total_users = cursor.fetchone()["total_users"]

    cursor.execute("SELECT COUNT(*) AS fraud_count FROM user_transactions WHERE prediction=1")
    fraud_count = cursor.fetchone()["fraud_count"]

    cursor.execute("SELECT COUNT(*) AS safe_count FROM user_transactions WHERE prediction=0")
    safe_count = cursor.fetchone()["safe_count"]

    cursor.close()

    return render_template("admin/dashboard.html",
                           total_users=total_users,
                           fraud_count=fraud_count,
                           safe_count=safe_count)


# ------------------ VIEW ALL USERS ------------------
@admin_bp.route("/users")
def users():
    if not session.get("is_admin"):
        return redirect(url_for("login"))

    cursor = mysql.connection.cursor(MySQLdb.cursors.DictCursor)
    cursor.execute("""
        SELECT u.id, u.name, u.email, COUNT(t.id) AS total_transactions,
               SUM(CASE WHEN t.prediction=1 THEN 1 ELSE 0 END) AS fraud_count
        FROM users u
        LEFT JOIN user_transactions t ON u.id = t.user_id
        GROUP BY u.id
    """)
    users = cursor.fetchall()
    cursor.close()

    return render_template("admin/users.html", users=users)


# ------------------ VIEW USER TRANSACTIONS ------------------
@admin_bp.route("/user/<int:user_id>")
def user_transactions(user_id):
    if not session.get("is_admin"):
        return redirect(url_for("login"))

    cursor = mysql.connection.cursor(MySQLdb.cursors.DictCursor)
    cursor.execute("SELECT * FROM user_transactions WHERE user_id=%s ORDER BY created_at DESC", (user_id,))
    transactions = cursor.fetchall()
    cursor.close()

    return render_template("admin/transactions.html", transactions=transactions, user_id=user_id)


# ------------------ EXPORT USER HISTORY ------------------
@admin_bp.route("/export/<int:user_id>")
def export_user_history(user_id):
    if not session.get("is_admin"):
        return redirect(url_for("login"))

    cursor = mysql.connection.cursor(MySQLdb.cursors.DictCursor)
    cursor.execute("SELECT * FROM user_transactions WHERE user_id=%s", (user_id,))
    transactions = cursor.fetchall()
    cursor.close()

    df = pd.DataFrame(transactions)
    file_path = f"user_{user_id}_history.csv"
    df.to_csv(file_path, index=False)

    return send_file(file_path, as_attachment=True)


# ------------------ REVIEW / DELETE TRANSACTIONS ------------------
@admin_bp.route("/review/<int:txn_id>")
def review_transaction(txn_id):
    if not session.get("is_admin"):
        return redirect(url_for("login"))

    cursor = mysql.connection.cursor()
    cursor.execute("UPDATE user_transactions SET reviewed=1 WHERE id=%s", (txn_id,))
    mysql.connection.commit()
    cursor.close()

    return redirect(request.referrer)


@admin_bp.route("/delete/<int:txn_id>")
def delete_transaction(txn_id):
    if not session.get("is_admin"):
        return redirect(url_for("login"))

    cursor = mysql.connection.cursor()
    cursor.execute("DELETE FROM user_transactions WHERE id=%s", (txn_id,))
    mysql.connection.commit()
    cursor.close()

    return redirect(request.referrer)
