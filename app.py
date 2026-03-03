import os
import json
import sqlite3
import hashlib
import datetime
from flask import Flask, request, jsonify, session, redirect, url_for, render_template_string
import requests
import google.generativeai as genai

app = Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY', 'nnc-news-ayzad-secret-2024')

# ─── CONFIG ────────────────────────────────────────────────────────────────────
MASTER_CODE = "369369"
ADMIN_PASSWORD = "369369"
WHATSAPP_TOKEN = os.environ.get('WHATSAPP_TOKEN', '')
WHATSAPP_PHONE_ID = os.environ.get('WHATSAPP_PHONE_ID', '')
VERIFY_TOKEN = os.environ.get('VERIFY_TOKEN', 'nnc_verify_token')
GEMINI_API_KEY = os.environ.get('GEMINI_API_KEY', '')
BRANDING = "\n\n_NNC News - AYZAD Private Limited._"
DB_PATH = os.environ.get('DB_PATH', 'nnc_news.db')

if GEMINI_API_KEY:
    genai.configure(api_key=GEMINI_API_KEY)

# ─── DATABASE ──────────────────────────────────────────────────────────────────
def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db()
    c = conn.cursor()

    c.execute('''CREATE TABLE IF NOT EXISTS users (
        phone TEXT PRIMARY KEY,
        state TEXT DEFAULT 'idle',
        state_data TEXT DEFAULT '{}',
        last_message_at TEXT,
        name TEXT,
        city TEXT
    )''')

    c.execute('''CREATE TABLE IF NOT EXISTS submissions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        phone TEXT,
        type TEXT,
        content TEXT,
        category TEXT,
        media_url TEXT,
        created_at TEXT DEFAULT (datetime('now'))
    )''')

    c.execute('''CREATE TABLE IF NOT EXISTS employees (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        phone TEXT UNIQUE,
        name TEXT,
        added_at TEXT DEFAULT (datetime('now'))
    )''')

    c.execute('''CREATE TABLE IF NOT EXISTS bulk_sent (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        phone TEXT,
        sent_at TEXT DEFAULT (datetime('now')),
        campaign TEXT
    )''')

    c.execute('''CREATE TABLE IF NOT EXISTS settings (
        key TEXT PRIMARY KEY,
        value TEXT
    )''')

    c.execute('''CREATE TABLE IF NOT EXISTS subscribers (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        phone TEXT UNIQUE,
        subscribed_at TEXT DEFAULT (datetime('now')),
        active INTEGER DEFAULT 1
    )''')

    # Default settings
    defaults = {
        'welcome_message': 'Welcome to *NNC News*! Please press a number:\n\n1️⃣ Donate\n2️⃣ Send News/Complaint\n3️⃣ Talk to Representative\n4️⃣ Updates\n5️⃣ Subscribe\n6️⃣ Other',
        'donate_message': 'Thank you for your interest in donating! 🙏\n\nPlease share your details:\n\n*Step 1:* What is your full name?',
        'donate_bank_pk': '🏦 *Pakistan Bank Details:*\n\nBank: HBL\nAccount Title: AYZAD Private Limited\nAccount No: 1234-5678-9012\nIBAN: PK00HABB0123456789012\n\nScan QR below to pay.\n\n_Press 3 for US bank details_\n_US بینک کی تفصیلات کے لیے 3 دبائیں_',
        'donate_bank_us': '🏦 *US Bank Details:*\n\nBank: Chase Bank\nAccount Title: AYZAD Private Limited\nAccount No: 987654321\nRouting No: 021000021\n\nScan QR below to pay.',
        'news_complaint_message': 'Please describe your complaint or news tip 📝\n\n_(You can also upload a photo, video, or document)_',
        'representative_message': 'A representative will contact you shortly. ✅\n\nOur team is available Mon-Fri, 9AM-6PM PKT.',
        'updates_message': '📰 *Latest Updates from NNC News*\n\nStay tuned for the latest news and updates!\n\nVisit our website for more details.',
        'subscribe_message': '✅ You have been successfully subscribed to NNC News updates!\n\nYou will receive the latest news directly on WhatsApp.',
        'other_message': 'Thank you for contacting NNC News! 📩\n\nPlease describe how we can help you, and our team will respond shortly.',
        'pk_qr_image': '',
        'us_qr_image': '',
        'session_expired_message': 'Your session has expired ⏰\n\nPlease send any message to start a new conversation.',
    }
    for k, v in defaults.items():
        c.execute('INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)', (k, v))

    conn.commit()
    conn.close()

