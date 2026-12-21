# VPS deployment runbook — AKSIKU

Target: `/var/www/marketplace`, `https://aksiku.shop`.

This runbook deliberately keeps `junix.tech` and `/var/www/junix` separate. The
Marketplace Compose file runs `backend`, `cms`, `storefront`, and `redis`; PostgreSQL
is native on the host and is shared by database/role, never by a public port.

## Release layout

```text
/var/www/marketplace/
├── releases/<git-sha>/
├── current -> releases/<git-sha>/
└── shared/acme/

/var/lib/marketplace/media/
/var/lib/marketplace/shipping-documents/
/var/lib/marketplace/payment-evidence/
/var/lib/marketplace/push-keys/  # persistent private VAPID key, encrypted backup
/etc/marketplace/marketplace.env  # chmod 600
```

Deploy only a validated commit/tag. Do not copy a dirty development tree into a
production release.

## Native PostgreSQL migration order

1. Confirm the existing `shared-postgres` container and `junix` database are healthy.
2. Create a custom dump of `junix` and a globals/roles dump, and copy the backup off-server.
3. Install native PostgreSQL 16 on an alternate port (5433) while the old container remains on 5432.
4. Restore `junix` to native PostgreSQL and verify its tables and application connection.
5. Create a separate `marketplace` database and `marketplace` login role. Never run Marketplace migrations against `junix`.
6. Allow PostgreSQL only from localhost and the Marketplace Docker subnet (`172.30.0.0/24`, after collision check). Do not open 5432 publicly.
7. Deploy and validate Marketplace against native PostgreSQL on its alternate port first if needed. The Compose release pins `host.docker.internal` to the private Marketplace bridge gateway (`172.30.0.1`) because this VPS's default Docker bridge is link-down; PostgreSQL still accepts only the Marketplace subnet.
8. During a maintenance window, stop the old container, move native PostgreSQL to 5432, update the env file, and restart only the Marketplace backend.
9. Keep the old PostgreSQL container volume and verified backups until the rollback window has passed.

## Application deployment

From `/var/www/marketplace/current`:

```bash
docker compose --env-file /etc/marketplace/marketplace.env -f deploy/production/docker-compose.yml config --quiet
sudo bash deploy/production/deploy.sh "$PWD"
docker compose --env-file /etc/marketplace/marketplace.env -f deploy/production/docker-compose.yml ps
curl --fail -H 'Host: aksiku.shop' -H 'X-Forwarded-Proto: https' http://127.0.0.1:8080/api/health
curl --fail -H 'Host: aksiku.shop' -H 'X-Forwarded-Proto: https' http://127.0.0.1:8080/api/ready
```

The deploy script first prepares the persistent admin Web Push key, then runs
and verifies migrations before starting application services. The production
backend command starts Uvicorn directly. Alembic is intentionally
run by the one-shot `migrate` service and not on every backend restart.

## Required production environment

Copy `deploy/production/marketplace.env.example` to
`/etc/marketplace/marketplace.env`. Keep `CHECKOUT_ENABLED=false` until a
payment method is selected and implemented. Fill the SMTP
credentials, database password, and operator bootstrap values required by the
application, then run:

```bash
chown root:root /etc/marketplace/marketplace.env
chmod 600 /etc/marketplace/marketplace.env
```

For Hostinger Email, use `SMTP_HOST=smtp.hostinger.com`, `SMTP_PORT=587`,
`SMTP_USE_TLS=true`, the complete mailbox address as `SMTP_USERNAME`, and that
mailbox's password. `SMTP_FROM` should be the verified mailbox address.

When a payment method is selected, implement and certify its complete workflow
before enabling checkout. Do not enable checkout by changing an environment
flag alone.

## Nginx and HTTPS

1. Create `/var/www/marketplace/shared/acme`.
2. Install `deploy/production/nginx/aksiku.shop.http.conf` as a separate site.
3. Run `nginx -t && systemctl reload nginx`.
4. Verify `A aksiku.shop -> 187.124.138.79` and `www` resolution.
5. Obtain the certificate for both names with Certbot.
6. Replace the temporary site with `aksiku.shop.https.conf`.
7. Run `nginx -t && systemctl reload nginx` again.

