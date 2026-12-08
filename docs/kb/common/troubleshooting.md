# troubleshooting — start here

Keyed by symptom. Every row names a command, because the useful answer is nearly
always state you cannot see from the outside.

**The rule this page follows:** a symptom whose diagnosis needs state you cannot
read — a container's environment, a hook error that was swallowed, which process
owns a socket — is answered by a *command*. A symptom that is a concept or a
choice is answered by a *page*.

## First two commands

```sh
tstack doctor      # the install: clone, chezmoi, shells, hooks, config store
tstack services doctor # the services: engine, .env files, health, ports, toggle drift
```

Between them they cover everything below. If you only remember one thing,
remember these two.

## No voice

| check | what it means |
|---|---|
| `tstack config tts show` | is TTS on at all, and which engine is selected |
| `tstack services status` | is `kokoro` running (only matters when the engine is kokoro) |
| `tstack config tts test` | end to end, right now |

The usual causes, in order: TTS is off; the engine is `kokoro` and the container
is not running; the tray daemon is running an older build (`tstack config tts daemon
restart`); or the notification was suppressed as a duplicate. Concepts:
`doc tts`.

## Memories are not being captured

**Do not read logs for this — there are none.** Every vendor hook does
`fetch(...).catch(() => {})` and then `exit(0)`, so a machine wired to a server
that is refusing writes captures nothing and reports nothing.

```sh
tstack services test                              # writes a probe and reads it back
services/stacks/agentmemory/ts-verify.sh   # the same round trip, on its own
tstack agentmemory --check                     # is the host wiring still in place
```

A plugin upgrade replaces the vendor cache and silently reverts the wiring; both
sync paths repair it, and `tstack doctor` reports it. If the round trip returns 401,
the cached secret is stale — `tstack services doctor` compares the copies.

## Memories are captured but never summarised, and the dead-letter count climbs

The console's LLM Calls panel shows a large **dead letter** figure, "Observation
compression" glows coral, and the server log repeats

```
warn Failed to parse compression XML {"obsId":"…","retried":true}
```

next to `llm_call … "outcome":"success","providerLatencyMs":0`. Those two lines
together mean the job "succeeded" without any HTTP request happening: with no
usable chat provider AgentMemory produces an empty completion, the XML parse
fails, the job retries once and dead-letters. Storage, search and embeddings are
unaffected throughout, which is why nothing looks broken.

```sh
docker exec ts-agentmemory-server printenv OPENAI_BASE_URL OPENAI_API_KEY
services/stacks/agentmemory/ts-verify.sh    # asks the provider with the container's own credentials
```

Ask **inside** the container. The credential arrives through an optional
`env_file`, and compose says nothing at all when an optional `env_file` path
does not exist, so from outside a container with no key is indistinguishable
from one with a working key.

Two causes, in order: the key never reached the container (empty above), or the
provider refuses it (`401` from the verify). Provider choice and the no-provider
default: `doc agentmemory`.

A third cause applies when `providerLatencyMs` is **not** 0: the provider answered,
but the reply was cut off at `AGENTMEMORY_COMPRESSION_MAX_TOKENS`, so the XML was
never closed. A small local model that starts repeating itself runs straight into
the cap. The shipped value is 1024 (it was 512). A `.env` created before that
change keeps 512, because bootstrap copies `.env.example` only when `.env` is
missing. Raise it in `services/stacks/agentmemory/.env`, then recreate the
container (`tstack services up agentmemory`). On a vLLM server the cut-offs show
up as `finish_reason="length"` in `vllm:request_success_total`.

Clearing a backlog that built up while the provider was broken:

```sh
services/stacks/agentmemory/reconcile-llm-queue.sh            # preview, changes nothing
services/stacks/agentmemory/reconcile-llm-queue.sh --apply    # cold backup, quarantine, one recovery pass
```

`--apply` stops the stack briefly. It never deletes: the old queue store is
moved aside to `/data/queue_store.quarantine-<stamp>` and a full volume backup
is written first.

Run it from the clone the stack was started from, normally the runtime clone
(`~/.local/share/terminal-stack/services/stacks/agentmemory`). A dev clone has
no `.env` there, so a restart from it drops the provider credentials and the
backlog dead-letters all over again. The script checks this and names the right
directory if you get it wrong.

A dead-letter count that stays put while compression succeeds is a leftover,
not a live failure. Check that recent `llm_call` lines show a real
`providerLatencyMs`, not `0`, and reconcile once the queue `depth` is back to 0.

## Dead letters climb while every logged LLM call succeeds

Look for the worker re-registering on a regular beat:

```sh
docker logs --since 5m ts-agentmemory-server 2>&1 | grep -E 'attempt 1\)|Worker registered'
```