def get_setting(key):
    conn = get_db()
    row = conn.execute('SELECT value FROM settings WHERE key=?', (key,)).fetchone()
    conn.close()
    return row['value'] if row else ''

def set_setting(key, value):
    conn = get_db()
    conn.execute('INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)', (key, value))
    conn.commit()
    conn.close()

def get_user(phone):
    conn = get_db()
    user = conn.execute('SELECT * FROM users WHERE phone=?', (phone,)).fetchone()
    conn.close()
    return dict(user) if user else None

def upsert_user(phone, **kwargs):
    conn = get_db()
    user = conn.execute('SELECT phone FROM users WHERE phone=?', (phone,)).fetchone()
    if user:
        sets = ', '.join(f'{k}=?' for k in kwargs)
        vals = list(kwargs.values()) + [phone]
        conn.execute(f'UPDATE users SET {sets} WHERE phone=?', vals)
    else:
        kwargs['phone'] = phone
        kwargs.setdefault('state', 'idle')
        kwargs.setdefault('state_data', '{}')
        keys = ', '.join(kwargs.keys())
        placeholders = ', '.join('?' * len(kwargs))
        conn.execute(f'INSERT INTO users ({keys}) VALUES ({placeholders})', list(kwargs.values()))
    conn.commit()
    conn.close()

def is_employee(phone):
    conn = get_db()
    row = conn.execute('SELECT id FROM employees WHERE phone=?', (phone,)).fetchone()
    conn.close()
    return row is not None

def hours_since_last_message(last_message_at_str):
    if not last_message_at_str:
        return 999
    try:
        last = datetime.datetime.fromisoformat(last_message_at_str)
        diff = datetime.datetime.utcnow() - last
        return diff.total_seconds() / 3600
    except:
        return 999

# ─── WHATSAPP API ──────────────────────────────────────────────────────────────
def send_message(to, text):
    if not WHATSAPP_TOKEN or not WHATSAPP_PHONE_ID:
        print(f"[MOCK SEND to {to}]: {text}")
        return
    url = f"https://graph.facebook.com/v18.0/{WHATSAPP_PHONE_ID}/messages"
    payload = {
        "messaging_product": "whatsapp",
        "to": to,
        "type": "text",
        "text": {"body": text + BRANDING}
    }
    headers = {"Authorization": f"Bearer {WHATSAPP_TOKEN}", "Content-Type": "application/json"}
    resp = requests.post(url, json=payload, headers=headers)
    print(f"[WA Send] {resp.status_code} -> {resp.text[:200]}")

def send_image(to, image_url, caption=""):
    if not WHATSAPP_TOKEN or not WHATSAPP_PHONE_ID:
        print(f"[MOCK IMG to {to}]: {image_url}")
        return
    url = f"https://graph.facebook.com/v18.0/{WHATSAPP_PHONE_ID}/messages"
    payload = {
        "messaging_product": "whatsapp",
        "to": to,
        "type": "image",
        "image": {"link": image_url, "caption": (caption + BRANDING) if caption else BRANDING}
    }
    headers = {"Authorization": f"Bearer {WHATSAPP_TOKEN}", "Content-Type": "application/json"}
    requests.post(url, json=payload, headers=headers)

# ─── AI REPLY ─────────────────────────────────────────────────────────────────
def get_ai_reply(user_message):
    try:
        model = genai.GenerativeModel('gemini-1.5-flash')
        prompt = (
            "You are a helpful assistant for NNC News, a news channel by AYZAD Private Limited (Pakistan). "
            "Reply professionally and briefly in the same language as the user. "
            f"User message: {user_message}"
        )
        response = model.generate_content(prompt)
        return response.text
    except Exception as e:
        print(f"Gemini error: {e}")
        return "Thank you for your message. Our team will get back to you shortly."

