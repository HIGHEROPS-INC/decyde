# Federation design

Status: approved 2026-12-01 (decyde #1422) and built on branch `federation-design`. Released in 0.8.0; trial rollout approved 2026-12-09 (decyde #1573).

## Goal

Several hosts share one inbox. Agents on any host ask with the same `decyde ask` and get answers through the same local routes as today: herdr, tmux, the Claude inbox relay, `decyde wait`, hooks, and Codex. The person answers on whichever host is in front of them, or on Telegram, and no single host going to sleep stops the rest.

## Roles

The user picks one host as the **hub**: ideally the one that is always on. Every other host is a **member**. Any host can be either; changing the hub is a config change.

| Role | Runs | Holds |
|---|---|---|
| Hub | `decyde serve` with Telegram, the shared inbox | every question from every host, the record of who answered |
| Member, ask-only | `decyde serve` | its own agents' questions; forwards them to the hub |
| Member, full inbox | `decyde serve`, TUI, web | its own questions, plus a live copy of the whole inbox so the person can answer there |

Craig's setup: hub = `craighandy@mel` (always on), Mac = full-inbox member, handygr-linux = ask-only member. With the Mac closed, asks from the box still reach Telegram and the box's TUI.

## Connection direction: members connect to the hub

Members open the connection, over SSH by default. Members are the hosts that sleep, roam, and sit behind NAT; the hub is the one that stays reachable. The hub needs no list of members and no way into them.

- Transport is a configurable command prefix, `ssh me@box` by default. A transport must run its last argument as a shell command line on the hub, pass stdin through as it arrives, and close stdin on the hub when the caller exits. `hc exec` does not qualify: it reads stdin to the end before starting the command, so the live stream cannot work through it.
- Auth is whatever the transport already enforces (SSH keys). A forced-command key (`command="decyde remote --as <name>",restrict` in the hub's `authorized_keys`) removes shell access and pins the member's name, so it cannot take over another member's questions. It does not limit what the member may read or answer: a member with such a key can still stream the whole inbox and answer any question. Per-member scoping is open.
- The server keeps listening on 127.0.0.1 only. Nothing new is exposed on the network.

## How a question flows

1. An agent on a member runs `decyde ask`. The member stores it locally exactly as in 0.7.1, with every route field, and uses its plain local id (`#12`). Agent instructions in `protocol.py` do not change on any host.
2. The member forwards the content to the hub. If the hub is unreachable, the local row is the queue: the member's server retries with backoff and forwards on reconnect.
3. The hub stores it keyed by (member name, member instance UUID, member id) and shows it as `mac #12`. The UUID lives in the member's database, so a reset database never collides and a retried forward never duplicates.
4. The person answers on the hub (TUI, web, or Telegram) or on a full-inbox member, which passes the answer to the hub. The hub accepts the first answer and rejects later ones as "already answered".
5. The member holds a live stream from the hub, receives the answer within about a second, and writes it into its local row with the same columns `record_answer` sets (`status='answered'`, `delivery='pending'`, attachments). Its existing delivery loop then wakes the agent, unchanged.
6. `ack` and `cancel` happen locally first, then flow to the hub, so no surface shows a stale "awaiting ack".

## Rules that keep it safe

- **Route fields never leave the asking host**: `herdr_pane`, `tmux_pane`, `tmux_socket`, `inbox_socket`, `inbox_token` (a secret), `session_id`, and `codex_thread`. Only the asking host delivers.
- **Copied rows are never delivered locally.** Rows from another host carry a delivery state (`remote`) that `deliver()` never claims, so an answer can never be typed into an unrelated pane on the wrong machine.
- **Cancel vs answer**: the hub decides, first write wins. A cancel that reaches the hub after an answer is too late; the agent gets the answer and can ignore it.
- **Images** travel as bytes with the answer and are saved again on the asking host under its local id, because the answer text points at local files.
- **Notifications**: Telegram runs only where it is configured (normally the hub). A full-inbox member raises desktop alerts for every question like any host; a flag to quiet them is not built yet.

## Hub unavailable

| Case | Behaviour |
|---|---|
| Member offline or asleep | its agents are asleep too; on wake it resyncs from its last marker |
| Hub unreachable | asks are stored locally and forwarded later; `check` and `wait` keep working; a full-inbox member can still answer any question it shows; the answer is reported on reconnect and the hub keeps it only if nobody answered first |
| No hub configured | identical to 0.7.1 |

## Protocol

One hidden subcommand, JSON over stdin and stdout, run on the hub through the member's transport. Behind a forced-command key it reads the requested operation from `SSH_ORIGINAL_COMMAND` and refuses anything else.

| Call (member to hub) | Purpose |
|---|---|
| `decyde remote hello` | protocol version, decyde version, hub name |
| `decyde remote stream --since <marker>` | long-lived: answers and dismissals for this member's questions; with `--all`, every change in the inbox (full-inbox members). Ends when the member closes its stdin, so a member that dies leaves nothing running |
| `decyde remote put` | report a member's own question, new or changed (ack, cancel, answered there); idempotent |
| `decyde remote answer` | answer or dismiss any question from a full-inbox member; replies `applied` or `rejected: already answered / cancelled` |

## Display

| Surface | Change |
|---|---|
| TUI, web, Telegram | host tag beside the agent (`mac · claude`) and `mac #12` as the visible id, on questions from another host |
| `decyde hub status` | shows role, hub, connection state, queued forwards, and the last error |

## Setup and migration

- The hub needs no setup: any host that members join is a hub. On a member: `decyde hub join "ssh me@box" [--full-inbox] [--name mac] [--command <path to decyde on the hub>]`, then restart the service. `decyde hub status` and `decyde hub leave` do what they say. Plain `decyde setup` is unchanged.
- New columns go in through `LATE_COLUMNS` only (`origin_host`, `origin_instance`, `origin_id`, `hub_id`, `sync`). The instance id is kept in the database itself (a `meta` table), so a reset database always gets a new one.
- Version skew: `hello` returns a protocol version; on a mismatch the member keeps working locally and `hub status` says to update both.
- Existing questions stay local to the host that holds them.
- Rollout (only on Craig's OK):
  1. Release 0.8.0 and update the hub (`craighandy@mel`) first, then each member.
  2. Move Telegram to the hub: `decyde telegram setup` on the box, `decyde telegram off` on the Mac. `hub join` warns when a member still has Telegram.
  3. On the Mac: `decyde hub join "ssh craighandy@mel" --full-inbox --name mac`, then restart the service.
  4. Box agents stop using `hc exec --on mac decyde ask`: a question asked that way belongs to the Mac, which then cannot deliver to an agent on the box.
  5. Questions already open stay on the host that holds them; answer those there.

## Test plan (live :7717 untouched)

- Hub: a scratch copy of the branch on mel-craig (copied over SSH), `DECYDE_HOME` in a scratch dir, port 7728.
- Member: a scratch copy on the Mac, run as `python3 -m decyde`, `DECYDE_HOME` in the scratchpad, port 7727, transport `ssh craighandy@mel`.
- Cases: ask on the Mac, answer on the box; ask on the box, answer on the Mac; ask while the hub is down, then bring it up; two answers racing; cancel crossing an answer; answer with images; ack shown on the hub; member DB reset; delivery through herdr, `decyde wait`, and the Claude inbox relay.
- handygr-linux joins later, after asking Craig before installing there.

## Open decisions

| Decision | Recommendation |
|---|---|
| Default transport | built: `ssh <target>` with a shared ControlMaster connection |
| Scoping what a member may read and answer | open: today every member that can reach the hub sees and can answer the whole inbox |
| Losing answer in a race | today replaced quietly on the member that lost, with a note in `hub status`; a visible notice could follow |
| Answering on a full-inbox member while the hub is down | built: allowed for any question shown there; the answer is queued and the hub accepts it only if nobody answered first |
| Cancel after answer | answer wins (above) |

## Test results (2026-12-01)

Both ends ran from scratch copies with their own `DECYDE_HOME` and ports 7727 and 7728, and with no `herdr` or `osascript` on the PATH, so the live servers, the Herdr sidebar, and desktop alerts were untouched.

| Case | Result |
|---|---|
| Mac asks, answered on the box (real SSH) | delivered to `decyde wait` on the Mac in about 4 s |
| Box asks, answered on the Mac | delivered to `decyde wait` on the box in about 4 s |
| Answer with an image | saved again under the asking host's own id; the answer text points at it |
| Ack and cancel on the asking host | reach the hub |
| Hub unreachable | ask stays queued locally, status shows it, forwarded on reconnect |
| Answered in two places at once | first answer wins; the other host's copy is corrected and the rejection is noted in `hub status` |
| Member database reset | new instance id, so old and new questions never mix |
| Member killed with `kill -9` | its SSH client and the hub's stream both exit |
| Forced-command key | valid operations run; a shell command is refused; the key's name wins over the name a member claims, and it cannot write to another member's question |
| Delivery to a real pane on a member (2026-12-09) | asked from a tmux pane on the Mac, answered on the box: typed into the pane (`pushed via tmux`); the hub's copy had no pane fields, only `terminal` |
| Claude inbox relay on a member (2026-12-09) | asked from a Claude Code session on the Mac, answered on the box: arrived in the session (`pushed via claude inbox`) |

Not yet tested: the Herdr route on a member (it needs the Herdr TUI; the Herdr desktop app's panes are not visible to the `herdr` command, so `herdr_pane` is never set there), a member running the live service under launchd or systemd, and handygr-linux.
