

from app.i18n import tr
import re
from pathlib import Path


def split_volume_info(file_path):
    """识别常见分卷压缩包；返回 None 表示普通文件。"""
    path = Path(file_path)
    name = path.name
    lower_name = name.lower()

    match = re.match(r"^(?P<base>.+\.7z)\.(?P<num>\d{3})$", name, re.IGNORECASE)
    if match:
        base_name = match.group("base")
        num_text = match.group("num")
        return {
            "type": "7z",
            "label": tr("report.split_volume_info.text_65b3b30c20"),
            "base_name": base_name,
            "num": int(num_text),
            "num_text": num_text,
            "first_name": f"{base_name}.001",
            "entry_is_first": int(num_text) == 1,
        }

    match = re.match(r"^(?P<base>.+)\.part(?P<num>\d+)\.rar$", name, re.IGNORECASE)
    if match:
        base_name = match.group("base")
        num_text = match.group("num")
        return {
            "type": "rar_part",
            "label": tr("report.split_volume_info.text_a3dd1d079b"),
            "base_name": base_name,
            "num": int(num_text),
            "num_text": num_text,
            "first_name": f"{base_name}.part1.rar",
            "entry_is_first": int(num_text) == 1,
        }

    match = re.match(r"^(?P<base>.+)\.r(?P<num>\d{2,3})$", name, re.IGNORECASE)
    if match:
        base_name = match.group("base")
        num_text = match.group("num")
        return {
            "type": "rar_old",
            "label": tr("report.split_volume_info.text_b9f0721392"),
            "base_name": base_name,
            "num": int(num_text) + 2,
            "num_text": num_text,
            "first_name": f"{base_name}.rar",
            "entry_is_first": False,
        }

    match = re.match(r"^(?P<base>.+)\.z(?P<num>\d{2,3})$", name, re.IGNORECASE)
    if match:
        base_name = match.group("base")
        num_text = match.group("num")
        return {
            "type": "zip_split",
            "label": tr("report.split_volume_info.text_aadbb1ef23"),
            "base_name": base_name,
            "num": int(num_text),
            "num_text": num_text,
            "first_name": f"{base_name}.zip",
            "entry_is_first": False,
        }

    if lower_name.endswith(".rar"):
        base_name = name[:-4]
        try:
            if any(re.fullmatch(re.escape(base_name) + r"\.r\d{2,3}", item.name, re.IGNORECASE) for item in path.parent.iterdir()):
                return {
                    "type": "rar_old",
                    "label": tr("report.split_volume_info.text_b9f0721392"),
                    "base_name": base_name,
                    "num": 1,
                    "num_text": "rar",
                    "first_name": name,
                    "entry_is_first": True,
                }
        except Exception:
            pass

    if lower_name.endswith(".zip"):
        base_name = name[:-4]
        try:
            if any(re.fullmatch(re.escape(base_name) + r"\.z\d{2,3}", item.name, re.IGNORECASE) for item in path.parent.iterdir()):
                return {
                    "type": "zip_split",
                    "label": tr("report.split_volume_info.text_aadbb1ef23"),
                    "base_name": base_name,
                    "num": 999999,
                    "num_text": "zip",
                    "first_name": name,
                    "entry_is_first": True,
                }
        except Exception:
            pass
    return None


def split_group_key(path, info):
    return (str(Path(path).parent.resolve(strict=False)).lower(), info["type"], info["base_name"].lower())


def discover_split_parts(first_path, info):
    """发现首卷同目录下的分卷，并检查是否存在明显断号。"""
    first_path = Path(first_path)
    parts = {}
    try:
        siblings = list(first_path.parent.iterdir())
    except Exception as e:
        return [], [tr("report.discover_split_parts.text_51b60edf15", value1=e)]

    for item in siblings:
        if not item.is_file():
            continue
        item_info = split_volume_info(item)
        if not item_info:
            continue
        if item_info["type"] != info["type"]:
            continue
        if item_info["base_name"].lower() != info["base_name"].lower():
            continue
        parts[item_info["num"]] = item

    if info["type"] == "zip_split":
        if first_path.exists():
            parts[999999] = first_path
    else:
        parts.setdefault(1, first_path)

    errors = []
    numeric_parts = sorted(n for n in parts if n != 999999)
    if numeric_parts:
        start = 1 if info["type"] != "rar_old" or 1 in numeric_parts else min(numeric_parts)
        max_num = max(numeric_parts)
        missing = [n for n in range(start, max_num + 1) if n not in parts]
        if missing:
            missing_names = []
            for n in missing[:10]:
                if info["type"] == "7z":
                    missing_names.append(f"{info['base_name']}.{n:03d}")
                elif info["type"] == "rar_part":
                    missing_names.append(f"{info['base_name']}.part{n}.rar")
                elif info["type"] == "rar_old":
                    missing_names.append(f"{info['base_name']}.r{n - 2:02d}" if n > 1 else f"{info['base_name']}.rar")
                elif info["type"] == "zip_split":
                    missing_names.append(f"{info['base_name']}.z{n:02d}")
            errors.append(tr("report.discover_split_parts.text_2438e03cac") + "、".join(missing_names))

    return [parts[n] for n in sorted(parts)], errors