# ─── MESSAGE HANDLER ───────────────────────────────────────────────────────────
def handle_message(phone, text, media_url=None):
    text = (text or '').strip()
    now = datetime.datetime.utcnow().isoformat()

    user = get_user(phone)
    if not user:
        upsert_user(phone, state='idle', state_data='{}', last_message_at=now)
        user = get_user(phone)

    hours_elapsed = hours_since_last_message(user.get('last_message_at'))

    # Update last_message_at
    upsert_user(phone, last_message_at=now)

    state = user.get('state', 'idle')
    state_data = json.loads(user.get('state_data', '{}'))

    # ── SESSION EXPIRED CHECK (only for non-idle states)
    if state != 'idle' and hours_elapsed >= 23:
        upsert_user(phone, state='idle', state_data='{}')
        send_message(phone, get_setting('session_expired_message'))
        return

    # ── MASTER CODE OVERRIDE ──
    if text == MASTER_CODE:
        upsert_user(phone, state='idle', state_data='{}')
        send_message(phone, "✅ Master code accepted. Session reset. Please send any message to start fresh.")
        return

    # ── IDLE / WELCOME ──
    if state == 'idle':
        upsert_user(phone, state='menu', state_data='{}')
        send_message(phone, get_setting('welcome_message'))
        return

    # ── MAIN MENU ──
    if state == 'menu':
        if text == '1':
            upsert_user(phone, state='donate_name', state_data='{}')
            send_message(phone, get_setting('donate_message'))
        elif text == '2':
            upsert_user(phone, state='news_content', state_data='{}')
            send_message(phone, get_setting('news_complaint_message'))
        elif text == '3':
            if is_employee(phone):
                upsert_user(phone, state='idle', state_data='{}')
                send_message(phone, get_setting('representative_message'))
            else:
                upsert_user(phone, state='representative_ai', state_data='{}')
                send_message(phone, get_setting('representative_message'))
        elif text == '4':
            upsert_user(phone, state='idle', state_data='{}')
            send_message(phone, get_setting('updates_message'))
        elif text == '5':
            conn = get_db()
            conn.execute('INSERT OR IGNORE INTO subscribers (phone) VALUES (?)', (phone,))
            conn.execute('UPDATE subscribers SET active=1 WHERE phone=?', (phone,))
            conn.commit()
            conn.close()
            upsert_user(phone, state='idle', state_data='{}')
            send_message(phone, get_setting('subscribe_message'))
        elif text == '6':
            upsert_user(phone, state='other_ai', state_data='{}')
            send_message(phone, get_setting('other_message'))
        else:
            send_message(phone, "Please press a number from *1 to 6* to continue.")
        return

    # ── DONATION FLOW ──
    if state == 'donate_name':
        state_data['name'] = text
        upsert_user(phone, state='donate_city', state_data=json.dumps(state_data))
        send_message(phone, "Great! What is your *city*?")
        return

    if state == 'donate_city':
        state_data['city'] = text
        upsert_user(phone, state='donate_phone', state_data=json.dumps(state_data))
        send_message(phone, "Thank you! What is your *phone number*?")
        return

    if state == 'donate_phone':
        state_data['phone_num'] = text
        # Save donation inquiry
        conn = get_db()
        conn.execute('INSERT INTO submissions (phone, type, content) VALUES (?,?,?)',
                     (phone, 'donation', json.dumps(state_data)))
        conn.commit()
        conn.close()
        upsert_user(phone, state='donate_bank', state_data=json.dumps(state_data))
        send_message(phone, get_setting('donate_bank_pk'))
        pk_qr = get_setting('pk_qr_image')
        if pk_qr:
            send_image(phone, pk_qr, "Pakistan Payment QR Code")
        return

    if state == 'donate_bank':
        if text == '3':
            upsert_user(phone, state='idle', state_data='{}')
            send_message(phone, get_setting('donate_bank_us'))
            us_qr = get_setting('us_qr_image')
            if us_qr:
                send_image(phone, us_qr, "US Payment QR Code")
        else:
            upsert_user(phone, state='idle', state_data='{}')
            send_message(phone, "Thank you for your interest in donating! Our team will follow up. 🙏")
        return

    # ── NEWS/COMPLAINT FLOW ──
    if state == 'news_content':
        state_data['content'] = text
        if media_url:
            state_data['media_url'] = media_url
        upsert_user(phone, state='news_category', state_data=json.dumps(state_data))
        send_message(phone, "Thank you! What is the *category* of your news/complaint?\n\n_(e.g. Politics, Crime, Sports, Entertainment, Other)_")
        return

    if state == 'news_category':
        state_data['category'] = text
        conn = get_db()
        conn.execute('INSERT INTO submissions (phone, type, content, category, media_url) VALUES (?,?,?,?,?)',
                     (phone, 'news_complaint', state_data.get('content', ''),
                      state_data.get('category', ''), state_data.get('media_url', '')))
        conn.commit()
        conn.close()
        upsert_user(phone, state='idle', state_data='{}')
        send_message(phone, "✅ Thank you! We have received your submission and will review it shortly.")
        return

    # ── REPRESENTATIVE / AI STATES ──
    if state in ('representative_ai', 'other_ai'):
        if hours_elapsed >= 23:
            upsert_user(phone, state='idle', state_data='{}')
            send_message(phone, get_setting('session_expired_message'))
            return
        ai_reply = get_ai_reply(text)
        send_message(phone, ai_reply)
        return

    # Fallback
    upsert_user(phone, state='menu', state_data='{}')
    send_message(phone, get_setting('welcome_message'))

