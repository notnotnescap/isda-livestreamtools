"""
ISDA Live Stream Tools - Flask Backend

Hosts the main control UI and a dynamic transparent overlay page.
Uses SSE (Server-Sent Events) for real-time overlay triggers.
"""

import contextlib
import json
import queue

from flask import Flask, Response, jsonify, render_template, request

import config
from ptz.state import read_status

app = Flask(__name__)

# Fan-out list: one queue per connected overlay client.
# When a trigger comes in, the event is pushed to every queue.
_overlay_clients: list[queue.Queue[dict]] = []


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------

@app.route("/")
def index():
    """Main control UI."""
    return render_template(
        "index.html",
        host_url=request.host_url.rstrip("/"),
        obs_config=config.OBS_CONFIG,
    )


@app.route("/overlay")
def overlay():
    """Transparent overlay page for OBS browser source."""
    return render_template("overlay.html")


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------

@app.route("/api/trigger-overlay", methods=["POST"])
def trigger_overlay():
    """
    Queue an overlay animation on ALL connected overlay clients.

    JSON body: {"text": "Welcome", "duration": 8}
    """
    data = request.get_json(silent=True) or {}
    event = {
        "text": str(data.get("text", "Welcome")),
        "duration": max(8, int(data.get("duration", 8))),
    }
    # Broadcast to every connected overlay page
    for q in _overlay_clients:
        with contextlib.suppress(queue.Full):
            q.put_nowait(event)
    return jsonify({"status": "ok", "clients": len(_overlay_clients)})


