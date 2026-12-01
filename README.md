# Newsfeed

A self-hosted, single-user news reader: configurable categories, ~170 ready-made sources (tech,
research, EU law, GitHub discovery, career/SRE…), people you follow and everything they publish,
ranking by your interests, and alerts to your phone or Discord.

See [docs/DESIGN.md](docs/DESIGN.md) for requirements, architecture and the roadmap.

## Layout

```
backend/    FastAPI + SQLAlchemy + SQLite, background fetcher, source adapters
frontend/   React + Vite + TypeScript web app (installable as a PWA)
docs/       Design document
```

## Development

Requirements: Python 3.11+ (3.12 recommended) and Node.js 20+.

**Backend** (http://localhost:8000, API docs at `/docs`). On Windows, use the start script: it
creates the virtual environment and installs dependencies on first run, and always uses the
right Python.

```
cd backend
.\run.bat          (cmd)     or     .\run.ps1     (PowerShell)
```

> Running plain `python -m app` with your global Python fails with "No module named uvicorn",
> because the dependencies live in `backend\.venv`, not in your global Python.

Manually, on any OS:

```bash
cd backend
python -m venv .venv          # on Windows with several Pythons: py -3.12 -m venv .venv
# Windows: .venv\Scripts\activate    Linux/macOS: source .venv/bin/activate
pip install -e ".[dev]"
python -m app                 # or simply: newsfeed
```

Options: `--port 8000`, `--host 0.0.0.0` (reachable from other devices), `--reload` (restart on
code changes). On first start the database (`backend/data/newsfeed.db`) is seeded with starter
categories and sources, and fetching begins.

**Frontend** (http://localhost:5173, proxies `/api` to the backend):

```bash
cd frontend
npm install
npm run dev
```

**Tests:** `cd backend && pytest` and `cd frontend && npm run typecheck`.
**Catalog health:** `cd backend && .venv\Scripts\python scripts\check_catalog.py` fetches every catalog entry live.

## Login

Login is **off** until you set a password, which is fine on your own machine but **never** for a
server reachable from the internet:

```bash
cd backend
.\run.bat set-password          # or: python -m app set-password
```

The password is stored scrypt-hashed in the data folder (`auth.json`); sessions last 30 days.
Repeated wrong passwords are slowed down progressively. Alternatively set `NEWSFEED_PASSWORD`.

## Deploying on a home server

1. **Install Docker** on the server, copy this folder over, then:

   ```bash
   cp .env.example .env                                      # adjust later
   docker compose up -d --build
   docker compose run --rm newsfeed python -m app set-password
   docker compose restart newsfeed
   ```

   The app now runs on `http://<server-ip>:8000`. Everything (database, login, push keys) lives
   in `./data`, so back that folder up.

2. **HTTPS from anywhere, with Cloudflare Tunnel** (needed for phone push notifications):
   - In the Cloudflare dashboard (free plan): **Zero Trust → Networks → Tunnels → Create a tunnel**
     (type *cloudflared*). Copy the token into `.env` as `CLOUDFLARE_TUNNEL_TOKEN`.
   - Add a **public hostname**, e.g. `news.yourdomain.com`, pointing to service `http://newsfeed:8000`.
   - Start the connector: `docker compose --profile tunnel up -d`.

3. **Lock it down with Cloudflare Access** (recommended, in front of the app's own login):
   **Zero Trust → Access → Applications → Add → Self-hosted**, domain `news.yourdomain.com`,
   policy *Allow* → *Emails* → your email (one-time PIN). Visitors must pass Cloudflare's check
   before they ever reach the server.
   - Push notifications are sent from your server to Google/Apple/Mozilla, so Access doesn't block them.

4. **Push notifications:** set `NEWSFEED_VAPID_SUBJECT=mailto:you@example.com` in `.env` (push
   services require a contact), restart, open the app through your `https://` address and use
   **Alerts → Push notifications → Turn on for this device**. On iPhone, first add the app to your
   Home Screen (Share → Add to Home Screen), then turn push on from the installed app.

5. **Discord alerts:** create a webhook (Discord server settings → Integrations → Webhooks) and paste
   it under **Alerts → Discord**.

**Updating:** `git pull && docker compose up -d --build`. New database columns are added
automatically on startup; your data is kept.

## Adding a new source type

1. Create `backend/app/adapters/<name>.py` with a `SourceAdapter` subclass. Declare
   `config_fields` (they drive the UI form) and implement `fetch()` returning `RawItem`s.
2. Call `register(MyAdapter())` at the bottom of the module and import it in
   `backend/app/adapters/__init__.py`.

Adding a new *source* of an existing type needs no code: use **Sources** in the app.
