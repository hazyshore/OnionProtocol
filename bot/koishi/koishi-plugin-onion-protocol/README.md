# koishi-plugin-onion-protocol

OnionProtocol commands for Koishi. Version 0.6.0 queries and downloads directly from the fnOS browser; no cloud service or member key is used.

## Commands

- `op ping`
- `op help`
- `op guid <guid>`
- `op shader <name>`
- `op ocr [text/image-url]`
- `op coin`
- `op bank [in/out amount]`
- `op pay <user> <amount>`
- `op lottery [count]`
- `op lottery prob`
- `op shop`
- `op bag`
- `op bag detail <item>`
- `op use <item>`
- `op rank [type]`
- `op name <name>`
- `op send <id>`
- `op filetest [ext] [MB]`
- `op.ping`
- `op.help`
- `op.guid <guid>`
- `op.shader <name>`
- `op.ocr`
- `op.coin`
- `op.bank`
- `op.pay`
- `op.lottery`
- `op.lottery.prob`
- `op.shop`
- `op.bag`
- `op.bag detail <item>`
- `op.use <item>`
- `op.rank`
- `op.name`
- `op.send <id>`
- `op.filetest [ext] [MB]`

`op guid`, `op shader`, and `op ocr` query the browser local Mod index through
`POST /api/bot/resolve` when `browserBaseUrl` and `browserApiKey` are configured.
Primary GUIDs, migration GUIDs and manifest Shader names are supported.
Only indexed `.zipmod` / `.zip` archives with a readable `manifest.xml` are served.

Enable **Bot 接入** in browser 0.13.22 or later and save the generated Key in
Koishi. Set `browserBaseUrl` to `http://<NAS-LAN-IP>:18888` (the browser root URL,
without `/api/bot`) and `browserApiKey` to that independent Key. A Dockerized
Koishi must use the NAS LAN IP, since `127.0.0.1` points to its own container.

The old `cloudBaseUrl`, `memberKey`, and device binding are no longer used.
Browser setup steps are in the [Chinese deployment guide](../../browser-setup.md).

For screenshot OCR, send an image first, then send:

```text
op ocr
```

The plugin remembers the latest image for 10 minutes by default.
Images are preprocessed with `sharp` before Tesseract runs to improve thin game
UI screenshots. GUID candidates may contain Chinese, Japanese kana/kanji,
English letters, numbers, brackets, parentheses, underscores, dots, and hyphens.
For wide UAR screenshots, the plugin also crops the text-line band and builds a
white-text mask to reduce colorful UI background noise.

If OCR finds downloadable local entries, the result includes numbered items.
The same user can reply to that OCR result message with:

```text
下载 1
```

Any user in the same channel can reply within the pending download window.
During file delivery the bot sends progress messages for download start and
group-file upload start. The final reply says `已提交发送` because QQ may still
need a long time to display larger files after Koishi returns. Real QQ official
adapter tests have shown that a file may appear more than 10 minutes later.
If the QQ adapter returns `Internal Server Error`, the plugin reports it as a QQ
upload failure instead of treating every failure as a full group-file storage
error.

`op filetest` sends a small generated text file through Koishi `h.file()`.
`op filetest 6` sends a 6 MB generated `.bin` file. `op filetest zipmod 6`
sends a 6 MB generated `.zipmod` file with the filename preserved, which is
useful for checking whether QQ rejects a specific extension. Use it to verify
whether the current adapter can send files of the size and type you expect before
enabling group file delivery.
`op filetest zip realzip 6` sends a real stored-zip payload, and
`op filetest zip space 6` tests a filename containing spaces.

Downloads stream to a temporary file and verify the SHA256 returned by the
browser. Only same-origin `/api/bot/` download URLs are accepted; redirects are
rejected. Failed queries do not charge query currency.

## Config Highlights

