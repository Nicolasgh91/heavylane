# Changes

## 0.1.0

The first release. For Linux, x86 and ARM.

- **A queue for heavy commands:** `heavylane run -- command` waits its turn, then runs. One at a time, or as many as you say.
- **First come, first served.** Nobody jumps the queue.
- **See it and change it:** `heavylane status` and `heavylane cancel`.
- **Limits:** `--max-wait` to stop waiting and `--timeout` to stop running.
- **Self-healing.** If a process dies, the queue moves on and nothing is left behind.
- **Claude Code hook.** It spots a heavy command and asks the agent to use the queue. It respects your permission rules.
- **It never stores the arguments** of your commands.
