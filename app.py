from flask import Flask, render_template, request, jsonify, session
from flask_cors import CORS
import os, json, uuid, hashlib, sqlite3
from datetime import datetime

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "stakedx-secret-2025-xK9mP")
CORS(app, supports_credentials=True)

DB_PATH = os.environ.get("DB_PATH", "stakedx.db")

# ─── DATABASE SETUP ───
def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db()
    c = conn.cursor()
    c.execute("""CREATE TABLE IF NOT EXISTS users (
        id TEXT PRIMARY KEY,
        email TEXT UNIQUE NOT NULL,
        name TEXT,
        password TEXT,
        balance REAL DEFAULT 0,
        invested REAL DEFAULT 0,
        profit REAL DEFAULT 0,
        ref_code TEXT,
        joined TEXT,
        status TEXT DEFAULT 'active',
        auth_provider TEXT DEFAULT 'email'
    )""")
    c.execute("""CREATE TABLE IF NOT EXISTS transactions (
        id TEXT PRIMARY KEY,
        user_email TEXT,
        type TEXT,
        amount REAL,
        network TEXT,
        ref TEXT,
        address TEXT,
        status TEXT DEFAULT 'pending',
        date TEXT
    )""")
    c.execute("""CREATE TABLE IF NOT EXISTS stakes (
        id TEXT PRIMARY KEY,
        user_email TEXT,
        plan_id INTEGER,
        plan TEXT,
        emoji TEXT,
        amount REAL,
        daily REAL,
        period INTEGER,
        daily_earn REAL,
        earned REAL DEFAULT 0,
        start TEXT,
        days_left INTEGER,
        status TEXT DEFAULT 'active'
    )""")
    conn.commit()
    conn.close()

init_db()

# ─── PLANS ───
PLANS = [
    {"id": 1, "label": "Starter", "emoji": "🥉", "daily": 1.2, "period": 30,
     "min": 100, "max": 499, "color": "#cd7f32",
     "bg": "linear-gradient(135deg,#3d2414,#7c4012,#cd7f32)",
     "desc": "Starter plan — perfect for first-time investors"},
    {"id": 2, "label": "Silver", "emoji": "🥈", "daily": 1.5, "period": 25,
     "min": 200, "max": 999, "color": "#9ca3af", "hot": True,
     "bg": "linear-gradient(135deg,#1f2937,#374151,#6b7280)",
     "desc": "Entry-level plan for new investors"},
    {"id": 3, "label": "Gold", "emoji": "🏆", "daily": 2.0, "period": 20,
     "min": 500, "max": 4999, "color": "#f59e0b",
     "bg": "linear-gradient(135deg,#1c1400,#78350f,#d97706)",
     "desc": "Balanced returns for growing investors"},
    {"id": 4, "label": "Elite", "emoji": "💎", "daily": 2.5, "period": 15,
     "min": 1000, "max": 100000, "color": "#8b5cf6",
     "bg": "linear-gradient(135deg,#1e0a3c,#4c1d95,#7c3aed)",
     "desc": "Maximum returns for elite investors"},
]

WALLETS = {
    "TRC20": os.environ.get("WALLET_TRC20", "TQn9Y2khEsLJW1ChVWFMSMeRDow5KcbLSE"),
    "ERC20": os.environ.get("WALLET_ERC20", "0x742d35Cc6634C0532925a3b844Bc454e4438f44e"),
}

ADMIN_EMAIL = os.environ.get("ADMIN_EMAIL", "admin@stakedx.com")
ADMIN_PASS  = os.environ.get("ADMIN_PASS",  "admin123")

def hash_pass(p):
    return hashlib.sha256(p.encode()).hexdigest()

def _safe_user(email):
    conn = get_db()
    u = conn.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
    if not u:
        conn.close()
        return {}
    stakes = conn.execute("SELECT * FROM stakes WHERE user_email=? ORDER BY rowid DESC", (email,)).fetchall()
    txs    = conn.execute("SELECT * FROM transactions WHERE user_email=? ORDER BY rowid DESC LIMIT 50", (email,)).fetchall()
    conn.close()
    d = dict(u)
    d.pop("password", None)
    d["stakes"] = [dict(s) for s in stakes]
    d["txs"]    = [dict(t) for t in txs]
    return d

# ─── PAGES ───
@app.route("/")
def index():
    return render_template("index.html", plans=json.dumps(PLANS), wallets=json.dumps(WALLETS))

@app.route("/admin")
def admin_page():
    if session.get("role") != "admin":
        return render_template("index.html", plans=json.dumps(PLANS), wallets=json.dumps(WALLETS))
    return render_template("admin.html")

