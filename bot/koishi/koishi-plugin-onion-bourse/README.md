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

## Current Scope

- Package name: `koishi-plugin-onion-bourse`
- Koishi plugin name: `onion-bourse`
- User commands remain compatible with the original stock plugin.
- Database table names remain compatible with the original stock plugin.
- The first pass preserves behavior; Onion-specific economy changes should be
  implemented in later commits.

## Development

```bash
npm run build
npm test
npm pack --dry-run
```
