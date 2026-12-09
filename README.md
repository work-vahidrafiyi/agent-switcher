🇬🇧 English | [🇮🇷 فارسی](README.fa.md)

# Agent Switcher 🔄

**Keep all your Codex accounts in one place, check their remaining quota, and switch between them in seconds.**

> 📌 **Current provider support:** Agent Switcher currently works with **OpenAI Codex only**. Support for other coding agents is planned for future releases.

## Why Agent Switcher? 🤔

Many Codex users have more than one account: a personal account, a work account, a client account, or a separate account for another project. Signing out, signing back in, and remembering which account still has quota quickly becomes frustrating.

There is also a hidden problem. Signing out of Codex can invalidate the saved login, and Codex may update its login information in the background. That means a simple "copy the login file" solution can stop working when you need it most.

Agent Switcher takes care of this automatically. Before changing accounts or starting a new login, it safely saves the latest state of the current account. If a login is cancelled or fails, your previous account is restored exactly as it was. You just pick an account and continue working. ✨

> 🔐 Saved accounts contain private login information. Never share or commit those files.

## Features 🚀

### 👤 Account management

- ✅ Add accounts with browser sign-in
- ✅ Add accounts with a one-time device code
- ✅ Switch accounts with one click
- ✅ Rename and remove saved accounts
- ✅ See account email, plan, and last refresh time
- ✅ Restore the previous account after a failed or cancelled login
- ✅ Warn when Codex is still running during a switch
- ✅ View recent account-switch history

### 📊 Usage and quota

- ✅ Five-hour remaining quota
- ✅ Weekly remaining quota
- ✅ Color-coded progress bars
- ✅ Reset time and last-check time
- ✅ Small usage-history charts
- ✅ Refresh one account or all accounts
- ✅ Automatic background refresh every 15 minutes
- ✅ Smooth background checks without freezing the app
- ✅ Keeps inactive accounts signed in during quota checks
- ✅ Low-quota tray notifications
- ✅ Friendly "usage unavailable" state when a check fails
- ✅ Automatic retries for temporary connection and proxy failures

### 🧠 Smart Pick

- ✅ Finds the account with the most useful remaining quota
- ✅ Checks both five-hour and weekly limits
- ✅ Uses recent saved results to avoid unnecessary requests
- ✅ Refreshes old results before choosing
- ✅ Refreshes incomplete or failed results before choosing
- ✅ Never guesses when no reliable data is available

### 🖥️ Desktop and tray

- ✅ One desktop app for Linux and Windows
- ✅ Quick switching from the system tray
- ✅ Active account and remaining quota in the tray tooltip
- ✅ Closing the window keeps the app in the tray
- ✅ Explicit Quit action in the tray menu
- ✅ Configurable system-wide keyboard shortcut
- ✅ Small quick-switch popup near the tray
- ✅ Graceful tray fallback when a global hotkey is unavailable
- ✅ In-app update checks with verified download, automatic install, and restart for standalone releases

> ℹ️ The keyboard shortcut works best on Windows and X11 Linux. Wayland may block it, but tray switching still works.

### 🛡️ Privacy and control

- ✅ Offline mode for disabling all quota checks
- ✅ Direct connection or custom HTTP proxy for app requests
- ✅ No automatic account request when the app first opens, so you can configure the proxy first
- ✅ Login and account switching still work in offline mode
- ✅ Network transparency panel
- ✅ Clear list of sign-in, quota-check, and account-update requests
- ✅ Local activity log with automatic size limits
- ✅ API-key accounts are skipped during quota checks
- ✅ IP Guard checks the public route before sign-in, usage checks, and account switching
- ✅ Per-account IP fingerprints stay local; raw public IP addresses are never saved
- ✅ A new IP warns once before an OpenAI request; previously seen IP fingerprints remain trusted across rotating proxy routes
- ✅ If the public-IP service is blocked or unavailable, the requested operation continues without the IP check

IP Guard uses a small public-IP lookup through the same direct or proxy route as Agent Switcher's OpenAI requests. Keyed fingerprints are stored locally without raw IP addresses, and previously acknowledged fingerprints remain trusted so rotating proxies do not repeat the same warning. The updater's GitHub traffic is not treated as account activity. Browser sign-in itself runs in your browser, so its route can differ from the Codex CLI route and cannot be enforced by Agent Switcher.

### 🎨 Personalization and accessibility

- ✅ Dark theme
- ✅ Light theme
- ✅ Automatic system theme
- ✅ English interface
- ✅ Persian interface with right-to-left layout
- ✅ Bundled Vazirmatn font for Persian
- ✅ First-run onboarding
- ✅ Replayable onboarding and contextual help

### ⌨️ CLI

- ✅ Short `asw` command
- ✅ List, switch, add, rename, remove, and inspect accounts
- ✅ Optional quota details with `asw list --details`
- ✅ JSON output for scripts with `--json`
- ✅ Launch the GUI with `asw gui`

