# Changelog

This file lists the changes users will notice in each Agent Switcher release.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.7.0] - 2026-12-09

### Added

- Choose **Continue with ChatGPT** when adding an account to connect Agent Switcher through OpenAI's sign-in flow. Browser login and Device code remain available.
- Select connected accounts from the app, tray, or quick switch. Expand a connected account to test it, reconnect, or open ChatGPT usage settings.
- Run Codex with a connected account using `asw run`. The command uses that account's ChatGPT plan and renews its credentials as needed.

### Compatibility

- Native Codex login continues to handle the VS Code and ChatGPT Desktop account switch and in-app quota counters. For connected accounts, quota controls are available in ChatGPT settings.

## [1.6.3] - 2026-11-03

### Fixed

- Restore HTTPS requests in Linux standalone builds by bundling the OpenSSL libraries required by Python's SSL module.
- Build Linux releases on Ubuntu 24.04 and verify SSL initialization in both standalone release binaries.

## [1.6.2] - 2026-11-03

### Fixed

- Restart the running ChatGPT desktop app after a Codex account switch on Linux and Windows; leave it closed when it was not running.
- Keep the Windows update helper from terminating the running app while waiting for it to exit.
- Sync the replacement executable through a writable file handle, avoiding Windows `Bad file descriptor` errors.
- Start update helpers and replacement apps with independent PyInstaller environments and valid standard handles, so the app reopens after installation.
- Restart Agent Switcher reliably after a language change in standalone builds.

## [1.6.0] - 2026-11-01

### Added

- Offer to install the official standalone Codex CLI for the current user when it is missing, without bundling Node.js or Codex into Agent Switcher.
- Add a per-user Windows installer and a Linux `.deb` package with application-menu shortcuts, uninstall metadata, and a native app icon.
- Install a bundled VS Code bridge from the GUI and apply account switches to active Codex extensions by restarting the extension host once per switch.
- Show client refresh acknowledgements with `asw clients`; allow a one-switch opt-out with `asw switch <name> --no-refresh-vscode`.

### Changed

- Recognize the official standalone Codex installation directory on Windows.
- Keep portable Windows and Linux downloads alongside the new installers.

## [1.5.3] - 2026-08-22

### Fixed

- Restore Continue and Cancel actions to the changed-IP warning and add a persistent option to disable future warnings.
- Read live credentials when checking usage for the active account so refreshed Codex tokens do not produce stale-profile HTTP 401 errors.

## [1.5.2] - 2026-08-22

### Fixed

- Remember previously acknowledged IP fingerprints so rotating proxies do not repeat the same warning.
- Make the changed-IP notice a single acknowledgement instead of a repeating cancel/continue prompt.

## [1.5.1] - 2026-08-22

### Fixed

- Let sign-in, usage checks, and account switching continue when the public-IP service is unavailable.
- Show one warning per accepted IP change instead of repeating it for every account check.

## [1.5.0] - 2026-08-12

### Added

- Add automatic and manual update checks with SHA-256 verification, in-place installation, and restart.
- Add per-account IP Guard checks before OpenAI sign-in, usage refreshes, and account switching without storing raw IP addresses.
- Add the launch-time local-privacy notice, configurable global quick-switch hotkey, smarter account selection, proxy retries, and expanded Codex CLI discovery.

### Changed

- Redesign the main interface, dialogs, and Settings with clearer sections and concise safety warnings.
- Reduce the Linux standalone download by more than 50% compared with v0.2.1 while retaining tested Qt functionality.

### Fixed

- Add the discovered NVM Codex directory to the login subprocess `PATH`, so Linux desktop launches can resolve the matching `node` runtime instead of failing with `/usr/bin/env: 'node': No such file or directory`.
- Force file-based Codex credentials for reliable account switching and improve browser/device authorization parsing.

## [0.3.0] - 2026-08-12

### Added

- Retry temporary network and proxy failures before reporting quota or token-refresh errors.
- Search common desktop and Node installation paths when a GUI launch cannot find the Codex CLI.
- Show a privacy notice explaining that saved login data stays local until the user explicitly hides it.
- Check GitHub for updates and securely download, verify, replace, and restart standalone releases.
- Add a lightweight per-account IP Guard that checks the public route before OpenAI sign-in, usage checks, and account switching without storing raw IP addresses.

### Changed

- Use a fixed, screen-safe main-window size and a consistent themed confirmation dialog.
- Organize Settings into separate appearance, network, quota, and quick-switch cards.
- Make the Linux standalone release more than 50% smaller than v0.2.1 by using a tested minimal Qt runtime, one icon family, system libraries, and stripped symbols.

### Fixed

- Force Codex to use file-based credentials so account switching is recognized on Windows.
- Prefer the actual device-authorization URL printed by Codex and decode escaped links correctly.
- Detect asynchronous global-hotkey registration failures and show the quick switch as an independent popup.
- Refresh incomplete quota samples before Smart Pick chooses an account.
- Replace raw process IDs and executable paths in the switch warning with concise guidance.

## [0.2.1] - 2026-08-05

### Fixed

- Agent Switcher no longer checks account usage immediately when the app opens.
- You now have time to choose a direct connection or configure an HTTP proxy before the first usage request.

### Documentation

- Added public screenshots of the main account list and expanded quota details.
- Clarified that the current release supports OpenAI Codex accounts only.

## [0.2.0] - 2026-08-05

### Added

- Choose between a direct connection and a custom HTTP proxy in Settings.
- Use the selected proxy for sign-in, quota checks, token updates, and CLI requests.
- Keep the proxy choice after closing and reopening the app.

## [0.1.1] - 2026-08-05

### Fixed

- Fixed the Windows app failing to open with a missing `termios` error.

## [0.1.0] - 2026-08-04

### Added

- Save, rename, remove, and safely switch between multiple Codex accounts.
- Sign in through the browser or with a one-time device code.
- Restore the previous account when a new sign-in is cancelled or fails.
- View five-hour and weekly remaining quota, reset times, and recent trends.
- Refresh quota in the background and receive low-quota notifications.
- Let Smart Pick choose another account with the most useful remaining quota.
- Switch quickly from the system tray or with a configurable global shortcut.
- Use Offline mode and the network transparency panel to control and review requests.
- Choose Dark, Light, or System theme and use the English or Persian interface.
- Use the `asw` CLI with regular or JSON output.
- Download standalone builds for Linux and Windows.
