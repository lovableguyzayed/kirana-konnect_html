# Deploying Kirana Konnect on Render

The web app runs on **Render** (`render.yaml` creates it, free). The database is
a PostgreSQL on **Neon** (free plan, it does not expire).

**Never use Render's own free database.** It closes 30 days after it was created
and is deleted 14 days later, with every bill and udhar entry in it. When it
closes, nobody can sign in. That is why `render.yaml` lists no database.

A free web service sleeps after about 15 minutes without use; the next opening
then takes 30-60 seconds. A paid web plan does not sleep.

## Starting with a new, empty database

1. <https://neon.com> -> sign up -> new project. **Connect** -> copy the
   connection string (the copy button, so that the password is in it).
2. Render -> the web service `kirana-konnect` -> **Environment**: put it in
   `DATABASE_URL`. If there is an `OLD_DATABASE_URL`, delete that row, otherwise
   the start tries to copy the old shops first and ends when it cannot.
3. **Save, rebuild, and deploy**.
4. `/healthz` must say `"database": "connected"` and `"database_on": "neon"`.
5. Open the app -> Open a new shop account.

Do not delete the web service to start again: its address would be lost, and the
Android app opens exactly that address.

## Moving to another database, with all shops

The app copies everything by itself: all shops, passwords, PINs, bills, udhar
and photos. The old database is only read. Nobody has to sign in again. The
shops can go on selling: what they write meanwhile stays on their phones and is
sent when the new database answers.

1. Shop settings -> Backup -> **Download**, to be safe.
2. A new, empty Neon project (as above), in the region of the web service
   (Render -> Settings -> Region; Oregon = AWS us-west-2). Far apart, every bill
   takes seconds.
3. **First deploy: nothing is written any more.** Render -> `kirana-konnect` ->
   **Environment**: add `OLD_DATABASE_URL` with the address that is in
   `DATABASE_URL` now, and save with a deploy. `/healthz` must show `"moving"`.
   Without this step a bill made during the copy stays behind in the old
   database.
4. Wait 3 minutes: Render lets the server before this one go on for a while.
5. **Second deploy: the copy.** Put the new address in `DATABASE_URL` and save
   with a deploy. It takes about a minute longer than other deploys.
6. `/healthz` must not show `"moving"` any more, and the same number of products
   as before. Open the app: "only on this phone" goes away within half a minute.
7. Delete `OLD_DATABASE_URL`. Keep the old project for some weeks.

If the copy fails, the start ends with `NOT MOVED` in the log, the new database
stays empty, and Render keeps the running version, which still writes nothing:
correct the address and deploy again. Or give up: the old address back in
`DATABASE_URL`, delete `OLD_DATABASE_URL`, deploy. The copy runs only into a
database without shops, so after giving up take another empty one next time.

To play the whole move through on a computer, with phones and two shops:
`node docs/audit/tools/move_day.js postgresql://postgres:test@127.0.0.1:5432`

## Backups

| What | Where | Who does it |
|------|-------|-------------|
| Copy of every shop in a **second database**, once a day, last 7 kept | another Neon project | the server, by itself, once it is set up (below) |
| Copy on the shopkeeper's phone, once a day, last 3 days kept | inside the app's storage | the app, by itself, when Home is opened |
| Backup file to keep on Drive / WhatsApp | Shop settings -> Backup -> Send (Home reminds once a week) | the shopkeeper |
| Put a backup back | Shop settings -> Backup -> Restore (needs the password) | the shopkeeper |

### Switching on the daily copy (free, 5 minutes)

1. <https://neon.com> -> **New project**, for example `kirana-backup`. Leave it
   empty. Better still with another e-mail address: then a lost Neon account
   does not take both.
2. **Connect** -> copy the connection string.
3. Render -> `kirana-konnect` -> **Environment** -> add `BACKUP_DATABASE_URL`,
   paste, then **Save, rebuild, and deploy** ("Save only" changes nothing until
   the next deploy). It must not be the same database as `DATABASE_URL`.
