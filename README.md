<p align="center">
  <img src="resources/monitor.svg" alt="Claude Agent Monitor icon" width="110">
</p>

<h1 align="center">Claude Agent Monitor</h1>

<p align="center">
  A Linux desktop window that shows what each of your Claude Code agents is <b>really</b> doing, and which one is stuck.<br>
  <a href="#install">Install</a> · <a href="#what-each-state-means">States</a> · <a href="#how-it-works">How it works</a> · <a href="#limitations">Limitations</a> · <a href="README.es.md">Español</a>
</p>

<p align="center">
  <img src="assets/horizontal.png" alt="Agent list with one stuck agent selected and its open command on the right" width="860">
</p>

It started when an agent said a test suite was running in the background, and it wasn't. Halfway
through the command, a `cat > file` with no input was waiting forever, so the suite never started.
Claude Code still listed the command as running.

This monitor doesn't rely on what the agent says. It looks at the processes: whether they use CPU,
whether they read or write, and what they are waiting for.

> Independent project, not affiliated with or endorsed by Anthropic. "Claude" and "Claude Code"
> are trademarks of Anthropic.

**The interface is currently in Spanish only.** The table below translates the states.

## Features

- Every agent on one screen: name, session ID, PID, project, task and last activity.
- Stuck agents go to the top, with the reason: *"`cat` is waiting for input that never arrives"*.
- Click an agent to see its open commands with live output, the last thing it said, and its most
  recent tool calls with their results.
- Subagents are listed under the agent that launched them.
- Works on vertical monitors: the detail panel moves below the list.
- If the monitor itself can't read the data, it says so instead of showing an old picture.
- Read-only. No network access, no tokens used, nothing to configure in Claude Code.

## Requirements

- Linux with Python 3.10 or later.
- [Claude Code](https://code.claude.com) running under the same user.
- PySide6 and psutil.

Developed on Debian 13 (GNOME, X11) against Claude Code 2.1.354. Other distributions should work
but haven't been tested.

## Install

On Debian 13:

```bash
sudo apt install git rsync python3-pyside6.qtwidgets python3-psutil
git clone https://github.com/nktrabajo/claude-agent-monitor.git
cd claude-agent-monitor
./instalar.sh
```

It will be in your applications menu as **Claude Agent Monitor**. The installer copies the program
to `~/.local/share/claude-agent-monitor`; it needs no root access.

To run it without installing, use `python3 monitor.py`. Where the packages aren't available from
your distribution, `pip install PySide6 psutil` inside a virtual environment works for this mode.

**Update:** `git pull && ./instalar.sh`, then reopen the window.
**Uninstall:** `./instalar.sh --quitar`.

## Usage

| Action | How |
|---|---|
| See an agent's detail | Click its card |
| See a full command and its result | Click it in the detail panel |
| Change the text size | `Ctrl` `+` / `Ctrl` `-` |
| Hide agents that no longer exist | Untick *Ver caídos* |
| Print the same information in a terminal | `python3 monitor.py --texto 50` |

`--texto 50` watches for 50 seconds before printing. A stuck command can't be reported until it has
been observed for about 45 seconds, and the same applies when you open the window.

### The charts at the top

CPU, RAM, swap, network (*Red*) and disk (*Disco*) for the last two minutes, sampled once per second. Hover
to read the value at that moment.

- A chart turns **yellow** or **red** as shown below. Red also sends a desktop notification (through
  `notify-send`, package `libnotify-bin`) and shows in the window title.

  | | Yellow | Red |
  |---|---|---|
  | RAM | 80% | 90% for 5 seconds |
  | Swap | 50% | 80% for 5 seconds |
  | CPU | 90% for 1 minute | 90% for 5 minutes |

  You get one notification per episode, at least 5 minutes apart for the same resource, and only while the
  window is open. Limits live in [`src/equipo/alertas.py`](src/equipo/alertas.py).
- For network, ↓ is download and ↑ upload; for disk, L is read and E is write. The axis scales itself and
  shows its maximum (*tope*).
- Network and disk only add up physical devices, so VPN traffic is not counted twice.
- If the machine freezes and there are no samples, the line breaks.

### What each state means

| On screen | Meaning | When |
|---|---|---|
| 🔴 Posible pegado | Possibly stuck | A command has gone 5 minutes with no CPU, I/O, output or new processes; or a busy agent has been silent for 10 minutes |
| 🟡 Te espera | Waiting for you | It asked a question or needs a permission |
| 🟢 Trabajando | Working | There is recent activity |
| ⚪ Libre | Idle | It finished and has nothing open |
| ⚫ Caído | Gone | Its process no longer exists |

An agent with one stuck command shows red even if another of its commands is making progress.

Two cases are deliberately not reported as stuck: a command that only runs a server, and a command
waiting for a file lock held by someone else.

The limits are the constants at the top of [`src/agentes/recolector.py`](src/agentes/recolector.py):
`COMANDO_QUIETO` and `AGENTE_CALLADO`, in seconds.

## Privacy

The window shows the commands your agents run and their output, **which can include passwords or
keys**. Keep that in mind when sharing your screen.

Everything stays on your computer. The monitor only writes its window settings, in
`~/.config/ITCorp/ClaudeAgentMonitor.conf`, and a log in `~/Logs/` if a read fails.

## How it works

Every 2.5 seconds it combines:

| Source | What it provides |
|---|---|
| `~/.claude/sessions/*.json` | Sessions: PID, name and declared status |
| `~/.claude/projects/*/<session>.jsonl` | Tool calls, results and messages |
| `<session>/subagents/` | Subagents |
| `~/.claude/jobs/*/state.json` | Whether a background agent is blocked |
| `/proc` and `/sys` | Machine resources, every second |
| `/proc` | Open commands, CPU, I/O and what each process is waiting for |

Task names are optional. If `~/.local/share/trabajos/*.json` exists, the monitor also shows the
task noted there for each session:

```json
{"en_curso": [{"id": 1, "que": "Task description", "sesion": "<session id>", "pid": 1234, "desde": 1797882610}]}
```

## Limitations

- **"Possibly" is literal.** A slow network wait, such as an SSH session, looks the same as a stuck command.
- A loop that keeps checking for something that never happens looks active.
- Subagents have no process of their own, so for them it can only measure how long they've been silent.
- It reads Claude Code's internal files, which aren't a public interface. **An update may break it.**
- It only sees agents on this computer and under your user, not cloud sessions.

## Development

```bash
bash tests/correr.sh       # tests, about 10 seconds
python3 tools/demo.py      # the window with made-up agents
```

The tests start real processes and use a temporary Claude Code folder; they never read yours.
Code and comments are in Spanish. Issues and pull requests are welcome in English or Spanish. If you
attach a screenshot, take it from the demo or check that it shows nothing private.

## License

[MIT](LICENSE) © 2026 Neils Karlson. PySide6 and psutil are separate packages with their own licenses.
