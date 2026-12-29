"""Several hosts, one inbox. See docs/federation.md.

The hub is the host the person picks to hold the shared inbox (ideally one that is always
on). Members connect to it through a transport command (`ssh user@hub` by default) and run
`decyde remote <op>` there, JSON over stdin and stdout. The hub never connects to members.

Each question belongs to the host whose agent asked it. That host keeps the route fields
(panes, sockets, tokens) and is the only one that delivers the answer, through its usual
routes. Other hosts hold a copy: `origin_*` names where it came from, and its delivery state
is 'remote', which deliver() never claims.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import select
import shlex
import subprocess
import sys
import threading
import time
from pathlib import Path

from decyde import __version__
from decyde.store import (HOME, change_marker, connect, get_question, host_name, hub, instance_id, now,
                          row_dict)

PROTOCOL = 1
CONTENT = ("created_at", "agent", "agent_name", "task", "project", "cwd", "git_branch", "title", "question",
           "context", "why", "options", "recommendation", "urgency", "status", "answer", "answered_at",
           "acknowledged_at", "terminal_app", "terminal")
STATE_PATH = HOME / "federation.json"
PUSH_SECONDS = 2
STREAM_PING = 15
RECENT_DAYS = 14


# ---------------------------------------------------------------- shared helpers

def content(q: dict) -> dict:
    """What may leave this host: never panes, sockets, tokens or session ids."""
    out = {k: q.get(k) for k in CONTENT}
    out["images"] = images_out(q)
    return out


def images_out(q: dict) -> list[str]:
    if q.get("status") not in ("answered", "acknowledged"):
        return []
    data = []
    for item in q.get("attachments") or []:
        try:
            data.append(base64.b64encode(Path(item["path"]).read_bytes()).decode())
        except (OSError, KeyError):
            pass
    return data


def images_in(qid: int, data: list[str]) -> list[dict]:
    from decyde import attachments
    saved = []
    for b64 in data or []:
        try:
            saved.append(attachments.entry(attachments.save(qid, base64.b64decode(b64))))
        except (ValueError, OSError):
            pass  # an image this host refuses is left out; the answer text still names it
    return saved


def answer_columns(conn, qid: int, src: dict, delivery: str) -> None:
    """Write an answer from another host with the columns record_answer sets."""
    from decyde.attachments import discard
    old = get_question(conn, qid)
    if old and old.get("attachments"):
        discard(old["attachments"])
    saved = images_in(qid, src.get("images"))
    conn.execute(
        "UPDATE questions SET status=?, answer=?, attachments=?, answered_at=?, acknowledged_at=?, "
        "delivery=?, delivered_at=NULL, updated_at=? WHERE id=?",
        (src["status"], src.get("answer"), json.dumps(saved) if saved else None, src.get("answered_at") or now(),
         src.get("acknowledged_at"), delivery, now(), qid))


# ---------------------------------------------------------------- hub side: `decyde remote <op>`

def hub_put(conn, member: str, instance: str, row: dict, pinned: bool = False) -> dict:
    """A member reports one of its own questions: new, or its status changed there.
    Precedence: an answer given anywhere beats a later cancel; the asking host's ack ends it."""
    cur = conn.execute("SELECT * FROM questions WHERE origin_instance=? AND origin_id=?",
                       (instance, row["id"])).fetchone()
    if cur is None:
        ts = now()
        c = conn.execute(
            "INSERT INTO questions (created_at, updated_at, agent, agent_name, task, project, cwd, git_branch, "
            "title, question, context, why, options, recommendation, urgency, status, origin_host, "
            "origin_instance, origin_id, terminal_app, terminal) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'open',?,?,?,?,?)",
            (row.get("created_at") or ts, ts, row["agent"], row.get("agent_name"), row["task"], row.get("project"),
             row.get("cwd"), row.get("git_branch"), row["title"], row["question"], row.get("context"),
             row.get("why"), json.dumps(row["options"]) if row.get("options") else None,
             row.get("recommendation"), row.get("urgency") or "normal", member, instance, row["id"],
             row.get("terminal_app"), row.get("terminal")))
        hid = c.lastrowid
        q = get_question(conn, hid)
    else:
        q = row_dict(cur)
        hid = q["id"]
        if pinned and q["origin_host"] != member:
            return {"error": f"question belongs to {q['origin_host']}, not {member}"}
        if q["origin_host"] != member:
            conn.execute("UPDATE questions SET origin_host=?, updated_at=? WHERE id=?", (member, now(), hid))
    theirs, ours = row.get("status"), q["status"]
    if theirs in ("answered", "acknowledged") and ours == "open":
        answer_columns(conn, hid, row, "remote")  # answered on the asking host itself
    elif theirs == "acknowledged" and ours == "answered":
        conn.execute("UPDATE questions SET status='acknowledged', acknowledged_at=?, updated_at=? WHERE id=?",
                     (row.get("acknowledged_at") or now(), now(), hid))
    elif theirs == "cancelled" and ours == "open":
        conn.execute("UPDATE questions SET status='cancelled', answer=?, updated_at=? WHERE id=?",
                     (row.get("answer") or "Withdrawn by agent.", now(), hid))
    return {"hub_id": hid, "row": wire(get_question(conn, hid))}