One `Reconnecting … (attempt 1)` every half-minute or so means the engine is
closing the node worker's WebSocket, and each close fails every invocation in
flight, silently: the SDK logs neither the close code nor the lost jobs. The one
cause found so far is a single response over the engine's 16 MiB frame limit;
the engine drops the socket (close 1006) instead of sending it. That was
`GET /agentmemory/semantic` at 17.8 MB, polled by the console only to count it,
and the console now uses `/agentmemory/semantic/count`. Any route returning a
whole store can grow into the same failure. `api::memories` was 4.1 MB on
11/04/2026.

Resubmitting dead letters before the drops stop just feeds them back in.

## The memory server is unhealthy, or the engine was OOM-killed

```sh
docker stats --no-stream ts-agentmemory-server
docker exec ts-agentmemory-server sh -c 'ls -laS /data/state_store.db | head -5'
docker logs ts-agentmemory-server 2>&1 | grep -E 'compaction|hung|engine exited'
```

The `iii` engine holds every state scope in memory, so its size tracks the
biggest files in `state_store.db`. The one that grew without bound was
`mem%3Ainsights.bin` (1.0 GB, engine at 17 GB, OOM-killed at 28.5 GB). It is now
trimmed on every start once it passes 64 MB; the log line `insights compaction:`
reports what happened.

The second runaway was orphaned search-index shards: 385 files, 738 MB of
`mem%3Aindex%3Abm25%3A{bm25,vectors}%3Aidx_…`, left behind each time the node
worker died (`FATAL ERROR: Reached heap limit` in the log) with a save
unfinished. The engine held 6.9 GB. They are now removed on every start (log
line `index shard prune:`), and the worker heap defaults to 4 GB. Many `idx_`
generations with old dates in `ls -laS` mean the prune is off or failing.

The third was allocator fragmentation. An engine far larger than
`state_store.db` that keeps climbing for half an hour after a restart is not
data: compare `RssAnon` in its `/proc/<pid>/status` with
`du -sh /data/state_store.db`. With 522 MB on disk it went from 2.2 GB to
5.1 GB in 22 minutes and kept going. `MALLOC_ARENA_MAX=2`, now the default,
held it flat at 3.2 GB.

A hung engine (process alive, `livez` dead) restarts the container after 15
minutes. Detail and tuning: the agentmemory stack README.

An engine in trouble dead-letters the LLM jobs in flight: 455 within ten
minutes on 11/04/2026, the week the engine was growing towards its OOM kill.
Once the server is healthy and recent `llm_call` lines succeed with a real
`providerLatencyMs`, requeue them from the console's Dead letters page; they are
not bad work.

Large `mem%3Agraph%3Aedges.bin`, `nodes.bin` and `snapshot.bin` files with an
old date are not a stalled graph. They are the legacy graph scopes that
`AGENTMEMORY_GRAPH_STORAGE_V2` copied into 64 shards on its first start and left
untouched for rollback, so their date stops at the migration (08/21/2026 here,
185 MB). The live graph is the `…%3Av2%3ANN.bin` files; check those dates, and
`Graph extraction complete` in the log, before suspecting graph extraction. The
engine still loads the legacy files, so they cost memory, but nothing writes them.

## The console says "UPSTREAM OFFLINE"

It means one thing: the console could not reach AgentMemory's
`/agentmemory/livez` within its 3-second budget. That is the console-to-server
hop *inside Docker*. It says nothing about your LLM provider, and nothing about
Headroom.

```sh
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:3110/agentmemory/livez   # the server itself
docker exec ts-agent007memory sh -c 'wget -qO- "$UPSTREAM_HTTP/agentmemory/livez"'  # as the console sees it
```

If 3110 answers and the console cannot reach it, the two are not on the same
network. If neither answers, the server is down or still starting. A brief flap
during `tstack services restart` is expected.

## The LLM queue depth is large and the wait is minutes

Look at the trend, not the number. `Queue wait` is the age of the **oldest item
still waiting**, not how long new work waits, so it falls as a backlog clears.

```sh
curl -s http://127.0.0.1:3114/api/llm | python -c "import json,sys; print(json.load(sys.stdin)['queue'])"
```

`depth` falling over a minute or two is a backlog draining and needs nothing.
`depth` flat with `dlqDepth` climbing is the real failure — see the compression
section above. Throughput is bounded by the worker count times the provider's
latency, so a local 8B model at several seconds a call is a few jobs a minute
however deep the queue is.

## Claude is not compressing prompts

```sh
tstack config agents headroom status
```

That runs the authenticated probe and says *why* it failed. The one confusion
worth knowing: `{"error":"unauthorized"}` is headroom refusing your proxy token;
a body naming an API key means the request reached your provider, which is a
different problem. The proxy token is not your provider API key.

## The console is blank, or 3111 is dead

Four ports, and which one answers tells you what is broken:

| port | what it is |
|---|---|
| 3110 | the memory server itself (the bypass) |
| 3111 | the console's transparent proxy — **what every agent is configured to use** |
| 3113 | the stock viewer |
| 3114 | the console UI |

If 3110 answers and 3111 does not, the console is down, not agentmemory.
`tstack services status` shows all of them. Concepts: `doc agentmemory-console`.

## `ssh` works in a terminal but not in a herdr/tmux pane (Linux)

