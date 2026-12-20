# Moving WocconWaker from Azure to UIC

Status: **done (Dec 20, 2026).** `woccon.austinserio.com` and the Messenger webhook are served from
UIC. Azure hosting (Container App, environment, registry, Postgres) was deleted the same day at
Austin's request; only the Foundry LLM (`woccon-foundry-rg`) remains on Azure. There is no Azure
rollback any more: recovery is from the UIC backups (below).

## Why

The Waccamaw Azure non-profit grant expired on Dec 16, 2026 and did not renew, so hosting
(~$55/month) now goes to the card. Spend since June 2026:

| Azure item | Per month | Moves to UIC? |
| --- | --- | --- |
| Container App `wocconwaker-app-central` (1 always-on replica) | ~$22 | yes, Docker on UIC |
| Postgres Flexible Server `woccon-pg` (B1ms, PG 16) | ~$18 | yes, `postgres:16-alpine` on UIC |
| Container Registry `wocconwakerwicus` (Basic) | ~$12 | yes, images build or live on UIC |
| Foundry: Llama 4 Scout (the bot's LLM) | under $0.01 | **no, stays on Azure for now**; a separate pass |

## What stays the same

- **Domain:** `woccon.austinserio.com` (DNS on Cloudflare). The Messenger webhook and the panel
  both use it, so moving the DNS record moves everything; **no change in the Meta dashboard**.
- **LLM:** `FOUNDRY_ENDPOINT` / `FOUNDRY_DEPLOYMENT=Llama-4-Scout-17B-16E-Instruct` and its key.
- **Image:** the exact image Azure runs (`wocconwaker:02fe945…`, commit 02fe945 on `main`) is
  pulled to UIC, so behaviour is identical at cutover. Later builds happen on UIC.

## UIC layout

UIC is a Windows host; everything runs in WSL (systemd on, Docker enabled, `restart:
unless-stopped`), the same way Policy Tracker (`/opt/policy-tracker`) and ShockTalk run.

```
/opt/wocconwaker/
  docker-compose.yml      # from deploy/uic/ in this repo
  .env                    # copied from the Azure app's settings and secrets (chmod 600)
  cloudflared.yml         # from deploy/uic/cloudflared.yml.example
  cloudflared/credentials.json
  backups/                # pg_dump files
```

- App on `127.0.0.1:8030` (8000 is taken by uic-learning, 8002 Policy Tracker, 8010/8020 ShockTalk,
  8080 the Qwen llama-server).
- Postgres only on the compose network; data in the `wocconwaker_pgdata` volume.
- Uploads in the `wocconwaker_uploads` volume. (On Azure they were in the container's own disk
  and were lost on every restart.)

## Steps

Steps marked **(approval)** change something outside UIC and wait for Austin's OK.

1. **Done.** Inventory Azure; check UIC (Docker, ~760 GB free, 25 GB RAM in WSL).
2. **Done.** Pull the running image to UIC.
3. **Done.** Create `/opt/wocconwaker`, write `.env` from the Azure app's settings (secrets copied
   machine to machine, never printed), with `DB_PASSWORD` new and `WOCCON_IMAGE` set.
4. **Done (approved Dec 20).** Copy the database. Azure Postgres only admits listed IPs, so add a temporary
   firewall rule for UIC's public IP, `pg_dump` from UIC, restore into the UIC Postgres, remove
   the rule. The app then starts against it with no public traffic.
   Result: all 14 tables matched row for row (alembic `009_users_auth`); dump kept in
   `backups/azure_woccon_20261220.dump`. The temporary rule `TempUICMigration20261220` was removed.
5. **Done (approved Dec 20).** Create a Cloudflare tunnel for UIC and a test hostname
   (`woccon-uic.austinserio.com`). Sign in to the panel there and check pages, Listen audio and
   a test webhook verify (`GET /webhook?hub.mode=subscribe…`).
   Tunnel `wocconwaker-uic` (`8091eeae-…`, locally managed) in the austinserio.com Cloudflare
   account; proxied CNAME `woccon-uic` → `<id>.cfargotunnel.com`. Health, info, panel page and
   webhook verify (right token 200, wrong token 403) all pass through it. Panel sign-in not yet
   checked by a person.
6. **Done (approved Dec 20).** Cutover, about 5 minutes:
   - stop panel edits (tell reviewers), take a final dump from Azure and restore it on UIC;
   - add `woccon.austinserio.com` to the tunnel ingress and point its DNS record at the tunnel;
   - send a Messenger test message; watch `docker compose logs -f app`.
   Rollback: point the DNS record back at the Azure app, which is still running.
   Result: final dump matched all 14 tables; temporary rule `TempUICCutover20261220` removed.
   The DNS record was changed in place (record id `054661a9…`) from the Azure CNAME, DNS only, to
   `8091eeae-….cfargotunnel.com`, **proxied**. Webhook verify answers from UIC through it.
   Rollback exactly: set that record back to
   `wocconwaker-app-central.thankfulwave-1eff59a7.centralus.azurecontainerapps.io`, proxied off.
   Because the record is now proxied, Cloudflare's Browser Integrity Check (on for the zone)
   applies: Meta's crawlers (`facebookexternalua`, `facebookexternalhit`) pass, scripts with no
   or a default Python user agent get 403. Send a User-Agent when testing from scripts.
