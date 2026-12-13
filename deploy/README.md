# Deployment

CI tests and packages every push; main builds are published as GitHub releases, which the server pulls every minute. The [units](systemd), [installer](install.sh) and [updater](update.sh) are the reference.

## Install or upgrade

Apply [`db/migrations`](../db/migrations) in order in the Supabase SQL editor, then:

```bash
scp -r deploy ares:~/
ssh ares 'sudo bash ~/deploy/install.sh'   # first run writes a blank /etc/ares/env, then stops
ssh -t ares 'sudo -e /etc/ares/env'
ssh ares 'sudo bash ~/deploy/install.sh'
```

## Operate

- **Status:** each scheduled db run records itself in `pipeline_runs`; the site reads the `pipeline_status` view.
- **Alerts:** set `ALERT_WEBHOOK_URL` (a Discord webhook) in `/etc/ares/env` to hear about any failed unit.
- **Update now:** `sudo systemctl start ares-update.service`
- **Roll back:** mark an older release as latest on GitHub, then update now. The installed tag is in `/var/lib/ares/release`.
- **New season:** `select create_season_tables(2027);` in the Supabase SQL editor before its first pass.
- **Past season:** `sudo systemd-run --pty --collect --uid=ares --property=EnvironmentFile=/etc/ares/env /usr/local/bin/ares-db --year 2024 --all-events`