@app.route("/api/overlay-events")
def overlay_events_stream():
    """SSE endpoint: each overlay page gets its own queue."""
    q: queue.Queue[dict] = queue.Queue()
    _overlay_clients.append(q)

    def event_stream():
        try:
            while True:
                try:
                    event = q.get(timeout=30)
                    yield f"data: {json.dumps(event)}\n\n"
                except queue.Empty:
                    yield ": keepalive\n\n"
        finally:
            _overlay_clients.remove(q)

    return Response(
        event_stream(),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


# ---------------------------------------------------------------------------
# PTZ
# ---------------------------------------------------------------------------

@app.route("/api/ptz/status")
def ptz_status():
    """Current PTZ system state: controller, camera, axes, last action."""
    s = read_status()
    return jsonify({
        "controller_connected": s.controller_connected,
        "controller_name": s.controller_name,
        "camera_ip": s.camera_ip,
        "camera_connected": s.camera_connected,
        "last_action": s.last_action,
        "last_raw_input": s.last_raw_input,
        "axes": s.axes,
        "buttons": s.buttons,
    })


# ---------------------------------------------------------------------------
# Config reload
# ---------------------------------------------------------------------------

@app.route("/api/reload-config", methods=["POST"])
def reload_config():
    """Reload config.yaml without restarting the server."""
    import importlib
    import sys

    # Remove all cached config modules so they re-import on next access
    for mod_name in list(sys.modules):
        if mod_name.startswith("config") or mod_name == "config":
            del sys.modules[mod_name]
    # Also flush the ptz.config reference which caches config values
    if "ptz.config" in sys.modules:
        del sys.modules["ptz.config"]

    import config as cfg
    importlib.reload(cfg)

    # Reload ptz.config which re-exports from the main config
    from ptz import config as ptz_cfg
    importlib.reload(ptz_cfg)

    return jsonify({"status": "ok", "message": "Configuration reloaded"})


# ---------------------------------------------------------------------------
# Version & update
# ---------------------------------------------------------------------------

import os
import subprocess
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent
_GIT_DIR = _REPO_ROOT / ".git"


def _read_git_ref(ref_path: str) -> str:
    """Read a git ref file directly from disk.

    Returns the full 40-char SHA if the file exists, or empty string.
    """
    try:
        p = _GIT_DIR / ref_path
        if p.is_file():
            return p.read_text(encoding="ascii").strip()
        # Packed refs fallback
        packed = _GIT_DIR / "packed-refs"
        if packed.is_file():
            for line in packed.read_text(encoding="ascii").splitlines():
                if "\t" in line and line.strip().endswith(ref_path):
                    return line.split("\t")[0].strip()
    except Exception:
        pass
    return ""


def _git_head() -> str:
    """Return the current local HEAD commit hash (short)."""
    try:
        # Read HEAD symref first
        head_text = _read_git_ref("HEAD")
        if head_text.startswith("ref: "):
            branch_ref = head_text[5:]
            sha = _read_git_ref(branch_ref)
        else:
            sha = head_text
        return sha[:7] if sha else ""
    except Exception:
        return ""


def _git_remote_head() -> str | None:
    """Return the origin/main commit hash, or None if unreachable.

    Runs a lightweight git fetch first (so the ref is current), then
    reads origin/main from the filesystem.  Returns None when the fetch
    fails (e.g. offline or git not available).
    """
    try:
        subprocess.run(
            ["git", "fetch", "origin", "--quiet"],
            capture_output=True, cwd=_REPO_ROOT, timeout=10,
        )
    except Exception:
        return None
    sha = _read_git_ref("refs/remotes/origin/main")
    return sha[:7] if sha else None


def _git_pull() -> bool:
    """Pull latest code from origin/main. Returns True on success.

    Uses git fetch (which works from the scheduled-task context) then
    writes the fetched SHA directly to the local branch ref, avoiding
    a second subprocess call (git merge) that can fail in restricted
    environments.
    """
    try:
        fetch = subprocess.run(
            ["git", "fetch", "origin", "main"],
            capture_output=True, cwd=_REPO_ROOT, timeout=15,
        )
        if fetch.returncode != 0:
            return False
        # Parse the SHA from FETCH_HEAD …
        fetch_head = _GIT_DIR / "FETCH_HEAD"
        if not fetch_head.is_file():
            return False
        sha = fetch_head.read_text(encoding="ascii").split("\t")[0].strip()
        if not sha:
            return False
        # … and write it directly to the local branch ref.
        branch_ref = _GIT_DIR / "refs" / "heads" / "main"
        branch_ref.write_text(sha + "\n", encoding="ascii")
        return True
    except Exception:
        return False


def _restart_server() -> bool:
    """Schedule a detached restart of this server after a short delay.

    The freshly pulled code only takes effect once the process is restarted,
    so on success the current process is killed and ``app.py`` is relaunched
    from the repo root. Returns False if the restart could not be scheduled.
    """
    try:
        python = sys.executable
        script = Path(__file__).resolve()
        repo = _REPO_ROOT
        if os.name == "nt":
            # Detached cmd: wait ~2s so the HTTP response flushes, kill this
            # process tree, then relaunch app.py from the repo root.
            cmd = (
                f'ping -n 3 127.0.0.1 >nul & '
                f'taskkill /F /T /PID {os.getpid()} >nul 2>&1 & '
                f'cd /d "{repo}" & start "" /MIN "{python}" "{script}"'
            )
            subprocess.Popen(
                ["cmd", "/c", cmd],
                creationflags=(
                    subprocess.CREATE_NEW_PROCESS_GROUP
                    | subprocess.DETACHED_PROCESS
                ),
                close_fds=True,
            )
        else:
            cmd = (
                f'sleep 2; kill {os.getpid()} 2>/dev/null; '
                f'cd "{repo}" && exec "{python}" "{script}"'
            )
            subprocess.Popen(
                ["sh", "-c", cmd],
                start_new_session=True,
                close_fds=True,
            )
        return True
    except Exception:
        return False


@app.route("/api/version")
def api_version():
    """Return the current local version (commit hash) and the remote version."""
    local = _git_head()
    remote = _git_remote_head()
    return jsonify({
        "local": local,
        "remote": remote or "unknown",
        # Don't claim an update exists unless both versions are known
        "update_available": (
            remote is not None and local and remote != local
        ),
    })


@app.route("/api/update", methods=["POST"])
def api_update():
    """Pull latest code from GitHub, then restart the server to apply it."""
    old = _git_head()
    ok = _git_pull()
    new = _git_head()
    updated = ok and old != new
    restarting = _restart_server() if updated else False
    return jsonify({
        "status": "ok" if ok else "error",
        "old_version": old,
        "new_version": new,
        "updated": updated,
        "restarting": restarting,
    })


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


if __name__ == "__main__":
    import argparse
    import os

    print("   PTZ controller: launch run/joystick.bat (visible window)")

    parser = argparse.ArgumentParser(description="ISDA Live Stream Tools")
    parser.add_argument(
        "--port", type=int, default=int(os.environ.get("PORT", config.APP_PORT)),
        help=f"Port to listen on (default: {config.APP_PORT}, or $PORT)",
    )
    args = parser.parse_args()

    port = args.port
    print("ISDA Live Stream Tools")
    print(f"   Main UI:  http://localhost:{port}/")
    print(f"   Overlay:  http://localhost:{port}/overlay  (add as OBS browser source)")
    app.run(host=config.APP_HOST, port=port, debug=config.APP_DEBUG, threaded=True)