# ─── WEBHOOK ──────────────────────────────────────────────────────────────────
@app.route('/webhook', methods=['GET'])
def verify_webhook():
    mode = request.args.get('hub.mode')
    token = request.args.get('hub.verify_token')
    challenge = request.args.get('hub.challenge')
    if mode == 'subscribe' and token == VERIFY_TOKEN:
        return challenge, 200
    return 'Forbidden', 403

@app.route('/webhook', methods=['POST'])
def receive_message():
    data = request.get_json()
    try:
        entry = data['entry'][0]
        changes = entry['changes'][0]
        value = changes['value']
        if 'messages' not in value:
            return 'OK', 200
        msg = value['messages'][0]
        phone = msg['from']
        msg_type = msg.get('type', 'text')
        text = ''
        media_url = None
        if msg_type == 'text':
            text = msg['text']['body']
        elif msg_type in ('image', 'video', 'document', 'audio'):
            media_id = msg[msg_type]['id']
            media_url = f"https://media_id:{media_id}"
            text = msg[msg_type].get('caption', '')
        handle_message(phone, text, media_url)
    except Exception as e:
        print(f"Webhook error: {e}")
    return 'OK', 200

# ─── ADMIN PANEL ──────────────────────────────────────────────────────────────
ADMIN_HTML = '''<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>NNC News Bot - Admin Panel</title>
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body { font-family: 'Segoe UI', sans-serif; background: #0f172a; color: #e2e8f0; min-height: 100vh; }
  .header { background: linear-gradient(135deg, #1e3a5f, #25d366); padding: 20px 30px; display: flex; align-items: center; gap: 15px; }
  .header h1 { font-size: 22px; color: #fff; }
  .header span { font-size: 13px; color: #a7f3d0; }
  .container { max-width: 1100px; margin: 30px auto; padding: 0 20px; }
  .tabs { display: flex; gap: 5px; flex-wrap: wrap; margin-bottom: 25px; }
  .tab { padding: 8px 18px; border-radius: 8px; cursor: pointer; background: #1e293b; border: 1px solid #334155; color: #94a3b8; font-size: 14px; transition: all 0.2s; }
  .tab.active, .tab:hover { background: #25d366; color: #fff; border-color: #25d366; }
  .card { background: #1e293b; border: 1px solid #334155; border-radius: 12px; padding: 25px; margin-bottom: 20px; }
  .card h2 { font-size: 16px; color: #25d366; margin-bottom: 18px; }
  label { font-size: 13px; color: #94a3b8; display: block; margin-bottom: 5px; margin-top: 12px; }
  input, textarea, select { width: 100%; background: #0f172a; border: 1px solid #334155; color: #e2e8f0; padding: 10px 12px; border-radius: 8px; font-size: 14px; font-family: inherit; }
  textarea { min-height: 90px; resize: vertical; }
  input:focus, textarea:focus { outline: none; border-color: #25d366; }
  .btn { display: inline-block; padding: 9px 22px; border-radius: 8px; border: none; cursor: pointer; font-size: 14px; font-weight: 600; transition: 0.2s; }
  .btn-green { background: #25d366; color: #fff; }
  .btn-red { background: #ef4444; color: #fff; }
  .btn-blue { background: #3b82f6; color: #fff; }
  .btn:hover { opacity: 0.88; }
  .pane { display: none; }
  .pane.active { display: block; }
  table { width: 100%; border-collapse: collapse; font-size: 14px; }
  th { text-align: left; padding: 10px 12px; background: #0f172a; color: #64748b; font-weight: 600; }
  td { padding: 9px 12px; border-top: 1px solid #1e293b; }
  tr:hover td { background: #0f172a33; }
  .badge { display: inline-block; padding: 2px 8px; border-radius: 20px; font-size: 11px; }
  .badge-green { background: #14532d; color: #86efac; }
  .badge-red { background: #7f1d1d; color: #fca5a5; }
  .alert { padding: 12px 16px; border-radius: 8px; font-size: 14px; margin-bottom: 16px; }
  .alert-success { background: #14532d; color: #86efac; }
  .alert-error { background: #7f1d1d; color: #fca5a5; }
  .grid2 { display: grid; grid-template-columns: 1fr 1fr; gap: 15px; }
  @media(max-width:600px) { .grid2 { grid-template-columns: 1fr; } .tabs { gap: 4px; } .tab { padding: 7px 12px; font-size: 13px; } }
  .login-wrap { display: flex; justify-content: center; align-items: center; min-height: 100vh; background: #0f172a; }
  .login-box { background: #1e293b; border: 1px solid #334155; border-radius: 16px; padding: 40px; width: 100%; max-width: 380px; text-align: center; }
  .login-box h1 { font-size: 22px; color: #25d366; margin-bottom: 8px; }
  .login-box p { color: #64748b; font-size: 13px; margin-bottom: 24px; }
  .login-box input { margin-bottom: 14px; }
</style>
</head>
<body>
{% if not logged_in %}
<div class="login-wrap">
  <div class="login-box">
    <h1>🗞 NNC News Bot</h1>
    <p>AYZAD Private Limited — Admin Panel</p>
    {% if error %}<div class="alert alert-error">{{ error }}</div>{% endif %}
    <form method="POST" action="/admin/login">
      <label>Admin Password</label>
      <input type="password" name="password" placeholder="Enter password" required>
      <button class="btn btn-green" style="width:100%;margin-top:8px">Login →</button>
    </form>
  </div>
</div>
{% else %}
<div class="header">
  <div>
    <h1>🗞 NNC News Bot — Admin Panel</h1>
    <span>AYZAD Private Limited &nbsp;|&nbsp; <a href="/admin/logout" style="color:#a7f3d0">Logout</a></span>
  </div>
</div>
<div class="container">
  {% if flash %}<div class="alert alert-success">{{ flash }}</div>{% endif %}
  <div class="tabs">
    <div class="tab active" onclick="showPane('messages')">💬 Messages</div>
    <div class="tab" onclick="showPane('bank')">🏦 Bank Details</div>
    <div class="tab" onclick="showPane('employees')">👥 Employees</div>
    <div class="tab" onclick="showPane('submissions')">📋 Submissions</div>
    <div class="tab" onclick="showPane('bulk')">📢 Bulk Message</div>
    <div class="tab" onclick="showPane('subscribers')">🔔 Subscribers</div>
  </div>

  <!-- MESSAGES PANE -->
  <div class="pane active" id="pane-messages">
    <div class="card">
      <h2>Customize Bot Messages</h2>
      <form method="POST" action="/admin/settings">
        {% for key, label in msg_fields %}
        <label>{{ label }}</label>
        <textarea name="{{ key }}">{{ settings[key] }}</textarea>
        {% endfor %}
        <button class="btn btn-green" style="margin-top:16px">Save Messages</button>
      </form>
    </div>
  </div>

  <!-- BANK DETAILS PANE -->
  <div class="pane" id="pane-bank">
    <div class="card">
      <h2>Bank Details & QR Codes</h2>
      <form method="POST" action="/admin/settings">
        <label>Pakistan Bank Details (text)</label>
        <textarea name="donate_bank_pk">{{ settings['donate_bank_pk'] }}</textarea>
        <label>Pakistan QR Code (image URL)</label>
        <input name="pk_qr_image" value="{{ settings['pk_qr_image'] }}" placeholder="https://...">
        <label>US Bank Details (text)</label>
        <textarea name="donate_bank_us">{{ settings['donate_bank_us'] }}</textarea>
        <label>US QR Code (image URL)</label>
        <input name="us_qr_image" value="{{ settings['us_qr_image'] }}" placeholder="https://...">
        <button class="btn btn-green" style="margin-top:16px">Save Bank Details</button>
      </form>
    </div>
  </div>

  <!-- EMPLOYEES PANE -->
  <div class="pane" id="pane-employees">
    <div class="card">
      <h2>Employee List (Representative Access)</h2>
      <form method="POST" action="/admin/employee/add" style="display:flex;gap:10px;flex-wrap:wrap;margin-bottom:20px">
        <input name="phone" placeholder="Phone (e.g. 923001234567)" style="flex:1;min-width:200px">
        <input name="name" placeholder="Employee Name" style="flex:1;min-width:200px">
        <button class="btn btn-green">Add Employee</button>
      </form>
      <table>
        <tr><th>Phone</th><th>Name</th><th>Added</th><th>Action</th></tr>
        {% for emp in employees %}
        <tr>
          <td>{{ emp.phone }}</td>
          <td>{{ emp.name }}</td>
          <td>{{ emp.added_at[:10] }}</td>
          <td><a href="/admin/employee/delete/{{ emp.id }}" class="btn btn-red" style="padding:4px 12px;font-size:12px">Delete</a></td>
        </tr>
        {% else %}
        <tr><td colspan="4" style="color:#64748b;text-align:center;padding:20px">No employees yet</td></tr>
        {% endfor %}
      </table>
    </div>
  </div>

  <!-- SUBMISSIONS PANE -->
  <div class="pane" id="pane-submissions">
    <div class="card">
      <h2>News & Complaint Submissions</h2>
      <table>
        <tr><th>ID</th><th>Phone</th><th>Type</th><th>Category</th><th>Content</th><th>Date</th></tr>
        {% for sub in submissions %}
        <tr>
          <td>{{ sub.id }}</td>
          <td>{{ sub.phone }}</td>
          <td><span class="badge {{ 'badge-green' if sub.type=='news_complaint' else 'badge-red' }}">{{ sub.type }}</span></td>
          <td>{{ sub.category or '-' }}</td>
          <td style="max-width:220px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">{{ sub.content[:80] if sub.content else '-' }}</td>
          <td>{{ sub.created_at[:16] }}</td>
        </tr>
        {% else %}
        <tr><td colspan="6" style="color:#64748b;text-align:center;padding:20px">No submissions yet</td></tr>
        {% endfor %}
      </table>
    </div>
  </div>

  <!-- BULK MESSAGE PANE -->
  <div class="pane" id="pane-bulk">
    <div class="card">
      <h2>📢 Bulk Messaging</h2>
      <p style="color:#94a3b8;font-size:13px;margin-bottom:16px">Requires master code. Numbers messaged will be held for 2 days to prevent double-messaging.</p>
      <form method="POST" action="/admin/bulk">
        <label>Master Code</label>
        <input name="master_code" type="password" placeholder="Enter master code (369369)" required>
        <label>Message</label>
        <textarea name="message" placeholder="Type your broadcast message..." required></textarea>
        <label>Phone Numbers (one per line)</label>
        <textarea name="phones" placeholder="923001234567&#10;923009876543" style="min-height:120px" required></textarea>
        <label>Campaign Name</label>
        <input name="campaign" placeholder="e.g. March Newsletter" required>
        <button class="btn btn-blue" style="margin-top:16px">Send Bulk Message</button>
      </form>
    </div>
    <div class="card">
      <h2>Already Messaged (last 3 days)</h2>
      <table>
        <tr><th>Phone</th><th>Campaign</th><th>Sent At</th><th>Action</th></tr>
        {% for bs in bulk_sent %}
        <tr>
          <td>{{ bs.phone }}</td>
          <td>{{ bs.campaign }}</td>
          <td>{{ bs.sent_at[:16] }}</td>
          <td><a href="/admin/bulk/delete/{{ bs.id }}" class="btn btn-red" style="padding:4px 12px;font-size:12px">Remove</a></td>
        </tr>
        {% else %}
        <tr><td colspan="4" style="color:#64748b;text-align:center;padding:20px">No recent bulk sends</td></tr>
        {% endfor %}
      </table>
    </div>
  </div>

  <!-- SUBSCRIBERS PANE -->
  <div class="pane" id="pane-subscribers">
    <div class="card">
      <h2>Subscribers</h2>
      <table>
        <tr><th>Phone</th><th>Subscribed</th><th>Status</th></tr>
        {% for sub in subscribers %}
        <tr>
          <td>{{ sub.phone }}</td>
          <td>{{ sub.subscribed_at[:10] }}</td>
          <td><span class="badge {{ 'badge-green' if sub.active else 'badge-red' }}">{{ 'Active' if sub.active else 'Inactive' }}</span></td>
        </tr>
        {% else %}
        <tr><td colspan="3" style="color:#64748b;text-align:center;padding:20px">No subscribers yet</td></tr>
        {% endfor %}
      </table>
    </div>
  </div>

</div>
{% endif %}
<script>
function showPane(name) {
  document.querySelectorAll('.pane').forEach(p => p.classList.remove('active'));
  document.querySelectorAll('.tab').forEach(t => t.classList.remove('active'));
  document.getElementById('pane-' + name).classList.add('active');
  event.target.classList.add('active');
}
</script>
</body>
</html>'''

