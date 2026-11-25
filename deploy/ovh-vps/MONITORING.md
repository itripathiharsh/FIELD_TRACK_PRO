# FieldTrack Pro monitoring and alerts (release 3.4)

## What runs where

| Check | Runs in | Warning | Critical | Clears when |
|---|---|---|---|---|
| Database reachable | API (every 5 min) | SELECT 1 slower than 2 s | not reachable (reported once it is back) | query answers |
| API server errors | API, in-process counter | 5+ HTTP 5xx in 15 min | 25+ in 15 min | count drops |
| API reachable from outside | `fieldtrack-healthcheck.timer` (every minute) writes `/var/lib/fieldtrack/monitor/healthcheck.json`; API reads it | outage ended within 6 h (≥ 1 min), or probe timer stopped | probe failing while the API runs (Caddy/TLS/DNS problem) | probe passes |
| Tally agent heartbeat | API | no heartbeat for 30 min | 120 min | heartbeat |
| Tally sync failures | API | last cycle FAILED, quarantine, or failed operations in the last hour | 20+ failed operations in 1 h | none for 1 h |
| Nightly backup | `backup.sh` writes `/var/lib/fieldtrack/monitor/backup-status.json`; API reads it | – | last run FAILED, or no success for 30 h | next successful run |
| Disk usage (`/` and the media disk) | API | 80 % | 90 % | below 80 % |
| Repeated photo-upload failures | API, in-process counter | 5+ failed uploads in 1 h | 20+ in 1 h | count drops |
| Stale visits / workdays | API | visits checked in for over 4 h; workdays from earlier days still open | – | none left |

Each condition has at most one unresolved alert (a unique database index enforces it). While the condition lasts, the same alert is updated. Admins get one in-app notification when it opens, and one more only if it escalates from warning to critical. Acknowledging an alert stops further notifications. It still resolves by itself.

Admins see the alerts on **System Health** (`/system-health`), in a banner above every admin page, and in the notification bell. Employees and the accountant cannot see them.

## Install on the VPS (only after deployment approval)

```bash
# after installing the 3.4 release into /opt/fieldtrack/current
sudo install -d -m 755 /var/lib/fieldtrack/monitor
sudo cp /opt/fieldtrack/current/deploy/ovh-vps/systemd/fieldtrack-healthcheck.{service,timer} /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now fieldtrack-healthcheck.timer
sudo systemctl start fieldtrack-backup.service      # writes the first backup-status.json
cat /var/lib/fieldtrack/monitor/*.json
```

The backup service already runs `/opt/fieldtrack/current/deploy/ovh-vps/scripts/backup.sh`, so the new status file is written from the next run on. No backup behaviour changes, and no off-site copy is configured: off-site is out of scope.

Optional thresholds (in `/etc/fieldtrack/backend.env`; defaults shown): `MONITORING_INTERVAL_MINUTES=5`, `MONITORING_AGENT_HEARTBEAT_WARNING_MINUTES=30`, `MONITORING_AGENT_HEARTBEAT_CRITICAL_MINUTES=120`, `MONITORING_DISK_WARNING_PERCENT=80`, `MONITORING_DISK_CRITICAL_PERCENT=90`, `MONITORING_STALE_VISIT_HOURS=4`, `MONITORING_BACKUP_MAX_AGE_HOURS=30`. To switch monitoring off: `MONITORING_ENABLED=false`.

## What still needs external setup

1. **Phone push (FCM) is not configured.** The server has no Firebase credentials (`FIREBASE_CREDENTIALS_PATH` is empty). The Android build has no `google-services.json`, and `user_devices` has 0 rows. Alerts are therefore **in-app only**. To enable push:
   1. Create a Firebase project for package `com.fieldtrackpro.android`.
   2. Put `google-services.json` into `fieldtrackpro-android/app/` and rebuild the app.
   3. Place the service-account JSON on the VPS, for example `/etc/fieldtrack/firebase.json` (mode 640, group fieldtrack).
   4. Set `FIREBASE_CREDENTIALS_PATH` to that path and restart the service.
   5. Test with one device.

   The System Health page shows whether credentials are present. Do not report push as working before that end-to-end test.
2. **Paging during a full outage.** Nothing on the server can send an alert while the server, or the API process, is down. The health probe records the outage, and the API reports it once it is back. To be paged during an outage, add an external uptime monitor for `https://51-79-158-138.sslip.io/health`. Alternatively, set `HEALTHCHECK_WEBHOOK=<inbound webhook of an alerting service>` in `fieldtrack-healthcheck.service`. The probe then POSTs when an outage starts and ends (it only covers API-process outages, not a server outage).
