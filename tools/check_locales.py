"""Validate shipped desktop catalogs and find uncovered UI strings. Requires Python 3.10+ and Node 24."""
from __future__ import annotations

import ast
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / "frontend"
OUTPUT = FRONTEND / "locales"
LOCALES = ("zh-CN", "zh-TW", "en-US", "ja-JP", "ko-KR", "ru-RU")
PLACEHOLDER = re.compile(r"\{[a-zA-Z_]\w*\}")
CHINESE = re.compile(r"[\u3400-\u9fff]")
UI_TERMS = re.compile(
    r"(?<![A-Za-z])(?:KK(?:S|Ex)?|BepInEx|PNG|zipmod|7-Zip|WinRAR|MEGA|Unity|Timeline|"
    r"EXE|GUID|MMD|VR|DLL|ZIP|JSON|Ctrl|F1|Esc)(?![A-Za-z])"
)
SPACE = re.compile(r"\s+")
GO_FORMAT = re.compile(r"%(?:\[[1-9][0-9]*\])?[+#0 .\-\d]*[sdvwxXqf]")


class MarkupStrings(HTMLParser):
    def __init__(self):
        super().__init__()
        self.values: list[str] = []
        self.ignored: str | None = None

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self.ignored = tag
        for key, value in attrs:
            if key in {"title", "aria-label", "aria-description", "placeholder", "alt", "data-tip", "data-empty"} and value:
                self.values.append(value)

    def handle_endtag(self, tag):
        if tag == self.ignored:
            self.ignored = None

    def handle_data(self, data):
        if not self.ignored:
            self.values.append(data)


def normalized(text: str) -> str:
    return SPACE.sub(" ", text.strip())


def preview_messages():
    """Extract messages emitted by the bundled Python readers, without importing game code."""
    folder = ROOT / "tools" / "unity_preview"
    for path in [folder / "motion_reader.py", *sorted((folder / "character_core").glob("*.py"))]:
        if path.name.startswith("test_"):
            continue
        for call in ast.walk(ast.parse(path.read_text(encoding="utf-8-sig"))):
            if not isinstance(call, ast.Call) or not call.args:
                continue
            name = getattr(call.func, "id", None) or getattr(call.func, "attr", None)
            if name not in {"ValueError", "RuntimeError", "OSError", "Exception", "append", "warn", "error", "fail"}:
                continue
            arg = call.args[0]
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                yield arg.value
            elif isinstance(arg, ast.JoinedStr):
                slots = iter(range(len(arg.values)))
                yield "".join(part.value if isinstance(part, ast.Constant) else f"{{v{next(slots)}}}"
                              for part in arg.values)


def collect() -> set[str]:
    markup = MarkupStrings()
    markup.feed((FRONTEND / "index.html").read_text(encoding="utf-8"))
    script = Path(__file__).with_name("v3_locale_sources.cjs")
    result = subprocess.run(["node", script, FRONTEND], check=True, capture_output=True, encoding="utf-8")
    values = markup.values + list(preview_messages())
    for item in json.loads(result.stdout):
        if re.search(r"</?[a-zA-Z]", item):
            parser = MarkupStrings()
            parser.feed(item)
            values.extend(parser.values)
        else:
            values.append(item)
    for path in (ROOT / "internal" / "desktop").glob("*.go"):
        if path.name.endswith("_test.go"):
            continue
        code = path.read_text(encoding="utf-8")
        for literal in re.findall(r'(?:(?:errors\.New|fmt\.(?:Errorf|Sprintf)|uiTemplate|uiText|progress\(\d+,|(?:\w+\.)?(?:Warnings|AnalysisNotes)\s*=\s*append\([^,]+,)\(\s*|\b(?:Title|DisplayName):\s*)("(?:[^"\\]|\\.)*")', code):
            try:
                value = json.loads(literal)
            except ValueError:
                continue
            # Exported documents and recovery file names are not UI messages.
            if "\n" in value and path.name.startswith(("share_", "scene_timeline")):
                continue
            if "_提取保留_" in value or value.startswith("OnionProtocol_"):
                continue
            index = iter(range(30))
            values.append(GO_FORMAT.sub(lambda _: f"{{v{next(index)}}}", value))
        values.extend(re.findall(r'"((?:选择|添加|导出|保存)[^"\\\r\n]{1,80})"', code))
    return {normalized(text) for text in values if CHINESE.search(text) and len(normalized(text)) <= 600 and "\x00" not in text}


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate translation key: {key}")
        result[key] = value
    return result


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)