MSG_FIELDS = [
    ('welcome_message', 'Welcome / Main Menu Message'),
    ('donate_message', 'Donation Start Message'),
    ('news_complaint_message', 'News/Complaint Prompt'),
    ('representative_message', 'Representative Message'),
    ('updates_message', 'Updates Message'),
    ('subscribe_message', 'Subscribe Confirmation'),
    ('other_message', 'Other / Generic Message'),
    ('session_expired_message', 'Session Expired Message'),
]

def admin_context(flash=None):
    conn = get_db()
    settings_rows = conn.execute('SELECT key, value FROM settings').fetchall()
    settings = {r['key']: r['value'] for r in settings_rows}
    employees = [dict(r) for r in conn.execute('SELECT * FROM employees ORDER BY id DESC').fetchall()]
    submissions = [dict(r) for r in conn.execute('SELECT * FROM submissions ORDER BY id DESC LIMIT 100').fetchall()]
    subscribers = [dict(r) for r in conn.execute('SELECT * FROM subscribers ORDER BY id DESC').fetchall()]
    # bulk sent in last 3 days
    cutoff = (datetime.datetime.utcnow() - datetime.timedelta(days=3)).isoformat()
    bulk_sent = [dict(r) for r in conn.execute('SELECT * FROM bulk_sent WHERE sent_at > ? ORDER BY id DESC', (cutoff,)).fetchall()]
    conn.close()
    return dict(logged_in=True, settings=settings, employees=employees,
                submissions=submissions, subscribers=subscribers,
                bulk_sent=bulk_sent, msg_fields=MSG_FIELDS, flash=flash, error=None)

