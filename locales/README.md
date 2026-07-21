# OnionProtocol localization catalogs

Catalogs are split by product area. `zh-CN` is the source catalog and every
shipped locale must contain the same keys and placeholders.

- Use dotted, semantic keys. Do not use source text as a key.
- Use `{name}` placeholders and `plurals` for count-dependent sentences.
- Translation values are plain text. HTML, colors and effects are forbidden.
- Rich text is an ordered segment array. A segment may reference a semantic
  theme role, but the theme remains responsible for rendering that role.
- Persistent values, cache fields and protocol identifiers must not be
  translated.
