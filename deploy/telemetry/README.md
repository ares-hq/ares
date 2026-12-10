# Oracle status telemetry

Optional publisher for the System Status viewer. It samples two existing units, uses actual systemd timer timestamps and estimates remaining time from the median of up to five completed runs. It sends updates on meaningful changes and at most one heartbeat per minute when idle. If samples stop, the page marks the display stale. The viewer does not start jobs.

The only public fields are the job category, coarse state, timestamps, estimated duration, and the installed build tag and commit. No job logs, host identifiers, addresses, tokens, or row data are exposed. The publisher has no listener and does not require a new inbound route. Anonymous and signed-in clients can read the two rows, not write. The service uses the existing server credential to write this table; nothing new is sent to the browser as a secret.

## Enable after review

1. Apply the additive `schema.sql` in the intended ARES Supabase project. Verify anonymous reads and that anonymous writes fail. The schema does not alter existing tables.
2. Install the publisher and optional units on Oracle (not part of the existing installer):

   ```sh
   sudo install -m 644 deploy/telemetry/publish.py /usr/local/lib/ares/publish-status.py
   sudo install -m 644 deploy/telemetry/ares-status.service deploy/telemetry/ares-status.timer /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl enable --now ares-status.timer
   ```

3. Verify that the public read endpoint has exactly the two fresh summaries and check the preview System Status page against `systemctl list-timers`. If disabled, stop the timer with `sudo systemctl disable --now ares-status.timer`; the website will age out the last observation. Do not delete rows during rollback.