@app.route('/admin')
def admin():
    if not session.get('admin'):
        return render_template_string(ADMIN_HTML, logged_in=False, error=None)
    ctx = admin_context()
    return render_template_string(ADMIN_HTML, **ctx)

@app.route('/admin/login', methods=['POST'])
def admin_login():
    pw = request.form.get('password', '')
    if pw == ADMIN_PASSWORD:
        session['admin'] = True
        return redirect('/admin')
    return render_template_string(ADMIN_HTML, logged_in=False, error='❌ Incorrect password.')

@app.route('/admin/logout')
def admin_logout():
    session.pop('admin', None)
    return redirect('/admin')

@app.route('/admin/settings', methods=['POST'])
def admin_settings():
    if not session.get('admin'):
        return redirect('/admin')
    for key, _ in MSG_FIELDS:
        if key in request.form:
            set_setting(key, request.form[key])
    for key in ('donate_bank_pk', 'donate_bank_us', 'pk_qr_image', 'us_qr_image'):
        if key in request.form:
            set_setting(key, request.form[key])
    ctx = admin_context(flash="✅ Settings saved successfully!")
    return render_template_string(ADMIN_HTML, **ctx)

@app.route('/admin/employee/add', methods=['POST'])
def admin_employee_add():
    if not session.get('admin'):
        return redirect('/admin')
    phone = request.form.get('phone', '').strip()
    name = request.form.get('name', '').strip()
    if phone:
        conn = get_db()
        conn.execute('INSERT OR IGNORE INTO employees (phone, name) VALUES (?, ?)', (phone, name))
        conn.commit()
        conn.close()
    ctx = admin_context(flash=f"✅ Employee {name} ({phone}) added.")
    return render_template_string(ADMIN_HTML, **ctx)

