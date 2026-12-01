# Deploying Hamish (free tiers)

Last researched: 2026-11-22. Free tiers change often: re-check the linked pages before you sign up.
You (the owner) create every account and enter every password or card detail yourself.

## 1. The pick

| Need | Choice | Why |
|---|---|---|
| Web container | **Render** free web service (Docker) | Runs our `Dockerfile`; HTTPS on `<name>.onrender.com`; env vars in the dashboard |
| Database | **Neon** free Postgres | Free plan is permanent (no expiry, no card); Render's own free Postgres expires after 30 days |
| Email | **Resend** free plan (SMTP) | 100 emails/day, 3,000/month, SMTP included |
| `sync_stores` schedule | **GitHub Actions** cron (`.github/workflows/sync-stores.yml`) | Render's free plan has no cron jobs |

### Comparison (official pages, read 2026-11-22)

| Option | What the page says | Verdict |
|---|---|---|
| Render free web service | 750 free instance hours/month per workspace; spins down after 15 min without traffic, about 1 min to wake; cron jobs and workers are not available on Free. Source: https://render.com/docs/free | Chosen for the web service. Cold start after idle is the price. Whether a card is needed was not stated on the pages read: check at sign-up. |
| Render free Postgres | Expires 30 days after creation (14-day grace, then deleted); 1 GB; no backups. Same source. | Rejected: expires. |
| Neon free | $0, permanent, no card; 1 GB storage per project; 100 compute-hours/month; compute suspends after 5 min idle and wakes in a few hundred ms; 6-hour history window; 1 manual snapshot; no expiry. Source: https://neon.com/pricing | Chosen for Postgres. |
| Koyeb | One free web service (512 MB RAM, 0.1 vCPU) plus a free Postgres limited to 5 active hours; a card is required (a $29 hold is placed, then released). Sources: https://www.koyeb.com/docs/faqs/pricing , https://www.koyeb.com/pricing | Rejected: card needed, 5-hour database. |
| Fly.io | New accounts get $1 credit with no card, $5/month only after adding a card; organisations need a card on file. Source: https://docs.fly.io/about/pricing | Rejected: not free without a card. |
| Resend | Free: 100 emails/day, 3,000/month, 3 domains, SMTP relay included. Source: https://resend.com/pricing | Chosen. Needs a domain you own for the sender address. |
| Brevo | Page says the free plan has a daily limit and SMTP relay, but the figure could not be read from the page. Source: https://www.brevo.com/pricing/ | Fallback; confirm the daily limit yourself. |
| cron-job.org | Free, max 60 runs/hour, but it only sends HTTP requests; `sync_stores` is a management command. Source: https://cron-job.org/en/ | Not usable without adding an HTTP endpoint. |

Consequences to accept for the demo:
- The first request after 15 idle minutes takes about a minute (Render wake-up), then the
  database wakes too (Neon, under a second). Open the site before showing it to someone.
- Salla webhooks that arrive while the service sleeps may time out; Salla retries, and the
  nightly `sync_stores` closes any gap.
- 1 GB of Neon storage is plenty for the demo. There are no scheduled backups (section 8).
- Switching to paid later is config-only: change the plan on Render and Neon, no code change.

## 2. Accounts to create (you do this)

1. **GitHub**: create a repository and push this project (there is no remote yet:
   `git remote add origin <url>` then `git push -u origin main`). Private is fine.
