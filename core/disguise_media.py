import random
import re
from pathlib import Path


DISGUISE_MEDIA_EXTENSIONS = (".jpg", ".jpeg", ".png", ".gif", ".mp4", ".mp3")


def collect_disguise_media_files(media_dir, valid_exts=DISGUISE_MEDIA_EXTENSIONS):
    root = Path(media_dir)
    if not root.is_dir():
        return []
    allowed = {str(ext).lower() for ext in valid_exts}
    return [path for path in root.iterdir() if path.is_file() and path.suffix.lower() in allowed]


def choose_media_file(media_files, *, remove_from_pool=False):
    if not media_files:
        return None
    media = random.choice(media_files)
    if remove_from_pool:
        try:
            media_files.remove(media)
        except ValueError:
            pass
    return media


def final_disguise_name(folder_path, media_path, part_index, *, use_media_name=False, variant_label=""):
    part_index = int(part_index)
    base_name = Path(media_path).stem if use_media_name else Path(folder_path).name
    if use_media_name:
        base_name = re.sub(r"(?i)(?:[_\-\s]*part\s*\d+)+$", "", str(base_name or "")).strip(" _-")
    base_name = str(base_name or "disguised").strip(" .") or "disguised"
    if variant_label:
        base_name = f"{base_name}_{variant_label}"
    part_suffix = "" if use_media_name and part_index == 1 else f"_part{part_index}"
    return f"{base_name}{part_suffix}{Path(media_path).suffix}"


def minimum_media_uses_per_folder(*, onion_encrypt=False, pack_layers=1, export_plain_copy=False, has_password=False):
    layers = max(1, int(pack_layers or 1))
    if onion_encrypt:
        return 1
    plain_copy_uses = layers if export_plain_copy and has_password else 0
    return layers + plain_copy_uses


def required_media_uses_for_folder(volume_count, plain_volume_count=0, *, onion_encrypt=False, pack_layers=1):
    layers = max(1, int(pack_layers or 1))
    primary_uses = max(0, int(volume_count or 0)) * layers
    if onion_encrypt:
        return primary_uses
    plain_uses = max(0, int(plain_volume_count or 0)) * layers
    return primary_uses + plain_uses


def remove_media_file(media_path):
    path = Path(media_path)
    path.unlink(missing_ok=True)
    return path
