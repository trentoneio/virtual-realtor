# Virtual Realtor

A self-hosted home-search assistant for US buyers. You fill in a realtor-style intake form (budget, commutes, home type, must-have features) and say how much each thing matters. Virtual Realtor pulls for-sale listings, scores every home from 0 to 100 against your priorities, shows them ranked on a map and list, keeps re-checking on a schedule, and sends you a push notification when something new matches.

It runs on a Raspberry Pi (or any Docker host) on your home network. Everything is free to run: no paid API and no credit card.

<!-- Screenshot: add docs/images/results-page.png and link it here. -->
*Screenshot placeholder: the results page with the map on the left and ranked listing cards on the right.*

## What it does

- **Intake form** covering price, estimated monthly payment, home type, beds, baths, square footage, lot size, year built, stories, parking, HOA, commutes and must-have keywords.
- **Every criterion is your call:** ignore it, make it a dealbreaker, or make it a weighted preference (importance 1 to 5).
- **Transparent scores:** each home has a 0 to 100 score with a per-criterion breakdown, so you can see why it ranked where it did.
- **Commutes** for one or two buyers: any number of destinations, each by car, bike or walking, with optional rush-hour padding.
- **Tracking:** new, seen, favorited (shortlist), ruled out and off market. Price drops are tracked, and a home you ruled out resurfaces if its price falls past your threshold.
- **Notifications** by [ntfy](https://ntfy.sh) push, or optionally email, when a check finds something new.
- **Dark theme** by default with a light toggle, and a layout that works on a phone.

## Architecture

Four services, plus a one-shot helper, run by Docker Compose:

| Service (container) | What it is |
|----------|------------|
| `db` (`realtor-db`) | PostgreSQL 17. Data is stored under `./data/postgres`. |
| `api` (`realtor-api`) | FastAPI JSON API: login, searches and criteria, listings with scores, statuses, "Check now". It never fetches listings or computes commute times itself (it only looks up addresses through ORS). Runs database migrations on start. The login file is stored under `./data/auth`. |
| `worker` (`realtor-worker`) | Same image as `api` with a different entrypoint. Runs the scheduler and the check pipeline: fetch listings, filter, compute commutes, score, update statuses, notify. Picks up jobs from a table in Postgres. |
| `web` (`realtor-web`) | React app built to static files and served by unprivileged nginx, which also proxies `/api` to the API. Port 8080 is the LAN listener and the only published port (default 8095 on the host). Port 8081 is the Cloudflare tunnel listener: never published, reachable only over the `realtor-proxy` network, where `web` is the only service. |
| `init` (`realtor-init`) | Runs once at each start and exits: makes `./data/auth` owned by the api's user (uid 10001), because Docker creates a missing folder as root. No network, only the chown/chmod capabilities. |

Networks: `front` (web and api), `back` (api, worker and db) and `realtor-proxy` (web, plus an optional `cloudflared` you run separately).

Everything that must survive lives under `./data/` on the host (`./data/postgres` and `./data/auth`), so `docker compose down -v` or rebuilding the images loses nothing.

Listings come from [HomeHarvest](https://github.com/Bunsly/HomeHarvest) (which reads Realtor.com). Routing and address lookup use the hosted [OpenRouteService](https://openrouteservice.org) (ORS) free tier. The listing source, routing provider and notifier are separate interfaces so they can be swapped later.

## Quick start

You need Docker with the Compose plugin (a Raspberry Pi works; all images support arm64).

```sh
git clone <this repository's URL> virtual-realtor
cd virtual-realtor
cp .env.example .env
# edit .env: set POSTGRES_PASSWORD (letters and digits only, e.g. openssl rand -hex 24)
docker compose up -d --build
```

Then open `http://<pi-ip>:8095` from any device on your network and create a search.

**See [USAGE.md](USAGE.md) for the full guide:** every `.env` setting, login, commutes, notifications, connecting a domain, updating, backups, security and troubleshooting.

## Development

Backend (Python 3.11 or newer):

```sh
scripts/test-db.sh                    # start the throwaway test Postgres on 127.0.0.1:55432
cd backend
python3 -m venv .venv
. .venv/bin/activate
pip install -e '.[dev]'
python -m pytest -q
```

Run it as a module from `backend/` (`python -m pytest`): some tests import the `tests` package (`from tests.test_check import ...`), which a bare `pytest` does not put on the path: it stops with `ModuleNotFoundError: No module named 'tests'`. `python -m pytest` adds the current folder. `scripts/test-db.sh` creates a container `vr-testdb` (Postgres on `127.0.0.1:55432`; set `TEST_DATABASE_URL` to use another database), and the database tests are skipped if it is unreachable. Tests never touch the network; HomeHarvest and ORS are faked.

Frontend: there is no need for Node on the host. `scripts/npm.sh` runs npm in a Docker container.

```sh
scripts/npm.sh install
scripts/npm.sh run test -- --run     # one pass (plain `test` watches)
scripts/npm.sh run build
scripts/npm.sh run dev               # dev server on port 5173
```

The dev server proxies `/api` to `http://host.docker.internal:8000`, the host as seen from the npm container. Either run the API on the host on all interfaces (`uvicorn realtor.api.app:create_app --factory --host 0.0.0.0 --port 8000` from `backend/`, with `DATABASE_URL` set), or point it at the running compose stack instead:

```sh
VITE_API_TARGET=http://host.docker.internal:8095 scripts/npm.sh run dev
```

## Personal use

This project scrapes Realtor.com through HomeHarvest for personal, non-commercial use. Respect the site's terms of service, keep check intervals modest, and don't redistribute the data.