2. **Neon** (https://neon.com): sign up, create a project, in the region closest to Saudi
   Arabia that is offered (Frankfurt is usually the nearest).
3. **Render** (https://render.com): sign up with GitHub.
4. **Resend** (https://resend.com): sign up, add and verify the domain you will send from
   (DNS records at your registrar), then create an API key. Without a verified domain
   Resend only delivers to your own address.
5. **Salla Partners** (https://salla.partners): already pending (ID verification).

## 3. Generate the secrets (on your PC)

```
python -m uv run python -c "import secrets; print(secrets.token_urlsafe(50))"
python -m uv run python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```
The first is `SECRET_KEY`, the second `FIELD_ENCRYPTION_KEY`. Keep a copy of
`FIELD_ENCRYPTION_KEY` in a password manager: if it is lost, every stored Salla token becomes
unreadable and sellers must reconnect. Pick a random `ADMIN_URL` such as `ops-k29x/` (ends
with `/`, not `admin/`).

## 4. Environment variables

The full annotated list is `.env.production.example`. Required with `DEBUG=false`:
`SECRET_KEY`, `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS`, `DATABASE_URL`, `ADMIN_URL`,
`FIELD_ENCRYPTION_KEY`, `BREVO_API_KEY` (or `EMAIL_URL`), `DEFAULT_FROM_EMAIL`, `SITE_URL` (the public address,
e.g. `https://<name>.onrender.com`, used for links in emails). The app refuses to start if a
secret is missing or a placeholder. The Salla variables stay empty until the app is registered.

`DATABASE_URL` comes from Neon ("Connect" -> connection string); keep `?sslmode=require`.
Email: Render's free plan blocks outgoing SMTP ports (25/465/587, since September 2025), so
an `EMAIL_URL` pointing at Gmail or any SMTP server hangs and the sign-up page times out. On
the free plan set `BREVO_API_KEY` (Brevo -> Settings -> SMTP & API -> API keys; free, 300
emails a day, sent over HTTPS) and leave `EMAIL_URL` empty. `DEFAULT_FROM_EMAIL` must be a
sender verified in Brevo (Settings -> Senders). On a paid Render plan, SMTP works again:
Gmail `smtp+tls://NAME%40gmail.com:APPPASSWORD@smtp.gmail.com:587` or Resend
`smtp+tls://resend:<API_KEY>@smtp.resend.com:587` (Resend needs your own domain).

## 5. First deploy (Render)

1. Render dashboard -> New -> **Web Service** -> pick the GitHub repo.
2. Language/runtime: **Docker** (it finds the `Dockerfile`). Instance type: **Free**.
3. Health check path: `/healthz`.
4. Add the environment variables from section 4. `ALLOWED_HOSTS` and `CSRF_TRUSTED_ORIGINS`
   need the final host name: choose the service name first (the URL is
   `https://<name>.onrender.com`), or edit them after the first deploy and redeploy.
5. Deploy. The container runs `migrate` and `load_fees` on every start
   (`scripts/docker-entrypoint.sh`), then gunicorn. So the fee tables load themselves, and an
   edit to `catalog/fees/*.json` reaches production with the next deploy.
6. Open `https://<name>.onrender.com/` and `/healthz`.

## 6. After the first deploy

Run this once. The free plan has no shell, so run it from your PC against the Neon
database (real values; never save them in a file inside the repo). On this PC, Windows Smart
App Control blocks the Postgres driver in the local venv, so run it in a Docker container
instead (see CLAUDE.md):

```
# PowerShell
$env:DEBUG="false"; $env:SECRET_KEY="<same as Render>"; $env:ADMIN_URL="<same>"
$env:FIELD_ENCRYPTION_KEY="<same>"; $env:DATABASE_URL="<Neon string>"; $env:SITE_URL="<same>"
python -m uv run python manage.py createsuperuser
```
- `createsuperuser` makes the admin login. Admin is at `https://<host>/<ADMIN_URL>`.
- Optional demo data: `seed_demo` needs `--force` and `DEMO_PASSWORD` when DEBUG is off.
  Only do this if you want public demo logins.
- Sign up through the site once and confirm the verification email arrives (Resend).

## 7. Salla

In the Salla Partners portal, app settings (Custom Mode):
- OAuth callback (redirect) URL: `https://<host>/en/integrations/salla/callback/`
- Webhook URL: `https://<host>/integrations/salla/webhook/`
- Copy the client id, client secret and webhook secret into Render:
  `SALLA_CLIENT_ID`, `SALLA_CLIENT_SECRET`, `SALLA_WEBHOOK_SECRET`; set `SALLA_REDIRECT_URI`
  to the callback URL above, character for character. Redeploy.
- Test with a demo Salla store: connect, check that products and sales arrive, then disconnect.

### Nightly sync (`sync_stores`)
`.github/workflows/sync-stores.yml` runs `manage.py sync_stores` (04:00 Riyadh time once its
schedule is on: it is commented out until the Salla app and the secrets exist, so only the
manual "Run workflow" button works today).
In GitHub -> Settings -> Secrets and variables -> Actions add: `SECRET_KEY`, `DATABASE_URL`,
`ADMIN_URL`, `FIELD_ENCRYPTION_KEY`, `SITE_URL`, `SALLA_CLIENT_ID`, `SALLA_CLIENT_SECRET`,
`SALLA_WEBHOOK_SECRET` (same values as Render). Test it from Actions -> Sync stores ->
"Run workflow". GitHub pauses scheduled workflows after 60 days without repository activity.

### Market checks (`run_market_checks`)
Settings (Render and the GitHub secrets): `MARKET_PROVIDER` (`fake` or `gemini`), `GEMINI_API_KEY`,
`GEMINI_MODEL` (default `gemini-2.5-flash`), `MARKET_SEARCH_DAILY_LIMIT` (20),
`MARKET_MANUAL_PER_ACCOUNT_DAILY` (3), and `SITE_URL` (required when DEBUG is off). The container
starts gunicorn with `--timeout 60` so an inline search (up to 30 s) is not killed.

`.github/workflows/market-checks.yml` (schedule commented out until Gemini and the secrets
exist; uncomment its three schedule lines to turn it on) runs `manage.py run_market_checks` every day at 05:00
Riyadh time (as many due products as the daily search budget allows) and, on Sundays at
06:00, `run_market_checks --summaries --limit 0` (the weekly summary emails only). It needs
the same secrets as the nightly sync plus `MARKET_PROVIDER` (`gemini`), `GEMINI_API_KEY`,
`BREVO_API_KEY` (or `EMAIL_URL`), `DEFAULT_FROM_EMAIL` and `SITE_URL` (same as Render); `GEMINI_MODEL`,
`MARKET_SEARCH_DAILY_LIMIT` and `MARKET_MANUAL_PER_ACCOUNT_DAILY` are optional secrets. An
unset secret reaches the app as an empty value, which the settings treat as "use the default"
(an empty `SITE_URL` stops the job when DEBUG is off). Until a real search provider is
configured, real sellers' products are not checked at all (the fake provider is for demo
accounts and development only). Demo accounts are refreshed with their fixed demo offers, so
the demo never goes stale; they get no email.

## 8. Backups

Neon's free plan keeps only a 6-hour history window and 1 manual snapshot, so keep your own dump:
```
pg_dump "<Neon connection string>" --no-owner -Fc -f hamish-YYYY-MM-DD.dump
```
Do this weekly while real data exists (install the Postgres client tools, or use
`docker run --rm postgres:17 pg_dump ...`). Store dumps outside the repo. Restore into an
empty database with `pg_restore --no-owner -d "<connection string>" hamish-....dump`.
Before any risky change, also take a Neon manual snapshot.

## 9. Rollback

- **Bad code:** Render -> the service -> Deploys -> pick the last good deploy -> Rollback
  (or `git revert` and push).
- **Bad migration:** a code rollback does not undo migrations. Restore the pre-deploy dump
  (section 8) or Neon snapshot, then roll the code back. So: dump or snapshot before every
  deploy that adds a migration.
- **Leaked secret:** rotate it in Render (and the GitHub secrets) and redeploy. Rotating
  `FIELD_ENCRYPTION_KEY` makes stored tokens unreadable: sellers reconnect. Follow
  `docs/security/breach-response.md` if personal data may be affected.

## 10. Final checklist
- [ ] `/healthz` returns 200, HTTP redirects to HTTPS
- [ ] Sign-up email arrives; login works; Arabic is the default language
- [ ] Admin reachable at the secret path and NOT at `/admin/`
- [ ] Public calculator works; fee tables loaded (the start-up log shows `load_fees`)
- [ ] Salla connect, sync, webhook, disconnect
- [ ] Privacy page: export and account deletion
- [ ] First backup dump taken