# ─── AUTH ───
@app.route("/api/register", methods=["POST"])
def register():
    d     = request.json
    email = d.get("email", "").lower().strip()
    pwd   = d.get("password", "")
    name  = d.get("name", email.split("@")[0])
    provider = d.get("provider", "email")
    if not email:
        return jsonify({"ok": False, "msg": "Email required"}), 400
    conn = get_db()
    existing = conn.execute("SELECT id FROM users WHERE email=?", (email,)).fetchone()
    if existing:
        conn.close()
        return jsonify({"ok": False, "msg": "Email already registered"}), 400
    uid      = str(uuid.uuid4())
    ref_code = "STDK-" + str(uuid.uuid4())[:8].upper()
    joined   = datetime.now().strftime("%b %Y")
    hpwd     = hash_pass(pwd) if pwd else ""
    conn.execute(
        "INSERT INTO users (id,email,name,password,balance,invested,profit,ref_code,joined,status,auth_provider) VALUES (?,?,?,?,0,0,0,?,?,?,?)",
        (uid, email, name, hpwd, ref_code, joined, "active", provider)
    )
    conn.commit()
    conn.close()
    session["email"] = email
    session["role"]  = "user"
    return jsonify({"ok": True, "user": _safe_user(email)})

@app.route("/api/login", methods=["POST"])
def login():
    d     = request.json
    email = d.get("email", "").lower().strip()
    pwd   = d.get("password", "")
    provider = d.get("provider", "email")
    if email == ADMIN_EMAIL and pwd == ADMIN_PASS:
        session["email"] = email
        session["role"]  = "admin"
        return jsonify({"ok": True, "role": "admin"})
    conn = get_db()
    u = conn.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
    conn.close()
    if not u:
        return jsonify({"ok": False, "msg": "Invalid credentials"}), 401
    u = dict(u)
    # Google login - skip password check
    if provider == "google":
        if u["status"] == "suspended":
            return jsonify({"ok": False, "msg": "Account suspended"}), 403
        session["email"] = email
        session["role"]  = "user"
        return jsonify({"ok": True, "role": "user", "user": _safe_user(email)})
    if not pwd or u["password"] != hash_pass(pwd):
        return jsonify({"ok": False, "msg": "Invalid credentials"}), 401
    if u["status"] == "suspended":
        return jsonify({"ok": False, "msg": "Account suspended"}), 403
    session["email"] = email
    session["role"]  = "user"
    return jsonify({"ok": True, "role": "user", "user": _safe_user(email)})

@app.route("/api/google_auth", methods=["POST"])
def google_auth():
    d     = request.json
    email = d.get("email", "").lower().strip()
    name  = d.get("name", "")
    if not email:
        return jsonify({"ok": False, "msg": "Email missing"}), 400
    conn = get_db()
    u = conn.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
    if not u:
        uid      = str(uuid.uuid4())
        ref_code = "STDK-" + str(uuid.uuid4())[:8].upper()
        joined   = datetime.now().strftime("%b %Y")
        conn.execute(
            "INSERT INTO users (id,email,name,password,balance,invested,profit,ref_code,joined,status,auth_provider) VALUES (?,?,?,?,0,0,0,?,?,?,?)",
            (uid, email, name or email.split("@")[0], "", ref_code, joined, "active", "google")
        )
        conn.commit()
    else:
        u = dict(u)
        if u["status"] == "suspended":
            conn.close()
            return jsonify({"ok": False, "msg": "Account suspended"}), 403
    conn.close()
    session["email"] = email
    session["role"]  = "user"
    return jsonify({"ok": True, "role": "user", "user": _safe_user(email)})

@app.route("/api/logout", methods=["POST"])
def logout():
    session.clear()
    return jsonify({"ok": True})

@app.route("/api/me")
def me():
    email = session.get("email")
    if not email:
        return jsonify({"ok": False}), 401
    if session.get("role") == "admin":
        return jsonify({"ok": True, "role": "admin"})
    return jsonify({"ok": True, "role": "user", "user": _safe_user(email)})

# ─── USER API ───
@app.route("/api/deposit", methods=["POST"])
def deposit():
    email = session.get("email")
    if not email or session.get("role") != "user":
        return jsonify({"ok": False, "msg": "Not authenticated"}), 401
    d   = request.json
    amt = float(d.get("amount", 0))
    net = d.get("network", "TRC20")
    ref = d.get("ref", "")
    if amt < 10:
        return jsonify({"ok": False, "msg": "Minimum deposit is $10"}), 400
    tx = {
        "id": "TX" + str(uuid.uuid4())[:8].upper(),
        "user_email": email, "type": "deposit",
        "amount": amt, "network": net, "ref": ref,
        "status": "pending",
        "date": datetime.now().strftime("%b %d, %Y · %I:%M %p")
    }
    conn = get_db()
    conn.execute(
        "INSERT INTO transactions (id,user_email,type,amount,network,ref,status,date) VALUES (?,?,?,?,?,?,?,?)",
        (tx["id"], email, "deposit", amt, net, ref, "pending", tx["date"])
    )
    conn.commit()
    conn.close()
    return jsonify({"ok": True, "tx": tx})

