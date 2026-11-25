#!/usr/bin/env bash
# FieldTrack Pro - external health probe (release 3.4), run every minute by fieldtrack-healthcheck.timer.
#
# Probes the PUBLIC API URL (through Caddy/TLS, like the phones) and the local uvicorn port, and records the result in
# /var/lib/fieldtrack/monitor/healthcheck.json. The API's monitoring job reads that file, so an outage of the API
# process itself (which cannot alert about itself) is reported as soon as it is back ("API was down for 7 min").
# Changes nothing else: no restarts, no config. Exit code is always 0 so the timer never enters a failed state.
#
#   HEALTHCHECK_URL      public URL to probe       (default: https://$API_HOST/health from /etc/caddy/env, else local)
#   HEALTHCHECK_WEBHOOK  optional: an https URL that receives a short JSON POST when an outage starts and ends
#                        (e.g. an uptime/alerting service's inbound webhook). Never used unless set.
set -uo pipefail

STATE_DIR="${MONITOR_STATE_DIR:-/var/lib/fieldtrack/monitor}"
STATE_FILE="$STATE_DIR/healthcheck.json"
LOCAL_URL="${HEALTHCHECK_LOCAL_URL:-http://127.0.0.1:8000/health}"
if [ -z "${HEALTHCHECK_URL:-}" ] && [ -r /etc/caddy/env ]; then
  host="$(sed -n 's/^API_HOST=//p' /etc/caddy/env | tail -n1)"
  [ -n "$host" ] && HEALTHCHECK_URL="https://$host/health"
fi
PUBLIC_URL="${HEALTHCHECK_URL:-$LOCAL_URL}"

mkdir -p "$STATE_DIR" && chmod 755 "$STATE_DIR"
get() { sed -n "s/.*\"$1\": *\"\{0,1\}\([^\",}]*\)\"\{0,1\}.*/\1/p" "$STATE_FILE" 2>/dev/null | head -n1; }
now="$(date -u +%Y-%m-%dT%H:%M:%SZ)"; now_s="$(date -u +%s)"
fails="$(get consecutive_failures)"; fails="${fails:-0}"
outage_started="$(get outage_started_at)"
last_end="$(get last_outage_ended_at)"; last_secs="$(get last_outage_seconds)"
last_ok="$(get last_ok_at)"

probe() { curl -fsS -o /dev/null --max-time 10 "$1" 2>/dev/null; }
public_ok=0; local_ok=0
probe "$PUBLIC_URL" && public_ok=1
probe "$LOCAL_URL" && local_ok=1

notify() {  # $1 = started | ended, $2 = text
  [ -n "${HEALTHCHECK_WEBHOOK:-}" ] || return 0
  curl -fsS --max-time 10 -H 'Content-Type: application/json' \
    -d "{\"service\":\"fieldtrack-backend\",\"event\":\"$1\",\"text\":\"$2\",\"at\":\"$now\"}" \
    "$HEALTHCHECK_WEBHOOK" >/dev/null 2>&1 || true
}

if [ "$public_ok" = 1 ]; then
  if [ -n "$outage_started" ]; then
    start_s="$(date -u -d "$outage_started" +%s 2>/dev/null || echo "$now_s")"
    last_secs=$(( now_s - start_s )); last_end="$now"
    notify ended "FieldTrack API reachable again after ${last_secs}s"
    logger -t fieldtrack-healthcheck "API recovered after ${last_secs}s"
  fi
  fails=0; outage_started=""; last_ok="$now"
else
  fails=$(( fails + 1 ))
  # 2 consecutive failures (about 2 minutes) = an outage; a single blip is ignored.
  if [ "$fails" -ge 2 ] && [ -z "$outage_started" ]; then
    outage_started="$now"
    notify started "FieldTrack API unreachable (public=$public_ok local=$local_ok)"
    logger -t fieldtrack-healthcheck "API unreachable: public=$public_ok local=$local_ok"
  fi
fi

printf '{"last_run_at": "%s", "last_ok_at": "%s", "public_ok": %s, "local_ok": %s, "consecutive_failures": %s, "outage_started_at": "%s", "last_outage_ended_at": "%s", "last_outage_seconds": %s}\n' \
  "$now" "$last_ok" "$public_ok" "$local_ok" "$fails" "$outage_started" "$last_end" "${last_secs:-0}" > "$STATE_FILE.tmp" \
  && chmod 644 "$STATE_FILE.tmp" && mv "$STATE_FILE.tmp" "$STATE_FILE"
exit 0
