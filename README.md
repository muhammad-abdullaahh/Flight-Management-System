# ✈️ SkyBound — Advanced Flight Management System

[![Python](https://img.shields.io/badge/Python-3.8%2B-blue?logo=python&logoColor=white)](https://www.python.org/)
[![Deploy](https://img.shields.io/badge/Deploy-Vercel_%2B_Supabase-black)](docs/DEPLOYMENT.md)
[![Design Patterns](https://img.shields.io/badge/Design_Patterns-GoF_Implemented-violet)](#-implemented-design-patterns)

SkyBound is a full-stack Flight Management System with a decoupled static frontend (`frontend/`), a Python REST & SSR backend (`backend/`) ready for Vercel Serverless + local execution, and PostgreSQL/SQLite persistence (`database/`).

![SkyBound Homepage](docs/homepage.png)

---

## 📁 Project Structure

```text
├── backend/                  # Deployable Vercel Backend Project (Root Directory: backend)
│   ├── api/index.py          # Vercel Python Serverless WSGI entrypoint
│   ├── core/                 # MVC framework, services, sessions, views, templates, static
│   ├── scripts/              # seed_data.py & test_search.py
│   ├── tests/                # Automated unit, security & concurrency tests
│   ├── server.py             # Local multithreaded WSGI server
│   ├── requirements.txt      # Vercel Python dependencies (psycopg)
│   ├── vercel.json           # Vercel backend routing config
│   └── .env.example          # Environment variable template
├── frontend/                 # Deployable Vercel Frontend Project (Root Directory: frontend)
│   ├── admin/                # Admin portal pages
│   ├── assets/               # Images & styles
│   ├── js/api.js             # Frontend API client & auth helper
│   ├── config.js             # Backend API URL configuration
│   ├── vercel.json           # Vercel static hosting config
│   └── *.html                # User-facing pages
├── database/
│   └── supabase_schema.sql   # PostgreSQL schema for Supabase
├── docs/
│   ├── DEPLOYMENT.md         # Vercel + Supabase deployment guide
│   └── homepage.png          # UI screenshot
└── legacy_django/            # Archived Django reference files
```

---

## ⚙️ Quick Start (Local)

1. **Seed sample flights & create an admin account:**
   ```bash
   python backend/scripts/seed_data.py --create-admin
   ```
2. **Start the backend server:**
   ```bash
   python backend/server.py
   ```
3. **Start the decoupled frontend (optional, or visit `http://localhost:8081/` directly):**
   ```bash
   python -m http.server 3000 -d frontend
   ```
4. **Run the test suite:**
   ```bash
   python -m unittest discover -s backend/tests -v
   ```

---

## 🚀 Production Deployment (Vercel + Supabase)

See [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) for full instructions on deploying `backend/` and `frontend/` as separate Vercel projects connected to Supabase PostgreSQL.

---

## 🧩 Implemented Design Patterns

* **Singleton Pattern:** [backend/core/singleton.py](backend/core/singleton.py) — `AppConfigManager`
* **Strategy Pattern:** [backend/core/strategies.py](backend/core/strategies.py) — `CreditCardStrategy`, `EasyPaisaStrategy`, `PayPalStrategy`, `PaymentContext`
* **Observer Pattern:** [backend/core/observers.py](backend/core/observers.py) — `booking_notifier`
* **Factory Pattern:** [backend/core/factories.py](backend/core/factories.py) — `DomainFactory`
