# Virtual Realtor: usage guide

How to install, configure, run and use Virtual Realtor. The [README](README.md) has the short version; this is the full guide.

Contents: [Requirements](#requirements) · [Install and first start](#install-and-first-start) · [Settings reference](#settings-reference-env) · [Applying changes](#applying-env-changes) · [Login](#login) · [Creating a search](#creating-a-search) · [Reading results](#reading-results) · [How scoring works](#how-scoring-works) · [Notifications](#notifications) · [Checks and schedule](#checks-and-schedule) · [Connecting your domain](#connecting-your-domain) · [Updating](#updating) · [Backups and restore](#backups-and-restore) · [Memory limits](#memory-limits-on-raspberry-pi-os) · [Security](#security) · [Troubleshooting](#troubleshooting) · [Uninstall and reset](#uninstall-and-reset)

## Requirements

- **A Docker host.** A Raspberry Pi (64-bit OS, 4 GB recommended: the memory limits in `compose.yaml` are sized for it) or any machine running Docker Engine with the Compose plugin (Compose v2). All images support arm64. Install Docker by following Docker's official instructions for Debian (Raspberry Pi OS 64-bit is Debian): <https://docs.docker.com/engine/install/debian/>. Make sure `docker compose version` works.
- **Git**, to clone and update (`sudo apt install git`).
- **A free OpenRouteService (ORS) key (optional).** Needed only for commutes: it looks up commute addresses and estimates drive, bike and walk times. Sign up at <https://openrouteservice.org> (no credit card) and create a token. Without it everything else works.
- **The ntfy app (optional)**, for push notifications: [Android](https://play.google.com/store/apps/details?id=io.heckel.ntfy) or [iOS](https://apps.apple.com/app/ntfy/id1625396347).
- **An SMTP account (optional)**, if you want email notifications.
- **A Cloudflare account and a domain (optional)**, only to reach the app from outside your home. See [Connecting your domain](#connecting-your-domain).

## Install and first start

Before you start, let your user run Docker without `sudo`, then log out and back in so it takes effect, and find the Pi's address (you need it to open the app):

```sh
sudo usermod -aG docker $USER
# log out and back in, then:
hostname -I
```

1. **Clone the repository.**

   ```sh
   git clone <this repository's URL> virtual-realtor
   cd virtual-realtor
   ```

2. **Create your config file.**

   ```sh
   cp .env.example .env
   ```

   `.env` is git-ignored. Every setting is explained in the [settings reference](#settings-reference-env).

3. **Set a database password.** `POSTGRES_PASSWORD` is empty in `.env.example`, and Compose refuses to start ("set POSTGRES_PASSWORD in .env") until you set it. Use a random value of letters and digits only, for example the output of `openssl rand -hex 24`. Set it before the first start: Postgres fixes the password when `./data/postgres` is first created, so changing `.env` later does not change it, and the easy way to start over is deleting that directory, which deletes your data.

4. **Optional settings.** Add your `ORS_API_KEY` for commutes, set `APP_BASE_URL` to how your phone reaches the app (for example `http://192.168.1.50:8095`) so links in notifications work, and fill in the `SMTP_*` settings if you want email.

5. **Start it.**

   ```sh
   docker compose up -d --build
   ```

   The first build takes a few minutes on a Pi. Start-up order: `realtor-init` runs once and exits and `realtor-db` starts and becomes healthy; `realtor-api` then runs the database migrations and becomes healthy (allow up to about a minute); only then do `realtor-worker` and `realtor-web` start. Until the api is healthy the web page is not up yet, so a browser refused at first is normal. `docker compose ps` should list db, api, worker and web as running (`realtor-init` has exited, which is correct; `docker compose ps -a` shows it).

6. **Open `http://<pi-ip>:8095`** (the address from `hostname -I`) from any device on your network (`8095` is the default `PORT`). Create a search (see [Creating a search](#creating-a-search)) and its first full check starts automatically.

Login is off by default. That is fine on a trusted home network; turn it on (see [Login](#login)) before you connect a domain, and never forward port 8095 on your router.

Logs: `docker logs realtor-api`, `docker logs realtor-worker`, `docker logs realtor-web`, `docker logs realtor-db`.

## Settings reference (.env)

All settings live in `.env` in the project folder. Compose reads it for `POSTGRES_PASSWORD`, `PORT`, `BIND_ADDR` and `ALLOWED_HOSTS`, and passes the whole file to the api and worker.

| Variable | Default | Purpose |
|----------|---------|---------|
| `POSTGRES_PASSWORD` | none (required) | Database password. Random, letters and digits only (it is embedded in the `DATABASE_URL` connection string, so no `@ : / # % ?`). Fixed once `./data/postgres` exists. |
| `PORT` | `8095` | Port the web UI is published on, on the host. |
| `BIND_ADDR` | `0.0.0.0` | Host address the web port is published on. `0.0.0.0` means every IPv4 address of the Pi (not IPv6). Set the Pi's LAN address (for example `192.168.1.50`) to keep it off other interfaces such as a VPN. If you set `::` or another IPv6 address, remember IPv6 addresses are often reachable from the internet unless your router firewalls them. |
| `ALLOWED_HOSTS` | empty | Optional comma-separated Host names the LAN port answers to, for example `pi.local,192.168.1.50`. Requests for any other name get no reply (nginx closes the connection, status 444), which blunts DNS-rebinding tricks from web pages. Empty: answer any name. Names may contain only letters, digits and `. : _ -`; anything else stops the `realtor-web` container from starting. Does not affect the tunnel. |
| `APP_BASE_URL` | `http://localhost:8095` | Base URL used for the link in notifications. Set it to how your phone reaches the app, with no trailing slash (for a tunnel, your `https://` address). |
| `AUTH_ENABLED` | `false` | Require the household login. Turn on before connecting a domain. See [Login](#login). |
| `ORS_API_KEY` | empty | OpenRouteService key, used by the api (address lookup) and the worker (commute times). |
| `ORS_BASE_URL` | `https://api.openrouteservice.org` | ORS endpoint. Change only for a self-hosted ORS. |
| `NTFY_SERVER` | `https://ntfy.sh` | ntfy server for push notifications. Set it to use your own server. |
| `SMTP_HOST` | empty | SMTP server for email notifications. Email is off unless this is set. Used by the worker only; the api never sees any `SMTP_*` value. |
| `SMTP_PORT` | `587` | SMTP server port. Email is always sent with STARTTLS (usually port 587); implicit-TLS SMTPS on port 465 is not supported. |
| `SMTP_USER`, `SMTP_PASSWORD` | empty | SMTP login. If `SMTP_USER` is empty, no login is attempted. |
| `SMTP_FROM` | empty | The From address on notification emails. |
| `LISTING_REQUEST_DELAY_SECONDS` | `3.0` | Pause between one location and the next within a single check (it only matters for searches with several locations). |
| `WORKER_POLL_SECONDS` | `30` | How long the worker sleeps when it has no job. It looks for due and queued jobs this often, so "Check now" can take up to this long to start. |

Set by `compose.yaml` for you; leave them out of `.env`:

| Variable | Value | Purpose |
|----------|-------|---------|
| `DATABASE_URL` | `postgresql+psycopg://realtor:<POSTGRES_PASSWORD>@db:5432/realtor` | Set yourself only when running the backend outside Compose (the code default is `postgresql+psycopg://realtor:realtor@db:5432/realtor`). |
| `AUTH_DIR` | `/data/auth` | Where the api keeps the login file (host folder `./data/auth`). |

Development-only variables (not for `.env`): `TEST_DATABASE_URL` (test database, default `postgresql+psycopg://realtor:realtor@127.0.0.1:55432/realtor_test`) and `VITE_API_TARGET` (where the dev server proxies `/api`). See the README's Development section.

## Applying .env changes

After editing `.env`, run this in the project folder:

```sh
docker compose up -d
```

Compose recreates the containers whose settings changed. If a change does not seem to take effect, force it with `docker compose up -d --force-recreate`. Because the api and worker read the whole `.env` file, any edit to it recreates both of them (a restart of a few seconds; running jobs are cut short and retried); `PORT`, `BIND_ADDR` and `ALLOWED_HOSTS` also recreate `realtor-web`. Changing the `POSTGRES_PASSWORD` here does not change the database's password (see [Install](#install-and-first-start)).

## Login

One shared login for the household. It is switched on in `.env`, not in the app, so a stranger can never turn it on and claim the account.

### Turn it on

1. Set `AUTH_ENABLED=true` in `.env` and run `docker compose up -d`.
2. Find the one-time setup code in the api log:

   ```sh
   docker logs realtor-api 2>&1 | grep "setup code"
   ```

   It looks like `Virtual Realtor setup code: K7QM-4XPA`. A code is printed when the api starts with login on and no login exists, so only someone with access to the Pi can create the account. A new code is printed each time the api restarts while no login exists (the old one stops working).
3. Open the app. It shows **Create your login**: pick a username, a password of at least 12 characters, confirm it, and enter the setup code (letter case and the dash do not matter). The username is 1 to 64 ordinary characters. You are signed in straight away. Share the username and password with the rest of the household.

After that the app shows **Sign in** (username and password) to anyone without a session, and **Sign out** is in the header. The header also has a **Light mode** / **Dark mode** button (dark is the default; your choice is remembered in the browser).

### Sessions

Sign-ins last 30 days per browser (a fixed 30 days from sign-in, not extended by use). Sessions are stored in the database. Re-creating the login (see below) signs everyone out. Over https the cookie is `__Host-vr_session`, over plain http `vr_session`; the two addresses do not share a session, so you sign in once on each.

### Lockout

Wrong passwords and wrong setup codes share one counter per visitor address (IPv6 visitors are counted per /64). After 5 wrong tries, each further try has to wait: 1, 2, 4, 8, then 16 seconds ("Too many failed attempts. Try again in N seconds."). The 10th wrong try locks that address out for 15 minutes ("Too many failed attempts. Sign-in is locked for 15 minutes from this address."). A successful sign-in clears the count. The counts live in the api's memory, so restarting the api (`docker restart realtor-api`) clears them. nginx also rate-limits the sign-in and setup endpoints; if you hit that, the app says "Too many attempts. Wait a minute and try again." Failed sign-ins and lockouts are logged with the visitor's address in `docker logs realtor-api`.

### Forgot the password, or want to change it

There is no password change in the app. Only an argon2id hash is stored, in `data/auth/user.json` in the project folder. On the Pi, in the project folder, delete the login file and restart the api; everyone is signed out and a new setup code is printed. The folder belongs to the api's user (uid 10001), so you will probably need `sudo`:

```sh
sudo rm data/auth/user.json
docker restart realtor-api
docker logs realtor-api 2>&1 | grep "setup code"
```

Then open the app and create the login again.

### If the login file is damaged

- **Garbled contents** (not valid JSON, or fields missing): the api treats it as "no login", logs `Login file ... is unreadable (...); create the login again.` once, and prints a setup code. The app shows **Create your login**; completing it replaces the file. Nobody can sign in until then.
- **Cannot be read at all** (wrong owner or mode, or something that is not a file in the way): the api refuses to start rather than offer account creation to whoever asks first, and logs `Cannot read login file ... fix its owner or mode (the api runs as uid 10001).` Fix it with `sudo chown 10001:10001 data/auth/user.json && sudo chmod 600 data/auth/user.json`, or delete the file as above, then `docker restart realtor-api`.

### Login off

With `AUTH_ENABLED=false` the app is open to anyone who can reach it. Requests that arrive through the tunnel are refused while login is off (see [Connecting your domain](#connecting-your-domain)).

## Creating a search

From the home page (**Searches**), click **New search**. A search is one set of locations and criteria with its own results. Save it with **Save**; a first full check starts straight away. The home page lists each search with **Results**, **Edit** and **Delete** (which asks to confirm: it deletes the search and all of its results). Search names must be unique (ignoring letter case): "A search with that name already exists."

The button is disabled, with a reason listed above it, until the form can be saved: "Give the search a name.", "Add at least one location.", "Find a match for every commute address."

### The three modes

Most criteria have a mode:

| Mode | Meaning |
|------|---------|
| **Ignore** | Not used. This is the starting mode for every criterion on a new search. |
| **Dealbreaker** | A hard limit. A home that fails it is dropped (it does not show in New or All matches). You enter one number, the **limit**. |
| **Preference** | Worth points in the score, weighted by **importance**. You enter two numbers, **ideal** and **still OK**. |

For a preference, a home earns full points at the **ideal** value, falling in a straight line to zero at the **still OK** value, and zero beyond it. **Importance** runs from 1 to 5 (default 3) and says how much the criterion counts relative to the others: a criterion of importance 5 counts five times as much as one of importance 1.

Direction is fixed per criterion: lower is better for price, monthly payment, HOA and commute minutes; higher is better for bedrooms, bathrooms, square footage, lot size, year built and parking spaces. For a "lower is better" criterion the ideal must be at or below still OK; for "higher is better" it must be at or above (the form shows the server's error if not). **Stories** has its own selector, **Fewer is better** or **More is better**.

Missing data is never a reason to hide a home; see [Missing data](#missing-data-is-never-hidden).

### Name

A name for the search, for example "Family home search".

### Search area

One location per row, as a city and state (`Boise, ID`) or a ZIP code. Use **Add location** and **Remove** for more. Put each place in its own row; do not join several into one row. Every location is searched for for-sale homes. A home that appears in more than one location is counted once, under the first location (in the order listed) that returned it. Very large areas can hit Realtor.com's 10,000-listing cap: split them into smaller locations (see [incomplete areas](#checks-and-schedule)).

### Budget & financing

- **Price** and **Monthly payment (est.)**: each with a mode (dollars).
- **Down payment as**: **Percent of price** (default 20%) or **Dollar amount**.
- **Interest rate** (default 6.5%), **Loan term** (default 30 years, 1 to 50), **Property tax rate** (default 1.0%), **Insurance per year** (default $1500), **PMI rate** (default 0.5%).

The monthly payment of each home is an estimate built from these plus the listing's HOA: principal and interest, property tax, insurance, PMI and HOA. The tax rate is used only when the listing has no tax figure; PMI applies when the down payment is under 20%. Payments are shown as "est.".

### The home

- **Home type**: mode and, for a preference, an importance, then tick the types you accept: House, Townhome, Condo, Multi-family, Mobile, Land, Other. With no type ticked the criterion does nothing.
- **Bedrooms**, **Bathrooms**, **Square footage**, **Lot size** (sqft), **Year built**, **Stories**, **Parking spaces**, **HOA** ($ per month): each with a mode.

Parking is the listing's garage spaces. HOA is the monthly fee and can be blank on a listing.

### Commutes

For each destination (a workplace, a school) click **Add commute** and fill in:

- **Label**: a short name, unique within the search (for example `Alex → office`). It is shown on cards and on the map.
- **Address**, then click **Find**. The app looks the address up through OpenRouteService (US addresses only) and shows **Matched: *the place found***. If the match is wrong, add the city and state and Find again; you cannot save until every commute address is matched, and editing an address clears its match. Messages you can see: "Couldn't find that address — try adding the city and state.", "Couldn't reach the commute service — try again in a minute.", and without an ORS key: "Commute lookup needs an OpenRouteService key — add ORS_API_KEY to .env." (HTTP 503).
- **Travel mode**: Drive, Cycle or Walk.
- **Arrival time (optional)**: stored, but not used today ("Arrival time is used by future traffic-aware providers").
- A mode (Ignore, Dealbreaker, Preference) on the commute **minutes**, like any criterion. With Ignore, the commute is still shown on each card and the map, just not scored.

Use **Remove** to drop one. You can add as many destinations as you need, for one buyer or two.

Commute times are estimates from ORS. They are cached per home, destination and travel mode, and only recomputed when you change a destination or its travel mode. They are worked out only for homes that pass your other dealbreakers. If ORS is unreachable, a rate limit is hit, or the key is missing or wrong, the commute shows as "unavailable", the check still succeeds, and a commute dealbreaker reports "Couldn't verify". The next check or edit tries again for homes with no cached time.

**Rush-hour padding (estimate)** is a percentage (0 to 200, default 0) added to drive times only: 25 turns a 20-minute drive into 25 minutes. It is applied after routing, so changing it does not call ORS again. ORS does not model live or time-of-day traffic, so padding is your own correction.

### Must-have features

**Add keyword** for words to look for in the listing description, for example `basement` or `fenced yard`. Each keyword is a **Dealbreaker** or a **Preference** (with **Importance 1** to **5**). The match is not case-sensitive and finds the text anywhere in the description, so `yard` also matches "backyard". If the listing has a description and the keyword is not in it, the answer is "no": a preference earns zero and a dealbreaker drops the home. If the listing has no description, the answer is unknown (see [Missing data](#missing-data-is-never-hidden)). Realtors word things differently, so keywords are usually better as preferences.

### Checks & notifications

| Field | Default | Meaning |
|-------|---------|---------|
| **Quick check every** (hours, min 1) | 4 | How often a quick check runs. |
| **Full sweep every** (hours, min 24) | 24 | How often a full sweep runs. |
| **ntfy topic** | empty | Topic for push notifications; empty means no push. |
| **Email** | empty | Recipient address; needs `SMTP_HOST` in `.env`. |
| **Price-drop alert threshold** ($, 0 = off) | 0 | A home you ruled out comes back to New, and you are notified, when its price falls by more than this since you ruled it out. 0 turns that off. |

See [Notifications](#notifications) and [Checks and schedule](#checks-and-schedule).

### Editing a search

**Edit** (or **Edit criteria** on the results page) opens the same form. Saving criteria changes queues a re-score of your existing homes, without fetching again; the worker starts it on its next poll (up to `WORKER_POLL_SECONDS`, 30 seconds by default). Changing the locations also starts a full sweep of the new area. Locations cannot be changed while a check or re-score for that search is queued or running: the form says "A check is running — change the locations when it finishes." (the API's 409 reads "A check is running for this search. Try again when it finishes."). Every other edit is allowed.

## Reading results

Click **Results** on a search. The header shows the search name, the tabs, when it was last checked and when the next check is due (for example "Last checked 2 h ago · next in 4 h"; "Never checked"; "next check due"), **Edit criteria** and **Check now**.

### Tabs, paging and kept cards

| Tab | Shows |
|-----|-------|
| **New** | Homes that match and that you haven't opened or acted on yet. |
| **All matches** | Every matching home except ruled-out ones and those off the market. |
| **★ Shortlist** | Homes you favorited. |
| **Ruled out** | Homes you ruled out. |

Each tab shows its count, for example `New (3)`. Homes are listed best score first (unscored last); equal scores put the cheaper home first. The list shows 10 per page, with **Prev** and **Next** and "Page 2 of 7" under it. The map shows the current page's homes and your commute destinations. Switching tabs goes back to page 1. Opening a card or changing a home's status keeps you on the same page, and a home you changed keeps its place on that tab until you switch tabs, so the next page does not skip any (kept cards).

The New tab also has **Mark all seen**, which marks every home there as seen at once.

### Cards, statuses and actions

A card shows the score, address, tags, price and estimated payment ("$425,000 · ~$2,800/mo est."), bedrooms, bathrooms, type and size, each commute, and a photo. Click a card to open it: it shows the score breakdown, any notes, and the actions:

| Action | Effect |
|--------|--------|
| **★ Favorite** / **★ Unfavorite** | Adds to or removes from the Shortlist (status favorited / seen). |
| **✕ Rule out** / **↺ Restore** | Moves to Ruled out and records the current price; Restore puts it back to seen. |
| **View on Realtor.com ↗** | Opens the listing in a new tab. |

A home's status is one of **new**, **seen**, **favorited** or **ruled out**, plus **off market** as a separate flag. Opening a New card marks it seen. Statuses are per search.

### Tags

| Tag | Meaning |
|-----|---------|
| **NEW** | You haven't opened it yet. |
| **PRICE ↓$X** | The price dropped by $X, within the last 14 days. |
| **PRICE ↓$X since you ruled it out** | A ruled-out home whose price fell by more than your price-drop threshold since you ruled it out. It returns to the New tab. Needs a threshold above 0. |
| **OFF MARKET** | The home was not returned by two complete full sweeps in a row. Off-market homes are hidden from New and All matches; they show on Shortlist and Ruled out so you can see a favorite is gone. |

### The score and its breakdown

The score is 0 to 100, shown whole when it is whole and with one decimal otherwise (so a small gap stays visible), and colored: 80 and up green, 60 to 79 amber, below 60 red, "—" for unscored. The breakdown lists each criterion:

- A bar for how well the home did (full at the ideal value) and dots for the importance, with the home's value on the right.
- **Dealbreaker ✓** when the value is known and passes, **Dealbreaker ✗ fails** when it is known and fails, and **⚠ couldn't verify** when the value is unknown. A check mark is never shown for an unknown value.
- **ignored (not listed)** for a preference whose value the listing lacks.
- **Price edge**: "+1.2 bonus for a lower price", a few points for a price under your reference (see [How scoring works](#how-scoring-works)).

Notes in a card (marked with ⚠) explain missing data.

### Estimates

- Monthly payment is always an estimate: "~$2,800/mo est.".
- Commute times show `~` (for example `~24 min`). A drive time with rush-hour padding applied shows `~31 min*`, and the page adds "* est., includes rush-hour padding". A commute that couldn't be worked out reads "unavailable".

### The map

Numbered pins show each home's score (colored like the badge, "—" if unscored) and labelled pins show your commute destinations. Click a pin to open its card; click a card to highlight its pin. Homes without coordinates are listed but not pinned. The map tiles come from OpenStreetMap and are loaded by your browser, so the device viewing the app needs internet access for the background map.

### Warnings and errors above the list

- **Last check failed: ...** (highlighted): the last check did not finish; see [Troubleshooting](#troubleshooting). It retries on its own schedule.
- **⚠ Some areas returned incomplete results: Boise, ID (no homes returned)**: the last full sweep may have missed homes in those areas; see [Checks and schedule](#checks-and-schedule). It clears after a complete full sweep.

### Check now

**Check now** runs a check immediately: a full sweep the first time, a quick check afterwards. The button reads "Checking…" and the page refreshes the search status every 10 seconds and reloads the lists when the check finishes. It works even while the schedule is backing off after an error.

## How scoring works

Each preference earns between 0 and 1 of its weight (the sub-score: 1 at the ideal value, a straight line down to 0 at still OK). A home's **fit** is the importance-weighted average of its preference points, scaled to 0 to 100. Dealbreakers do not add points; they only keep or drop the home.

When price is a preference or a dealbreaker, the score instead combines two parts:

- **Fit (up to 98 points):** the fit above, scaled to 0 to 98.
- **Price edge (up to 2 points):** a home priced under your reference earns a small bonus (a home with no listed price earns none). The reference is your *ideal* price for a preference and your *limit* for a dealbreaker. The bonus grows in a straight line from 0 at the reference to the full 2 points at 20% or more under it; homes at or above the reference get none.

When price is ignored, the score is simply the fit (0 to 100).

So of two homes that meet your criteria equally well, the cheaper one scores slightly higher and is listed first (with price ignored they tie, and the cheaper one is still listed first).

If you have no preferences at all, or none has data for a home, the home has no score ("—"), is kept, and is sorted last.

### Missing data is never hidden

Listings are often incomplete, and the app never quietly drops a home for that:

- **A dealbreaker value is missing:** the home is kept and shows "⚠ Couldn't verify dealbreaker: *criterion*".
- **A preference value is missing:** that criterion is left out of the score as if it did not exist, and the card says "⚠ *criterion* not listed: ignored in this score".
- **No preference has data:** the home is unscored and sorted last.
- **A dealbreaker result is unknown:** the breakdown shows "couldn't verify", never a check mark.

A few things are often blank on real listings: HOA (for homes with no HOA), lot size, year built, stories and the description (so keywords can't be checked).

## Notifications

A notification is sent at the end of every check except the first check of a new search (every home would be new). New homes found by the sweep after a location change are not announced. The message lists what the check found, any of:

- new homes that match your criteria, with the top score ("2 new homes · top score 87");
- a ruled-out home that dropped past your price-drop threshold;
- a price drop on a home on your shortlist.

When a check finds none of these, it still sends "Check done · nothing new to report", so you can tell a quiet market from a stopped app. On ntfy that notice is low priority: it shows up without sound or vibration.

The title is "Virtual Realtor: *search name*" and the message joins the parts with " · ". It contains counts, not addresses. Tapping it opens `APP_BASE_URL/searches/<id>`, so `APP_BASE_URL` must be an address your phone can reach. The worker logs every notification (`docker logs realtor-worker`): "NtfyNotifier sent the notification for search 1: …" when it goes out, "… failed to send the notification …" with the error when it does not (a failure does not fail the check), and "search 1 has no ntfy topic or email; nothing sent" when the search has no channel.

**Push (ntfy).** Install the ntfy app, subscribe to a topic name of your choosing, and enter the same topic in the search's **ntfy topic** field. Make the name unguessable (for example `homes-k3v9x2qa7m`), because anyone who knows a topic on the public server can read it. To use your own ntfy server, set `NTFY_SERVER`.

**Checking that notifications work.** The first check is silent and there is no test button, so test the channel yourself: subscribe to your topic in the ntfy app, then send a test message from any computer: `curl -d "test" ntfy.sh/<your-topic>` (with your own server, use its address). If it arrives, the app can reach you too. After that, every check after the first sends a notification, even if it is only "nothing new to report". To confirm delivery, run `docker logs realtor-worker 2>&1 | grep notification`.

**Email.** Set `SMTP_HOST` (and `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`) in `.env`, run `docker compose up -d`, then enter a recipient in the search's **Email** field. It can be used in addition to push. The subject is the title above; the body is the message and the link. The connection always uses STARTTLS (port 587); port 465 does not work. The email field is ignored when `SMTP_HOST` is empty.

## Checks and schedule

The app asks Realtor.com (through [HomeHarvest](https://github.com/Bunsly/HomeHarvest)) only for **for-sale listings in your locations**. Your criteria are never sent; all filtering happens locally on your own machine. One worker handles one check at a time, so with several searches they take turns.

| Check | What it does | Default | Minimum |
|-------|--------------|---------|---------|
| **Quick check** | Asks for the area's listings newest-updated first, looking back to the last check plus a margin, one page at a time, so usually only the first page or two is downloaded. Only listings added or updated since the last check are processed. | every 4 hours | 1 hour |
| **Full sweep** | Fetches every for-sale listing in the area. The only check that can mark a home off market. | every 24 hours | 24 hours |

- The scheduler runs a full sweep when none has happened yet or the sweep interval has passed, otherwise a quick check when the quick interval has passed since the last check of either kind.
- **After an error, the search backs off** for one quick interval (at least an hour) before the scheduled retry. **Check now** is not held back.
- A failed or blocked check changes nothing: no statuses are updated and nothing is marked off market. The error is shown on the results page and on the home page.
- A home is marked **off market** only after **two full sweeps in a row** did not return it. Seeing it again in any check, quick or full, puts it back on the market and resets the count; quick checks never count as a miss, and an incomplete sweep (below) neither counts a miss nor resets the count.
- A sweep is **incomplete** when homes may be missing from it: a location came within 200 of Realtor.com's 10,000-listing cap, a location returned nothing while others returned homes, or some listing records could not be read. An incomplete sweep still adds and updates the homes it returned, but **marks nothing off market**. The results page shows "⚠ Some areas returned incomplete results: ..." with the area and reason (for example `Boise, ID (no homes returned)`) until a complete full sweep. Split a very large area into smaller locations to stay under the cap.
- A full sweep that returns no homes at all, for a search that already has homes, is treated as a likely block and fails with "Last check failed: The listing site returned no homes for this area", rather than marking everything off market. A brand-new search, or the first sweep after a location change, accepts an empty result.
- Editing your criteria queues a re-score of existing listings; the worker picks it up on its next poll (up to `WORKER_POLL_SECONDS`, 30 seconds by default). Commute times are cached and only recomputed when a destination or travel mode changes.
- Each home remembers which of your locations returned it. Changing a search's locations also starts a full sweep of the new area, and homes it adds are not announced as new. Homes from a removed location are never called off market: they stop being tracked (and disappear), except favorites and ruled-out homes, which stay as they are, marked as out of the area. This happens even if the new area returns nothing. Homes from locations you kept follow the normal rules above.
- Locations cannot be changed while a check or re-score for that search is queued or running (a check for the old area could otherwise be mistaken for one of the new area). If the locations still change while a sweep runs, that sweep counts no misses and the next one handles the change as above.

## Connecting your domain

To reach the app from outside your home without opening router ports, run a [Cloudflare Tunnel](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/) (`cloudflared`) in its own Compose project and attach it to the `realtor-proxy` network that this project creates.

1. Turn the [login](#login) on (`AUTH_ENABLED=true`) and create the account first.
2. In `.env`, set `APP_BASE_URL` to your address, for example `https://homes.example.com`, so links in notifications use it. Run `docker compose up -d`.
3. In the Cloudflare dashboard, create a tunnel and copy its token. Add a public hostname (for example `homes.example.com`) with service `http://realtor-web:8081`. (Port 8081, not 8080 or 8095: 8081 is the tunnel listener.)
4. Run `cloudflared` from its own folder. Put `TUNNEL_TOKEN=<your token>` in a `.env` file there, next to a `compose.yaml` like this:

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

   Start Virtual Realtor first (it creates the network), then `docker compose up -d` in the cloudflared folder. The image version is pinned; see [Updating](#updating) for moving it forward.
5. In the Cloudflare dashboard for your domain, turn on **SSL/TLS → Edge Certificates → Always Use HTTPS**. The app also redirects plain-http tunnel visits to https and sends an HSTS header (one year), so browsers stick to https.

If `AUTH_ENABLED` is still false, every api request that arrives through the tunnel gets a 403, and the app shows "Login is off. Set AUTH_ENABLED=true before using the domain." instead of any data, so a forgotten setting doesn't publish an open app.

Only `realtor-web` is on that network, so the tunnel cannot reach the database, the api or the worker directly. Port 8081 is the tunnel's own listener: it is not published on the host, and only there does the app trust Cloudflare's `CF-Connecting-IP` header (to apply the sign-in limits to each visitor) and `X-Forwarded-Proto` (to mark the session cookie `Secure`). Port 8095 (the 8080 listener) keeps working on your home network and ignores those headers, so a LAN device cannot pose as tunnel traffic. Do not point the tunnel at port 8080: the app would not know the traffic came through the tunnel.

### Optional: Cloudflare Access in front

For a second lock before anyone even sees the sign-in page, add a free [Cloudflare Access](https://developers.cloudflare.com/cloudflare-one/applications/configure-apps/self-hosted-public-app/) application for the same hostname (Zero Trust → Access → Applications → Self-hosted):

- **Policy:** Allow, with *Emails* set to the household's addresses (an allow-list).
- **Login methods:** *One-time PIN* (Cloudflare emails a code) needs no setup; *Google* works too if you add it as an identity provider.
- **Session duration:** up to 1 month, so you are not asked often.

The household members only need their email inbox (or Google account); nobody needs access to your Cloudflare account. They then also sign in to the app with the shared username and password.

## Updating

Back up first (see [Backups and restore](#backups-and-restore)), then:

```sh
git pull
docker compose up -d --build
```

Migrations run automatically when the api starts. Your data in `./data` is kept.

Base images are pinned to a version tag (`postgres:17-alpine`, `python:3.12-slim`, `node:22-alpine`, `nginxinc/nginx-unprivileged:1.30-alpine`, `alpine:3.23`); `docker compose build --pull` fetches the latest patch release of those tags. To move to a newer version, edit the tag in `backend/Dockerfile`, `frontend/Dockerfile` or `compose.yaml` and rebuild. For cloudflared, find the newest tag on [Docker Hub](https://hub.docker.com/r/cloudflare/cloudflared/tags) (or the [releases](https://github.com/cloudflare/cloudflared/releases) page), check it exists with `docker manifest inspect cloudflare/cloudflared:<tag>`, change the tag in its `compose.yaml` and run `docker compose up -d` there. The pinned `2026.11.1` was confirmed to exist; `2026.11.2` was the newest at the time of writing.

## Backups and restore

What to keep:

- **The database** (searches, results, statuses, sessions): the most important part.
- **`.env`**: it holds `POSTGRES_PASSWORD`, which is baked into `./data/postgres` when it is first created, plus your ORS and SMTP secrets. Keep it somewhere private; anyone with it has those keys.
- **`./data/auth`** (the login file `user.json`): optional. If it is lost, you just create the login again.

Everything the app stores is under `./data/` on the host (`./data/postgres` and `./data/auth`).

### Backup while it runs (recommended)

A database dump works while the app is running:

```sh
mkdir -p ~/vr-backups
docker exec realtor-db pg_dump -U realtor realtor | gzip > ~/vr-backups/db-$(date +%F).sql.gz
cp .env ~/vr-backups/env
sudo cp -a data/auth/user.json ~/vr-backups/user.json
```

(`realtor-db` is the container, `realtor` both the database user and the database; no password is needed from inside the container.) Check the dump is not empty: `gzip -t ~/vr-backups/db-*.sql.gz && ls -l ~/vr-backups`.

A simple nightly schedule with root's crontab (`sudo crontab -e`; change `/home/pi` to your home folder; `%` must be written `\%` in cron):

```cron
30 3 * * * cd /home/pi/virtual-realtor && mkdir -p /home/pi/vr-backups && docker exec realtor-db pg_dump -U realtor realtor | gzip > /home/pi/vr-backups/db-$(date +\%F).sql.gz; cp -a .env data/auth/user.json /home/pi/vr-backups/ 2>/dev/null; find /home/pi/vr-backups -name 'db-*.sql.gz' -mtime +30 -delete
```

Copy the backup folder off the Pi now and then (another machine, a USB drive): a backup on the same SD card does not survive the card failing.

### Backup of the whole data folder (stopped)

Files in `./data` are owned by the containers' users (`./data/auth` by uid 10001, `./data/postgres` by the database user), so copy with `sudo` and use `-a` so ownership and permissions are kept. Stop the stack first so the database files are consistent:

```sh
docker compose stop
sudo cp -a data /path/to/backup/data-$(date +%F)
cp .env /path/to/backup/env
docker compose start
```

### Restore from a dump

This works on a new Pi or a fresh start, and does not need the old `POSTGRES_PASSWORD` (the new database gets whatever is in your `.env`). Start from a clone with a `.env` that has a `POSTGRES_PASSWORD`.

```sh
docker compose down
sudo mv data data.old-$(date +%F)          # keep the old folder instead of deleting it
docker compose up -d db
# wait until this prints 2 (the database restarts once while setting itself up):
docker logs realtor-db 2>&1 | grep -c "ready to accept connections"
gunzip -c ~/vr-backups/db-2026-01-31.sql.gz | docker exec -i realtor-db psql -U realtor -d realtor -v ON_ERROR_STOP=1
docker compose up -d --build
```

`data.old-<date>` is renamed each time, so an earlier leftover never clashes; delete it with `sudo rm -rf` once you are happy. To bring the login back too, after the last command: `sudo cp ~/vr-backups/user.json data/auth/user.json && sudo chown 10001:10001 data/auth/user.json && sudo chmod 600 data/auth/user.json && docker restart realtor-api` (or just create the login again).

### Restore a copy of the data folder

This needs the same `.env` as when the copy was taken (the same `POSTGRES_PASSWORD`), the same Postgres major version (17, as pinned in `compose.yaml`) and the same CPU architecture (for example arm64 to arm64). Otherwise use a dump.

```sh
docker compose down
sudo mv data data.old-$(date +%F)
sudo cp -a /path/to/backup/data-2026-01-31 data
cp /path/to/backup/env .env
docker compose up -d
```

A plain `cp` (without `-a` or `sudo`) makes the files yours, and the containers then can't read them: the database won't start, and the api refuses to start on an unreadable login file (fix with `sudo chown -R 10001:10001 data/auth`; for the database, restore again with `sudo cp -a`).

## Memory limits on Raspberry Pi OS

`compose.yaml` caps each container's memory (db 512 MB, api 384 MB, worker 768 MB, web 64 MB). The Raspberry Pi OS kernel ships with the memory cgroup off, so Docker ignores those limits and warns "Your kernel does not support memory limit capabilities". To enforce them, add `cgroup_enable=memory` to the single line in `/boot/firmware/cmdline.txt` (keep it one line) and reboot. Check with `grep memory /proc/cgroups`: the last column is `1` when it is on.

## Security

What the defaults protect against:

- **Strangers on the internet** (with `AUTH_ENABLED=true`): every `/api` call needs a session. Passwords are stored only as argon2id hashes, guessing is slowed per visitor (IPv6 visitors per /64) and locked out after 10 failures, at most two password checks run at once, and nginx rate-limits the sign-in and setup endpoints per visitor and overall for the tunnel. The account can only be created with a setup code from the Pi's logs. Tunnel visits are forced to https, and are refused while login is off. Failed sign-ins and lockouts are logged with the visitor's address (`docker logs realtor-api`).
- **Cross-site tricks:** the session cookie is `HttpOnly` and `SameSite=Lax` (and `Secure` over HTTPS), and state-changing requests must be JSON or carry an `X-Requested-With` header, which other sites cannot send. A strict Content-Security-Policy, `frame-ancestors 'none'`, `nosniff` and `no-referrer` headers are set.
- **Breaking out to the Pi:** every long-running container runs as a non-root user (the database switches to `postgres` after start-up; the one-shot `init` runs as root with no network and only the chown/chmod capabilities), drops all Linux capabilities (the database keeps only the few its entrypoint needs to set up its data folder), cannot gain new privileges, and the api, worker and web have read-only filesystems. No container gets the Docker socket or privileged mode. The database and api are not published; only the web port is, and only `realtor-web` is on the tunnel's network. Internally web can reach only the api (network `front`), and only the api and worker can reach the database (network `back`). SMTP credentials go to the worker only.
- **Resource abuse:** request bodies are capped at 64 KB, upstream timeouts are set, and containers have process-count and memory limits (see [Memory limits](#memory-limits-on-raspberry-pi-os)).

What they don't protect against:

- **A weak or shared-too-widely password.** The 12-character minimum helps; a long passphrase is better. Adding [Cloudflare Access](#optional-cloudflare-access-in-front) is a strong second layer.
- **Devices on your home network.** Port 8095 is plain HTTP and open to the LAN. With login off, anyone on the network has full access. (Faking Cloudflare's headers on port 8095 does not help: that listener drops them, and sign-in limits count the device's real address.)
- **An attacker with many addresses.** Sign-in limits are per visitor address (nginx and the app both use Cloudflare's visitor address for tunnel traffic), so someone spreading guesses over many addresses gets more tries. A long password, or Cloudflare Access, is the defence. The overall cap on tunnel sign-ins also means a flood can make sign-in answer "try again" for everyone for a minute or two; existing sessions keep working.
- **A compromised dependency or base image.** Dependencies are pinned and were audited (`pip-audit`, `npm audit`) when this was written, but new problems appear; update with `git pull` and rebuild now and then.
- **Someone with access to the Pi** (or your Cloudflare account). They can read the database and the logs, and reset the login.
- **Containers reaching other devices on your LAN.** The worker and api need the internet (listings, routing, ntfy, mail), and Docker lets them reach your home network too. If one were compromised it could probe your router or NAS. To block that, add a host firewall rule (see [below](#optional-stop-containers-reaching-your-lan)).
- **Memory limits on Raspberry Pi OS** are not enforced until you enable the memory cgroup (see [Memory limits](#memory-limits-on-raspberry-pi-os)).

### Optional: stop containers reaching your LAN

Docker routes container traffic through the `DOCKER-USER` iptables chain. These rules let containers reach the internet but refuse new connections from them to your home network, while replies to your own browsers still flow. Replace `192.168.1.0/24` with your LAN range. Docker networks normally come from `172.16.0.0/12`; check with `docker network inspect virtual-realtor_back --format '{{(index .IPAM.Config 0).Subnet}}'` (and `_front`) and adjust `-s` if yours differ. The network names start with the project folder's name, so use that instead of `virtual-realtor` if you cloned elsewhere.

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

Check the order with `sudo iptables -L DOCKER-USER -n --line-numbers`: the ACCEPT lines must be listed above the REJECT.

If you point `NTFY_SERVER` or `ORS_BASE_URL` at a server on your LAN (your own ntfy, a self-hosted ORS), it needs an exception like the SMTP one: another ACCEPT line for that address and its port (for example `-d 192.168.1.20 -p tcp --dport 443`, or 80 for plain http). The same goes for any LAN SMTP server.

Docker normally gives its networks addresses from `172.16.0.0/12`, but if those run out (many Compose projects) it falls back to `192.168.x.x` ranges, which would overlap your LAN and escape the `-s 172.16.0.0/12` rule. After each `docker compose up`, check that `docker network inspect virtual-realtor_front virtual-realtor_back --format '{{(index .IPAM.Config 0).Subnet}}'` prints `172.x` addresses.

### Keep the rules after a reboot

The rules are lost on reboot. A small systemd service adds them again after Docker starts. Each run first removes any copies of its own rules, then inserts them in a fixed order, so re-running never creates duplicates and the ACCEPT lines always end up above the REJECT. Edit the addresses at the top, then create `/usr/local/sbin/realtor-lan-rules`:

```sh
#!/bin/sh
# Keep Docker containers off the home LAN (see USAGE.md). Safe to re-run.
set -eu
CONTAINERS=172.16.0.0/12
LAN=192.168.1.0/24

# One rule per line. The first line is the REJECT; the ACCEPT lines after
# it are exceptions and end up above it. Delete the lines you don't need.
RULES="
-s $CONTAINERS -d $LAN -m conntrack --ctstate NEW -j REJECT
-s $CONTAINERS -d 192.168.1.1 -p udp --dport 53 -j ACCEPT
-s $CONTAINERS -d 192.168.1.1 -p tcp --dport 53 -j ACCEPT
"
# Only if you use a LAN mail server, add a line like:
# -s $CONTAINERS -d 192.168.1.10 -p tcp --dport 587 -j ACCEPT

# Remove every existing copy of these rules ...
echo "$RULES" | while read -r r; do
  [ -n "$r" ] || continue
  # shellcheck disable=SC2086
  while iptables -C DOCKER-USER $r 2>/dev/null; do iptables -D DOCKER-USER $r; done
done
# ... then insert them in order; each -I goes to the top of the chain.
echo "$RULES" | while read -r r; do
  [ -n "$r" ] || continue
  # shellcheck disable=SC2086
  iptables -I DOCKER-USER $r
done
```

The two DNS lines are for a LAN resolver (192.168.1.1 is an example); delete them if `/etc/resolv.conf` doesn't list a LAN address. Then:

```sh
sudo chmod 755 /usr/local/sbin/realtor-lan-rules
sudo tee /etc/systemd/system/realtor-lan-rules.service >/dev/null <<'EOF'
[Unit]
Description=Keep Docker containers off the home LAN
After=docker.service
Requires=docker.service
PartOf=docker.service

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/local/sbin/realtor-lan-rules

[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable --now realtor-lan-rules.service
sudo iptables -L DOCKER-USER -n --line-numbers
```

`PartOf=docker.service` makes the service run again whenever Docker restarts. To remove the rules: `sudo systemctl disable --now realtor-lan-rules.service`, then delete the lines with `sudo iptables -D DOCKER-USER <line number>`.

## Troubleshooting

**The setup code isn't shown.** `AUTH_ENABLED` must be `true` in `.env` and applied (`docker compose up -d`). A code is printed only when the api starts with login on and no login exists; if a login already exists the app shows **Sign in** instead. Search the whole log: `docker logs realtor-api 2>&1 | grep "setup code"` (the `2>&1` matters). If the log is gone or the code was lost, `docker restart realtor-api` prints a fresh one. If the api won't start, see "login file" in [Login](#if-the-login-file-is-damaged).

**"A check is running for this search" (409) when saving.** You changed the locations while a check or re-score was queued or running. Wait for **Checking…** to finish (the results page shows it; a re-score after an edit takes seconds once the worker picks it up, a sweep minutes) and save again.

**"⚠ Some areas returned incomplete results".** The last full sweep may have missed homes, so nothing was marked off market. Common causes: one location returned nothing while another did (a flaky page, or a place with nothing for sale, or a misspelled location), a location near the 10,000-listing cap, or unreadable records. It clears on the next complete sweep. If one area keeps failing, check its spelling, or split a big area into smaller locations.

**"Last check failed: The listing site returned no homes for this area" (an "empty sweep").** A full sweep returned nothing for a search that already has homes, which usually means a soft block. Nothing was changed. It retries after the backoff; use **Check now** later.

**"Last check failed: blocked by the listing site — will retry at the next scheduled check" (403 and similar).** Realtor.com refused the request. Nothing was changed. The search backs off for one quick interval (at least an hour) and retries. Don't hammer it with **Check now**; keep intervals modest, use fewer or smaller locations, and raise `LISTING_REQUEST_DELAY_SECONDS` if you have many locations. Other errors read "Last check failed: *location*: *reason*"; the worker log (`docker logs realtor-worker`) has the detail.

**Find fails with 503 / "Commute lookup needs an OpenRouteService key".** `ORS_API_KEY` is empty. Add it to `.env` and run `docker compose up -d`. If the key is set but Find says "Couldn't reach the commute service", ORS is down or rejecting the key (or its rate limit was hit): wait a minute, and check the key. Commutes already saved show "unavailable" until routing works.

**Can't reach the app on port 8095.** Check `docker compose ps` (is `realtor-web` up? is `realtor-api` healthy?), `docker logs realtor-web`, that you use the Pi's address and your `PORT`, that `BIND_ADDR` is `0.0.0.0` or the Pi's LAN address, and that no firewall blocks the port. Opening it from the Pi itself with `curl -I http://localhost:8095` separates a Pi problem from a network one (if `ALLOWED_HOSTS` is set, add `-H "Host: <a name from the list>"`, or list `localhost`). If the web page loads but says it can't reach the server, the api is down: `docker logs realtor-api`.

**The browser gets no reply or "connection reset", and `ALLOWED_HOSTS` is set (444).** The LAN port only answers the Host names listed in `ALLOWED_HOSTS`. Use one of those names exactly as listed (for example the IP address, or `pi.local`), add the name you are using, or empty the setting. A name with a character other than letters, digits and `. : _ -` stops `realtor-web` from starting: see `docker logs realtor-web`.

**Signing in works but you land back on Sign in.** The browser isn't keeping the session cookie. The https address and the http address do not share a session, so sign in on the one you are using. Check that cookies are allowed for the site and that the device's clock is right. If you just reset the login file, everyone has to sign in again. If you reach the app through the tunnel, the hostname must go to `http://realtor-web:8081` (see [Connecting your domain](#connecting-your-domain)); plain http through the tunnel is redirected to https.

**"Login is off. Set AUTH_ENABLED=true before using the domain."** You reached the app through the tunnel while `AUTH_ENABLED` is false. Turn login on and create the account.

**"required variable POSTGRES_PASSWORD is missing a value" (or "set POSTGRES_PASSWORD in .env").** Compose won't start without it. Set `POSTGRES_PASSWORD` in `.env` (not a shell variable), in the same folder you run `docker compose` from.

**"password authentication failed for user realtor" in `docker logs realtor-api`, and the api never becomes healthy.** `POSTGRES_PASSWORD` in `.env` no longer matches the one the database was created with (it is fixed when `./data/postgres` is first created). Put the old value back in `.env` and run `docker compose up -d`. If it is lost, the only way is to reset the data: [restore a backup](#backups-and-restore), or delete `./data/postgres` (this deletes all searches and results; see [Uninstall and reset](#uninstall-and-reset)).

**"Too many sign-in attempts right now — try again shortly." (429).** Many sign-ins were being checked at once (the app does at most two password checks at the same time, to protect the Pi). Wait a few seconds and try again. It is different from the lockout messages ("Too many failed attempts...") and from nginx's "Too many attempts. Wait a minute and try again.".

**Memory problems (containers killed or the Pi slow).** Check `docker stats` and `dmesg | grep -i oom`. If the limits aren't enforced, a runaway container can use all memory: see [Memory limits](#memory-limits-on-raspberry-pi-os). Use fewer or smaller locations (a sweep of a big area is the heaviest job).

**Nothing happens after saving a search.** The worker runs the checks: `docker compose ps` and `docker logs realtor-worker`. It starts only after the api is healthy and looks for work every `WORKER_POLL_SECONDS` seconds.

## Uninstall and reset

- **Stop it** (keeps everything): `docker compose stop`. Start again with `docker compose start`.
- **Remove the containers and networks:** `docker compose down`. Stop `cloudflared` first, or Compose can't remove the `realtor-proxy` network while it is attached. Your data stays in `./data`.
- **What `docker compose down -v` does:** it also removes named volumes, but this project has none: everything is stored in `./data` on the host, so `-v` deletes nothing, and `down`, `down -v` and rebuilding the images never lose data.
- **Remove the images too:** `docker compose down --rmi local` removes only the images built here (the api/worker and web images). The base images they were built from (`postgres`, `alpine`, `python`, `node`, `nginxinc/nginx-unprivileged`) stay until you run `docker image rm <image>` or `docker image prune -a`.
- **Delete all data and start fresh:** `docker compose down`, then `sudo rm -rf data` (this deletes every search, result and the login), then `docker compose up -d --build`. Keep `.env` if you want the same settings, but note a new database gets whatever `POSTGRES_PASSWORD` is in `.env` at that time.
- **Delete only the login:** `sudo rm data/auth/user.json` (see [Login](#forgot-the-password-or-want-to-change-it)).
- **Remove it entirely:** first save what you want to keep: your `.env` and any backups (see [Backups and restore](#backups-and-restore)); they are lost with the folder. Then `docker compose down` and delete the project folder with `sudo rm -rf` (the `data` folder is owned by container users).
- **If you connected a domain,** also clean up Cloudflare: in the tunnel's `cloudflared` folder run `docker compose down` (add `--rmi all` to remove its image), delete the tunnel and its public hostname in the Zero Trust dashboard (Networks → Tunnels), delete the DNS record for the hostname if one is left in the DNS settings, and delete the Cloudflare Access application if you made one. Then delete the cloudflared folder.
