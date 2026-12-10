# Deployment

CI runs tests and builds the Linux archive in parallel. Only a successful, fully packaged main-branch build is published as a GitHub release; the server downloads it. The [units](systemd), [installer](install.sh) and [updater](update.sh) are the reference for what runs and when.

## Install

```bash
scp -r deploy ares:~/
ssh ares 'sudo bash ~/deploy/install.sh'   # writes a blank /etc/ares/env, then stops
ssh -t ares 'sudo -e /etc/ares/env'
ssh ares 'sudo bash ~/deploy/install.sh'   # installs the release, starts everything
```

## Upgrade an existing installation

After this change is merged, run the versioned installer from the new checkout on the server once:

```bash
sudo bash deploy/install.sh --update-timer-only
```

This replaces only the updater script and its timer, and re-arms the timer. It does not restart the bot directly or start a database job. Older installations cannot pick up timer changes from a GitHub release: the archive contains only binaries and checksums.

## Operate

- **Update now:** `sudo systemctl start ares-update.service` (otherwise checked every minute, with up to five seconds of timer slack).
- **Timing:** GitHub still needs to finish testing and packaging. The minute timer applies after publication; database ingestion schedules are unchanged.
- **Roll back:** mark an older release as latest on GitHub, then update now. The installed tag is in `/var/lib/ares/release`.
- **New season:** before its first pipeline pass, run `select create_season_tables(2027);` in the Supabase SQL editor.
- **Past season:**

  ```bash
  sudo systemd-run --pty --collect --uid=ares \
      --property=EnvironmentFile=/etc/ares/env \
      /usr/local/bin/ares-db --year 2024 --all-events
  ```