7. **Done (approved Dec 20, same day as cutover, instead of after a week).** Final Azure dump
   taken first and checked against the cutover copy (identical: same size, same row counts, newest
   audit entry Aug 2026), then the Container App, its environment (with the managed certificate),
   the registry and the Postgres server were deleted. `woccon-foundry-rg` (the LLM) and the Log
   Analytics workspace in `rg-wocconwaker` were left. Backups, on UIC in
   `/opt/wocconwaker/backups/` and on the Mac in `data/backups/`:
   `azure_woccon_20261220_shutdown.dump` (Azure's last state) and
   `uic_woccon_20261220_after_azure_shutdown.dump` (UIC after the vocabulary sync).

**Messenger callback URL (found after cutover):** the Meta app's webhook was registered with the
Azure app's own address (`wocconwaker-app-central.thankfulwave-1eff59a7.centralus.azurecontainerapps.io`),
not `woccon.austinserio.com`, so after the DNS switch Messenger still went to Azure. Fix in the
Meta App Dashboard: Messenger → Webhooks → Callback URL `https://woccon.austinserio.com/webhook`,
verify token = `VERIFY_TOKEN`. Azure must stay up until this is done and confirmed in UIC's logs.

**First deploy on UIC (Dec 20, 2026):** commit 86f467b (PR #3), built on UIC as `wocconwaker:86f467b`
with the pronunciation clips copied from the previous image; database backed up first to
`backups/uic_before_deploy_86f467b.dump`. The previous image name is kept in `.env` for rollback.

**Vocabulary sync from the live docs (Dec 20, 2026):** production had never run the base
vocabulary sync against the live Google Docs (no Drive key), so it lacked most of English-Woccon
(e.g. Mother = Yi). The Drive service-account key is at `/opt/wocconwaker/secrets/drive-sa.json`
(chmod 600) and is mounted only for the sync run, not into the running app:

```bash
cd /opt/wocconwaker
docker compose exec -T db pg_dump -U woccon -d woccon -Fc > backups/before_vocab_sync_$(date +%Y%m%d).dump
docker compose run --rm --no-deps -T \
  -v /opt/wocconwaker/secrets/drive-sa.json:/secrets/drive-sa.json:ro \
  -e GOOGLE_APPLICATION_CREDENTIALS=/secrets/drive-sa.json \
  app python -c "from panel_api.db import get_session_factory, init_db; from panel_api.services.base_vocab import import_base_vocab; init_db(); db=get_session_factory()(); print(import_base_vocab(db)); db.close()"
docker compose restart app   # reload the bot's language data
```

First run: English-Woccon read live from Drive (284 rows): 162 entries created, 22 promoted, 145
merged; lexicon 403 → 562 rows. Swan's "after" (a copying error; Lawson prints "Atter") is
corrected by curation on every sync.

Notes from staging:
- On startup the app re-applies the Messenger page profile (get-started button, menu) with the
  page token. Azure does the same, so a second copy running is harmless, but it is a write to
  Facebook each time the container starts.
- At cutover the final dump needs the temporary firewall rule again (UIC's public IP
  173.56.35.201).

## Anthropic key for the page-reading runner

A dedicated API key for the page re-reading runner (see docs/LOCAL_READER_PLAN.md) is stored at
`/opt/wocconwaker/secrets/anthropic-reader.env` (root, 600). It is mounted only into runner jobs,
never into the bot, whose `.env` still holds an older, unused `ANTHROPIC_API_KEY` from Azure
(the Anthropic fallback is off). Store or rotate it from a Mac terminal, typing the key at a hidden
prompt: `bash deploy/uic/store-anthropic-key.sh`. Verified Dec 20, 2026 with a free token-count call.

## Afterwards

- **Deploys:** build on UIC (`docker build -f Dockerfile.azure -t wocconwaker:<sha> .` from a
  checkout), set `WOCCON_IMAGE`, `docker compose up -d app`. `scripts/sync-azure-container-env.sh`
  no longer applies.
- **Backups:** nightly `pg_dump` into `/opt/wocconwaker/backups` (cron in WSL), and copy off the
  machine.
- **Known risks:** UIC becomes production for the bot: a Windows update reboot, WSL shutdown or
  power cut takes it down until WSL comes back. Policy Tracker and ShockTalk already accept this.
