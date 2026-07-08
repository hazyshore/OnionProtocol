# koishi-plugin-onion-protocol

OnionProtocol commands for Koishi.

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
- `op use <item>`
- `op rank [type]`
- `op name <name>`
- `op send <id>`
- `op filetest`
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
- `op.use <item>`
- `op.rank`
- `op.name`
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
English letters, numbers, brackets, parentheses, underscores, dots, and hyphens.
For wide UAR screenshots, the plugin also crops the text-line band and builds a
white-text mask to reduce colorful UI background noise.

If OCR finds downloadable cloud entries, the result includes numbered items.
The same user can reply to that OCR result message with:

```text
下载 1
```

Any user in the same channel can reply within the pending download window.

`op filetest` sends a small generated text file through Koishi `h.file()`. Use
it to verify whether the current adapter can send files before enabling group
file delivery.

## Config Highlights

- `cloudBaseUrl`: OnionProtocol cloud API base URL.
- `memberKey`: member key for cloud query and download requests.
- `requestRetryCount`: retry count for temporary cloud request failures.
- `ocrEngine`: `rapidocr`, `tesseract`, or `auto`.
- `ocrServiceUrl`: external RapidOCR service URL.
- `allowGroupFileSend`: enables group file sending after adapter testing.
- `sendFileMode`: `koishi-file` sends a file message. `url-only` is kept only
  for old config compatibility and will not output download URLs.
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

If `economyAllowedChannelIds` is configured, most economy mini-game commands
only work in those groups. `op sign` and `op rank` remain available in every
group.

- `op coin`: show wallet balance.
- `op bank`: show wallet, bank balance, and daily interest rate.
- `op bank in 100` / `存钱 100`: deposit 100 currency into the bank.
- `op bank out 100` / `取钱 100`: withdraw 100 currency from the bank.
- `op pay @user 100`: transfer 100 currency to another user.
- `op sign` / `签到`: daily check-in, default 100-150 currency. Check-in
  income repays loan debt first.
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

## Mguawu Website Check-In

This feature signs in to the mguawu.org WordPress/Zibll website through the
separate `mguawu-koishi-bridge` WordPress plugin. It does not store user
cookies in Koishi.

Koishi config:

- `mguawuEnabled`: enable website check-in commands.
- `mguawuApiBaseUrl`: WordPress site URL, for example `https://mguawu.org`.
- `mguawuApiSecret`: API Secret shown in the WordPress bridge plugin settings.
- `mguawuTimeoutMs`: request timeout.

User commands:

- `op mguawu`: show binding status.
- `op mguawu bind <code>`: bind a website account with a code generated from
  `[mguawu_qq_bind]`.
- `op mguawu sign`: run the website check-in.
- `op mguawu status`: show website check-in status.
- `op mguawu unbind`: remove the binding.

Chinese shortcuts are also supported: `op 麻瓜屋`, `op 麻瓜屋绑定 <code>`, and
`op 麻瓜屋签到`.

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
