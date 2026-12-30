# koishi-plugin-onion-bourse

OnionProtocol local source-restored fork of `koishi-plugin-monetary-bourse`.

The OnionProtocol team modified this fork between July 9 and August 26, 2026.
The changes include multi-stock trading and profit tracking. The fork remains
under [GPL-3.0](LICENSE). The npm package includes the TypeScript source,
templates and build scripts. See [Development](#development) to rebuild it.

## Upstream Source

- npm package: `koishi-plugin-monetary-bourse@3.0.2`
- tarball: `https://registry.npmjs.org/koishi-plugin-monetary-bourse/-/koishi-plugin-monetary-bourse-3.0.2.tgz`
- shasum: `a7b9fdceb7feb4e8ba0936cb24a4528366a39efb`
- integrity: `sha512-33KuIXGA8XsXAaDRJnwFmOrR95z3n2ws/I6hcnQfBo463JYumxBxeUCnf08fqE/YmbeSkA9d1+4v3VkEV8OSyw==`
- license: GPL-3.0

The npm package did not include the original `src/` directory. The local source
was restored from the published `lib/index.js` bundle and its `.d.ts` files. It
is not expected to match the upstream author's original TypeScript line-for-line.
The upstream declaration files are kept under `upstream-dts/` as restoration
references.

## Expansion Reference

This fork also integrates the practical profit-tracking portion of
`koishi-plugin-monetary-bourse-expansion`.

- repository: `https://github.com/wj6ej3ck6y3/koishi-plugin-monetary-bourse-expansion`
- commit: `28d4895a78a2e41ceb0cc972fd46eb655e7ac7d2`
- license: [MIT](assets/LICENSE-expansion.txt)

The expansion's separate scheduled dividend engine is not enabled as a second
money faucet because the restored stock plugin already has built-in dividend and
ex-dividend logic. The added behavior is:

- emit `bourse/sell-settled` when a sell order is paid out;
- record cumulative net sell profit in `user_trade_history`;
- add `stock.profitrank` / `stock.收益排行`.

## Onion Market Enrichment

The local fork adds a lightweight market enrichment layer:

- complete multi-stock runtime with independent prices, K-line state, trade
  pressure, macro state, dividends, news, and system dealer events per stock;
- default stocks are `ONION` 洋葱股份, `DF` DeepFunk科技, `ZIP` ZipMod物流, and
  `MGW` 麻瓜屋文娱. Legacy `MAIN` records are mapped to `ONION`;
- system dealer events are enabled by default and broadcast semi-visible market
  rumors such as accumulation, pump, washout, support, smash, and distribution;
- stock history now stores `volume` and charts render volume bars;
- buy/sell orders create short-lived market pressure that gently affects the
  next price updates, with configurable strength and decay;
- default trade settlement waits are tuned for group play: 1000 currency per
  minute, minimum 1 minute, maximum 30 minutes per order, and at most 60 minutes
  total queue time per user and order type through `maxPendingQueueMinutes`.
  Existing overlong pending orders are capped when the user checks `stock.my` or
  when the settlement loop runs.
- default economy pacing is more conservative for website-point linkage:
  integer precision is enabled, sell fees default to 3% / 2% / 1.5%, and the
  periodic dividend cap defaults to 0.05%. Existing Koishi configurations may
  need these values adjusted manually because saved plugin configs override new
  defaults.
- the K-line script library includes additional false-break, shakeout, panic,
  pin-bar and volume-pulse patterns.
- manual `stock.control` now switches to a same-direction K-line pattern and
  strengthens tracking toward the target, so an upward intervention will not be
  immediately dominated by a bearish script.
- manual `stock.control` uses `manualControlMaxMovePercent` for the target
  clamp and can settle to the requested target at the end of the manual window,
  so administrator intervention behaves like an explicit target rather than a
  weak macro hint.
- manual intervention broadcasts can use separate playful Onion company news
  pools, such as DeepFunk product launches or QQ upload incidents.
- news broadcasts hide internal target-price data by default; enable
  `showNewsMarketData` only if you want to expose market adjustment numbers.
- default company news pools now include more playful finance-style positive,
  negative, and volatile events; automatic news can trigger neutral K-line
  volatility through `manualVolatileNews`.
- every default stock now has a dedicated news profile through
  `stockNewsProfiles`, including positive, negative, volatile, and dealer
  broadcast text. Stock-specific pools are used first, then global news pools
  are used as fallback.
- default stock-specific news pools include more playful finance-style events
  for Onion economy, DeepFunk AI/OCR, ZipMod logistics, and Mguawu community
  operations.
- automatic price stabilization is enabled by default. When no players are
  interacting, auto cycles, company news, and dealer events are gently biased
  back toward each stock's initial anchor price, and non-manual ticks are
  capped by `maxAutoTickMovePercent` to avoid sudden waterfall drops.
- automatic company news events can fire on a real-time interval and write a
  matching macro trend so the following K-line movement reflects the news.
- auto market hours now default to `daily`, so weekend trading stays open for
  group play. Set `tradingDayMode` to `weekday` to restore weekend closure.

## Current Scope

- Package name: `koishi-plugin-onion-bourse`
- Koishi plugin name: `onion-bourse`
- Current local package version: `0.2.6`.
- User commands remain compatible with the original stock plugin.
- Database table names remain compatible with the original stock plugin.
- The fork keeps the original command surface while adding Onion-specific
  market feedback features.

## Install In Koishi Docker

Upload the generated package to the Koishi data directory, for example:

```text
/koishi/external/packages/koishi-plugin-onion-bourse-0.2.6.tgz
```

Then install it inside the Koishi container:

```bash
cd /koishi
yarn add koishi-plugin-onion-bourse@file:./external/packages/koishi-plugin-onion-bourse-0.2.6.tgz
```

Enable the plugin as `onion-bourse`. Do not enable the original
`monetary-bourse` at the same time because both provide `stock` commands.

## Development

```bash
npm run build
npm test
npm pack --dry-run
```