4. Open the app, wait 2 minutes, open `/healthz`: `"daily_backup"` shows today's
   date. `off: ...` says what is missing, `failed` = the string is wrong or Neon did
   not answer. `started` and `commit` show whether the last deploy is running.

The first visit of a day starts the copy, one minute later, in the background.
A shop deleted by its owner is deleted there too.

### When something was lost

- **One shop** (deleted by mistake, a wrong restore): in that shop, Shop settings
  -> Backup -> Bring data back -> *Copies on the second server*.
- **The whole first database**: make a new, empty Neon project, put its string in
  `DATABASE_URL`, add `RESTORE_ALL_SHOPS` = `yes`, deploy. All shops are back as
  they were at the last copy, with the same passwords. Then remove
  `RESTORE_ALL_SHOPS`.
- **No second database was set up**: each shopkeeper creates the account again with
  the same mobile number on the same phone, then Shop settings -> Backup ->
  Bring data back.

## When something breaks

`/healthz` shows `errors_7_days`: the places in the program that failed on any
phone or on the server, and how often. Render -> Logs has the details; look for
`SCREEN ERROR` and `ERROR`. Names, numbers and amounts are removed first.

## First deployment

1. Open <https://dashboard.render.com> and sign in with GitHub.
2. **New +** -> **Blueprint** -> choose this repository -> **Apply**.
3. Wait a few minutes. The address looks like `https://kirana-konnect.onrender.com`.
4. Open `/healthz` on that address: it shows the version and `database: connected`.
5. Sign up **your own shop first**. The first shop on the server is the admin.

## Before deploying an update

1. Shop settings -> Backup -> **Download** (keep the file).
2. Merge to `main`; Render deploys by itself.
3. Check `/healthz`: the `version` must be the new one.

New database columns are added automatically at start-up. Existing data is
never deleted or rewritten by a start-up or an update.

## Settings (Render -> kirana-konnect -> Environment)

| Variable | Set by | Purpose |
|----------|--------|---------|
| `DATABASE_URL` | you | The database in use (Neon connection string) |
| `OLD_DATABASE_URL` | you, only while moving | First the same address as `DATABASE_URL`: nothing is written. Then the database to copy all shops from, once |
| `BACKUP_DATABASE_URL` | you | A second database for the daily copy, see Backups |
| `NEW_SHOPS_PER_HOUR` | you, optional | New shops allowed per hour from one internet address (20) |
| `SESSION_SECRET` | Render (random) | Signs the login cookie. Changing it signs everybody out. Not set: made from `DATABASE_URL` (`/healthz` says which in `sign_in_key`). |
| `OWNER_RESET_CODE` | Render (random) | Your master code, see below. Never give it to a shop. |
| `SUPPORT_NAME`, `SUPPORT_PHONE`, `SUPPORT_WHATSAPP`, `SUPPORT_EMAIL` | you | Shown on the Help and Privacy pages |
| `SMS_PROVIDER`, `MSG91_AUTHKEY`, `MSG91_OTP_TEMPLATE_ID` | you, optional | Switches on login by SMS code |
| `PYTHON_VERSION` | `render.yaml` | Python for the build |

## A shopkeeper forgot the password

1. They use their own **recovery code** (shown after sign-up; a new one can be
   made in Shop settings): Sign in -> Forgot password.
2. Lost the code too? Make sure it really is them, then in **your** shop:
   Shop settings -> Help a shopkeeper -> their mobile number + your
   `OWNER_RESET_CODE`. You get a new code for that one shop to read out.

## Running locally (optional)

```bash
pip install -r requirements.txt
cp .env.example .env          # then fill in DATABASE_URL + SESSION_SECRET
gunicorn app:app --bind 0.0.0.0:5000
python -m pytest tests        # TEST_DATABASE_URL=postgresql://... to test on PostgreSQL
```
