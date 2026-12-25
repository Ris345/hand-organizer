# hand-organizer

One-hand webcam control of the macOS desktop. See
`~/.claude/plans/plan-a-windows-desktop-wise-moth.md` for the design.

## Quickstart

```bash
./run.sh                   # launch the app (sets up venv, deps, model on first run)
./run.sh --debug           # overlay + HUD
./run.sh --preview         # M1 OpenCV preview, no mouse control
./run.sh test              # run the unit test suite
```

`./run.sh` is idempotent: it creates `.venv`, installs pinned deps, and
fetches the MediaPipe model file on first run, then launches. On every
subsequent run it just launches (unless `requirements.txt` changed).

## macOS permissions

The first time you run the app, grant:

- **Camera** — System Settings → Privacy & Security → Camera
- **Accessibility** — System Settings → Privacy & Security → Accessibility
- **Input Monitoring** (for the global Esc hotkey) — same section

Enable your terminal (or whatever process is launching Python). Without
Accessibility, cursor/click events are silently dropped.

## Development inside Docker

Editing, running tests, and linting all work in a container; **only the
app itself must run on the host** (see next section for why).

```bash
docker compose up dev                 # runs the test suite
docker compose run --rm shell         # drop into a bash shell in the dev env
```

Or with VS Code / Cursor: "Reopen in Container" — the devcontainer config
installs all deps and runs tests automatically on first open.

## Why the app itself can't run in Docker on macOS

Docker Desktop for Mac runs containers inside a hidden Linux VM — your
Mac and the container are two different operating systems.

- **Webcam**: macOS doesn't pass the FaceTime camera through to guest
  VMs. There's no `/dev/video0` for the container to claim.
- **Mouse control**: we drive the cursor via Quartz `CGEvent` — a macOS
  host API that doesn't exist in a Linux container.
- **Overlay window**: the click-through NSWindow lives in the host
  WindowServer.

`./run.sh` on the host gets you a one-command launch that handles venv +
install + model fetch, so you never manage Python manually.

## Safety

- Esc quits instantly and releases any held mouse button.
- Tracking loss mid-drag cancels the drag at origin (folder returns).
- First test against `~/hand-organizer-sandbox/`, not your real Desktop.
