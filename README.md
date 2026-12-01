# decyde

Your agents ask. You decide.

When you run several coding agents at once (Claude Code, Codex, Grok, Gemini,
Antigravity), their questions scroll past in terminals you are not watching.
decyde gives them one place to ask: a local inbox you keep open in a browser
tab or a terminal pane. You answer there, and the answer goes back to the agent
that asked.

```sh
curl -fsSL https://decyde.dev/install | sh
```

Requires Python 3.11+ (standard library only, nothing else to install) on
macOS or Linux. Run the same command again to upgrade.

## What setup does

`decyde setup` (run by the installer) is safe to re-run and fully reversed by
`decyde uninstall`:

- Creates a SQLite database in `~/.decyde`.
- Installs a background server (launchd on macOS, systemd user service on
  Linux) serving the web UI at http://127.0.0.1:7717. It binds to localhost only.
- Adds the decyde protocol to each agent it finds, between
  `<!-- decyde:begin -->` markers: `~/.claude/CLAUDE.md`, `~/.codex/AGENTS.md`,
  `~/.grok/AGENTS.md`, `~/.gemini/GEMINI.md`.
- Adds three hooks for Claude Code (`~/.claude/settings.json`, backed up first), Codex
  (`~/.codex/hooks.json`) and Grok (`~/.grok/hooks/decyde.json`), plus a `/decyde`
  command for Claude Code.
