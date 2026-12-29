"""SQLite storage and settings. Agents write here directly, so the CLI works without the server."""
from __future__ import annotations

import getpass
import json
import os
import sqlite3
import subprocess
from datetime import datetime, timezone
from pathlib import Path

HOME = Path(os.environ.get("DECYDE_HOME", Path.home() / ".decyde"))
DB_PATH = HOME / "decyde.db"
CONFIG_PATH = HOME / "config.json"
PORT = int(os.environ.get("DECYDE_PORT", "7717"))
KNOWN_AGENTS = ("claude", "codex", "grok", "antigravity", "gemini", "other")
URGENCIES = ("low", "normal", "high")

SCHEMA = """
CREATE TABLE IF NOT EXISTS questions (
  id              INTEGER PRIMARY KEY AUTOINCREMENT,
  created_at      TEXT NOT NULL,
  updated_at      TEXT NOT NULL,
  agent           TEXT NOT NULL,          -- claude | codex | grok | antigravity | gemini | other
  agent_name      TEXT,                   -- free-form identity, e.g. "Codex, billing lane"
  task            TEXT NOT NULL,          -- what the agent is working on
  project         TEXT,
  cwd             TEXT,
  git_branch      TEXT,
  herdr_pane      TEXT,                   -- where to push the answer, if asked inside Herdr
  tmux_pane       TEXT,                   -- ... or inside tmux
  tmux_socket     TEXT,
  session_id      TEXT,                   -- agent session, for hook delivery
  inbox_socket    TEXT,                   -- Claude Code session inbox, to message it directly
  inbox_token     TEXT,
  codex_thread    TEXT,                   -- Codex thread, to start a turn through its app-server
  terminal_app    TEXT,                   -- the app the agent's terminal belongs to (herdr, orca, ...)
  terminal        TEXT,                   -- that app's id for the terminal, for apps to match questions
  waiter_pid      INTEGER,                -- a running `decyde wait` that will hand the answer over
  relay_pid       INTEGER,                -- the asker's own relay that posts to its Claude inbox
  title           TEXT NOT NULL,
  question        TEXT NOT NULL,
  context         TEXT,
  why             TEXT,                   -- at most two sentences: why the ask matters
  options         TEXT,                   -- JSON array of strings
  recommendation  TEXT,
  urgency         TEXT NOT NULL DEFAULT 'normal',
  status          TEXT NOT NULL DEFAULT 'open',  -- open | answered | acknowledged | cancelled
  answer          TEXT,
  attachments     TEXT,                   -- JSON array of images sent with the answer: {path, from}
  answered_at     TEXT,
  delivery        TEXT,                   -- pending | pushed via ... | skipped: ... | failed: ...
  delivered_at    TEXT,
  acknowledged_at TEXT,
  origin_host     TEXT,                   -- federation: the host that asked, when not this one
  origin_instance TEXT,                   -- ... that host's instance id, so a reset DB never collides
  origin_id       INTEGER,                -- ... and the question's id there
  hub_id          INTEGER,                -- federation: this question's id on the hub
  sync            TEXT,                   -- federation: queued | dirty | synced (NULL when not federated)
  hub_status      TEXT                    -- federation: a copy's status as the hub last reported it
);
CREATE INDEX IF NOT EXISTS questions_status ON questions(status);
CREATE TABLE IF NOT EXISTS telegram_messages (  -- the Telegram message showing each question
  qid        INTEGER PRIMARY KEY,
  chat_id    INTEGER NOT NULL,
  message_id INTEGER NOT NULL,
  closed     INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS meta (         -- per-database facts, e.g. its federation instance id
  key   TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (     -- agent sessions that turned decyde on or off
  session_id      TEXT PRIMARY KEY,
  enabled         INTEGER NOT NULL DEFAULT 0,
  updated_at      TEXT NOT NULL,
  turn_started_at TEXT,                   -- last prompt, so the stop check knows the turn
  nudged_at       TEXT                    -- last time the stop check sent the agent back
);
"""
LATE_COLUMNS = ("tmux_pane", "tmux_socket", "session_id", "inbox_socket", "inbox_token", "codex_thread",
                "waiter_pid", "relay_pid", "why", "attachments", "terminal_app", "terminal", "origin_host",
                "origin_instance", "origin_id", "hub_id", "sync", "hub_status")


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect() -> sqlite3.Connection:
    HOME.mkdir(mode=0o700, parents=True, exist_ok=True)  # holds per-session inbox tokens
    conn = sqlite3.connect(DB_PATH, timeout=10, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=10000")
    conn.executescript(SCHEMA)
    have = {r[1] for r in conn.execute("PRAGMA table_info(questions)")}
    for col in LATE_COLUMNS:
        if col not in have:
            conn.execute(f"ALTER TABLE questions ADD COLUMN {col} "
                         f"{'INTEGER' if col.endswith(('_pid', '_id')) and col != 'session_id' else 'TEXT'}")
            if col == "hub_status":  # copies already here: an answer never forwarded still reads as open
                conn.execute("UPDATE questions SET hub_status=CASE WHEN status='answered' AND delivery IS NOT 'remote' "
                             "THEN 'open' ELSE status END WHERE origin_host IS NOT NULL")
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS questions_origin "
                 "ON questions(origin_instance, origin_id) WHERE origin_instance IS NOT NULL")
    return conn