def hub_answer(conn, req: dict) -> dict:
    """A full-inbox member answers (or dismisses) a question held here. First answer wins."""
    from decyde.delivery import dismiss_question, record_answer
    q = get_question(conn, int(req["hub_id"]))
    if not q:
        return {"result": "rejected: no such question"}
    if q["status"] != "open":
        return {"result": f"rejected: already {q['status']}", "row": wire(q)}
    if req.get("dismiss"):
        dismiss_question(conn, q["id"])
    else:
        saved = images_in(q["id"], req.get("images"))
        # The hub's server delivers it (or the asking member picks it up), not this short-lived process.
        record_answer(conn, q["id"], req.get("answer") or "", deliver_now=False, attachments=saved)
    return {"result": "applied", "row": wire(get_question(conn, q["id"]))}


def wire(q: dict) -> dict:
    """A hub row as members see it: content plus where it came from."""
    out = content(q)
    out["hub_id"] = q["id"]
    out["origin_host"] = q.get("origin_host") or host_name()
    out["origin_instance"] = q.get("origin_instance") or instance_id()
    out["origin_id"] = q.get("origin_id") if q.get("origin_instance") else q["id"]
    out["updated_at"] = q["updated_at"]
    return out


def emit(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


def hub_stream(conn, instance: str, everything: bool, since: str) -> None:
    """Changes a member needs, one JSON line each, until the connection drops."""
    marker, last_ping = None, time.time()
    if not since and everything:
        since = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(time.time() - RECENT_DAYS * 86400))
    while True:
        m = change_marker(conn)
        if m != marker:
            marker = m
            sql = "SELECT * FROM questions WHERE updated_at >= ?"
            args: tuple = (since or "",)
            if not everything:
                sql += " AND origin_instance=?"
                args += (instance,)
            for r in conn.execute(sql + " ORDER BY updated_at, id", args).fetchall():
                q = row_dict(r)
                emit({"type": "question", **wire(q)})
                since = max(since or "", q["updated_at"])
        if time.time() - last_ping >= STREAM_PING:
            emit({"type": "ping", "since": since})
            last_ping = time.time()
        # The member holds our stdin open and never writes to it. When it goes away, however
        # it died, the transport closes stdin: stop instead of streaming to nobody.
        if select.select([sys.stdin], [], [], 1)[0] and not sys.stdin.buffer.read1(1):
            return


def cmd_remote(args) -> int:
    """Run on the hub by a member's transport. `--as` (set in a forced-command key) overrides
    the name a member claims for itself."""
    if args.op is None:  # a forced command in authorized_keys: the member's request is in the env
        args = forced(args)
        if args is None:
            print("decyde remote: no operation", file=sys.stderr)
            return 1
    conn = connect()
    try:
        if args.op == "hello":
            emit({"protocol": PROTOCOL, "version": __version__, "host": host_name(), "instance": instance_id()})
        elif args.op == "put":
            req = json.load(sys.stdin)
            emit(hub_put(conn, args.as_ or req["member"], req["instance"], req["row"], pinned=bool(args.as_)))
        elif args.op == "answer":
            emit(hub_answer(conn, json.load(sys.stdin)))
        elif args.op == "stream":
            hub_stream(conn, args.instance, args.all, args.since or "")
        else:
            print(f"unknown op {args.op}", file=sys.stderr)
            return 1
    except (BrokenPipeError, KeyboardInterrupt):
        return 0
    return 0


def remote_args(r) -> None:
    r.add_argument("op", nargs="?", choices=("hello", "put", "answer", "stream"))
    r.add_argument("--as", dest="as_", help="the member name, fixed by the hub's authorized_keys")
    r.add_argument("--instance")
    r.add_argument("--all", action="store_true")
    r.add_argument("--since")