- If [Herdr](https://herdr.dev) is installed, adds a sidebar row to
  `~/.config/herdr/config.toml` (between `# >>> decyde` markers) so agents
  waiting on you are marked there. If you already customise the sidebar rows,
  setup leaves them alone and prints the one token to add.

Skip any part with `--no-service`, `--no-agents`, `--no-hooks` or `--no-herdr`.

## Turning it on

decyde is off by default in every agent session, so short hands-on sessions stay as
they are. Turn it on for a session by telling the agent **"use decyde"** (or
`decyde on`; Claude Code also has `/decyde on`), and off with "decyde off". While it
is on, every ask for you goes to decyde: decisions, confirmations the agent will not
proceed without (merges, deletes, deploys, sending, spending), steps only you can take
(logins, keys, dashboards), and any "your call" or "want me to...?" hand-off at the end
of a turn. Tool-permission prompts are left to the agent's own approval flow.

Claude Code, Codex and Grok also get a safety net: if a session with decyde on ends its
turn on something that reads like an ask without posting it, a Stop hook sends the agent
back once to post it. Codex asks you to approve new hooks the first time it sees them.

## Answering

- **Browser:** http://127.0.0.1:7717 (or `decyde open`). Live updates, a chime
  and a desktop notification when a question arrives.
- **Terminal:** `decyde`. Mouse and keyboard; scroll through questions, click an
  option to answer with it, skip the ones you are not ready for. Drag across any
  text to copy it (decyde does its own selection, since mouse mode takes over the
  terminal's).

### Images

An answer can carry images, such as a screenshot of the bug or the layout you want.

- **Terminal:** while typing an answer, Ctrl+V adds the image on the clipboard, and
  dropping an image file into the terminal attaches it. Each shows as `[Image #1]`;
  backspace removes it.
- **Browser:** paste or drop an image into the answer box, or use "attach image".
- **Telegram:** reply to the question with a photo, with or without a caption.

decyde saves each image under `~/.decyde/attachments/` and gives the agent its path, which
the agent opens with its own image tool. Up to 10 images of 20 MB each per answer, kept
for 30 days after the question is settled.

## On your phone

Connect your own Telegram bot and questions reach your phone as messages, with a button
for each option. Tap one, or reply to the message with your own answer or a photo; it is delivered
to the agent like any other answer. If you answer on your computer instead, the Telegram
message updates to match. `/open` lists what is waiting.

```sh
decyde telegram setup    # paste a token from @BotFather, then press Start in your bot
decyde telegram off
```

Create a new bot for decyde rather than reusing one another app polls. Setup gives the
bot decyde's photo and description if it has none yet; anything you set yourself in
@BotFather is left alone. Only the Telegram
account that pressed Start can answer; anything from anyone else is ignored. Nothing on
your machine listens for connections, but with Telegram on, the text of your questions
and answers, and any photos you reply with, pass through Telegram's servers.

## Herdr sidebar

While an agent has an open question, its row in Herdr's sidebar shows it in
purple (`? #12 Keep webhooks in Edge?`) and its Space shows a count
(`? 2 waiting on you`). Marks clear as soon as you answer, and expire on their
own if the decyde server stops.

## How answers reach the agent

Every agent can poll with `decyde check <id>` or `decyde wait <id>`. On top of
that, decyde pushes the answer to an agent that has gone quiet:

| Where the agent runs | Delivery |
|---|---|
| [Herdr](https://herdr.dev) pane | Typed in as a prompt once the agent is idle |
| tmux pane | Pasted in once the pane is still and no approval dialog is showing |
| Claude Code, any terminal | Sent to the session's own inbox: an idle session wakes, a busy one reads it at its next step |
| Codex, any terminal | Started as a turn in the asking thread through Codex's app-server (or added to the running turn) |
| Grok, any terminal | The agent's background `decyde wait` returns with the answer, which wakes it |
| Anything else | Polling |

Pushed answers start with `[decyde]` and tell the agent to run `decyde ack <id>`.
Both UIs show whether each answer was delivered and acknowledged.

## Several hosts, one inbox

Agents on other machines can ask you too. Pick one host as the hub, ideally one that is
always on, and join the others to it:

```sh
decyde hub join "ssh me@box"                 # an ask-only host: its agents' questions go to the hub
decyde hub join "ssh me@box" --full-inbox    # also show and answer every question here
decyde hub status
```

Then restart the decyde service. Members connect to the hub over SSH; pass `--command`
if `decyde` is not on the hub's PATH for non-interactive logins. The hub needs no setup
and never connects to members, and nothing listens on the network. Run Telegram on the
hub only.

Agents keep using their local question numbers, and only the host whose agent asked
delivers the answer, through the routes above. Other hosts show the question as
`mac #12`. If the hub is unreachable, questions wait on the asking host and are
forwarded when it is back. If you answer the same question in two places, the first
answer wins. A forced command in the hub's `authorized_keys`
(`command="decyde remote --as mac",restrict ssh-ed25519 ...`) keeps a member's key from
getting a shell and pins its name, but that member can still read and answer the whole
inbox.
Design notes: [docs/federation.md](docs/federation.md).

## For agents

```sh
decyde ask --agent codex --name "Codex, billing lane" --task "Stripe webhook refactor" \
  --title "Keep webhooks in Edge Functions?" \
  --question "Move the Stripe webhooks to a Next.js route or keep them in Supabase Edge Functions?" \
  --context "Both work today. The route would add a cold start; Edge Functions already have the secrets." \
  --why "Payments stop if webhooks break, and the refactor can't continue until this is settled." \
  --option "Keep in Edge Functions" --option "Move to Next.js route" \
  --recommend "Keep: no cold-start difference and one less migration" --urgency high
decyde check 12      # exit 0 answered, 2 still open, 3 dismissed
decyde wait 12       # block until answered (default 10 min)
decyde ack 12        # confirm receipt
decyde cancel 12     # withdraw
```

The project, git branch, and Herdr or tmux pane are recorded automatically.
The full protocol agents follow is in [`decyde/protocol.py`](decyde/protocol.py).

## Commands

| Command | |
|---|---|
| `decyde` | Terminal UI (`--no-splash` skips the intro) |
| `decyde open` | Web UI in your browser |
| `decyde status` | What is installed and running, and whether an update is out |
| `decyde update` | Install the latest version and refresh agent instructions and hooks |
| `decyde config [key] [value]` | `name`, `host_name`, `claude_stop_wait_minutes`, `splash`, `update_check` |
| `decyde hub join\|leave\|status` | Share one inbox across hosts (see above) |
| `decyde setup` / `decyde uninstall [--purge]` | Install or remove |

Once a day the server reads the latest release of this repo on GitHub so the UIs can
tell you about updates. Nothing else is sent; turn it off with
`decyde config update_check off`.

Environment: `DECYDE_HOME` (default `~/.decyde`), `DECYDE_PORT` (default 7717).

## Releases

Changes are listed in [CHANGELOG.md](CHANGELOG.md) and published as
[GitHub releases](https://github.com/HIGHEROPS-INC/decyde/releases). The installer and
`decyde update` install the latest release, not the tip of `main`. To cut one: bump
`__version__` in `decyde/__init__.py`, add the changelog section, push, then run
`scripts/release.sh X.Y.Z`.

## License

MIT
