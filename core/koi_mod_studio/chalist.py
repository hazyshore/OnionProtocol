from __future__ import annotations

import csv
import io
from dataclasses import dataclass

from .project import ModListEntry


@dataclass(frozen=True)
class CategoryProfile:
    key: str
    category_no: int
    label: str
    kind: int = 0
    possess: int = 1
    parent: str = ""


CATEGORY_PROFILES: dict[str, CategoryProfile] = {
    "top": CategoryProfile("top", 105, "上衣", kind=4),
    "bottom": CategoryProfile("bottom", 106, "下装", kind=4),
    "bra": CategoryProfile("bra", 107, "胸罩"),
    "shorts": CategoryProfile("shorts", 108, "内裤"),
    "gloves": CategoryProfile("gloves", 109, "手套"),
    "pantyhose": CategoryProfile("pantyhose", 110, "连裤袜"),
    "socks": CategoryProfile("socks", 111, "袜子"),
    "shoes": CategoryProfile("shoes", 112, "鞋"),
    "hair_back": CategoryProfile("hair_back", 101, "后发"),
    "hair_front": CategoryProfile("hair_front", 102, "前发"),
    "hair_side": CategoryProfile("hair_side", 103, "侧发"),
    "hair_extension": CategoryProfile("hair_extension", 104, "扩展发型"),
    "accessory_none": CategoryProfile("accessory_none", 120, "饰品-未分类"),
    "accessory_hair": CategoryProfile(
        "accessory_hair", 121, "饰品-头发", parent="a_n_headtop"
    ),
    "accessory_head": CategoryProfile(
        "accessory_head", 122, "饰品-头", parent="a_n_headtop"
    ),
    "accessory_face": CategoryProfile(
        "accessory_face", 123, "饰品-脸", parent="a_n_face"
    ),
    "accessory_neck": CategoryProfile(
        "accessory_neck", 124, "饰品-颈", parent="a_n_neck"
    ),
    "accessory_body": CategoryProfile(
        "accessory_body", 125, "饰品-胸背", parent="a_n_back"
    ),
    "accessory_waist": CategoryProfile(
        "accessory_waist", 126, "饰品-腰", parent="a_n_waist"
    ),
    "accessory_leg": CategoryProfile(
        "accessory_leg", 127, "饰品-腿", parent="a_n_leg_l"
    ),
    "accessory_arm": CategoryProfile(
        "accessory_arm", 128, "饰品-手臂", parent="a_n_arm_l"
    ),
    "accessory_hand": CategoryProfile(
        "accessory_hand", 129, "饰品-手", parent="a_n_hand_l"
    ),
}


BASE_COLUMNS = ["ID", "Kind", "Possess", "Name", "MainManifest", "MainAB", "MainData"]
TAIL_COLUMNS = ["ThumbAB", "ThumbTex"]


def validate_list_entry(entry: ModListEntry) -> list[str]:
    errors: list[str] = []
    if entry.category not in CATEGORY_PROFILES:
        errors.append(f"未知类别：{entry.category}")
    if entry.item_id <= 0:
        errors.append("条目 ID 必须大于 0。")
    if not entry.name.strip():
        errors.append("条目名称不能为空。")
    for label, value in (("MainAB", entry.main_ab), ("MainData", entry.main_data)):
        if not value.strip():
            errors.append(f"{label} 不能为空。")
        if "\\" in value or value.startswith("/") or ".." in value.split("/"):
            errors.append(f"{label} 必须是安全的 zipmod 相对路径/对象名。")
    if bool(entry.thumb_ab) != bool(entry.thumb_tex):
        errors.append("ThumbAB 与 ThumbTex 必须同时填写或同时留空。")
    return errors


def build_chalist_csv(entry: ModListEntry, *, compatibility: bool = False) -> bytes:
    errors = validate_list_entry(entry)
    if compatibility:
        errors = [message for message in errors if message.startswith("未知类别：")]
    if errors:
        raise ValueError("；".join(errors))
    profile = CATEGORY_PROFILES[entry.category]
    is_accessory = entry.category.startswith("accessory_")
    extra_keys = sorted(
        key
        for key in entry.extra
        if key not in set(BASE_COLUMNS + TAIL_COLUMNS + ["Parent"])
    )
    columns = [*BASE_COLUMNS]
    if is_accessory:
        columns.append("Parent")
    columns.extend(extra_keys)
    columns.extend(TAIL_COLUMNS)
    row = {
        "ID": str(entry.item_id),
        "Kind": str(profile.kind),
        "Possess": str(profile.possess),
        "Name": entry.name,
        "MainManifest": "",
        "MainAB": entry.main_ab,
        "MainData": entry.main_data,
        "Parent": entry.extra.get("Parent", profile.parent),
        "ThumbAB": entry.thumb_ab,
        "ThumbTex": entry.thumb_tex,
        **entry.extra,
    }
    output = io.StringIO(newline="")
    output.write(f"{profile.category_no}\r\n0\r\n0\r\n")
    writer = csv.DictWriter(
        output, fieldnames=columns, lineterminator="\r\n", extrasaction="ignore"
    )
    writer.writeheader()
    writer.writerow(row)
    return output.getvalue().encode("utf-8-sig")


def parse_chalist_csv(raw: bytes) -> ModListEntry:
    text = raw.decode("utf-8-sig", errors="replace")
    lines = text.splitlines()
    if len(lines) < 5:
        raise ValueError("ChaListData CSV 行数不足。")
    try:
        # Real KK list files commonly pad the category line to the table width
        # (for example ``105,,,,,,,,``) instead of storing a bare ``105``.
        category_no = int(next(csv.reader([lines[0]]), [""])[0].strip())
    except ValueError as exc:
        raise ValueError("ChaListData 首行不是 CategoryNo。") from exc
    profile = next(
        (
            item
            for item in CATEGORY_PROFILES.values()
            if item.category_no == category_no
        ),
        None,
    )
    if profile is None:
        raise ValueError(f"当前 Mod 制作范围不支持 CategoryNo {category_no}。")
    reader = csv.DictReader(io.StringIO("\n".join(lines[3:])))
    row = next(reader, None)
    if not row:
        raise ValueError("ChaListData 没有数据行。")
    known = set(BASE_COLUMNS + TAIL_COLUMNS + ["Parent"])
    extra = {
        key: str(value or "") for key, value in row.items() if key and key not in known
    }
    if str(row.get("Parent") or "").strip():
        extra["Parent"] = str(row.get("Parent") or "").strip()
    return ModListEntry(
        category=profile.key,
        item_id=int(str(row.get("ID") or "0").strip()),
        name=str(row.get("Name") or "").strip(),
        main_ab=str(row.get("MainAB") or "").strip(),
        main_data=str(row.get("MainData") or "").strip(),
        thumb_ab=str(row.get("ThumbAB") or "").strip(),
        thumb_tex=str(row.get("ThumbTex") or "").strip(),
        extra=extra,
    )
