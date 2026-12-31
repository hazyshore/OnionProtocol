# OnionProtocol localization catalogs

For the V3 desktop app, see [the runtime catalog guide](../frontend/locales/README.md). This directory contains the shared catalogs used by older versions and translation tools.

Catalogs are split by product area. `zh-CN` is the source catalog and every
shipped locale must contain the same keys and placeholders.

Shipped locales are `zh-CN`, `zh-TW`, `en-US`, `ja-JP`, `ko-KR`, and `ru-RU`.
Run `python tools/generate_locale_catalogs.py <locale>` to regenerate a derived
catalog. Japanese, Korean, and Russian use the reviewed English catalog as
their source; Traditional Chinese is converted from Simplified Chinese with
OpenCC phrase conversion.

Catalog generation dependencies are development-only:
`pip install opencc-python-reimplemented torch transformers sentencepiece ctranslate2`.
Japanese, Korean, and Russian are generated with the local
`facebook/nllb-200-distilled-600M` model. It is downloaded on first use and
converted to an INT8 CTranslate2 model for deterministic CPU batch generation.

- Use dotted, semantic keys. Do not use source text as a key.
- Use `{name}` placeholders and `plurals` for count-dependent sentences.
- Translation values are plain text. HTML, colors and effects are forbidden.
- Rich text is an ordered segment array. A segment may reference a semantic
  theme role, but the theme remains responsible for rendering that role.
- Persistent values, cache fields and protocol identifiers must not be
  translated.
