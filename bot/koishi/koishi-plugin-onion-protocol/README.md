# koishi-plugin-onion-protocol

OnionProtocol commands for Koishi.

## Commands

- `op ping`
- `op help`
- `op guid <guid>`
- `op shader <name>`
- `op ocr [text/image-url]`
- `op send <id>`
- `op filetest`
- `op.ping`
- `op.help`
- `op.guid <guid>`
- `op.shader <name>`
- `op.ocr`
- `op.send <id>`
- `op.filetest`

`op guid`, `op shader`, and `op ocr` query the OnionProtocol cloud `/resolve`
API when `cloudBaseUrl` and `memberKey` are configured.

For screenshot OCR, send an image first, then send:

```text
op ocr
```

The plugin remembers the latest image for 10 minutes by default.
Images are preprocessed with `sharp` before Tesseract runs to improve thin game
UI screenshots. GUID candidates may contain Chinese, Japanese kana/kanji,
English letters, numbers, brackets, underscores, dots, and hyphens.
For wide UAR screenshots, the plugin also crops the text-line band and builds a
white-text mask to reduce colorful UI background noise.

If OCR finds downloadable cloud entries, the result includes numbered items.
The same user can reply to that OCR result message with:

```text
下载 1
```

Only the user who started the OCR query can trigger that pending download in the
same channel. Other users replying to the result will be ignored.

`op filetest` sends a small generated text file through Koishi `h.file()`. Use
it to verify whether the current adapter can send files before enabling group
file delivery.

## Config Highlights

- `cloudBaseUrl`: OnionProtocol cloud API base URL.
- `memberKey`: member key for cloud query and download requests.
- `ocrEngine`: `rapidocr`, `tesseract`, or `auto`.
- `ocrServiceUrl`: external RapidOCR service URL.
- `allowGroupFileSend`: enables group file sending after adapter testing.
- `sendFileMode`: `koishi-file` sends a file message, `url-only` only replies a
  download URL.
- `enableMonetary`: charges query/download costs through `monetary`.
- `queryCost`: cost for `op guid`, `op shader`, and successful OCR queries.
- `downloadCost`: cost for each downloaded Mod file.

## Permissions

Default public command authority is `0`, so users that are not yet recorded in
the Koishi database can still use read-only commands.

Default admin command authority is `3`.

## Local Pack

From this directory:

```powershell
npm pack
```

This creates:

```text
koishi-plugin-onion-protocol-<version>.tgz
```

## Install In Koishi Docker

Koishi Docker uses a Yarn workspace under `/koishi`. Prefer installing local
plugins with Yarn instead of mixing in `npm install`.

Upload the tgz file to the Koishi data directory on the NAS, for example:

```text
/vol4/docker/koishi/data/external/packages/koishi-plugin-onion-protocol-<version>.tgz
```

Then run inside the Koishi container:

```bash
cd /koishi
yarn add koishi-plugin-onion-protocol@file:./external/packages/koishi-plugin-onion-protocol-<version>.tgz
```

Restart Koishi, then enable `onion-protocol` in the plugin list.

If Koishi does not show the plugin, open `/koishi/koishi.yml` and add it under
`plugins`, then restart Koishi:

```yaml
plugins:
  onion-protocol: {}
```

## First Test

In QQ:

```text
op ping
```

Expected reply:

```text
OnionProtocol 机器人在线
```