def row_dict(row: sqlite3.Row | None) -> dict | None:
    if row is None:
        return None
    d = dict(row)
    d["options"] = json.loads(d["options"]) if d.get("options") else []
    d["attachments"] = json.loads(d["attachments"]) if d.get("attachments") else []
    return d


def get_question(conn, qid: int) -> dict | None:
    return row_dict(conn.execute("SELECT * FROM questions WHERE id=?", (qid,)).fetchone())


def change_marker(conn) -> str:
    r = conn.execute("SELECT COUNT(*), COALESCE(MAX(updated_at),'') FROM questions").fetchone()
    return f"{r[0]}|{r[1]}"


# ---------------------------------------------------------------- settings

def default_name() -> str:
    try:
        out = subprocess.run(["git", "config", "--global", "user.name"], capture_output=True, text=True, timeout=3)
        if out.stdout.strip():
            return out.stdout.split()[0]
    except (FileNotFoundError, subprocess.TimeoutExpired):
        pass
    return getpass.getuser()


def load_config() -> dict:
    try:
        return json.loads(CONFIG_PATH.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save_config(cfg: dict) -> None:
    HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2) + "\n")
    CONFIG_PATH.chmod(0o600)  # may hold a Telegram bot token


def stop_wait_minutes() -> int:
    """How long a Claude Code session waits at the end of its turn for an open question."""
    return int(load_config().get("claude_stop_wait_minutes", 24 * 60))


def human_name() -> str:
    """The person agents are asking. Used in answer prompts and the UI."""
    return load_config().get("name") or default_name()


# ---------------------------------------------------------------- federation settings

def host_name() -> str:
    """How this host is labelled on other hosts ("mac", "mel")."""
    import socket
    return load_config().get("host_name") or socket.gethostname().split(".")[0]


def instance_id() -> str:
    """A random id made once per database, and kept in it. Questions are keyed across hosts by
    it, so a host whose database was reset can never reuse an old question's answer."""
    import uuid
    conn = connect()
    conn.execute("INSERT OR IGNORE INTO meta (key, value) VALUES ('instance', ?)", (uuid.uuid4().hex,))
    return conn.execute("SELECT value FROM meta WHERE key='instance'").fetchone()[0]


def hub() -> dict | None:
    """This host's hub when it is a member: {transport, command, full_inbox}. None otherwise."""
    h = load_config().get("hub")
    return h if isinstance(h, dict) and h.get("transport") else None