The canonical host is `https://aksiku.shop`. The `www` host redirects to it.
After verifying the new site and registering the Telegram webhook with the new
`FRONTEND_URL`, install `shanicantik.com.https.conf` on the legacy site only.
Keep the old domain and its certificate renewing to redirect existing links.
Check both hosts with `nginx -t` before reloading Nginx.

## Bootstrap and smoke test

After `/api/ready` is healthy, seed exactly one operator account, then seed the
catalog and CMS using the repository's backend scripts. Confirm that no seller
account or seller route is public. While checkout is disabled, test `/`,
`/shop`, `/login`, `/admin`, mobile navigation, catalog, inventory, CMS and local
media persistence. Confirm cart and product pages clearly show that online
purchase is unavailable and that `/api/ready` remains 200 with
`payment=disabled`. Test checkout only after a payment workflow is implemented.

## Backup and rollback

Before and after migration, create PostgreSQL custom-format and globals backups.
Back up `/var/lib/marketplace/media`, `/var/lib/marketplace/shipping-documents`,
`/var/lib/marketplace/payment-evidence`, and `/var/lib/marketplace/push-keys`
and copy backups outside the VPS. Encrypt the private notification key backup;
preserve this key across releases to keep installed devices subscribed.
Application rollback is a symlink switch to the
previous release followed by a Compose rebuild and health check. Database rollback
uses a verified backup restore, not Alembic downgrade.

## GitHub Actions deployment

Production deployment is a manual workflow dispatch after the reusable CI
workflow passes. It packages the selected commit and sends that immutable
release to the VPS over SSH; the VPS does not need GitHub credentials or a
`git pull` in the live directory. The dispatch requires confirmation that
database and media backups have been verified off-server. Backups must not be
uploaded to GitHub Actions artifacts.

Create the GitHub Actions environment `production`, require a deployment
reviewer where the repository plan supports it, and add environment secrets
`VPS_HOST`, `VPS_USER`, `VPS_DEPLOY_KEY`, and `VPS_KNOWN_HOSTS`. The workflow
expects these values before it can connect. Use a dedicated SSH account with no
Docker-group membership. Give it write access only to
`/var/www/marketplace/incoming` and allow passwordless sudo only for the
root-owned deployment wrapper installed at
`/usr/local/sbin/marketplace-deploy`. Keep `/var/www/marketplace/releases`,
`/var/www/marketplace/current`, `/etc/marketplace`, and media directories
unwritable by that account. Verify the VPS host-key fingerprint out of band
before saving `VPS_KNOWN_HOSTS`; do not populate it from an unverified
`ssh-keyscan` result.

Install the wrapper from a reviewed release as root, then restrict its owner
and permissions:

```bash
install -o root -g root -m 0750 \
  deploy/production/marketplace-deploy-vps.sh \
  /usr/local/sbin/marketplace-deploy
```

Add a narrowly scoped sudoers rule with `visudo` after confirming the deploy
account and paths on the VPS:

```sudoers
marketplace-deploy ALL=(root) NOPASSWD: /usr/local/sbin/marketplace-deploy
```

The wrapper verifies the uploaded archive checksum, runs the existing
migration/deploy script, checks `/api/health` and `/api/ready`, and only then
switches `current`. It attempts to rebuild the previous release if deployment
or health checks fail. Database migrations are not automatically reversed;
restore from the verified backup if a migration is incompatible with the old
application. Keep prior release directories until the rollback window passes.

The current production branch in this repository is
`codex/deployment-marketplace`; CI also watches `main` for the later branch
standardization. Dispatch production only from one of those reviewed branches.
The workflow file must exist on the repository's default branch to appear in
the Actions tab.

Only ports 22, 80, and 443 should be publicly reachable. Redis, backend,
PostgreSQL, and the frontend's 8080 listener remain private.
