"""Conservative, editable author rules for download organization."""
from __future__ import annotations

import re
import unicodedata
from functools import lru_cache
from pathlib import Path

from app.i18n import tr

DEFAULT_AUTHOR_RULES = "Yimeng\nNumb\nDecopong"


def _fold(value: str) -> str:
    return unicodedata.normalize("NFKC", value).strip().casefold()


def _safe_author(value: str) -> bool:
    return bool(value and value not in {".", ".."} and len(value) <= 80
                and not re.search(r'[<>:"/\\|?*\x00-\x1f]', value)
                and not value.endswith((".", " "))
                and not re.fullmatch(r"(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?", value, re.I))


@lru_cache(maxsize=32)
def parse_author_rules(text: str) -> dict[str, str]:
    """Map normalized aliases to canonical names; reject ambiguous aliases."""
    aliases: dict[str, str] = {}
    names: dict[str, str] = {}
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        parts = [part.strip() for part in line.split("|")]
        if not _safe_author(parts[0]) or any(not part for part in parts):
            raise ValueError(tr("share.cleanup.author_rules.invalid", line=number))
        name = names.setdefault(_fold(parts[0]), parts[0])
        for alias in parts:
            key = _fold(alias)
            if key in aliases and aliases[key] != name:
                raise ValueError(tr("share.cleanup.author_rules.duplicate", alias=alias))
            aliases[key] = name
    return aliases


@lru_cache(maxsize=32)
def _patterns(text: str):
    aliases = parse_author_rules(text)
    return aliases, tuple(
        (name, re.compile(r"(?:^" + re.escape(alias) + r"(?=$|[\W_])|(?<![^\W_])"
                          + re.escape(alias) + r"(?:[ _-]+\d+)?$)"))
        for alias, name in aliases.items()
    )


def author_for_alias(value: str, rules: str) -> str:
    return parse_author_rules(rules).get(_fold(value), "")


def match_author(relative: Path, rules: str, *, manifest_author: str = "") -> tuple[str, str]:
    """Return canonical author and evidence; conflicting matches stay ungrouped."""
    aliases, patterns = _patterns(rules)
    manifest_author = manifest_author.strip()
    if manifest_author and _safe_author(manifest_author):
        return aliases.get(_fold(manifest_author), manifest_author), "manifest"

    # Never inspect directories outside the selected source. File naming is
    # more specific than a containing package; nearest folders come next.
    parts = [(relative.stem, "filename")]
    parts.extend((part, "folder") for part in reversed(relative.parts[:-1]))
    for raw, source in parts:
        folded = _fold(raw)
        candidates = {aliases[value.strip()]
                      for groups in re.findall(r"\[([^\]]+)\]|【([^】]+)】|\(([^)]+)\)", folded)
                      for value in groups if value.strip() in aliases}
        candidates.update(name for name, pattern in patterns if pattern.search(folded))
        if len(candidates) > 1:
            return "", "conflict"
        if candidates:
            return next(iter(candidates)), source
    return "", ""
