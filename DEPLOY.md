# Deploying Kirana Konnect on Render

The web app runs on **Render** (`render.yaml` creates it). The database is a
PostgreSQL on **Neon** (free plan, it does not expire); Render's own free
database is only the start, because it gets deleted.

## IMPORTANT: the free database gets deleted

- Render's **free PostgreSQL expires 30 days after it was created** and is
  deleted 14 days later, with every bill and udhar entry in it.
- See the date: Render dashboard -> `kirana-konnect-db` -> top of the page.
- **Before real shops use the app**, move to Neon (next section). Or press
  **Upgrade** on that page and pick a paid plan (a monthly cost, see
  <https://render.com/pricing>); the data stays. Then write the same plan name
  in `render.yaml` in place of `plan: free`.
- A free web service also sleeps after about 15 minutes without use; the next
  opening then takes 30-60 seconds. A paid web plan does not sleep.

## Moving to Neon

The app copies everything by itself: all shops, passwords, PINs, bills, udhar
and photos. The old database is only read. Nobody has to sign in again.

1. Shop settings -> Backup -> **Download**, to be safe.
2. <https://neon.com> -> sign up -> new project, in the same region as the web
   service (Render shows it on the service page). Leave the project empty.
3. **Connect** -> copy the connection string (the copy button, so that the
   password is in it). Pooled or not does not matter.
4. Render -> `kirana-konnect` -> **Environment**: `OLD_DATABASE_URL` must be
   there. If not, add it with the *Internal Database URL* of `kirana-konnect-db`.
5. Nobody writes bills for the next 5 minutes. Put the Neon string in
   `DATABASE_URL` and save with a deploy.
6. `/healthz` must say `"database_on": "neon"` and the same number of products.

If the copy fails, the start ends with `NOT MOVED` in the log, Neon stays empty
and Render keeps the running version with the old database: correct the string
and deploy again. The copy runs only into a database without shops, so going
back to the old one and then to Neon again needs a new, empty Neon project.

When it has run well for some days: remove `OLD_DATABASE_URL` and the
`databases:` part from `render.yaml`, then both in the Render dashboard.

## Backups

| What | Where | Who does it |
|------|-------|-------------|
| Copy on the shopkeeper's phone, once a day, last 3 days kept | inside the app's storage | the app, by itself, when Home is opened |
| Backup file to keep on Drive / WhatsApp | Shop settings -> Backup -> Download | the shopkeeper |
| Put a backup back | Shop settings -> Backup -> Restore (needs the password) | the shopkeeper |

If the whole database is lost: create the account again with the same mobile
number on the same phone, then Shop settings -> Backup -> Restore.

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
| `OLD_DATABASE_URL` | Render | Render's own database, read once for the move to Neon |
| `SESSION_SECRET` | Render (random) | Signs the login cookie. Changing it signs everybody out. |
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