The multiplexer's **server** hands every pane the environment it was started
with, so a `SSH_AUTH_SOCK` added after that never arrives. `dot_zshrc` recomputes
it from `$XDG_RUNTIME_DIR/ssh-agent.socket` (Arch) or `openssh_agent`
(Debian/Ubuntu), so new panes are already right;
an open one is fixed with an `export`. Full detail: `doc ssh-config`.

## `ssh` / `git push` says "Error connecting to agent" (Windows, WezTerm)

The give-away is that **the same command works in cmd.exe or Windows Terminal**
and fails in every WezTerm pane, however many times you restart the service.

| check | what it means |
|---|---|
| `$env:SSH_AUTH_SOCK` **from the failing pane** | must be `\\.\pipe\openssh-ssh-agent`. A `...\wezterm\agent.<pid>` path, or an empty value, is the bug |
| `[System.IO.Directory]::GetFiles('\\.\pipe\') -match 'openssh'` | the agent's pipe exists — if it does, the service is not your problem |
| `Get-Service ssh-agent` | Running is necessary, and tells you almost nothing on its own |
| `Get-Command ssh-add -All` | System32's OpenSSH should win over Git for Windows' `usr/bin` copy. This is about **PATH only** — `git` picks its ssh separately, see the next section |

Windows OpenSSH reaches its agent over a **named pipe**, but honours
`SSH_AUTH_SOCK` ahead of it whenever that variable is set — so anything that sets
it to a filesystem path breaks every ssh in that shell while the agent stays
perfectly healthy. WezTerm did exactly that by default. The stack pins the
variable to the pipe in `~/.wezterm.lua`; if a pane disagrees, it is running an
older config — restart WezTerm (a new tab is not enough) after `tstack update`.

**Never fix this by setting `SSH_AUTH_SOCK` to a socket path or starting a Unix
`ssh-agent`** — neither can serve Windows OpenSSH. Concepts: `doc ssh-config`.

## Every git command asks for the passphrase, but `ssh` works (Windows)

Different bug from the one above, and the give-away is the opposite: `ssh` and
`ssh-add -l` are **fine**, only `git` prompts — and the path it names is
MSYS-spelled (`/c/Users/...`) rather than `C:\Users\...`.

| check | what it means |
|---|---|
| `git config --get core.sshCommand` | must be `C:/Windows/System32/OpenSSH/ssh.exe`. Empty is the bug |
| `tstack doctor` | reports it as `git-ssh-command` |
| `git ls-remote origin HEAD` | the real test: a SHA and no prompt |

With `core.sshCommand` unset, git runs **Git for Windows' bundled MSYS ssh**, not
the one on your PATH. That build cannot open the agent's named pipe, so it never
finds your keys and asks for the passphrase every single time. The stack sets
the value in the Windows gitconfig, so the fix is usually just:

```powershell
tstack apply
```

Then open a new pane. If it still prompts, something below the `[include]` line
in your own `~/.gitconfig` is overriding it — the stack's file resolves last
among includes, but a plain setting in `~/.gitconfig` after that line wins.

Concepts: `doc ssh-config`. Full diagnosis: `docs/powershell-quirks.md`.

## A port is already in use

```sh
tstack services status          # names the conflicting listener when it can
```

On Linux/macOS `lsof -nP -iTCP:<port> -sTCP:LISTEN`; on Windows
`Get-NetTCPConnection -State Listen -LocalPort <port>`. Note `lsof` prints
nothing and exits 1 when there is no match, which looks exactly like a typo.
Ports are overridable per machine in each stack's `.env`.

## The container engine is down

```sh
tstack services doctor
```

It names which runtime it looked for and how to start it, per platform. It never
says "is Docker Desktop running?" when that is not the question.

## `docker` exists in WSL but every command fails

That is Docker Desktop's stub, left on `PATH` when WSL integration is switched
off for this distro. It exits 1 for everything and prints its complaint on
**stdout**, so `command -v docker` is true and useless. Two fixes, either works:

- Docker Desktop → Settings → Resources → WSL Integration → enable this distro
- run `tstack services` from Windows PowerShell instead

`tstack services` detects this and re-runs its Windows twin for you when it can.
Details: `doc docker-desktop`.

## A secret was rotated

```sh
tstack doctor        # compares the container's copy against the host's
```

The injected hook wrapper re-reads the authoritative value on a 401 and retries
once, so this normally self-heals. It did not always: a stale value once cost 56
consecutive captures with nothing in any log, which is why the recovery exists.

## Volumes still carry their old names

`tstack services up` refuses and names one command:

```sh
tstack services migrate-volumes    # copies, verifies the count, keeps the old volume
```

The refusal is the point — compose would otherwise create an empty replacement
and start the stack with no memories in it, reporting success.

## When a command says something this page does not explain

The stack READMEs are the long-form reference:
`services/stacks/<stack>/README.md`. `doc services` is the command surface,
`docs/decisions.md` is why any of it is shaped the way it is.
