import os
import socket
import sqlite3
import time
from datetime import datetime, timezone
from urllib.parse import urlparse

import requests
from flask import Flask, flash, jsonify, redirect, render_template, request, url_for

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "portfolio-demo-secret-change-in-production")
DB_PATH = os.environ.get("DB_PATH", os.path.join(os.path.dirname(__file__), "netops.db"))


def db_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with db_connection() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS monitors (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                target TEXT NOT NULL,
                check_type TEXT NOT NULL CHECK(check_type IN ('http', 'tcp', 'dns')),
                port INTEGER,
                status TEXT NOT NULL DEFAULT 'pending',
                latency_ms REAL,
                last_error TEXT,
                last_checked_at TEXT,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS check_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                monitor_id INTEGER NOT NULL,
                status TEXT NOT NULL,
                latency_ms REAL,
                error TEXT,
                checked_at TEXT NOT NULL,
                FOREIGN KEY (monitor_id) REFERENCES monitors(id) ON DELETE CASCADE
            );
            """
        )


def utc_now():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def check_http(target):
    parsed = urlparse(target)
    if parsed.scheme not in {"http", "https"}:
        target = "https://" + target
    started = time.perf_counter()
    response = requests.get(target, timeout=8, allow_redirects=True, headers={"User-Agent": "NetOpsMonitor/1.0"})
    latency = round((time.perf_counter() - started) * 1000, 1)
    if response.status_code >= 500:
        return "offline", latency, f"HTTP {response.status_code}"
    return "online", latency, f"HTTP {response.status_code}"


def check_tcp(target, port):
    if not port:
        raise ValueError("A TCP port is required")
    started = time.perf_counter()
    with socket.create_connection((target, int(port)), timeout=5):
        latency = round((time.perf_counter() - started) * 1000, 1)
    return "online", latency, None


def check_dns(target):
    started = time.perf_counter()
    result = socket.getaddrinfo(target, None)
    latency = round((time.perf_counter() - started) * 1000, 1)
    if not result:
        return "offline", latency, "No DNS records returned"
    addresses = sorted({item[4][0] for item in result})
    return "online", latency, ", ".join(addresses[:3])


def run_check(monitor):
    try:
        if monitor["check_type"] == "http":
            return check_http(monitor["target"])
        if monitor["check_type"] == "tcp":
            return check_tcp(monitor["target"], monitor["port"])
        if monitor["check_type"] == "dns":
            return check_dns(monitor["target"])
        return "error", None, "Unsupported check type"
    except requests.RequestException as exc:
        return "offline", None, str(exc)[:240]
    except (OSError, ValueError, socket.gaierror) as exc:
        return "offline", None, str(exc)[:240]
    except Exception as exc:
        return "error", None, str(exc)[:240]


def save_check(monitor_id, status, latency, error):
    checked_at = utc_now()
    with db_connection() as conn:
        conn.execute(
            """
            UPDATE monitors
            SET status = ?, latency_ms = ?, last_error = ?, last_checked_at = ?
            WHERE id = ?
            """,
            (status, latency, error, checked_at, monitor_id),
        )
        conn.execute(
            """
            INSERT INTO check_history (monitor_id, status, latency_ms, error, checked_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (monitor_id, status, latency, error, checked_at),
        )
        conn.execute(
            """
            DELETE FROM check_history
            WHERE id IN (
                SELECT id FROM check_history
                WHERE monitor_id = ?
                ORDER BY id DESC
                LIMIT -1 OFFSET 20
            )
            """,
            (monitor_id,),
        )


@app.route("/")
def index():
    with db_connection() as conn:
        monitors = conn.execute("SELECT * FROM monitors ORDER BY id DESC").fetchall()
        history = conn.execute(
            """
            SELECT h.*, m.name AS monitor_name
            FROM check_history h
            JOIN monitors m ON m.id = h.monitor_id
            ORDER BY h.id DESC
            LIMIT 12
            """
        ).fetchall()

    totals = {
        "all": len(monitors),
        "online": sum(1 for item in monitors if item["status"] == "online"),
        "offline": sum(1 for item in monitors if item["status"] in {"offline", "error"}),
        "pending": sum(1 for item in monitors if item["status"] == "pending"),
    }
    return render_template("index.html", monitors=monitors, history=history, totals=totals)


@app.post("/monitors")
def create_monitor():
    name = request.form.get("name", "").strip()
    target = request.form.get("target", "").strip()
    check_type = request.form.get("check_type", "http").strip()
    port_raw = request.form.get("port", "").strip()

    if not name or not target:
        flash("Name and target are required.", "error")
        return redirect(url_for("index"))
    if check_type not in {"http", "tcp", "dns"}:
        flash("Unsupported check type.", "error")
        return redirect(url_for("index"))

    port = None
    if check_type == "tcp":
        try:
            port = int(port_raw)
            if not 1 <= port <= 65535:
                raise ValueError
        except ValueError:
            flash("TCP checks require a valid port from 1 to 65535.", "error")
            return redirect(url_for("index"))

    with db_connection() as conn:
        conn.execute(
            """
            INSERT INTO monitors (name, target, check_type, port, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (name, target, check_type, port, utc_now()),
        )
    flash("Monitor added successfully.", "success")
    return redirect(url_for("index"))


@app.post("/monitors/<int:monitor_id>/check")
def check_one(monitor_id):
    with db_connection() as conn:
        monitor = conn.execute("SELECT * FROM monitors WHERE id = ?", (monitor_id,)).fetchone()
    if monitor is None:
        flash("Monitor not found.", "error")
        return redirect(url_for("index"))
    status, latency, error = run_check(monitor)
    save_check(monitor_id, status, latency, error)
    flash(f"Check completed for {monitor['name']}.", "success")
    return redirect(url_for("index"))


@app.post("/checks/run-all")
def run_all_checks():
    with db_connection() as conn:
        monitors = conn.execute("SELECT * FROM monitors ORDER BY id").fetchall()
    for monitor in monitors:
        status, latency, error = run_check(monitor)
        save_check(monitor["id"], status, latency, error)
    flash(f"Completed {len(monitors)} check(s).", "success")
    return redirect(url_for("index"))


@app.post("/monitors/<int:monitor_id>/delete")
def delete_monitor(monitor_id):
    with db_connection() as conn:
        conn.execute("DELETE FROM check_history WHERE monitor_id = ?", (monitor_id,))
        conn.execute("DELETE FROM monitors WHERE id = ?", (monitor_id,))
    flash("Monitor deleted.", "success")
    return redirect(url_for("index"))


@app.get("/api/monitors")
def api_monitors():
    with db_connection() as conn:
        rows = conn.execute("SELECT * FROM monitors ORDER BY id DESC").fetchall()
    return jsonify([dict(row) for row in rows])


@app.get("/health")
def health():
    return jsonify({"status": "ok", "time": utc_now()})


init_db()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5001"))
    app.run(host="0.0.0.0", port=port, debug=os.environ.get("FLASK_DEBUG") == "1")