@app.route("/api/withdraw", methods=["POST"])
def withdraw():
    email = session.get("email")
    if not email or session.get("role") != "user":
        return jsonify({"ok": False, "msg": "Not authenticated"}), 401
    d    = request.json
    amt  = float(d.get("amount", 0))
    addr = d.get("address", "")
    net  = d.get("network", "TRC20")
    conn = get_db()
    u    = conn.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
    if amt < 10:
        conn.close()
        return jsonify({"ok": False, "msg": "Minimum withdrawal is $10"}), 400
    if u["balance"] < amt:
        conn.close()
        return jsonify({"ok": False, "msg": "Insufficient balance"}), 400
    new_bal = u["balance"] - amt
    conn.execute("UPDATE users SET balance=? WHERE email=?", (new_bal, email))
    tx_id = "TX" + str(uuid.uuid4())[:8].upper()
    date  = datetime.now().strftime("%b %d, %Y · %I:%M %p")
    conn.execute(
        "INSERT INTO transactions (id,user_email,type,amount,network,address,status,date) VALUES (?,?,?,?,?,?,?,?)",
        (tx_id, email, "withdrawal", amt, net, addr, "pending", date)
    )
    conn.commit()
    conn.close()
    return jsonify({"ok": True, "tx": {"id": tx_id, "type": "withdrawal", "amount": amt, "status": "pending", "date": date}, "balance": new_bal})

@app.route("/api/stake", methods=["POST"])
def stake():
    email = session.get("email")
    if not email or session.get("role") != "user":
        return jsonify({"ok": False, "msg": "Not authenticated"}), 401
    d       = request.json
    plan_id = int(d.get("plan_id", 1))
    amt     = float(d.get("amount", 0))
    plan    = next((p for p in PLANS if p["id"] == plan_id), None)
    if not plan:
        return jsonify({"ok": False, "msg": "Invalid plan"}), 400
    if amt < plan["min"]:
        return jsonify({"ok": False, "msg": f"Minimum for {plan['label']} is ${plan['min']}"}), 400
    conn = get_db()
    u    = conn.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
    if u["balance"] < amt:
        conn.close()
        return jsonify({"ok": False, "msg": "Insufficient balance"}), 400
    new_bal  = u["balance"] - amt
    new_inv  = u["invested"] + amt
    daily_earn = amt * plan["daily"] / 100
    s_id     = str(uuid.uuid4())
    start    = datetime.now().strftime("%d %b %Y")
    conn.execute("UPDATE users SET balance=?, invested=? WHERE email=?", (new_bal, new_inv, email))
    conn.execute(
        "INSERT INTO stakes (id,user_email,plan_id,plan,emoji,amount,daily,period,daily_earn,earned,start,days_left,status) VALUES (?,?,?,?,?,?,?,?,?,0,?,?,?)",
        (s_id, email, plan_id, plan["label"], plan["emoji"], amt, plan["daily"], plan["period"], daily_earn, start, plan["period"], "active")
    )
    tx_id = "TX" + str(uuid.uuid4())[:8].upper()
    date  = datetime.now().strftime("%b %d, %Y · %I:%M %p")
    conn.execute(
        "INSERT INTO transactions (id,user_email,type,amount,network,status,date) VALUES (?,?,?,?,?,?,?)",
        (tx_id, email, "stake", amt, "—", "active", date)
    )
    conn.commit()
    conn.close()
    s = {"id": s_id, "plan": plan["label"], "emoji": plan["emoji"], "amount": amt,
         "daily": plan["daily"], "period": plan["period"], "daily_earn": daily_earn,
         "earned": 0, "start": start, "days_left": plan["period"], "status": "active"}
    return jsonify({"ok": True, "stake": s, "balance": new_bal})

@app.route("/api/transactions")
def get_txs():
    email = session.get("email")
    if not email:
        return jsonify({"ok": False}), 401
    conn = get_db()
    txs  = conn.execute("SELECT * FROM transactions WHERE user_email=? ORDER BY rowid DESC LIMIT 50", (email,)).fetchall()
    conn.close()
    return jsonify({"ok": True, "txs": [dict(t) for t in txs]})

@app.route("/api/plans")
def get_plans():
    return jsonify({"ok": True, "plans": PLANS})

@app.route("/api/wallets")
def get_wallets():
    return jsonify({"ok": True, "wallets": WALLETS})

# ─── ADMIN API ───
@app.route("/api/admin/users")
def admin_users():
    if session.get("role") != "admin":
        return jsonify({"ok": False}), 403
    conn  = get_db()
    users = conn.execute("SELECT id,email,name,balance,invested,profit,ref_code,joined,status,auth_provider FROM users").fetchall()
    conn.close()
    return jsonify({"ok": True, "users": [dict(u) for u in users]})