def forced(args):
    """Read the member's request from SSH_ORIGINAL_COMMAND (`... remote <op> [flags]`). Only
    the remote operations parse, and the name fixed by the key's `--as` always wins."""
    words = shlex.split(os.environ.get("SSH_ORIGINAL_COMMAND", ""))
    if "remote" not in words:
        return None
    p = argparse.ArgumentParser(prog="decyde remote", add_help=False)
    remote_args(p)
    try:
        req = p.parse_args(words[words.index("remote") + 1:])
    except SystemExit:
        return None
    if req.op is None:
        return None
    req.as_ = args.as_
    return req


def add_parser(sub) -> None:
    r = sub.add_parser("remote")  # run on the hub by members, not by people
    remote_args(r)
    r.set_defaults(fn=cmd_remote)


# ---------------------------------------------------------------- member side

def argv(h: dict, op: str, *extra: str) -> list[str]:
    cmd = shlex.split(h["transport"])
    if cmd and os.path.basename(cmd[0]) == "ssh":
        # One shared connection for the stream and every call; never prompt for a password.
        cmd[1:1] = ["-o", "BatchMode=yes", "-o", "ServerAliveInterval=15", "-o", "ControlMaster=auto",
                    "-o", f"ControlPath={Path.home() / '.ssh' / 'decyde-%C'}", "-o", "ControlPersist=120"]
    remote = " ".join([h.get("command") or "decyde", "remote", op, *map(shlex.quote, extra)])
    return cmd + [remote]


def call(h: dict, op: str, body: dict | None = None, timeout: float = 60) -> dict:
    out = subprocess.run(argv(h, op), input=json.dumps(body) if body is not None else "",
                         capture_output=True, text=True, timeout=timeout)
    if out.returncode != 0:
        raise ConnectionError((out.stderr or out.stdout).strip()[:200] or f"exit {out.returncode}")
    return json.loads(out.stdout.strip().splitlines()[-1])


def save_state(**kw) -> None:
    try:
        state = json.loads(STATE_PATH.read_text())
    except (OSError, json.JSONDecodeError):
        state = {}
    state.update(kw, updated_at=now())
    try:
        STATE_PATH.write_text(json.dumps(state, indent=2) + "\n")
    except OSError:
        pass


def load_state() -> dict:
    try:
        return json.loads(STATE_PATH.read_text())
    except (OSError, json.JSONDecodeError):
        return {}


def apply_own(conn, w: dict) -> None:
    """The hub's view of a question asked here. Only an answer or a dismissal comes back."""
    q = get_question(conn, int(w["origin_id"]))
    if not q:
        return
    if q.get("hub_id") != w["hub_id"]:
        conn.execute("UPDATE questions SET hub_id=? WHERE id=?", (w["hub_id"], q["id"]))
    if w["status"] in ("answered", "acknowledged") and q["status"] in ("open", "cancelled"):
        # Answer beats cancel: the agent gets it and can ignore it. Delivery runs as usual.
        answer_columns(conn, q["id"], {**w, "status": "answered", "acknowledged_at": None}, "pending")
    elif w["status"] == "cancelled" and q["status"] == "open":
        conn.execute("UPDATE questions SET status='cancelled', answer=?, updated_at=? WHERE id=?",
                     (w.get("answer") or "Dismissed without an answer.", now(), q["id"]))


def apply_copy(conn, w: dict) -> None:
    """A question asked on another host, shown here so the person can answer it here too."""
    r = conn.execute("SELECT * FROM questions WHERE origin_instance=? AND origin_id=?",
                     (w["origin_instance"], w["origin_id"])).fetchone()
    if r is not None and r["sync"] == "dirty":
        return  # answered here and not reported yet; the hub's verdict comes back after
    ts = now()
    if r is None:
        c = conn.execute(
            "INSERT INTO questions (created_at, updated_at, agent, agent_name, task, project, cwd, git_branch, "
            "title, question, context, why, options, recommendation, urgency, status, delivery, origin_host, "
            "origin_instance, origin_id, hub_id, sync, terminal_app, terminal, hub_status) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'open','remote',?,?,?,?,'synced',?,?,?)",
            (w.get("created_at") or ts, ts, w["agent"], w.get("agent_name"), w["task"], w.get("project"), w.get("cwd"),
             w.get("git_branch"), w["title"], w["question"], w.get("context"), w.get("why"),
             json.dumps(w["options"]) if w.get("options") else None, w.get("recommendation"),
             w.get("urgency") or "normal", w["origin_host"], w["origin_instance"], w["origin_id"], w["hub_id"],
             w.get("terminal_app"), w.get("terminal"), w["status"]))
        q = get_question(conn, c.lastrowid)
    else:
        q = row_dict(r)
        # Before the status itself, so requeue_unsent never takes the hub's news for a local answer.
        conn.execute("UPDATE questions SET hub_status=? WHERE id=?", (w["status"], q["id"]))
        if q["origin_host"] != w["origin_host"] or q["hub_id"] != w["hub_id"]:
            conn.execute("UPDATE questions SET origin_host=?, hub_id=?, updated_at=? WHERE id=?",
                         (w["origin_host"], w["hub_id"], ts, q["id"]))
    if w["status"] == q["status"] and w.get("answer") == q.get("answer"):
        return
    if w["status"] in ("answered", "acknowledged"):
        answer_columns(conn, q["id"], w, "remote")
    else:
        conn.execute("UPDATE questions SET status=?, answer=?, updated_at=? WHERE id=?",
                     (w["status"], w.get("answer"), ts, q["id"]))


