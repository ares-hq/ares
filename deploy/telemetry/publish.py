"""Publish only the two public job summaries; never expose raw host data."""
import json
import os
from pathlib import Path
import re
import stat
import statistics
import subprocess
import time
from datetime import datetime, timezone
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import urlopen

JOBS = {"recent": "ares-db", "full": "ares-db-full"}
ACTIVE = {"active", "activating", "deactivating"}
SERVICE_PROPS = (
    "ActiveState", "Result", "ExecMainStartTimestampMonotonic", "ExecMainExitTimestampMonotonic"
)
STATE_DIR = Path(os.environ.get("STATE_DIRECTORY", "/var/lib/ares-status"))
RELEASE = Path("/var/lib/ares/release")
CACHE_FILE = STATE_DIR / "sample.json"
TAG = re.compile(r"build-[0-9]{1,12}")
SHA = re.compile(r"[a-f0-9]{40}")
PROGRESS_FILES = {key: Path(f"/var/lib/ares/opr-progress-{key}.json") for key in JOBS}
PHASES = {"starting", "solving", "prior", "verifying", "publishing", "completed", "failed"}
COUNTERS = ("attempted", "total", "solved", "skipped")



def props(unit, fields):
    spec = [arg for field in fields for arg in ("-p", field)]
    result = subprocess.run(
        ["systemctl", "show", "--no-pager", *spec, unit],
        check=True, timeout=3, capture_output=True, text=True,
        env={**os.environ, "LC_ALL": "C", "TZ": "UTC"},
    )
    return dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)


def as_int(value):
    return int(value) if isinstance(value, str) and value.isascii() and value.isdigit() else 0