## Screenshots 📸

![Agent Switcher main window](docs/screenshot-main.png)

![Expanded account usage details](docs/screenshot-usage.png)

## Installation 📦

Agent Switcher currently supports **Linux and Windows**. macOS has not been built or tested and is not supported yet.

The Codex CLI is required only when adding an account. If it is missing, Agent Switcher offers to download and run OpenAI's official standalone installer for the current user. This does not require Node.js or administrator access, and Codex is not bundled into the Agent Switcher download.

Agent Switcher sets `cli_auth_credentials_store = "file"` in Codex's `config.toml`. This is required because switching works by safely replacing `auth.json`; OS-keyring credentials would otherwise override the selected account, especially on Windows.

### Install with pipx

From a checkout of this repository:

```shell
pipx install .
asw --version
asw gui
```

`pipx` is recommended because it keeps Agent Switcher and its dependencies separate from the rest of your Python environment.

### Install with pip

Linux:

```shell
python3 -m venv .venv
source .venv/bin/activate
python -m pip install .
asw gui
```

Windows PowerShell:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install .
asw gui
```

### Install the desktop app

Open [GitHub Releases](../../releases/latest) and download the installer for your system. Install with `pipx` or `pip` when you also need the `asw` CLI.

Linux x86_64:

```shell
sudo apt install ./agent-switcher-linux-x86_64.deb
```

The Debian package lets `apt` install the required Linux runtime library automatically.

Windows x86_64:

1. Download `agent-switcher-setup-windows-x86_64.exe`.
2. Run the per-user installer. It adds Start Menu and uninstall entries without requesting administrator access.

Portable downloads remain available as `agent-switcher-windows-x86_64.exe` and `agent-switcher-linux-x86_64.tar.gz`.

### Windows trust and SmartScreen

The Windows downloads are unsigned, so SmartScreen may show an unknown-publisher warning. A trusted code-signing certificate would be needed to identify the publisher; the installer and icon alone do not remove that warning.

## Quick start ⚡

See your saved accounts:

```shell
asw list
```

Switch accounts:

```shell
asw switch <name>
```

Open the GUI:

```shell
asw gui
```

After opening the GUI, you can close the main window and keep Agent Switcher ready in the system tray.

### Sign in with ChatGPT

In **Add account**, choose **ChatGPT**, then **Continue with ChatGPT**. Approve
the connection in your browser. Expand the saved account to test a short
request using your plan, reconnect, or manage usage in ChatGPT.

```shell
asw add work --method chatgpt
asw run work
asw reconnect work
```

Selecting a connected account makes it the default for `asw run`. This command
uses a recent Codex CLI with command-backed provider authentication. Browser and
Device code accounts continue to apply to the standard Codex CLI, VS Code, and
ChatGPT Desktop. Numeric quota checks and Smart pick use those native accounts.

### Running clients after a switch

The GUI attempts to install its bundled VS Code bridge locally when it opens; no
Node.js or network download is needed. The bridge needs one VS Code extension-host
restart after its first installation. Switching native Codex accounts sends a small
notification. If Codex is active in VS Code, the bridge restarts the extension
host once to make Codex read the selected account. The GUI warns when it detects
a running Codex process. Editor windows stay
open, but all extensions reload and an active Codex turn can be interrupted.
If Codex is not running, the next launch reads the new account without a restart.

The CLI also requests VS Code refresh by default. Use
`asw switch <name> --no-refresh-vscode` to skip it for one switch.
If the ChatGPT desktop app is running, Agent Switcher restarts it after the
account switch on Linux and Windows. Use `asw switch <name> --no-restart-chatgpt`
to leave it open for one switch. This interrupts active work in that app.
`asw bridge install` installs the bundled bridge,
and `asw clients --json` shows refresh acknowledgements and the desktop restart result. A custom `CODEX_HOME`
must also be set as `agentSwitcher.codexHome` in VS Code.

Existing terminal Codex sessions are not refreshed automatically and may retain
their previous in-memory account. The desktop restart does not change the
ChatGPT app's own sign-in; it makes its Codex process start again after the switch.

## Coming soon 🛠️

These features are planned, but **are not included in the current release**:

- 🔜 Secure account storage with the operating system keyring
- 🔜 VS Code account switching without restarting extensions
- 🔜 Claude Code account support
- 🔜 A separate `CODEX_HOME` for every account

## Responsible use 🤝

Agent Switcher is for managing separate accounts, such as personal and work accounts. It is not intended to bypass a provider's rate limits. Users are responsible for following OpenAI's terms of service.

## Contributing 🛠️

Issues, focused pull requests, tests, documentation improvements, and Linux or Windows verification are welcome. Please never include real login files or tokens in an issue or commit.

## License 📄

Agent Switcher is released under the [MIT License](LICENSE).
