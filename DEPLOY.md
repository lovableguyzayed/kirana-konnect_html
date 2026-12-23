# Deploying Kirana Konnect on Render

Everything runs on **Render**: the web app and its PostgreSQL database. No
Supabase or other service is needed. `render.yaml` creates both.

## IMPORTANT: the free database gets deleted

- Render's **free PostgreSQL expires 30 days after it was created** and is
  deleted 14 days later, with every bill and udhar entry in it.
- See the date: Render dashboard -> `kirana-konnect-db` -> top of the page.
- **Before real shops use the app**, press **Upgrade** on that page and pick a
  paid plan (a monthly cost, see <https://render.com/pricing>). The data stays.
  Then write the same plan name in `render.yaml` in place of `plan: free`.
- A free web service also sleeps after about 15 minutes without use; the next
  opening then takes 30-60 seconds. A paid web plan does not sleep.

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
| `DATABASE_URL` | Render | Database connection |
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
