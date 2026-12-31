<p align="center"><img src="frontend/assets/onion.png" width="68" height="68" alt=""></p>

<h1 align="center">OnionProtocol · All-in-One Koikatsu Toolkit</h1>

<p align="center">
  <a href="README.md">简体中文</a> · <strong>English</strong> · <a href="README.ja-JP.md">日本語</a> · <a href="README.ko-KR.md">한국어</a> · <a href="README.zh-TW.md">繁體中文</a> · <a href="README.ru-RU.md">Русский</a>
</p>

**OnionProtocol (洋葱协议) is a Koikatsu card manager and missing mods checker for Windows x64.** Browse character, outfit and Studio scene cards from Koikatsu / Koikatu (KK), Koikatsu Party and Koikatsu Sunshine (KKS). Check a card’s ZipMod dependencies before importing it, or try on an outfit in the 3D viewer without starting the game.

**[V3.0.0-pre.4 preview](https://github.com/hazyshore/OnionProtocol/releases/tag/v3.0.0-pre.4)** · [Installer EXE](https://github.com/hazyshore/OnionProtocol/releases/download/v3.0.0-pre.4/OnionProtocol.V3.Setup-3.0.0-pre.4.exe) · [Portable ZIP](https://github.com/hazyshore/OnionProtocol/releases/download/v3.0.0-pre.4/OnionProtocol.V3.0.0-pre.4-win-x64.zip) · [SHA-256](https://github.com/hazyshore/OnionProtocol/releases/download/v3.0.0-pre.4/SHA256SUMS.txt)<br>
[V2.3.0 stable](https://github.com/hazyshore/OnionProtocol/releases/tag/v2.3.0) · [All releases](https://github.com/hazyshore/OnionProtocol/releases) · [Report an issue](https://github.com/hazyshore/OnionProtocol/issues/new/choose)

Pre.4 is unsigned and requires the Microsoft Edge WebView2 Runtime. For the portable build, extract the entire ZIP into a new folder and run `OnionProtocol.V3.exe`. Keep `tools` and `unity-preview` beside it. Both V3 builds use the same local settings. GitHub’s **Source code** archives are for developers.

[![Card browser with game filters, folders, ratings and character thumbnails](resources/readme/onionprotocol-v3-card-browser.png)](resources/readme/onionprotocol-v3-card-browser.png?raw=true)

## Start with one character card

1. Open Settings and select the game’s root folder, the one containing the game executable and `UserData`. Add any external Mod folders you want to search.
2. In **Mod repository**, choose **Build Global Index**. A Mod in an external folder can be available to copy even when the game cannot load it yet.
3. In **Card Browser**, choose **Add Card Folder**. Filter by game or card type, then open a card to check its required Mods. You can tag, rate and compare cards without moving the files.

## How do I find missing mods in Koikatsu?

Add a PNG or a folder to **Missing Mod Completion** and select **Check cards**. Look for **Available in repository**. Review the GUID, version and destination before choosing **Complete from local repository**. Run the check again and export the remaining missing GUIDs if needed.

Local checks use your own index. Optional cloud downloads require an enabled membership key, available quota and a matching file in the service. A second copy of a GUID can indicate a version conflict.

## What else can I do?

| Task | Where to start |
| --- | --- |
| [Preview a character](resources/readme/onionprotocol-v3-outfit-preview.png) | The complete V3 build uses local game assets. Drop an outfit card onto the model, adjust lighting or play an MMD motion. |
| [Edit a card](resources/readme/onionprotocol-v3-card-editor.png) | Save profile edits as a new PNG. Use batch conversion to keep KK/KKS originals. Single-card conversion overwrites the current card after creating a backup. |
| [Extract characters from a Studio scene](resources/readme/onionprotocol-v3-scene-characters.png) | Open the scene PNG, select the embedded characters and save them to a separate folder. Check the extracted cards for dependencies. |
| [Organize ZipMods](resources/readme/onionprotocol-v3-mod-library.png) | Search by GUID or author, compare duplicate versions and review unused files before archiving them. |
| Manage BepInEx plugins | Inspect version and dependency information. Only enable plugins you trust, as they run with your account’s permissions. |

**Can I preview a KK card with only KKS installed?** Yes. `KK → KKS` means the viewer is using KKS assets. Preview does not rewrite the original PNG. Missing Mods, shaders or plugins can affect the result. The package includes no games, cards, Mods or game plugins.

## Build and contribute

On Windows x64, install Go 1.24.6 or newer and WebView2. Close any running V3 instance and run `Start-V3-Preview.cmd` from the repository root. The full Unity viewer requires a [separate build](README.md#build). The main branch can contain features added after Pre.4, including the card network that links cards through shared Mods.

[Contributing](CONTRIBUTING.md) · [Code of conduct](CODE_OF_CONDUCT.md) · [Chinese manual](README.md#features)

Original desktop code and documentation are source-available under [MITNC-1.1](LICENSE). Components with separate notices retain their own licenses.
