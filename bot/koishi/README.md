# OnionProtocol Koishi Development Workspace

This directory is the local development workspace for OnionProtocol Koishi
plugins.

## Requirements

- Node.js 18 or newer
- Corepack

This workspace uses Yarn 4 through Corepack.

## Install

```powershell
cd .\bot\koishi
corepack prepare yarn@4.9.2 --activate
corepack yarn install
```

## Check

```powershell
corepack yarn check
corepack yarn test
```

## Local Run

Use `dev-run.js` like a small local `main.py` for the plugin.

```powershell
corepack yarn dev -- op ping
corepack yarn dev -- op help
corepack yarn dev -- op guid com.example.mod
```

Development loop:

```text
1. Edit koishi-plugin-onion-protocol/lib/index.js
2. Run corepack yarn dev -- op ping
3. Run corepack yarn test
4. Run corepack yarn pack:plugin
5. Upload the package or plugin directory to Koishi on the NAS
```

## Local Koishi GUI

Start the local Koishi console:

```powershell
cd .\bot\koishi
corepack yarn gui
```

Then open:

```text
http://127.0.0.1:5140
```

You can also double-click:

```text
.\bot\koishi\start-koishi-gui.cmd
```

The local GUI uses:

- config: `.\bot\koishi\koishi.local.yml`
- database: `.\bot\koishi\data\local-koishi.db`
- plugin: `koishi-plugin-onion-protocol`
- test chat: Koishi console `Sandbox`
- console plugins: market, explorer, dataview, actions, analytics, insight,
  notifier, oobe, logger, status, config, sandbox
- basic plugins: admin, bind, commands, help, inspect, locales, rate-limit

In the Sandbox, send:

```text
op ping
op help
op guid com.example.mod
op ocr Missing zipmod: 42_hair
```

Stop it with `Ctrl+C` in the terminal window.

For screenshot OCR testing, send an image in Sandbox first, then send:

```text
op ocr
```

The plugin keeps the latest image from the same chat/user for 10 minutes.
OCR images are preprocessed with `sharp` before Tesseract runs. This improves
thin game UI screenshots such as white text with dark outlines. GUID candidates
may contain Chinese, Japanese kana/kanji, English letters, numbers, brackets,
underscores, dots, and hyphens.
For wide UAR screenshots, the plugin also crops the text-line band and builds a
white-text mask to reduce colorful UI background noise.

## Local Browser Connection

Bot 0.6.0 reads the fnOS browser's local Mod index instead of the retired cloud.

1. Install browser 0.13.22 or later and authorize the NAS Mod directory.
2. Open **Bot 接入**, enable it, save, and copy the generated Key.
3. Configure `browserBaseUrl` and `browserApiKey` in Koishi's onion-protocol plugin.
4. For Docker Koishi, use `http://<NAS-LAN-IP>:18888`, not container loopback.
5. Wait for the local catalog to finish, then run `op diag <guid>` and `op guid <guid>`.

GUID, migration GUID and Shader lookups, OCR result selection, and file sending
use only this browser. `cloudBaseUrl`, `memberKey`, and `deviceHash` are unused.
The existing local RapidOCR service remains available for screenshot recognition.

See the [Chinese browser setup guide](../browser-setup.md) for upgrade details.

## Pack Plugin

```powershell
corepack yarn pack:plugin
```

The package is created at:

```text
.\bot\koishi\koishi-plugin-onion-protocol\koishi-plugin-onion-protocol-<version>.tgz
```

## Install Into Koishi Docker

Upload the plugin directory or the tgz package to the Koishi data directory.

Recommended simple local-package install:

```bash
cd /koishi
yarn add koishi-plugin-onion-protocol@file:./external/onion-protocol
```

Recommended tgz install:

```bash
cd /koishi
yarn add koishi-plugin-onion-protocol@file:./external/packages/koishi-plugin-onion-protocol-<version>.tgz
```

Then restart Koishi and enable `onion-protocol` in the plugin list.

## Real Browser Integration Test

Build a native executable for the test host, then run from the browser project:

```powershell
python tests/bot_integration.py --binary native/bin/onionprotocol-browser-bot-test.exe --bot-workspace ./bot/koishi --ui
```

This starts a disposable browser service, creates synthetic local Mods, checks the
settings dialog, and verifies GUID/Shader/OCR downloads through the real Bot.
Omit `--ui` to run without Playwright.