def validate(label, reference, messages, *, desktop=True):
    errors = []
    for key in sorted(reference.keys() - messages.keys()):
        errors.append(f"{label}: missing {key}")
    for key, translation in messages.items():
        if not isinstance(translation, str) or not translation.strip():
            errors.append(f"{label}: empty {key}")
            continue
        if key not in reference:
            errors.append(f"{label}: unknown {key}")
        elif sorted(PLACEHOLDER.findall(reference[key])) != sorted(PLACEHOLDER.findall(translation)):
            errors.append(f"{label}: placeholders differ for {key}")
        elif desktop:
            if label.startswith(("en-US/", "ru-RU/", "ko-KR/")) and CHINESE.search(translation):
                errors.append(f"{label}: untranslated Chinese text for {key}")
            for term in set(UI_TERMS.findall(reference[key])):
                if term.lower() not in translation.lower():
                    errors.append(f"{label}: missing {term} for {key}")
    return errors


def main():
    runtime = (FRONTEND / "i18n.js").read_text(encoding="utf-8")
    modules = json.loads(re.search(r"const modules = (\[.*?\]);", runtime, re.S)[1])
    reference = {name: read(OUTPUT / "zh-CN" / (name + ".json")) for name in modules}
    keys = unique((key, value) for group in reference.values() for key, value in group.items())
    html = (FRONTEND / "index.html").read_text(encoding="utf-8")
    required = set(re.findall(r'data-i18n(?:-[\w-]+)?="([^"]+)"', html))
    shell = (FRONTEND / "shell.js").read_text(encoding="utf-8")
    required.update(re.findall(r'"((?:cards|model)\.css_\w+)"', runtime))
    pages = re.search(r"const pageKeys = \{(.*?)\};", shell, re.S)[1]
    for page in re.findall(r':"([^"]+)"', pages):
        required.update([f"page.{page}.title", f"page.{page}.subtitle"])
    for script in FRONTEND.glob("*.js"):
        required.update(re.findall(r'\b(?:t|settingText|message|lookup)\("([a-z_]+\.[\w.]+)"',
                                   script.read_text(encoding="utf-8")))
    # Native cards may expose game-specific choices omitted by the preview form.
    personalities = read(ROOT / "internal" / "desktop" / "editor_personality.json")
    for choices in personalities.values():
        required.update(f"editor.options.personality.{row['id']}" for row in choices)
    for group, fields in read(FRONTEND / "editor-options.json").items():
        if group != "blood":
            required.update(f"editor.options.{group}.{index}" for index, _ in fields)
    required.update(("launcher.save_main", "launcher.save_studio"))
    errors = [f"Unknown UI key: {key}" for key in sorted(required - keys.keys())]
    legacy_keys = collect()
    baseline = read(OUTPUT / "en-US" / "legacy.json").keys() | legacy_keys
    for locale in LOCALES:
        directory = OUTPUT / locale
        expected = {name + ".json" for name in modules}
        if locale != "zh-CN":
            expected.add("legacy.json")
            legacy = read(directory / "legacy.json")
            errors.extend(validate(locale + "/legacy", {key: key for key in baseline}, legacy))
        for name in sorted({path.name for path in directory.glob("*.json")} ^ expected):
            errors.append(f"Unexpected or missing module: {locale}/{name}")
        for name, source in reference.items():
            errors.extend(validate(locale + "/" + name, source, read(directory / (name + ".json"))))
    # Shared V2 catalogs also feed the desktop migration tools.
    shared = ROOT / "locales"
    for path in sorted((shared / "zh-CN").glob("*.json")):
        source = read(path).get("strings", {})
        for locale in LOCALES[1:]:
            messages = read(shared / locale / path.name).get("strings", {})
            errors.extend(validate(f"{locale}/{path.name}", source, messages, desktop=False))
    if errors:
        raise SystemExit("\n".join(errors[:80]) + f"\n{len(errors)} localization errors")
    print(f"{len(LOCALES)} locales, {len(modules)} modules, {len(keys)} UI keys, "
          f"{len(legacy_keys)} extracted strings checked")


if __name__ == "__main__":
    main()