def iso(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat()


def monotonic_stamp(value, now, mono):
    stamp = as_int(value) / 1_000_000
    if not 0 < stamp <= mono:
        return None
    return iso(now - (mono - stamp))


def next_stamp(value):
    try:
        return datetime.strptime(value, "%a %Y-%m-%d %H:%M:%S UTC").replace(
            tzinfo=timezone.utc).isoformat()
    except ValueError:
        return None


def load_cache():
    try:
        return json.loads(CACHE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def write_cache(cache):
    tmp = CACHE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(cache, separators=(",", ":")), encoding="utf-8")
    tmp.replace(CACHE_FILE)


def release_info(cache, now):
    try:
        current = RELEASE.read_text(encoding="utf-8").strip()
        installed_at = iso(RELEASE.stat().st_mtime)
    except OSError:
        return None, None, None
    if not TAG.fullmatch(current):
        return None, None, None
    previous = cache.get("release", {})
    if previous.get("tag") == current:
        sha = previous.get("sha")
        if sha and SHA.fullmatch(sha):
            return current, sha, installed_at
        if now - previous.get("tried_at", 0) < 300:
            return current, None, installed_at
    sha = None
    try:
        # An installed GitHub Actions tag is lightweight; never treat the current
        # repository head or latest published release as the installed commit.
        with urlopen(f"https://api.github.com/repos/ares-hq/ares/git/ref/tags/{current}", timeout=4) as res:
            entry = json.loads(res.read(16384)).get("object", {})
            value = entry.get("sha")
            if entry.get("type") == "commit" and isinstance(value, str) and SHA.fullmatch(value):
                sha = value
    except (OSError, ValueError):
        pass
    cache["release"] = {"tag": current, "sha": sha, "tried_at": now}
    return current, sha, installed_at


def job_row(key, service, timer, active_jobs, history, now, mono):
    start = service.get("ExecMainStartTimestampMonotonic", "")
    finish = service.get("ExecMainExitTimestampMonotonic", "")
    started_at = monotonic_stamp(start, now, mono)
    finished_at = monotonic_stamp(finish, now, mono)
    active = service.get("ActiveState")
    result = service.get("Result")
    durations = history.setdefault("durations", [])
    if active in ACTIVE:
        # Both ARES units use the same flock. When both are starting, the
        # later-started one is waiting for the first, not a second live run.
        state = "running" if key == active_jobs[0] and started_at else "waiting"
    elif active in {"failed", "inactive"}:
        state = "failed" if active == "failed" or result not in {"success", None} else "idle"
        if finished_at and as_int(finish) >= as_int(start) > 0:
            run_id = (start, finish)
            if history.get("last_run") != list(run_id):
                history.update(last_run=list(run_id), finished_at=finished_at,
                               last_result="success" if result == "success" and state == "idle" else "failed")
                duration = round((as_int(finish) - as_int(start)) / 1_000_000)
                if history["last_result"] == "success" and 5 <= duration <= 3600:
                    durations.append(duration)
                    del durations[:-5]
    else:
        state = "unknown"
    return {
        "job": key, "state": state, "observed_at": iso(now),
        "next_run_at": next_stamp(timer.get("NextElapseUSecRealtime", "")),
        "started_at": started_at if state == "running" else None,
        "finished_at": history.get("finished_at"), "last_result": history.get("last_result"),
        "expected_seconds": round(statistics.median(durations)) if durations else None,
    }


def progress_columns(key, service, now, mono):
    # Associate the snapshot with this invocation, even when the service is
    # waiting on the other job's lock. Do not leak the source JSON or path.
    empty = {name: None for name in ("progress_phase", *(f"events_{k}" for k in COUNTERS))}
    started = monotonic_stamp(service.get("ExecMainStartTimestampMonotonic"), now, mono)
    if started is None:
        return empty
    try:
        fd = os.open(PROGRESS_FILES[key], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as report:
            if not stat.S_ISREG(os.fstat(report.fileno()).st_mode):
                return empty
            raw = report.read(4097)
        if len(raw) > 4096:
            return empty
        data = json.loads(raw)
        if not isinstance(data, dict):
            return empty
        phase = data.get("phase")
        counts = {k: data.get(k) for k in COUNTERS}
        began = datetime.fromisoformat(data["started_at"].replace("Z", "+00:00"))
        if began.tzinfo is None:
            return empty
        if not datetime.fromisoformat(started).timestamp() - 2 <= began.timestamp() <= now + 5:
            return empty
        if not isinstance(phase, str) or phase not in PHASES or not all(
            type(n) is int and 0 <= n <= 10000 for n in counts.values()
        ):
            return empty
        if counts["attempted"] > counts["total"] or counts["attempted"] != counts["solved"] + counts["skipped"]:
            return empty
        return {"progress_phase": phase, **{f"events_{k}": v for k, v in counts.items()}}
    except (OSError, ValueError, KeyError, AttributeError, TypeError, OverflowError):
        return empty


def send(rows):
    origin, key = os.environ["SUPABASE_URL"].rstrip("/"), os.environ["SUPABASE_KEY"]
    url = urlsplit(origin)
    if (url.scheme != "https" or not url.hostname or url.username or url.password or
            url.query or url.fragment or url.path):
        raise ValueError("Telemetry requires an HTTPS Supabase origin")
    target = origin + "/rest/v1/oracle_pipeline_status?on_conflict=job"
    # Use the host's standard TLS HTTP client. Pass auth via stdin, never
    # process arguments or logs. Do not read curlrc or follow redirects.
    items = [
        ("header", "apikey: " + key),
        ("header", "Authorization: Bearer " + key),
        ("header", "Content-Type: application/json"),
        ("header", "Prefer: resolution=merge-duplicates,return=minimal"),
        ("data-binary", json.dumps(rows, separators=(",", ":"))),
    ]
    config = "".join(f"{name} = {json.dumps(value)}\n" for name, value in items)
    response = subprocess.run(
        ["/usr/bin/curl", "-q", "--proto", "=https", "--silent", "--show-error",
         "--connect-timeout", "4", "--max-time", "7", "--output", "/dev/null",
         "--write-out", "%{http_code}", "--config", "-", target],
        input=config, timeout=8, check=True, capture_output=True, text=True,
    )
    code = int(response.stdout)
    if not 200 <= code < 300:
        raise HTTPError(target, code, "", None, None)


def main():
    cache = load_cache()
    now, mono = time.time(), time.monotonic()
    services = {key: props(name + ".service", SERVICE_PROPS) for key, name in JOBS.items()}
    active_jobs = sorted(
        (key for key, service in services.items() if service.get("ActiveState") in ACTIVE),
        key=lambda k: as_int(services[k].get("ExecMainStartTimestampMonotonic")) or float("inf"),
    )
    tag, sha, installed_at = release_info(cache, now)
    rows = [dict(job_row(key, service, props(JOBS[key] + ".timer", ["NextElapseUSecRealtime"]),
                         active_jobs, cache.setdefault(key, {}), now, mono),
                 **progress_columns(key, service, now, mono), release_tag=tag, release_commit=sha, installed_at=installed_at)
            for key, service in services.items()]
    signature = [{k: v for k, v in row.items() if k != "observed_at"} for row in rows]
    try:
        if signature != cache.get("sent") or not 0 <= now - cache.get("sent_at", 0) < 60:
            send(rows)
            cache.update(sent=signature, sent_at=now)
    finally:
        write_cache(cache)


if __name__ == "__main__":
    try:
        main()
    except HTTPError as exc:
        raise SystemExit(f"Oracle telemetry API returned HTTP {exc.code}") from None
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        raise SystemExit("Oracle telemetry sample could not be published") from None
