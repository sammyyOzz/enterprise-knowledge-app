# Deploying to a VPS

The whole app runs on one Linux server with Docker Compose. [Caddy](https://caddyserver.com)
is the only thing that listens on the internet. It gets the HTTPS certificate automatically,
serves the client at `https://APP_DOMAIN` and forwards `https://APP_DOMAIN/api/...` to the API.
Because the client and API share one origin, there is no cross-site cookie or CORS setup to get
wrong.

| File | Purpose |
|---|---|
| `docker-compose.prod.yml` | The production stack: no published ports except 80/443, no reload, secure cookies |
| `docker-compose.shared-proxy.yml` | Add-on for a server where another proxy already owns 80/443 |
| `deploy/Caddyfile` | Routing (`/api` to the API), and HTTPS when it faces the internet |
| `deploy/env.production.example` | Template for the server's `.env` |
| `deploy/deploy.sh` | Build, migrate, restart (`--pull` to update from git first) |
| `deploy/backup.sh` | Daily database and file backups |

A server with 4 GB of RAM is enough to run the app. Building the client needs about 2 GB more,
so add swap on smaller machines (step 2).

## 1. DNS

At your domain registrar, add an **A record** for the subdomain, e.g. `knowledge` →
the server's IPv4 address. Check it with `dig +short knowledge.samueloziegbe.com` before going
on: Caddy can only get a certificate once the name resolves to the server.

If the domain is on Cloudflare, set the record to "DNS only" (grey cloud) at first. If you turn the
proxy on later, set SSL/TLS to "Full (strict)".

## 2. Prepare the server (Ubuntu 22.04/24.04)

As root on a fresh server:

```bash
adduser deploy && usermod -aG sudo deploy
rsync --archive --chown=deploy:deploy ~/.ssh /home/deploy   # reuse your SSH key for the new user

# Firewall: SSH and web only. (Docker bypasses ufw for ports it publishes, which is why the
# production compose file publishes nothing but 80 and 443.)
ufw allow OpenSSH && ufw allow 80/tcp && ufw allow 443/tcp && ufw allow 443/udp && ufw enable

curl -fsSL https://get.docker.com | sh
usermod -aG docker deploy

# Only if the server has less than 8 GB of RAM:
fallocate -l 4G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
echo '/swapfile none swap sw 0 0' >> /etc/fstab
```

Log in as `deploy` with your key and check that it works. Then set `PasswordAuthentication no`
in `/etc/ssh/sshd_config` and run `systemctl restart ssh`.

## 3. Configure

```bash
git clone https://github.com/sammyyOzz/enterprise-knowledge-app.git
cd enterprise-knowledge-app
cp deploy/env.production.example .env
nano .env   # APP_DOMAIN, OPENAI_API_KEY, and the secrets (openssl rand -hex 24)
chmod 600 .env
```

## 4. Start

```bash
./deploy/deploy.sh
```

The first build takes several minutes. Then create your account:

```bash
docker compose -f docker-compose.prod.yml exec api python -m api.scripts.seed
```

(With `COMPOSE_FILE` set in `.env`, as in the next section, leave out `-f docker-compose.prod.yml`
in this and the other commands.)

This signs you in as `admin@example.com` with `SEED_ADMIN_PASSWORD` from `.env`. Open
`https://APP_DOMAIN`. The API docs are at `https://APP_DOMAIN/api/docs`.

For a minute after each start, the API may return 502 while its workers load.

## Sharing the server with other apps

Only one program can listen on ports 80 and 443. If the server hosts other sites, run one front
proxy that owns those ports and handles HTTPS for every domain. Each app then keeps its own
internal proxy, which publishes no ports, on a shared Docker network called `web`:

```
internet ─► front Caddy (80/443, all certificates)
              ├─► knowledge-proxy:80 ─► client / api      (this app)
              └─► other-app-proxy:80 ─► ...               (another app)
```

Only the proxies join `web`, so apps can't reach each other's databases or services. For this
app:

1. Create the network once: `docker network create web`.
2. In `.env`, uncomment
   `COMPOSE_FILE=docker-compose.prod.yml:docker-compose.shared-proxy.yml`.
   `deploy.sh` and `backup.sh` read it.
3. In the front proxy's Caddyfile:

   ```
   knowledge.samueloziegbe.com {
   	reverse_proxy knowledge-proxy:80
   }
   ```

The internal Caddy trusts `X-Forwarded-For` only from Docker-internal addresses, so the API still
sees each visitor's IP.

## Updating

```bash
./deploy/deploy.sh --pull
```

This pulls, rebuilds, runs migrations before the new API starts, and restarts what changed.

## Backups

```bash
crontab -e
# add:
15 3 * * * /home/deploy/enterprise-knowledge-app/deploy/backup.sh >> /home/deploy/backup.log 2>&1
```

Backups go to `backups/`, and the last 14 are kept. Copy them off the server regularly, for
example with `rsync` to your own machine. Restore the database with:

```bash
docker compose -f docker-compose.prod.yml exec -T db pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean < backups/db-<date>.dump
```

## Cost safety and usage limits

Questions are answered by gpt-4.1, and uploads and synced pages are embedded, all paid from your
OpenAI key. Anyone can sign up when `ALLOW_SIGNUP=true`, so production enforces daily limits.
Each limit applies per account and to all accounts together, and resets at midnight UTC:

| Action | Per account | All accounts | What it costs |
|---|---|---|---|
| Questions | 20 | 200 | about $0.02 each (gpt-4.1, one or two calls) |
| Uploads, including retries | 20 | 200 | embeddings: well under a cent for a typical file |
| Source syncs (adding a source or "Sync now") | 5 | 30 | embeddings of new and changed pages |

With these defaults, questions cost at most about $4 a day, however many accounts are opened.
Scheduled syncs are not counted, and unchanged pages cost nothing.

- **Where they're set:** `docker-compose.prod.yml`. Override any of them in `.env`, e.g.
  `QUOTA_QUESTIONS_TOTAL=100`; 0 means no limit.
- **Exempt accounts:** accounts in `QUOTA_EXEMPT_EMAILS` (by default `admin@example.com`, the
  seeded admin) have no limits.
- **What users see:** a request over a limit gets HTTP 429 with a message saying when it resets.
  The chat shows how many questions are left today.
- **If Redis is down:** the limits allow the request. Uploads and syncs stop working without
  Redis anyway.

Also set a monthly budget on the OpenAI project that owns the key, as a last line of defence.
To turn sign-up off again, set `ALLOW_SIGNUP=false` in `.env` and run `docker compose up -d api`.

## Troubleshooting

```bash
docker compose -f docker-compose.prod.yml ps
docker compose -f docker-compose.prod.yml logs -f caddy   # certificate problems show here
docker compose -f docker-compose.prod.yml logs -f api worker
```

If there is no certificate, the DNS record usually doesn't point at the server yet, or ports
80/443 are closed (check ufw and Contabo's firewall settings in the customer panel).