- `browserBaseUrl`: root URL of the fnOS browser, such as `http://192.168.1.10:18888`.
- `browserApiKey`: independent Key generated in the browser's **Bot 接入** dialog.
- `requestTimeoutMs`: timeout for browser queries (default 10 seconds).
- `requestRetryCount`: retries for temporary local service errors.
- `downloadTimeoutMs`: download timeout (default 15 minutes).
- `preferIpv4`: prefer IPv4 for network requests; enabled by default.
- `ocrEngine`: `rapidocr`, `tesseract`, or `auto`.
- `ocrServiceUrl`: external RapidOCR service URL.
- `allowGroupFileSend`: enables group file sending after adapter testing.
- `sendFileMode`: `koishi-file` sends a file message. `url-only` is kept only
  for old config compatibility and will not output download URLs.
- `sentFileKeepMs`: how long a successfully sent downloaded file is kept in the
  temporary directory before cleanup. The default is 1 hour. This avoids
  deleting large files while the QQ official file pipeline is still processing
  delayed group-file display.
- `sendFilenameMode`: how downloaded Mod filenames are presented to QQ. The
  default `zip-for-zipmod` sends `.zipmod` files as `.zip` to avoid QQ official
  adapter upload failures caused by extension handling. Upload names are also
  sanitized to avoid spaces and special characters. If QQ returns `Internal
  Server Error`, the plugin automatically retries once with an ASCII `.bin`
  compatibility filename. If Koishi does not return a message ID for the first
  upload, the plugin also retries with the compatibility filename. These changes
  do not modify the downloaded file content.
- `enableMonetary`: charges query/download costs through `monetary`.
- `queryCost`: cost for `op guid`, `op shader`, and successful OCR queries.
- `downloadCost`: cost for each downloaded Mod file.
- `enableEconomy`: enables bank, transfer, and lottery commands.
- `economyAllowedChannelIds`: group/channel IDs where economy mini-game
  commands are allowed. Empty means all groups are allowed.
- `economyAllowedChannelHint`: group name shown when users run mini-game
  commands outside allowed groups.
- `economyDeniedMessage`: full prompt shown outside allowed mini-game groups.
- `economyTimezoneOffsetMinutes`: daily reset timezone offset. The default is
  `480` for UTC+8.
- `economyDailyResetHour`: daily reset hour in that timezone. The default is
  `0`, meaning midnight.
- `bankDailyInterestBps`: daily bank interest in basis points.
- `lotteryCost`: cost for one lottery draw.
- `lotteryDailyLimit`: max lottery draws per user per day.
- `lotteryMaxBatchCount`: max draws in one lottery command.
- `lotteryPrizes[].probability`: probability percentage. Values are normalized when
  the total is not exactly 100.
- `lotteryDynamicWeightEnabled`: adjusts hidden lottery weights from recent
  personal lottery profit or loss.
- `shopEnabled`: enables shop, bag, item use, and rankings.
- `shopItems`: configurable shop items. Effects are fixed by item ID.
- `lotteryLuckyWinMultiplier`: lucky charm win-prize weight multiplier.
- `rankLimit`: max rows shown in rankings.

## Economy Commands

The economy system uses `koishi-plugin-monetary` as the wallet. Bank balances
are stored in this plugin's own database table.

All user-entered money amounts must be standalone positive integers. Inputs such
as `--123`, `-666abc`, `10.5`, `0`, and `0.00` are rejected instead of being
silently truncated.

If `economyAllowedChannelIds` is configured, most economy mini-game commands
only work in those groups. `op coin`, `op bank`, `op sign`, and `op rank`
remain available in every group.

- `op coin`: show wallet balance.
- `op bank`: show wallet, bank balance, and daily interest rate.
- `op bank in 100` / `存钱 100`: deposit 100 currency into the bank.
- `op bank out 100` / `取钱 100`: withdraw 100 currency from the bank.
- `op pay @user 100`: transfer 100 currency to another user.
- `op sign` / `签到`: daily check-in, default 100-150 currency. Check-in
  income repays loan debt first. If the user has bound a Mguawu account and
  `mguawuSignWithLocalSign` is enabled, this also runs the website check-in.
- `op loan` / `op loan 50`: view or borrow currency.
- `op repay 20`: repay loan debt.
- `op lottery`: spend onion coins for one fixed-prize lottery draw.
- `op lottery 10` / `op lottery 100`: multi-draw lottery with fixed miss rate
  and pity support. The maximum is controlled by `lotteryMaxBatchCount`.
- `op lottery prob` / `op 抽奖概率`: show prize probability, pity probability,
  and reward table from the current config.