@app.route('/admin/employee/delete/<int:emp_id>')
def admin_employee_delete(emp_id):
    if not session.get('admin'):
        return redirect('/admin')
    conn = get_db()
    conn.execute('DELETE FROM employees WHERE id=?', (emp_id,))
    conn.commit()
    conn.close()
    ctx = admin_context(flash="✅ Employee deleted.")
    return render_template_string(ADMIN_HTML, **ctx)

@app.route('/admin/bulk', methods=['POST'])
def admin_bulk():
    if not session.get('admin'):
        return redirect('/admin')
    master = request.form.get('master_code', '')
    if master != MASTER_CODE:
        ctx = admin_context(flash="❌ Invalid master code. Bulk send cancelled.")
        return render_template_string(ADMIN_HTML, **ctx)
    message = request.form.get('message', '').strip()
    phones_raw = request.form.get('phones', '')
    campaign = request.form.get('campaign', 'bulk').strip()
    phones = [p.strip() for p in phones_raw.splitlines() if p.strip()]

    # Check already messaged (last 3 days)
    conn = get_db()
    cutoff = (datetime.datetime.utcnow() - datetime.timedelta(days=3)).isoformat()
    already = set(r[0] for r in conn.execute('SELECT phone FROM bulk_sent WHERE sent_at > ?', (cutoff,)).fetchall())

    sent_count = 0
    skipped_count = 0
    for phone in phones:
        if phone in already:
            skipped_count += 1
            continue
        send_message(phone, message)
        conn.execute('INSERT INTO bulk_sent (phone, campaign) VALUES (?, ?)', (phone, campaign))
        sent_count += 1
    conn.commit()
    conn.close()

    ctx = admin_context(flash=f"✅ Bulk send complete: {sent_count} sent, {skipped_count} skipped (already messaged).")
    return render_template_string(ADMIN_HTML, **ctx)

@app.route('/admin/bulk/delete/<int:bs_id>')
def admin_bulk_delete(bs_id):
    if not session.get('admin'):
        return redirect('/admin')
    conn = get_db()
    conn.execute('DELETE FROM bulk_sent WHERE id=?', (bs_id,))
    conn.commit()
    conn.close()
    ctx = admin_context(flash="✅ Number removed from already-messaged list.")
    return render_template_string(ADMIN_HTML, **ctx)

# ─── HEALTH CHECK ─────────────────────────────────────────────────────────────
@app.route('/')
def index():
    return jsonify({"status": "NNC News Bot is running", "company": "AYZAD Private Limited"})

@app.route('/health')
def health():
    return jsonify({"status": "ok"})

# ─── STARTUP ──────────────────────────────────────────────────────────────────
if __name__ == '__main__':
    init_db()
    port = int(os.environ.get('PORT', 5000))
    app.run(host='0.0.0.0', port=port, debug=False)

# Initialize DB on import (for gunicorn)
init_db()
