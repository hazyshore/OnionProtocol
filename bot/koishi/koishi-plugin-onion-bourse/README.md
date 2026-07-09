# koishi-plugin-onion-bourse

OnionProtocol local source-restored fork of `koishi-plugin-monetary-bourse`.

This first version is intentionally a source-restoration baseline. It keeps the
stock behavior as close as possible to `koishi-plugin-monetary-bourse@3.0.2` and
does not yet add OnionProtocol economy rules.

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
- license: MIT

The expansion's separate scheduled dividend engine is not enabled as a second
money faucet because the restored stock plugin already has built-in dividend and
ex-dividend logic. The added behavior is:

- emit `bourse/sell-settled` when a sell order is paid out;
- record cumulative net sell profit in `user_trade_history`;
- add `stock.profitrank` / `stock.收益排行`.

## Onion Market Enrichment

The local fork adds a lightweight market enrichment layer:

- stock history now stores `volume` and charts render volume bars;
- buy/sell orders create short-lived market pressure that gently affects the
  next price updates, with configurable strength and decay;
- the K-line script library includes additional false-break, shakeout, panic,
  pin-bar and volume-pulse patterns.

## Current Scope

- Package name: `koishi-plugin-onion-bourse`
- Koishi plugin name: `onion-bourse`
- User commands remain compatible with the original stock plugin.
- Database table names remain compatible with the original stock plugin.
- The fork keeps the original command surface while adding Onion-specific
  market feedback features.

## Development

```bash
npm run build
npm test
npm pack --dry-run
```