- `op shop` / `op 商店`: show shop items.
- `op shop buy lucky_charm` / `op 购买 lucky_charm`: buy an item.
- `op bag` / `op 背包`: show inventory.
- `op bag detail lucky_charm`: show one item usage, source, and current count.
- `op use lucky_charm` / `op 使用 lucky_charm`: use an item.
- `op rank coin` / `op 排行榜 coin`: show rankings. Types: `coin`, `bank`,
  `sign`, `lottery`, `rare`, `spend`.
  Ranking names use the manually set display name, then `deerpipe.username`
  matched by the official QQ adapter user ID. For old records, the plugin also
  tries Koishi `binding` to map internal UID back to the adapter user ID. Then
  it falls back to Koishi `user.name` and finally the numeric user ID.
- `op name 群友昵称` / `op 昵称 群友昵称`: set your ranking display name.
  This manual name is kept before automatically cached names. Use
  `op name clear` to clear it.

Default shop item IDs:

- `lottery_ticket`: free one draw.
- `ten_lottery_ticket`: free ten draws.
- `lucky_charm`: boosts win-prize weights for the next lottery command.
- `download_coupon`: automatically waives one Mod download cost.
- `small_coin_pack`: grants 80-120 onion coins.
- `medium_coin_pack`: grants 250-400 onion coins.
- `lottery_bundle`: grants `lottery_ticket x3`.
- `download_bundle`: grants `download_coupon x2`.
- `lucky_bundle`: grants `lucky_charm x2`.
- `mystery_box`: grants a random supply reward.

`op bag` groups items by usage and shows each item's ID, count, purpose, and
use command. `op bag detail <item>` shows extra state, such as pending lucky
charm draws or automatic download-coupon behavior.

## Mguawu Website Check-In

This feature binds accounts, signs in, and exchanges onion coins for points on
the mguawu.org WordPress/Zibll website through the
separate `mguawu-koishi-bridge` WordPress plugin. It does not store user
cookies in Koishi.

Koishi config:

- `mguawuEnabled`: enable website check-in commands.
- `mguawuApiBaseUrl`: WordPress site URL, for example `https://mguawu.org`.
- `mguawuApiSecret`: API Secret shown in the WordPress bridge plugin settings.
- `mguawuTimeoutMs`: request timeout.
- `mguawuSignWithLocalSign`: when enabled, `op sign` also signs in on the
  bound Mguawu website account. Default is `true`.
- `mguawuExchangeSinglePointLimit`: maximum website points per exchange. Default
  is `5`; `0` disables this limit.
- `mguawuExchangeDailyPointLimit`: maximum website points per user per day.
  Default is `5`; `0` disables this limit.
- `mguawuExchangeMonthlyPointLimit`: maximum website points per user per month.
  Default is `50`; `0` disables this limit.

User commands:

- `op mguawu`: show binding status.
- `op mguawu bind <code>`: bind a website account with a code generated from
  `[mguawu_qq_bind]`.
- `op mguawu sign`: run the website check-in.
- `op mguawu exchange 1000`: spend onion coins for website points. The fixed
  rate is 1000 onion coins for 1 website point, and the amount must be a
  multiple of 1000. By default each user can exchange at most 5 website points
  per day and 50 website points per month.
- `op mguawu status`: show website check-in status.
- `op mguawu unbind`: remove the binding.

Chinese shortcuts are also supported: `op 麻瓜屋`, `op 麻瓜屋绑定 <code>`,
`op 麻瓜屋签到`, and `op 麻瓜屋兑换 1000`.

When `mguawuSignWithLocalSign` is enabled, bound users can simply run `op sign`.
The bot first settles the local onion-coin check-in, then appends the Mguawu
website check-in result. Unbound users only receive the local check-in reply.

Exchange requests use a persistent bot-side record and an idempotent request ID.
Definitive website failures are refunded automatically; ambiguous network
responses are resumed before any new exchange so the bot does not charge twice.
If Koishi's HTTP transport fails without receiving an HTTP response, the plugin
automatically retries the same idempotent request through a fresh IPv4 HTTP(S)
connection. Pending replies include the request ID and both transport errors.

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
