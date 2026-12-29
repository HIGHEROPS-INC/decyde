# Changelog

All notable changes to decyde. Versions follow [semantic versioning](https://semver.org);
each one is a [GitHub release](https://github.com/HIGHEROPS-INC/decyde/releases), and the
installer and `decyde update` install the latest release.

## [0.8.1] - 2026-12-28

### Fixed
- **Answers given in a window opened before an update reach the hub.** A TUI left open
  across the 0.8.0 update kept running the older code, which saved an answer to another
  host's question without forwarding it, so the asking agent never got it. A member's
  service now forwards any answer or dismissal that the hub has not seen, whichever
  window saved it.

- **A background `decyde wait` always gets the answer.** The Claude inbox relay used to race
  it, and Claude Code can hold a relayed message for approval in a session that skips
  permission prompts. The relay now stands aside while the agent's own wait is running.

### Added
- The TUI says when decyde has been updated since the window was opened, and asks to be
  reopened.

## [0.8.0] - 2026-12-09

### Added
- **Several hosts, one inbox.** `decyde hub join "ssh me@box"` makes a host a member of
  a hub. Its agents' questions are forwarded to the hub, answers come back within seconds
  and are delivered on the asking host through its usual routes, and questions wait
  locally while the hub is unreachable. `--full-inbox` also shows every question on the
  member so it can be answered there. The TUI, web inbox, and Telegram show which host
  asked (`mac #12`). Forwarded questions keep their terminal, beside `origin_host`.
  Hosts that join nothing behave exactly as before. See `docs/federation.md`.

## [0.7.2] - 2026-12-02

### Added
- **The terminal a question came from.** `decyde ask` records the asking terminal
  (`terminal_app`, `terminal`) from Herdr's `HC_TERMINAL_ID`, Orca's `ORCA_PANE_KEY`,
  T3 Code's `T3CODE_THREAD_ID`, or tmux, and `list --json` and `check --json` return it,
  so terminal apps can match questions to their panes. Other apps can set
  `DECYDE_TERMINAL_APP` and `DECYDE_TERMINAL`.

## [0.7.1] - 2026-11-17

### Changed
- The web inbox shows the decyde logo from the terminal in its header, with the same
  purple gradient and glint.

## [0.7.0] - 2026-11-17

### Added
- **Images in answers.** In the TUI, Ctrl+V while typing an answer adds the image on the
  clipboard and a dropped image file is attached; each shows as `[Image #1]`. Both also
  work from the question list, where they start an answer to the selected question. The web
  inbox takes pasted, dropped or picked images, and Telegram takes a photo reply (an
  album counts as one answer). decyde saves the images under `~/.decyde/attachments/`
  and gives the agent their paths to open, so they arrive on every delivery route. HEIC,
  TIFF and BMP are converted to PNG on macOS. Images are deleted 30 days after the
  question is settled.

## [0.6.1] - 2026-10-21

### Changed
- The question list in the TUI and the web inbox shows the agent's name (`--name`, e.g.
  "Claude, HigherDeal lead") instead of only its type, still coloured by type. Asks
  without a name show the type as before.

## [0.6.0] - 2026-10-21

### Added
- **Why this matters**: `decyde ask --why` takes at most two sentences on the most
  important reason for the ask. It shows under Context in the web inbox, the TUI and
  Telegram.

### Changed
- The agent protocol asks for short, plain context with only the facts that change the
  decision, and for `--why` on every ask. `decyde update` refreshes the instructions
  your agents already have.

## [0.5.2] - 2026-10-15

### Added
- `decyde telegram setup` gives the bot decyde's photo, description and about text, but
  only the ones it does not have yet, so anything set in @BotFather stays as it is.

## [0.5.1] - 2026-10-14

### Fixed
- `decyde telegram setup` crashed while waiting for your Start message, and the server's
  Telegram poller hit the same error: the HTTP timeout and Telegram's long-poll timeout
  shared one argument name.

## [0.5.0] - 2026-10-13

### Added
- Answer from your phone through your own Telegram bot (`decyde telegram setup`).
  Each question arrives with a button per option and a Dismiss button; replying to the
  message answers it with your own text, and `/open` lists what is waiting. Answers are
  delivered to the agent like any other. Messages update when a question is answered
  elsewhere or withdrawn. Only the Telegram account that set the bot up can answer.

### Changed
- `~/.decyde/config.json` is readable only by you, since it can hold the bot token.

## [0.4.3] - 2026-10-09

### Changed
- The terminal UI header shows the version beside the server address and a purple
  "by HigherOps" under it. Update notices move up to the free row so the two never clash.

## [0.4.2] - 2026-10-09

### Fixed
- Answers to Claude Code sessions that skip permissions were held behind an approval
  dialog, because Claude Code treats a message from the decyde server as coming from an
  unknown process. `decyde ask` now starts a small detached relay from inside the asking
  session; it waits for the answer and posts it to the session's inbox itself, which
  Claude Code delivers without approval as the session's own. The server no longer posts
  to Claude inboxes.

## [0.4.1] - 2026-10-09

### Fixed
- Answers given in the terminal UI are delivered by the background server, not by the
  TUI process. A TUI left open across an upgrade used to deliver with its old code and
  miss newer wake routes.

## [0.4.0] - 2026-10-09

### Added
- Answers wake agents in any terminal, not just Herdr or tmux:
  - **Claude Code**: decyde messages the session that asked through its own inbox
    socket (Claude Code 2.1.224+). An idle session starts a new turn; a busy one reads
    the answer at its next step.
  - **Codex**: decyde starts a turn in the asking thread through Codex's app-server
    daemon (Codex 0.161+), or adds the answer to the turn already running. It shows in
    the Codex terminal as if typed.
  - **Grok** (and any agent that runs background commands): the agent starts
    `decyde wait <id>` in the background after asking, and is woken when it returns with
    the answer. While a `decyde wait` is running, decyde hands the answer to it instead
    of pushing it anywhere else.

### Changed
- The Stop hook no longer holds any session decyde can wake, so answers never queue
  behind it. It only holds a session with no wake route at all, until the first answer.
- `decyde wait` polls every 3 seconds instead of 15.
- `~/.decyde` is created private (0700), since it now holds per-session inbox tokens.

## [0.3.2] - 2026-10-09

### Fixed
- Answers no longer pile up behind a waiting agent. An agent in Herdr or tmux that ended
  its turn with open questions was held by the Stop hook until every question was
  answered, so answers typed into its pane sat queued behind the hook. The Stop hook no
  longer holds the turn when the answer can be typed into a pane; that typed answer wakes
  the agent. In a plain terminal it now lets go at the first answer, not the last.

## [0.3.1] - 2026-10-09

### Fixed
- Saying "decyde on" or "decyde off" mid-sentence no longer flips the session. "Is the
  version of decyde on this mac up to date?" used to turn decyde on. Toggles now count
  only as instructions: outside questions, with "decyde on" ending the phrase.

### Changed
- The installer and `decyde update` install the latest GitHub release instead of the
  tip of `main`, and the daily update check reads the latest release.

## [0.3.0] - 2026-10-09

### Added
- `decyde update` installs the latest version and re-runs setup, refreshing agent
  instructions and hooks.
- A daily update check. The web UI, the TUI header and `decyde status` say when a newer
  version is out. Turn it off with `decyde config update_check off`.
- Landing page sections on turning decyde on and on what counts as an ask.

### Changed
- The local web UI uses the system monospace font instead of loading Google Fonts, so
  the update check is decyde's only outbound request.

## [0.2.0] - 2026-10-08

### Added
- Herdr sidebar marks: an agent with an open question shows `? #12 <title>` under its
  row, and its Space shows a count. Marks clear on answer and expire if the server stops.
- decyde is off by default per agent session. "use decyde", `decyde on` or `/decyde on`
  turns it on; "decyde off" turns it off.
- A broad definition of an ask in the agent protocol: decisions, confirmations the agent
  will not proceed without, steps only you can take, and end-of-turn hand-offs.
- Hooks for Codex (`~/.codex/hooks.json`) and Grok (`~/.grok/hooks/decyde.json`)
  alongside Claude Code. A Stop check sends a session with decyde on back once when it
  ends its turn on an ask it never posted.

### Fixed
- Codex 0.161 runs commands from a background server outside the multiplexer, so pane
  variables never reached `decyde ask`. The asker's Herdr or tmux pane is now looked up,
  and only a certain match is used.
- `decyde setup` waits for launchd to release the old server before starting the new one.

### Changed
- Requires Python 3.11 or newer.

## [0.1.0] - 2026-10-07

### Added
- `decyde ask`, `check`, `wait`, `ack` and `cancel` for agents, backed by one SQLite file.
- A web UI at http://127.0.0.1:7717 and a terminal UI with mouse support, drag-to-copy,
  and a launch animation that settles into the header.
- Answer delivery through Herdr panes, tmux panes and Claude Code hooks, sent as soon as
  you answer, with polling as the fallback. A Claude session that ends its turn with an
  open question waits for the answer (up to 24 hours by default).
- `decyde setup` and `decyde uninstall`: background service (launchd or systemd), agent
  instructions for Claude Code, Codex, Grok and Gemini/Antigravity, and Claude Code hooks.
- The curl installer at https://decyde.dev/install.

[0.7.1]: https://github.com/HIGHEROPS-INC/decyde/releases/tag/v0.7.1
[0.7.0]: https://github.com/HIGHEROPS-INC/decyde/releases/tag/v0.7.0
[0.6.1]: https://github.com/HIGHEROPS-INC/decyde/releases/tag/v0.6.1
[0.6.0]: https://github.com/HIGHEROPS-INC/decyde/releases/tag/v0.6.0
[0.5.2]: https://github.com/HIGHEROPS-INC/decyde/releases/tag/v0.5.2
[0.5.1]: https://github.com/HIGHEROPS-INC/decyde/releases/tag/v0.5.1
[0.5.0]: https://github.com/HIGHEROPS-INC/decyde/releases/tag/v0.5.0
[0.4.3]: https://github.com/HIGHEROPS-INC/decyde/releases/tag/v0.4.3
[0.4.2]: https://github.com/HIGHEROPS-INC/decyde/releases/tag/v0.4.2
[0.4.1]: https://github.com/HIGHEROPS-INC/decyde/releases/tag/v0.4.1
[0.4.0]: https://github.com/HIGHEROPS-INC/decyde/releases/tag/v0.4.0
[0.3.2]: https://github.com/HIGHEROPS-INC/decyde/releases/tag/v0.3.2
[0.3.1]: https://github.com/HIGHEROPS-INC/decyde/releases/tag/v0.3.1
[0.3.0]: https://github.com/HIGHEROPS-INC/decyde/releases/tag/v0.3.0
[0.2.0]: https://github.com/HIGHEROPS-INC/decyde/releases/tag/v0.2.0
[0.1.0]: https://github.com/HIGHEROPS-INC/decyde/releases/tag/v0.1.0
