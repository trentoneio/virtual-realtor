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
| `api` (`realtor-api`) | FastAPI JSON API: login, searches and criteria, listings with scores, statuses, "Check now". It never scrapes or routes itself. Runs database migrations on start. The login file is stored under `./data/auth`. |
| `worker` (`realtor-worker`) | Same image as `api` with a different entrypoint. Runs the scheduler and the check pipeline: fetch listings, filter, compute commutes, score, update statuses, notify. Picks up jobs from a table in Postgres. |
| `web` (`realtor-web`) | React app built to static files and served by unprivileged nginx, which also proxies `/api` to the API. Port 8080 is the LAN listener and the only published port (default 8095 on the host). Port 8081 is the Cloudflare tunnel listener: never published, reachable only over the `realtor-proxy` network, where `web` is the only service. |
| `init` (`realtor-init`) | Runs once at each start and exits: makes `./data/auth` owned by the api's user (uid 10001), because Docker creates a missing folder as root. No network, only the chown/chmod capabilities. |

Everything that must survive lives under `./data/` on the host (`./data/postgres` and `./data/auth`), so `docker compose down -v` or rebuilding the images loses nothing.

Listings come from [HomeHarvest](https://github.com/Bunsly/HomeHarvest) (which reads Realtor.com). Routing and address lookup use the hosted [OpenRouteService](https://openrouteservice.org) (ORS) free tier. The listing source, routing provider and notifier are separate interfaces so they can be swapped later.

## Setup

You need Docker with the Compose plugin. All images support arm64, so a Raspberry Pi works.

1. **Clone the repository.**

   ```sh
   git clone <this repository's URL> virtual-realtor
   cd virtual-realtor
   ```

2. **Create your config file.**

   ```sh
   cp .env.example .env
   ```

   `.env` is git-ignored. Edit it as described below.

3. **Set a database password.** `POSTGRES_PASSWORD` in `.env` is empty, and Compose refuses to start until you set it. Use a random value, for example the output of `openssl rand -hex 24`. Use letters and digits only (no `@ : / # % ?`), because Compose puts the password into the `DATABASE_URL` connection string. Set it before the first start: the password is fixed when `./data/postgres` is first created, and changing it later means deleting that directory, which deletes your data.

4. **Get a free OpenRouteService key.** Sign up at <https://openrouteservice.org> (no credit card), create a token, and put it in `.env` as `ORS_API_KEY`. It is used to look up commute destination addresses (geocoding) and to estimate drive, bike and walk times. Without a key the app still works for everything except commutes.

5. **Choose a notification topic (optional).** Notifications use ntfy. Install the ntfy app on your phone ([Android](https://play.google.com/store/apps/details?id=io.heckel.ntfy), [iOS](https://apps.apple.com/app/ntfy/id1625396347)), then subscribe to a topic name of your choosing. Make the name unguessable (for example `homes-k3v9x2qa7m`), because anyone who knows a topic on the public server can read it. Enter the same topic on your search's notification settings in the app. To use your own ntfy server, set `NTFY_SERVER` in `.env`.

6. **Set up email (optional).** To get email instead of, or as well as, push, fill in `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD` and `SMTP_FROM`, then enter a recipient on the search.

7. **Set the link address.** `APP_BASE_URL` is used for links inside notifications. Set it to how your phone reaches the app, for example `http://192.168.1.50:8095`.

8. **Start it.**

   ```sh
   docker compose up -d --build
   ```

   The first build takes a few minutes on a Pi. If you edit `.env` later, run `docker compose up -d` again to apply the change.

9. **Open `http://<pi-ip>:8095`** from any device on your network, create a search, and the first full check starts automatically.

Login is off by default. That is fine on a trusted home network; turn it on (see [Login](#login)) before you connect a domain, and never forward port 8095 on your router.

## Login

One shared login for the household. It is switched on in `.env`, not in the app, so a stranger can never turn it on and claim the account.

1. Set `AUTH_ENABLED=true` in `.env` and run `docker compose up -d`.
2. Find the one-time setup code in the api log:

   ```sh
   docker logs realtor-api 2>&1 | grep "setup code"
   ```

   It looks like `Virtual Realtor setup code: K7QM-4XPA`. A new code is printed each time the api starts while no login exists, so only someone with access to the Pi can create the account.
3. Open the app. It shows **Create your login**: pick a username, a password of at least 12 characters, and enter the setup code. You are signed in straight away. Share the username and password with the rest of the household.

Sign-ins last 30 days per browser; **Sign out** is in the header. After 5 wrong passwords (or setup codes) from one address, each further try has to wait a little longer, and after 10 that address is locked out for 15 minutes.

Only an argon2id hash of the password is stored, in `data/auth/user.json` in the project folder. There is no password change in the app. **Forgot the password, or want to change it?** On the Pi, in the project folder, delete the login file and restart the api; everyone is signed out, and a new setup code is printed. The folder belongs to the api's user (uid 10001), so you will probably need `sudo`:

```sh
sudo rm data/auth/user.json
docker restart realtor-api
docker logs realtor-api 2>&1 | grep "setup code"
```

With `AUTH_ENABLED=false` the app is open to anyone who can reach it, exactly as before.

## Connect your domain

To reach the app from outside your home without opening router ports, run a [Cloudflare Tunnel](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/) (`cloudflared`) in its own Compose project and attach it to the `realtor-proxy` network that this project creates.

1. Turn the [login](#login) on and create the account first.
2. In `.env`, set `APP_BASE_URL` to your address, for example `https://homes.example.com`, so links in notifications use it. Run `docker compose up -d`.
3. In the Cloudflare dashboard, create a tunnel and copy its token. Add a public hostname (for example `homes.example.com`) with service `http://realtor-web:8081`.
4. Run `cloudflared` from its own folder, with a `compose.yaml` like this:

   ```yaml
   services:
     cloudflared:
       image: cloudflare/cloudflared:2026.11.1
       restart: unless-stopped
       command: tunnel --no-autoupdate run
       environment:
         TUNNEL_TOKEN: ${TUNNEL_TOKEN}
       networks:
         - realtor-proxy

   networks:
     realtor-proxy:
       external: true
   ```

   Start Virtual Realtor first (it creates the network), then `docker compose up -d` in the cloudflared folder. The image version is pinned; see [Updating and backups](#updating-and-backups) for moving it forward.
5. In the Cloudflare dashboard for your domain, turn on **SSL/TLS → Edge Certificates → Always Use HTTPS**. The app also redirects plain-http tunnel visits to https and sends an HSTS header (one year), so browsers stick to https.

If `AUTH_ENABLED` is still false, visits through the tunnel get "Login is off. Set AUTH_ENABLED=true before using the domain." instead of the app, so a forgotten setting doesn't publish an open app.

Only `realtor-web` is on that network, so the tunnel cannot reach the database, the api or the worker directly. Port 8081 is the tunnel's own listener: it is not published on the host, and only there does the app trust Cloudflare's `CF-Connecting-IP` header (to apply the sign-in limits to each visitor) and `X-Forwarded-Proto` (to mark the session cookie `Secure`). Port 8095 (the 8080 listener) keeps working on your home network and ignores those headers, so a LAN device cannot pose as tunnel traffic.

### Optional: Cloudflare Access in front

For a second lock before anyone even sees the sign-in page, add a free [Cloudflare Access](https://developers.cloudflare.com/cloudflare-one/applications/configure-apps/self-hosted-public-app/) application for the same hostname (Zero Trust → Access → Applications → Self-hosted):

- **Policy:** Allow, with *Emails* set to the household's addresses (an allow-list).
- **Login methods:** *One-time PIN* (Cloudflare emails a code) needs no setup; *Google* works too if you add it as an identity provider.
- **Session duration:** up to 1 month, so you are not asked often.

The household members only need their email inbox (or Google account); nobody needs access to your Cloudflare account.

### Configuration reference

All settings live in `.env`.

| Variable | Default | Purpose |
|----------|---------|---------|
| `POSTGRES_PASSWORD` | none (required) | Database password; use a random one (`openssl rand -hex 24`). Set it before the first start. Letters and digits only (it is embedded in `DATABASE_URL`); fixed once `./data/postgres` exists. |
| `PORT` | `8095` | Port the web UI is published on. |
| `BIND_ADDR` | `0.0.0.0` | Host address the web port is published on. `0.0.0.0` means every IPv4 address of the Pi (not IPv6). Set the Pi's LAN address (for example `192.168.1.50`) to keep it off other interfaces such as a VPN. If you set `::` or another IPv6 address, remember IPv6 addresses are often reachable from the internet unless your router firewalls them. |
| `ALLOWED_HOSTS` | empty | Optional comma-separated Host names the LAN port answers to, for example `pi.local,192.168.1.50`. Requests for any other name get no reply, which blunts DNS-rebinding tricks from web pages. Empty: answer any name. Does not affect the tunnel. |
| `APP_BASE_URL` | `http://localhost:8095` | Base URL used for links in notifications. Set it to your domain when using a tunnel. |
| `AUTH_ENABLED` | `false` | Require the household login. Turn on before connecting a domain. See [Login](#login). |
| `ORS_API_KEY` | empty | OpenRouteService key for geocoding and commute times. |
| `ORS_BASE_URL` | `https://api.openrouteservice.org` | ORS endpoint (change only for a self-hosted ORS). |
| `NTFY_SERVER` | `https://ntfy.sh` | ntfy server for push notifications. |
| `SMTP_HOST`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM` | empty | Optional email notifications. |
| `SMTP_PORT` | `587` | SMTP server port. Email is always sent with STARTTLS (usually port 587); implicit-TLS SMTPS on port 465 is not supported. |
| `LISTING_REQUEST_DELAY_SECONDS` | `3.0` | Pause between listing requests. |
| `WORKER_POLL_SECONDS` | `30` | How often the worker looks for due jobs. |

`DATABASE_URL` is set for you by `compose.yaml`. Set it yourself only when running the backend outside Compose.

### Updating and backups

```sh
git pull
docker compose up -d --build
```

Migrations run automatically. Base images are pinned to a version tag (`postgres:17-alpine`, `python:3.12-slim`, `node:22-alpine`, `nginxinc/nginx-unprivileged:1.30-alpine`, `alpine:3.23`); `docker compose build --pull` fetches the latest patch release of those tags. To move to a newer version, edit the tag in `backend/Dockerfile`, `frontend/Dockerfile` or `compose.yaml` and rebuild. For cloudflared, change the tag in its `compose.yaml` to a newer [release](https://github.com/cloudflare/cloudflared/releases) and run `docker compose up -d` there.

Your data is in `./data/`; back that directory up to keep your searches and statuses. This includes the login file in `./data/auth` (if it is lost, just create the login again). Some files there are owned by the containers' users, so copy with `sudo`.

Upgrading from a version before the login and hardening changes: the containers are now named `realtor-*`, and `web` listens on 8080 (LAN, published as `PORT`) and 8081 (tunnel) inside the container. Run `docker compose up -d --build` as usual.

## Security

What the defaults protect against:

- **Strangers on the internet** (with `AUTH_ENABLED=true`): every `/api` call needs a session. Passwords are stored only as argon2id hashes, guessing is slowed per visitor (IPv6 visitors per /64) and locked out after 10 failures, at most two password checks run at once, and nginx rate-limits the sign-in and setup endpoints per visitor and overall for the tunnel. The account can only be created with a setup code from the Pi's logs. Tunnel visits are forced to https, and are refused while login is off. Failed sign-ins and lockouts are logged with the visitor's address (`docker logs realtor-api`).
- **Cross-site tricks:** the session cookie is `HttpOnly` and `SameSite=Lax` (and `Secure` over HTTPS), and state-changing requests must be JSON or carry an `X-Requested-With` header, which other sites cannot send. A strict Content-Security-Policy, `frame-ancestors 'none'`, `nosniff` and `no-referrer` headers are set.
- **Breaking out to the Pi:** every long-running container runs as a non-root user (the database switches to `postgres` after start-up; the one-shot `init` runs as root with no network and only the chown/chmod capabilities), drops all Linux capabilities (the database keeps only the few its entrypoint needs to set up its data folder), cannot gain new privileges, and the api, worker and web have read-only filesystems. No container gets the Docker socket or privileged mode. The database and api are not published; only the web port is, and only `realtor-web` is on the tunnel's network. Internally web can reach only the api (network `front`), and only the api and worker can reach the database (network `back`). SMTP credentials go to the worker only.
- **Resource abuse:** request bodies are capped at 64 KB, upstream timeouts are set, and containers have process-count and memory limits.

What they don't protect against:

- **A weak or shared-too-widely password.** The 12-character minimum helps; a long passphrase is better. Adding Cloudflare Access (above) is a strong second layer.
- **Devices on your home network.** Port 8095 is plain HTTP and open to the LAN. With login off, anyone on the network has full access. (Faking Cloudflare's headers on port 8095 does not help: that listener drops them, and sign-in limits count the device's real address.)
- **An attacker with many addresses.** Sign-in limits are per visitor address (nginx and the app both use Cloudflare's visitor address for tunnel traffic), so someone spreading guesses over many addresses gets more tries. A long password, or Cloudflare Access, is the defence. The overall cap on tunnel sign-ins also means a flood can make sign-in answer "try again" for everyone for a minute or two; existing sessions keep working.
- **A compromised dependency or base image.** Dependencies are pinned and were audited (`pip-audit`, `npm audit`) when this was written, but new problems appear; update with `git pull` and rebuild now and then.
- **Someone with access to the Pi** (or your Cloudflare account). They can read the database and the logs, and reset the login.
- **Containers reaching other devices on your LAN.** The worker and api need the internet (listings, routing, ntfy, mail), and Docker lets them reach your home network too. If one were compromised it could probe your router or NAS. To block that, add a host firewall rule (see [below](#optional-stop-containers-reaching-your-lan)).
- **Memory limits on Raspberry Pi OS:** the kernel ships with the memory cgroup off, so Docker ignores `mem_limit` (it warns "Your kernel does not support memory limit capabilities"). To enforce the limits, add `cgroup_enable=memory` to `/boot/firmware/cmdline.txt` and reboot.

### Optional: stop containers reaching your LAN

Docker routes container traffic through the `DOCKER-USER` iptables chain. These rules let containers reach the internet but refuse new connections from them to your home network, while replies to your own browsers still flow. Replace `192.168.1.0/24` with your LAN range. Docker networks normally come from `172.16.0.0/12`; check with `docker network inspect virtual-realtor_back --format '{{(index .IPAM.Config 0).Subnet}}'` (and `_front`) and adjust `-s` if yours differ.

Check the Pi's DNS server first: if `/etc/resolv.conf` lists a LAN address (often your router, or a Pi-hole), containers send their name lookups there, and the REJECT would break them. Run the commands in this order. `-I` inserts at the top of the chain, so each later line is checked before the earlier ones, and the ACCEPT lines end up before the REJECT:

```sh
# 1. Refuse new connections from containers to the LAN.
sudo iptables -I DOCKER-USER -s 172.16.0.0/12 -d 192.168.1.0/24 -m conntrack --ctstate NEW -j REJECT
# 2. Only if /etc/resolv.conf lists a LAN resolver (192.168.1.1 is an example):
sudo iptables -I DOCKER-USER -s 172.16.0.0/12 -d 192.168.1.1 -p udp --dport 53 -j ACCEPT
sudo iptables -I DOCKER-USER -s 172.16.0.0/12 -d 192.168.1.1 -p tcp --dport 53 -j ACCEPT
# 3. Only if you send email through a server on your LAN (address and port are examples):
sudo iptables -I DOCKER-USER -s 172.16.0.0/12 -d 192.168.1.10 -p tcp --dport 587 -j ACCEPT
```

Check the order with `sudo iptables -L DOCKER-USER -n --line-numbers`: the ACCEPT lines must be listed above the REJECT. These rules are lost on reboot; save them with your distribution's tool (for example the `iptables-persistent` package).

## How scoring works

Each criterion on the intake form has one of three modes:

- **Ignore:** not used.
- **Dealbreaker:** a hard limit. Homes that fail it are dropped.
- **Preference:** worth points, weighted by an importance from 1 to 5.

Numeric criteria take two values, **ideal** and **still OK**:

- As a dealbreaker, the *still OK* value is the hard limit.
- As a preference, a home earns full points at the *ideal* value, falling in a straight line to zero at the *still OK* value (and zero beyond it).

A home's **fit** is the importance-weighted average of its preference points, scaled to 0 to 100.

When price is a preference or a dealbreaker, the score instead combines two parts:

- **Fit (up to 98 points):** the fit above, scaled to 0 to 98.
- **Price edge (up to 2 points):** a home priced under your reference earns a small bonus (a home with no listed price earns none). The reference is your *ideal* price for a preference and your *still OK* price for a dealbreaker. The bonus grows in a straight line from 0 at the reference to the full 2 points at 20% or more under it; homes at or above the reference get none.

When price is ignored, the score is simply the fit (0 to 100).

So of two homes that meet your criteria equally well, the cheaper one scores slightly higher and is listed first (with price ignored they tie, and the cheaper one is still listed first). Scores are shown with one decimal place when they have one, so a small gap stays visible. Open a card to see the breakdown bars for each criterion and, when a home earns one, the price edge as its own line.

### Missing data is never hidden

Listings are often incomplete, and the app never quietly drops a home for that:

- **A dealbreaker value is missing:** the home is kept and shows "Couldn't verify dealbreaker: *criterion*".
- **A preference value is missing:** that criterion is left out of the score as if it did not exist, and the card says "*criterion* not listed, ignored in this score".
- **No preference has data:** the home is unscored and sorted last.
- **A dealbreaker result is unknown:** the breakdown shows "couldn't verify", never a check mark. A check mark means the value is known and passes.

### Estimates are labelled

- Monthly payment is always shown as an estimate ("est."). It is built from your down payment, interest rate, loan term, property tax (the listing's figure if it has one, otherwise your rate), insurance, PMI when the down payment is under 20%, and the listing's HOA.
- Commute times are estimates from ORS and are shown with `~` (for example `~24 min`). When rush-hour padding is applied to a drive time it is shown as `~31 min*`, and the `*` means "est., includes rush-hour padding". ORS does not model live or time-of-day traffic.

## Results

The results page has four tabs: New, All matches, Shortlist and Ruled out. Each tab lists homes best first, 10 per page, with Prev and Next under the list ("Page 2 of 7"). The map shows the current page's homes and your commute destinations. Switching tabs goes back to page 1; opening a card or changing its status keeps you on the same page, and the homes you changed keep their place in the list until you switch tabs, so the next page does not skip any.

## Checks and schedule

The app asks Realtor.com only for **for-sale listings in your locations**. Your criteria are never sent; all filtering happens locally on your own machine.

- **Quick check:** asks for the area's listings newest-updated first, one page at a time, and stops paging once results are older than the last check, so usually only the first page or two is downloaded. Only listings added or updated since the last check are processed. Default: every 4 hours (minimum 1 hour).
- **Full sweep:** fetches every for-sale listing in the area, and is the only check that can mark a listing off market. Default: once every 24 hours (minimum 24 hours).
- **Check now:** runs a check immediately (a full sweep the first time, a quick check afterwards).
- The first check of a new search does not notify you, since every home would be new.
- A failed or blocked check changes nothing: no statuses are updated and nothing is marked off market. The error is shown in the search header and the check is retried later.
- A home is marked off market only after **two full sweeps in a row** did not return it. Seeing it again in any check, quick or full, puts it back on the market and resets the count; quick checks never count as a miss.
- A sweep is **partial** when homes may be missing from it: a location came within 200 of Realtor.com's 10,000-listing cap, a location returned nothing while others returned homes, or some listing records could not be read. A partial sweep still adds and updates the homes it returned, but marks nothing off market. The results page notes which areas were incomplete and why (for example "Boise, ID (no homes returned)") until a complete sweep. Split a very large area into smaller locations to stay under the cap.
- A full sweep that returns no homes at all is treated as a likely block and fails, except right after a location change, when the new area may simply have nothing for sale.
- Editing your criteria re-scores existing listings straight away. Commute times are cached and only recomputed when a destination or travel mode changes.
- Each home remembers which of your locations returned it. Changing a search's locations also starts a full sweep of the new area. Homes it adds are not announced as new. Homes from a removed location are never called off market: they stop being tracked, except favorites and ruled-out homes, which stay as they are (marked as out of the area). This happens even if the new area returns nothing. Homes from locations you kept follow the normal rules above.
- Locations cannot be changed while a check or re-score for that search is queued or running (a check for the old area could otherwise be mistaken for one of the new area). The edit page says so and lets you save once it finishes; other edits are always allowed. If the locations still change while a sweep runs, that sweep counts no misses and the next one handles the change as above.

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

Run it as a module from `backend/` (`python -m pytest`): the tests import as the `tests` package, which a bare `pytest` does not put on the path. Tests never touch the network; HomeHarvest and ORS are faked.

Frontend: there is no need for Node on the host. `scripts/npm.sh` runs npm in a Docker container.

```sh
scripts/npm.sh install
scripts/npm.sh run test -- --run
scripts/npm.sh run build
scripts/npm.sh run dev               # dev server on port 5173
```

The dev server proxies `/api` to `http://host.docker.internal:8000`, the host as seen from the npm container. Either run the API on the host on all interfaces (`uvicorn realtor.api.app:create_app --factory --host 0.0.0.0 --port 8000` from `backend/`, with `DATABASE_URL` set), or point it at the running compose stack instead:

```sh
VITE_API_TARGET=http://host.docker.internal:8095 scripts/npm.sh run dev
```

## Personal use

This project scrapes Realtor.com through HomeHarvest for personal, non-commercial use. Respect the site's terms of service, keep check intervals modest, and don't redistribute the data.
