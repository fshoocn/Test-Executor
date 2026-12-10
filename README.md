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
