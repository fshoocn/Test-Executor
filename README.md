# Test Executor app

## Run the app

### uv

Run as a desktop app:

```bash
uv run flet run -r
```

Run as a web app:

```bash
uv run flet run --web -r
```

For more details on running the app, refer to the [Getting Started Guide](https://flet.dev/docs/).

## Rig setup (CANoe)

CANoe tasks need a Windows rig with Vector CANoe installed.

### Packaged app (recommended)

```bash
flet build windows -v --python-version 3.14
```

The build leaves a self-contained folder in `build\windows`. It bundles its own Python runtime and dependencies (including pywin32 and the vendored py-canoe), so rigs need no Python or uv installation. `--python-version` fixes the bundled runtime instead of relying on Flet's default. Copy the whole folder to each rig.

### Run from source

Requires uv. Any Python `>=3.10` works, so rigs do not need a specific version:

```bash
uv sync --locked
uv run python scripts/canoe_selfcheck.py
```

The self-check verifies Python, pywin32, the bundled py-canoe (`src/_vendor/py_canoe`) and the CANoe COM registration.

### CANoe session safety

- **"CANoe is already running" is detected without launching CANoe** (running-object lookup + process scan). The COM probe used by py_canoe can silently *start* CANoe (which auto-restores the last project) and is never used as the "is running" signal.
- **Parsing a `.cfg` never modifies the project file**: it is opened with `auto_save=False`, and on exit the modified flag is cleared without saving — the `.cfg` on disk is never written back.
- **After a parse finishes (successfully or not), CANoe is closed** so no project is left open — including when the app attached to an already-running CANoe that had the target project loaded. With no CANoe running, parse opens the project, reads it and closes CANoe.
- If CANoe is running with a *different* project, parsing aborts with a message (close CANoe first, or open the target project in CANoe) instead of replacing the open project.
- CANoe **tasks** refuse to start while CANoe is running (the run needs exclusive control): close CANoe first. The app only force-closes CANoe sessions it opened itself.
- After quitting CANoe, the app **waits until the CANoe process has fully exited** before handing over to the next task, so a following pytest task (which drives its own CANoe) never hits a dying COM instance.

## Runtime behavior

- **pytest custom options** (declared via `pytest_addoption` in the script's `conftest.py`) are parsed when the script is imported and stored with it — editing a task can pick them immediately, no separate "discover options" step. Re-importing a script refreshes them.
- **Single instance**: only one executor instance may run at a time (a second launch is refused with a message). Inside one instance only one plan run can be active; starting a new run while one is active is rejected at the service layer. The lock uses a Windows named mutex when pywin32 is available and falls back to a lock file otherwise; a broken lock backend never blocks startup.
- Task names must be unique (plans reference tasks by name). Renaming a task updates plan references automatically; deleting a task removes it from referencing plans after confirmation. Notify channel names follow the same rules, and renaming/deleting a script updates referencing tasks.
- Each task has an optional execution timeout (per-task setting on the task page; blank = unlimited). A hung pytest run is terminated when the limit is hit instead of blocking the plan forever.
- A pytest task **passes only when at least one case actually passes**: an all-skipped run (e.g. cases skipping themselves because of missing rights) is reported as **failed** with the skip reason, never a silent green.
- **Administrator rights are granted once at startup**: the app asks for elevation via a single UAC prompt when launched; all python test scripts then run elevated automatically — no prompts appear during unattended test runs. Declining UAC keeps the app running without elevation (admin-requiring cases will skip).
- The test page has a **Stop** button while a plan is running: the current task is terminated and remaining tasks are marked cancelled.
- Feishu webhook URLs are stored encrypted (Windows DPAPI, current user) in `src/data/notifications.json`.
- Data files under `src/data/` are written atomically (temp file + replace); a crash mid-save never leaves a half-written archive.

## Build the app

### Android

```bash
flet build apk -v
```

For more details on building and signing `.apk` or `.aab`, refer to the [Android Packaging Guide](https://flet.dev/docs/publish/android/).

### iOS

```bash
flet build ipa -v
```

For more details on building and signing `.ipa`, refer to the [iOS Packaging Guide](https://flet.dev/docs/publish/ios/).

### macOS

```bash
flet build macos -v
```

For more details on building macOS package, refer to the [macOS Packaging Guide](https://flet.dev/docs/publish/macos/).

### Linux

```bash
flet build linux -v
```

For more details on building Linux package, refer to the [Linux Packaging Guide](https://flet.dev/docs/publish/linux/).

### Windows

```bash
flet build windows -v
```

For more details on building Windows package, refer to the [Windows Packaging Guide](https://flet.dev/docs/publish/windows/).

### Web

```bash
flet build web -v
```

For more details on building Web app, refer to the [Web Packaging Guide](https://flet.dev/docs/publish/web/).
