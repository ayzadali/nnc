# 🗞 NNC News Bot — AYZAD Private Limited
WhatsApp Business API bot built with Flask + Gemini AI.

---

## 🚀 Render.com Deployment (Fix Exit Status 127)

### Step 1 — Push to GitHub
Push all files to your GitHub repo. Required files:
- `app.py`
- `requirements.txt`

### Step 2 — Create a Web Service on Render
1. Go to https://render.com → New → Web Service
2. Connect your GitHub repo
3. Configure:
   | Field | Value |
   |---|---|
   | **Environment** | Python 3 |
   | **Build Command** | `pip install -r requirements.txt` |
   | **Start Command** | `gunicorn app:app` |
   | **Instance Type** | Free (or Starter) |

### Step 3 — Set Environment Variables
In Render → Your Service → Environment → Add the following:

| Variable | Value |
|---|---|
| `WHATSAPP_TOKEN` | Your WhatsApp Cloud API token |
| `WHATSAPP_PHONE_ID` | Your WhatsApp Phone Number ID |
| `VERIFY_TOKEN` | Any string e.g. `nnc_verify_token` |
| `GEMINI_API_KEY` | Your Google Gemini API key |
| `SECRET_KEY` | Any random string for Flask sessions |

### Step 4 — Set Webhook in Meta Developer Console
1. Go to Meta for Developers → Your App → WhatsApp → Webhook
2. **Callback URL:** `https://YOUR-RENDER-URL.onrender.com/webhook`
3. **Verify Token:** Must match `VERIFY_TOKEN` env variable
4. Subscribe to: `messages`

---

## 🔐 Access
| | Value |
|---|---|
| Admin Panel | `https://YOUR-URL.onrender.com/admin` |
| Admin Password | `369369` |
| Master Code | `369369` |

---

## 📋 Bot Flow Summary

```
User sends any message
  → Welcome + menu (1-6)
     1 → Donation: Name → City → Phone → PK Bank + QR
                                          (press 3 → US Bank + QR)
     2 → News/Complaint: Content + media → Category → Saved to DB
     3 → If employee: "Representative will call" (human handoff)
         If not: Gemini AI replies (up to 23h session)
     4 → Updates message
     5 → Subscribe to news
     6 → Gemini AI general help
```

---

## ⚙️ Admin Panel Features
- **Messages tab** — Edit all bot messages
- **Bank Details tab** — Update PK/US bank info and QR image URLs
- **Employees tab** — Add/remove numbers with direct-to-human access
- **Submissions tab** — View all news/complaint submissions
- **Bulk Message tab** — Send to multiple numbers (requires master code `369369`, 2-day dedup)
- **Subscribers tab** — View all subscribed numbers

---

## 🗄 Database (SQLite)
Auto-created as `nnc_news.db` on first run. Tables:
- `users` — state machine per phone number
- `submissions` — news/complaint content
- `employees` — representative phone list
- `subscribers` — subscribed users
- `bulk_sent` — dedup tracking for bulk sends
- `settings` — all customizable messages

> ⚠️ **Note:** Render's free tier uses ephemeral storage. SQLite data will reset on redeploy. For persistence, upgrade to a paid tier with a persistent disk, or switch to PostgreSQL using `psycopg2`.
