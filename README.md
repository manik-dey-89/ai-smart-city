<div align="center">

# 🏙️ AI Smart City Dashboard

**A full-stack, role-based smart city management platform**

Real-time monitoring of weather, air quality, traffic, flood levels, emergencies,
complaints and city-wide alerts — built for citizens, administrators and emergency responders.

[![React](https://img.shields.io/badge/React-18-61DAFB?logo=react&logoColor=white)](https://react.dev)
[![TypeScript](https://img.shields.io/badge/TypeScript-5.2-3178C6?logo=typescript&logoColor=white)](https://www.typescriptlang.org)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.109-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com)
[![Python](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)](https://www.python.org)
[![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)](https://www.docker.com)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

[Live Demo](https://ai-smart-city-dashboard.onrender.com) · [API Docs](https://ai-smart-city-lnpe.onrender.com/docs) · [Deploy Guide](DEPLOY.md)

</div>

---

## ✨ Features

### 🌆 Citizen Panel

| Page | What it does | Data source |
|------|-------------|-------------|
| **Dashboard** | City search, real-time weather, AQI summary, traffic status, recent activity | Open-Meteo, DB |
| **Live City Map** | Interactive OSM map — hospitals, police, fire stations, pharmacies, banks, schools. Two-phase loading: DB pins instantly, OSM via Overpass in background. 3 mirrors raced simultaneously | OpenStreetMap / Overpass API |
| **Air Quality** | Live PM2.5, PM10, O₃, NO₂, CO, AQI index and hourly chart | Open-Meteo Air Quality API |
| **Traffic** | Congestion index, road segments, incident list, hourly forecast | Open-Meteo (time-of-day model) |
| **Weather** | 7-day forecast, hourly precipitation/wind, UV index | Open-Meteo |
| **Water / Flood** | 7-day rainfall forecast, flood risk level (LOW/MODERATE/HIGH/SEVERE), precipitation analysis, safety guidance | Open-Meteo |
| **Complaints** | Submit complaints with map location picker, track by CMP ID, view full case history | DB |
| **Emergency SOS** | One-tap SOS (Medical/Fire/Police/Flood/Gas Leak/Women Safety/General), nearby services via Overpass with browser fallback | DB + Overpass API |
| **Alerts** | City-wide alerts broadcast by admin, shown as live ticker on every page | DB |
| **Profile** | Account details, change password | DB |

### 🛡️ Admin Panel

| Page | What it does |
|------|-------------|
| **Admin Dashboard** | Stats: total complaints, emergencies, incidents, active alerts, user count |
| **Complaint Management** | Review, approve, reject, route complaints to departments with full audit trail |
| **Emergency Management** | Monitor all SOS requests, update status, assign responders |
| **Alert Command Center** | Create city-wide alerts (Traffic / Weather / Emergency / Flood / Air Quality / General) with severity — broadcast to all role panels via live AlertBanner |
| **User Management** | Create/edit/deactivate users, assign roles |
| **Role Management** | Define roles, assign granular permissions (RBAC) |

### 🚔 Officer / Responder Panels

| Role | Dedicated view |
|------|---------------|
| **Police** | Police Command Center — assigned cases, incident management |
| **Fire Service** | Fire Command Center — assigned incidents, dispatch |
| **Emergency Responder** | Emergency Responder Center — active SOS queue |
| **Traffic Officer** | Officer Complaints — assigned traffic/road cases |

---

## 🏗️ Architecture

```
Browser (React SPA)
  │
  ├── Vite + TypeScript + Tailwind CSS
  ├── React Leaflet (city map)
  ├── React Router v6
  ├── JWT + Google OAuth
  │
nginx (Render Static Site)
  │
  └── /api/* ──► FastAPI (Render Web Service)
                    ├── SQLAlchemy ORM → SQLite (dev) / PostgreSQL (prod)
                    ├── Alembic migrations
                    ├── python-jose JWT auth
                    ├── google-auth (Google OAuth)
                    └── httpx → Open-Meteo / Nominatim / Overpass API
```

---

## 🧰 Tech Stack

### Frontend
| Library | Version | Purpose |
|---------|---------|---------|
| React | 18.2 | UI framework |
| TypeScript | 5.2 | Type safety |
| Vite | 5.1 | Build tool |
| Tailwind CSS | 3.4 | Styling |
| Framer Motion | 11 | Animations |
| React Leaflet | 4.2 | Interactive maps |
| React Router | 6.22 | Client-side routing |
| Chart.js + react-chartjs-2 | 4.4 | Data charts |
| @react-oauth/google | 0.12 | Google One-Tap OAuth |

### Backend
| Library | Version | Purpose |
|---------|---------|---------|
| FastAPI | 0.109 | REST API |
| SQLAlchemy | 2.0 | ORM |
| Alembic | 1.13 | DB migrations |
| python-jose | 3.3 | JWT |
| passlib[bcrypt] | 1.7 | Password hashing |
| httpx | 0.27 | Async HTTP client |
| google-auth | 2.29 | Google OAuth verification |
| pydantic-settings | 2.1 | Config from env |
| email-validator | 2.3 | Email validation |
| requests | 2.32 | HTTP requests |

### External APIs (all free, no paid key required)
| API | Used for |
|-----|---------|
| [Open-Meteo](https://open-meteo.com) | Weather + Air Quality (7-day forecast, current conditions) |
| [Nominatim / OSM](https://nominatim.openstreetmap.org) | City geocoding + reverse geocoding |
| [Overpass API](https://overpass-api.de) | Nearby POI — 3 mirrors raced simultaneously from browser |
| [Google OAuth](https://console.cloud.google.com) | Social login (optional) |

---

## 🚀 Quick Start

### Docker Compose (recommended)

```bash
git clone https://github.com/manik-dey-89/ai-smart-city.git
cd ai-smart-city

# Configure backend
cp backend/.env.example backend/.env
# Set SECRET_KEY: python -c "import secrets; print(secrets.token_hex(32))"

docker compose up --build -d
```

| Service | URL |
|---------|-----|
| Frontend | http://localhost:3000 |
| API docs | http://localhost:8000/docs |
| Health | http://localhost:8000/api/health |

### Local Development

**Backend**
```bash
cd backend
python -m venv .venv
.venv\Scripts\activate        # Windows
# source .venv/bin/activate   # macOS/Linux
pip install -r requirements.txt
cp .env.example .env          # set SECRET_KEY
uvicorn main:app --reload --port 8000
```

**Frontend**
```bash
cd frontend
npm install
cp .env.local.example .env.local
# set VITE_GOOGLE_CLIENT_ID if using Google OAuth
npm run dev
```

---

## 🔑 Default Login Credentials

| Username | Password | Role | Panel |
|----------|----------|------|-------|
| `admin` | `Admin@1234` | city_admin | Admin panel |
| `citizen` | `Citizen@1234` | citizen | Citizen panel |
| `police` | `Police@1234` | police | Police panel |
| `fire` | `Fire@1234` | fire_service | Fire panel |
| `traffic` | `Traffic@1234` | traffic_officer | Traffic panel |
| `emergency` | `Emergency@1234` | emergency | Responder panel |

> Created automatically on first startup via `start.sh → seed.py`

---

## 🔑 Roles & Permissions

| Role | Panel | Key capabilities |
|------|-------|-----------------|
| `citizen` | Citizen | Dashboard, Map, Weather, AQI, Traffic, Water/Flood, Complaints, Emergency SOS |
| `city_admin` / `super_admin` | Admin | All citizen features + Admin panel, Alerts, Complaint routing, User & Role management |
| `police` | Officer | Map, Traffic, Emergency, Assigned cases, Police Command Center |
| `fire_service` | Officer | Map, Traffic, Emergency, Assigned cases, Fire Command Center |
| `emergency` | Officer | Map, Traffic, Emergency, Emergency Responder Center |
| `traffic_officer` | Officer | Map, Traffic, Assigned traffic/road cases |

---

## 📡 Key API Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/api/auth/login` | JWT login |
| `POST` | `/api/auth/google` | Google OAuth login |
| `GET` | `/api/auth/me` | Current user profile |
| `GET` | `/api/citizen/dashboard` | Weather + AQI + location for a city |
| `GET` | `/api/citizen/alerts` | Active city-wide alerts (all roles) |
| `GET` | `/api/citizen/activity` | Recent complaints + emergencies + alerts |
| `GET` | `/api/map/db-markers` | Instant DB map markers (<50ms) |
| `GET` | `/api/map/markers` | Full map: DB + Overpass OSM facilities |
| `POST` | `/api/citizen/emergency` | Submit SOS request |
| `GET` | `/api/complaints` | List complaints |
| `POST` | `/api/complaints` | Submit complaint |
| `GET` | `/api/admin/stats` | Admin dashboard statistics |
| `POST` | `/api/admin/alerts` | Create city-wide alert |
| `GET` | `/api/roles/` | List roles (admin only) |
| `GET` | `/api/permissions/` | List permissions (admin only) |

Full interactive docs at `/docs` (Swagger UI).

---

## 📁 Project Structure

```
ai-smart-city/
├── backend/
│   ├── app/
│   │   ├── routers/
│   │   │   ├── auth.py          # JWT + password reset + email verify
│   │   │   ├── google_auth.py   # Google OAuth token verification
│   │   │   ├── citizen.py       # Dashboard, weather, AQI, traffic, SOS, alerts, activity
│   │   │   ├── admin.py         # Admin stats, complaints, emergencies, alerts CRUD
│   │   │   ├── map.py           # City map — DB markers + Overpass (3-mirror race)
│   │   │   ├── complaints.py    # Complaint lifecycle + officer routing
│   │   │   ├── users.py         # User CRUD
│   │   │   ├── roles.py         # Role & permission management
│   │   │   ├── agriculture.py   # AgriHub crops, market, schemes
│   │   │   └── contact.py       # Contact form
│   │   ├── models.py            # SQLAlchemy ORM models
│   │   ├── schemas.py           # Pydantic schemas
│   │   ├── dependencies.py      # Auth guards
│   │   ├── security.py          # JWT + bcrypt
│   │   ├── database.py          # SQLAlchemy engine (WAL mode for SQLite)
│   │   └── config.py            # pydantic-settings
│   ├── alembic/                 # DB migrations
│   ├── main.py                  # FastAPI app entry point
│   ├── seed.py                  # Default users + roles + permissions
│   ├── start.sh                 # Entrypoint: seed → uvicorn (used by Render)
│   └── requirements.txt
│
├── frontend/
│   ├── src/
│   │   ├── pages/
│   │   │   ├── Dashboard.tsx           # Citizen dashboard + Recent Activity
│   │   │   ├── CityMap.tsx             # Interactive map (2-phase, browser Overpass fallback)
│   │   │   ├── AirQuality.tsx          # Live AQI
│   │   │   ├── Traffic.tsx             # Traffic congestion
│   │   │   ├── Weather.tsx             # 7-day forecast
│   │   │   ├── WaterFlood.tsx          # Rainfall + flood risk
│   │   │   ├── Complaints.tsx          # Submit + track complaints
│   │   │   ├── Emergency.tsx           # SOS + nearby services
│   │   │   ├── Admin.tsx               # Admin dashboard
│   │   │   ├── AdminAlerts.tsx         # Alert Command Center
│   │   │   ├── AdminComplaints.tsx     # Complaint management
│   │   │   ├── AdminEmergency.tsx      # Emergency management
│   │   │   ├── PoliceCommandCenter.tsx
│   │   │   ├── FireCommandCenter.tsx
│   │   │   ├── EmergencyResponderCenter.tsx
│   │   │   ├── OfficerComplaints.tsx
│   │   │   ├── UserManagement.tsx
│   │   │   ├── RoleManagement.tsx
│   │   │   └── Profile.tsx
│   │   ├── components/
│   │   │   ├── Layout.tsx              # Sidebar + role-aware nav
│   │   │   └── AlertBanner.tsx         # Global city-wide alert ticker
│   │   ├── contexts/
│   │   │   ├── AuthContext.tsx         # JWT auth + authFetch
│   │   │   └── LocationContext.tsx     # Shared city/GPS location
│   │   └── hooks/
│   │       ├── useRBAC.ts              # Permission checks
│   │       └── useGoogleAuth.ts        # Google OAuth flow
│   ├── nginx.conf                      # SPA routing + /api proxy
│   └── Dockerfile                      # Multi-stage: node build → nginx
│
├── docker-compose.yml
├── DEPLOY.md
└── README.md
```

---

## ⚙️ Environment Variables

### Backend — `backend/.env`

| Variable | Required | Default | Description |
|----------|:--------:|---------|-------------|
| `DATABASE_URL` | ✅ | `sqlite:///./smartcity.db` | SQLite (dev) or Postgres (prod) |
| `SECRET_KEY` | ✅ | — | JWT signing key — generate with `python -c "import secrets; print(secrets.token_hex(32))"` |
| `BACKEND_CORS_ORIGINS` | ✅ | `["*"]` | Allowed origins e.g. `https://myapp.onrender.com` |
| `GOOGLE_CLIENT_ID` | | — | Google OAuth client ID |
| `GOOGLE_CLIENT_SECRET` | | — | Google OAuth client secret |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | | `30` | JWT access token TTL |
| `REFRESH_TOKEN_EXPIRE_DAYS` | | `7` | Refresh token TTL |

### Frontend — build-time

| Variable | Required | Description |
|----------|:--------:|-------------|
| `VITE_API_BASE_URL` | ✅ on Render | Bare backend origin e.g. `https://ai-smart-city-lnpe.onrender.com` — **no `/api` suffix** |
| `VITE_GOOGLE_CLIENT_ID` | | Same as backend `GOOGLE_CLIENT_ID` |

---

## 🚢 Render Deployment

### Backend (Web Service)

| Setting | Value |
|---------|-------|
| Root Directory | `backend` |
| Build Command | `pip install -r requirements.txt` |
| Start Command | `bash start.sh` |
| Environment | See backend env vars above |

> `start.sh` runs `seed.py` (idempotent — skips existing users) then starts uvicorn. Default users are created automatically on first deploy.

### Frontend (Static Site)

| Setting | Value |
|---------|-------|
| Root Directory | `frontend` |
| Build Command | `npm ci && npm run build` |
| Publish Directory | `dist` |
| Redirect/Rewrite | Source `/*` → Destination `/index.html` → Type **Rewrite** |
| Environment | `VITE_API_BASE_URL` = your backend URL (no `/api`) |

---

## 🔒 Security

- JWT access tokens (30 min) + refresh tokens (7 days) with rotation
- Passwords hashed with bcrypt
- Brute-force lockout (5 attempts → 30 min lock)
- Backend Dockerfile runs as non-root `appuser`
- nginx sets `X-Frame-Options`, `X-Content-Type-Options`, `Referrer-Policy`
- SQLite WAL mode — no "database locked" errors under concurrent load
- `.env` and `.env.local` are gitignored — credentials never committed

---

## 📄 License

MIT © 2025 [Manik Dey](https://github.com/manik-dey-89)
