# Deploying SkyBound on Vercel (Backend + Frontend Separately) & Supabase

## 1. Database Setup (Supabase)
1. Create a new project in [Supabase](https://supabase.com/).
2. *(Optional)* Open **SQL Editor** in Supabase and run `database/supabase_schema.sql` (the backend also auto-creates tables on first request).
3. Go to **Project Settings → Database → Connection string** and copy the **Pooler** URI (`postgresql://postgres.<ref>:<password>@...pooler.supabase.com:6543/postgres`).

## 2. Deploy the Backend on Vercel
1. Create a new Vercel project from this repository with **Root Directory** set to `backend`.
   - Vercel automatically uses `backend/vercel.json`, `backend/requirements.txt`, and `backend/api/index.py`.
2. Add these **Environment Variables** in Vercel Project Settings (see `backend/.env.example`):
   - `DATABASE_URL` = your Supabase Pooler connection string
   - `FRONTEND_URL` = `https://<your-frontend-project>.vercel.app` (set or update after Step 3)
   - `SKYBOUND_ADMIN_USERNAME` = `admin`
   - `SKYBOUND_ADMIN_EMAIL` = `admin@skybound.aero`
   - `SKYBOUND_ADMIN_PASSWORD` = a strong password (at least 8 characters)
   - `SKYBOUND_COOKIE_SECURE` = `1`
3. Deploy and verify `https://<your-backend-project>.vercel.app/api/health` returns `{"status": "ok", "database": "postgres", "db_ok": true}`.

## 3. Deploy the Frontend on Vercel (Separate Project)
1. Open `frontend/config.js` and replace `PRODUCTION_API_URL` with your deployed backend URL:
   ```js
   const PRODUCTION_API_URL = "https://<your-backend-project>.vercel.app";
   ```
2. Create a **second** Vercel project from the same repository with **Root Directory** set to `frontend`.
   - Vercel serves it as a static site using `frontend/vercel.json`.
3. Copy your deployed frontend URL (`https://<your-frontend-project>.vercel.app`) back into the backend's `FRONTEND_URL` environment variable on Vercel and redeploy the backend so CORS allows your frontend domain.

## 4. Local Development
- **Backend (SQLite locally or Supabase via `DATABASE_URL`):**
  ```bash
  python backend/server.py
  ```
- **Frontend:**
  ```bash
  python -m http.server 3000 -d frontend
  ```
  (`frontend/config.js` automatically points to `http://localhost:8081` on localhost.)