def apply(conn, w: dict, me: str) -> None:
    (apply_own if w["origin_instance"] == me else apply_copy)(conn, w)


def push_one(conn, h: dict, me: str, q: dict) -> None:
    if q["origin_host"] is None:  # asked here: report it, or what changed
        res = call(h, "put", {"member": host_name(), "instance": me, "row": {"id": q["id"], **content(q)}})
        if res.get("error"):
            raise ConnectionError(f"hub refused #{q['id']}: {res['error']}")
        conn.execute("UPDATE questions SET hub_id=?, sync='synced' WHERE id=? AND updated_at=?",
                     (res["hub_id"], q["id"], q["updated_at"]))
        apply_own(conn, res["row"])  # the hub may already hold an answer
        return
    # answered or dismissed here, but asked elsewhere: the hub decides who was first
    body = {"hub_id": q["hub_id"], "dismiss": q["status"] == "cancelled", "answer": q.get("answer"),
            "images": images_out(q)}
    res = call(h, "answer", body)
    conn.execute("UPDATE questions SET sync='synced', hub_status=status WHERE id=? AND updated_at=?",
                 (q["id"], q["updated_at"]))
    if res.get("row"):
        apply_copy(conn, res["row"])
    if not res.get("result", "").startswith("applied"):
        save_state(last_note=f"#{q['id']}: {res.get('result')}")


def waiting(conn) -> int:
    return conn.execute("SELECT COUNT(*) FROM questions WHERE sync IN ('queued', 'dirty')").fetchone()[0]


def requeue_unsent(conn) -> None:
    """An answer or dismissal saved here without the forwarding mark, for a question asked on
    another host. A window left open across an update runs the code it started with, and code
    from before federation saves the answer and stops there. The hub still has it open."""
    conn.execute("UPDATE questions SET sync='dirty', delivery='remote' WHERE origin_host IS NOT NULL "
                 "AND sync='synced' AND hub_status='open' AND status IN ('answered', 'cancelled')")


def push_loop(conn, h: dict, me: str) -> None:
    requeue_unsent(conn)
    for r in conn.execute("SELECT * FROM questions WHERE sync IN ('queued', 'dirty') ORDER BY id").fetchall():
        push_one(conn, h, me, row_dict(r))
    save_state(queued=waiting(conn))


def stream_loop(h: dict, me: str, stop: threading.Event) -> None:
    conn = connect()
    since, backoff = "", 2
    while not stop.is_set():
        extra = ["--instance", me, *(["--all"] if h.get("full_inbox") else []), *(["--since", since] if since else [])]
        try:
            # stdin stays open and unused: when this process dies, its close ends the hub's stream.
            proc = subprocess.Popen(argv(h, "stream", *extra), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, text=True)
        except OSError as e:
            save_state(connected=False, last_error=str(e)[:200])
            stop.wait(backoff)
            continue
        for line in proc.stdout:
            if stop.is_set():
                break
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue
            save_state(connected=True, last_error=None)
            backoff = 2
            if msg.get("type") == "question":
                try:
                    apply(conn, msg, me)
                except Exception as e:  # one bad row must not end the stream
                    print(f"federation: applying hub #{msg.get('hub_id')}: {e}", file=sys.stderr, flush=True)
                since = max(since, msg.get("updated_at") or "")
            elif msg.get("since"):
                since = max(since, msg["since"])
        proc.kill()
        err = (proc.stderr.read() or "").strip()[:200] if proc.stderr else ""
        save_state(connected=False, last_error=err or "stream ended")
        stop.wait(backoff)
        backoff = min(backoff * 2, 60)