@app.route("/api/admin/transactions")
def admin_txs():
    if session.get("role") != "admin":
        return jsonify({"ok": False}), 403
    conn = get_db()
    txs  = conn.execute("SELECT * FROM transactions ORDER BY rowid DESC").fetchall()
    conn.close()
    return jsonify({"ok": True, "transactions": [dict(t) for t in txs]})

@app.route("/api/admin/approve_tx", methods=["POST"])
def approve_tx():
    if session.get("role") != "admin":
        return jsonify({"ok": False}), 403
    tid  = request.json.get("tx_id")
    conn = get_db()
    tx   = conn.execute("SELECT * FROM transactions WHERE id=?", (tid,)).fetchone()
    if not tx:
        conn.close()
        return jsonify({"ok": False, "msg": "TX not found"}), 404
    tx = dict(tx)
    conn.execute("UPDATE transactions SET status='completed' WHERE id=?", (tid,))
    if tx["type"] == "deposit":
        conn.execute("UPDATE users SET balance=balance+? WHERE email=?", (tx["amount"], tx["user_email"]))
    conn.commit()
    conn.close()
    return jsonify({"ok": True})

@app.route("/api/admin/reject_tx", methods=["POST"])
def reject_tx():
    if session.get("role") != "admin":
        return jsonify({"ok": False}), 403
    tid  = request.json.get("tx_id")
    conn = get_db()
    tx   = conn.execute("SELECT * FROM transactions WHERE id=?", (tid,)).fetchone()
    if not tx:
        conn.close()
        return jsonify({"ok": False, "msg": "TX not found"}), 404
    tx = dict(tx)
    if tx["type"] == "withdrawal":
        conn.execute("UPDATE users SET balance=balance+? WHERE email=?", (tx["amount"], tx["user_email"]))
    conn.execute("UPDATE transactions SET status='rejected' WHERE id=?", (tid,))
    conn.commit()
    conn.close()
    return jsonify({"ok": True})

@app.route("/api/admin/toggle_user", methods=["POST"])
def toggle_user():
    if session.get("role") != "admin":
        return jsonify({"ok": False}), 403
    email = request.json.get("email")
    conn  = get_db()
    u     = conn.execute("SELECT status FROM users WHERE email=?", (email,)).fetchone()
    if not u:
        conn.close()
        return jsonify({"ok": False}), 404
    new_status = "suspended" if u["status"] == "active" else "active"
    conn.execute("UPDATE users SET status=? WHERE email=?", (new_status, email))
    conn.commit()
    conn.close()
    return jsonify({"ok": True, "status": new_status})

@app.route("/api/admin/update_plan", methods=["POST"])
def update_plan():
    if session.get("role") != "admin":
        return jsonify({"ok": False}), 403
    d   = request.json
    pid = int(d.get("id"))
    for p in PLANS:
        if p["id"] == pid:
            p["daily"]  = float(d.get("daily", p["daily"]))
            p["period"] = int(d.get("period", p["period"]))
            p["label"]  = d.get("label", p["label"])
            return jsonify({"ok": True, "plan": p})
    return jsonify({"ok": False}), 404

@app.route("/api/admin/update_balance", methods=["POST"])
def update_balance():
    if session.get("role") != "admin":
        return jsonify({"ok": False}), 403
    d      = request.json
    email  = d.get("email")
    amount = float(d.get("amount", 0))
    conn   = get_db()
    conn.execute("UPDATE users SET balance=balance+? WHERE email=?", (amount, email))
    conn.commit()
    u = conn.execute("SELECT balance FROM users WHERE email=?", (email,)).fetchone()
    conn.close()
    return jsonify({"ok": True, "balance": u["balance"] if u else 0})

@app.route("/api/admin/stats")
def admin_stats():
    if session.get("role") != "admin":
        return jsonify({"ok": False}), 403
    conn      = get_db()
    total_dep = conn.execute("SELECT COALESCE(SUM(amount),0) FROM transactions WHERE type='deposit' AND status='completed'").fetchone()[0]
    pending_w = conn.execute("SELECT COUNT(*) FROM transactions WHERE type='withdrawal' AND status='pending'").fetchone()[0]
    aum       = conn.execute("SELECT COALESCE(SUM(invested),0) FROM users").fetchone()[0]
    total_u   = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    active_u  = conn.execute("SELECT COUNT(*) FROM users WHERE status='active'").fetchone()[0]
    conn.close()
    return jsonify({"ok": True, "total_users": total_u, "active_users": active_u,
                    "total_deposited": total_dep, "pending_withdrawals": pending_w, "aum": aum})

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)