def member_loop(stop: threading.Event) -> None:
    """Started by `decyde serve` on a member: keeps a live stream from the hub and reports
    this host's questions to it. While the hub is unreachable, questions wait here."""
    h = hub()
    if not h:
        return
    me = instance_id()
    try:
        hello = call(h, "hello", timeout=30)
        save_state(hub=hello.get("host"), hub_version=hello.get("version"), protocol_ok=hello.get("protocol") == PROTOCOL)
        if hello.get("protocol") != PROTOCOL:
            save_state(last_error=f"hub speaks protocol {hello.get('protocol')}, this host {PROTOCOL}: update both")
            return
    except (ConnectionError, OSError, subprocess.TimeoutExpired, ValueError, IndexError) as e:
        save_state(connected=False, last_error=f"hello: {e}"[:200])  # carry on; the stream retries
    threading.Thread(target=stream_loop, args=(h, me, stop), daemon=True).start()
    conn = connect()
    backoff = PUSH_SECONDS
    while not stop.wait(backoff):
        try:
            push_loop(conn, h, me)
            backoff = PUSH_SECONDS
        except (ConnectionError, OSError, subprocess.TimeoutExpired, ValueError, IndexError, KeyError) as e:
            save_state(last_error=f"push: {e}"[:200], queued=waiting(conn))
            backoff = min(backoff * 2, 60)


# ---------------------------------------------------------------- people: `decyde hub ...`

def cmd_hub(args) -> int:
    from decyde.store import load_config, save_config
    cfg = load_config()
    if args.hubcmd == "join":
        cfg["hub"] = {"transport": args.transport, "command": args.command or "decyde",
                      "full_inbox": bool(args.full_inbox)}
        if args.name:
            cfg["host_name"] = args.name
        save_config(cfg)
        try:
            hello = call(cfg["hub"], "hello", timeout=30)
        except (ConnectionError, OSError, subprocess.TimeoutExpired, ValueError, IndexError) as e:
            print(f"Saved, but the hub did not answer: {e}\nCheck the transport, then restart `decyde serve`.")
            return 1
        if hello.get("protocol") != PROTOCOL:
            print(f"The hub runs decyde {hello.get('version')} with protocol {hello.get('protocol')}; "
                  f"this host speaks {PROTOCOL}. Update both.")
            return 1
        print(f"Joined hub {hello['host']} (decyde {hello['version']}) as {host_name()}. "
              "Restart the decyde service so it starts syncing.")
        if cfg.get("telegram_token") or cfg.get("telegram"):
            print("Telegram is set up on this host too. Run it on the hub only (`decyde telegram off` here), "
                  "or every question reaches your phone twice and one bot token polled twice fails.")
        return 0
    if args.hubcmd == "leave":
        cfg.pop("hub", None)
        save_config(cfg)
        conn = connect()
        conn.execute("UPDATE questions SET sync=NULL WHERE origin_host IS NULL")
        print("Left the hub. Questions asked from now on stay on this host. Restart the decyde service.")
        return 0
    # status
    h = hub()
    print(f"this host: {host_name()}  instance {instance_id()[:8]}")
    if not h:
        print("role: hub or standalone (other hosts join it with `decyde hub join`)")
        n = connect().execute("SELECT COUNT(DISTINCT origin_instance) FROM questions "
                              "WHERE origin_instance IS NOT NULL").fetchone()[0]
        print(f"members seen: {n}")
        return 0
    st = load_state()
    print(f"role: member{' (full inbox)' if h.get('full_inbox') else ''}  hub: {st.get('hub') or '?'} via {h['transport']}")
    print(f"connected: {'yes' if st.get('connected') else 'no'}  waiting to forward: {st.get('queued', '?')}")
    if st.get("last_error"):
        print(f"last error: {st['last_error']}")
    return 0


def add_hub_parser(sub) -> None:
    hb = sub.add_parser("hub", help="share one inbox across hosts")
    hs = hb.add_subparsers(dest="hubcmd", required=True)
    j = hs.add_parser("join", help="make this host a member of a hub")
    j.add_argument("transport", help="runs its last argument as a command on the hub, e.g. 'ssh me@box'")
    j.add_argument("--command", help="decyde on the hub, if not on its PATH (default: decyde)")
    j.add_argument("--full-inbox", action="store_true", help="show and answer every question here too")
    j.add_argument("--name", help="how this host is labelled on others (default: hostname)")
    hs.add_parser("leave", help="stop being a member")
    hs.add_parser("status", help="show this host's role and connection")
    hb.set_defaults(fn=cmd_hub)
