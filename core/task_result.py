from app.i18n import tr


def with_environment_hint(detail, warnings):
    detail = str(detail or "").strip()
    warnings = list(warnings or [])
    if not warnings:
        return detail
    hint = "；".join(warnings[:3])
    if not hint:
        return detail
    if hint in detail:
        return detail
    return tr("task.detail_with_environment_hint", detail=detail, hint=hint) if detail else tr("task.environment_hint", hint=hint)


def classify_pack_result_message(status, reason_code=""):
    if status == "success":
        return tr("task.result.pack_success")
    if status == "partial":
        return tr("task.result.partial")
    key = {
        "media_pool": "task.result.pack_media_pool",
        "folder_missing": "task.result.pack_folder_missing",
        "compression": "task.result.pack_compression",
        "zip": "task.result.pack_zip",
        "onion": "task.result.pack_onion",
        "media": "task.result.pack_media",
        "timeout": "task.result.pack_timeout",
        "exception": "task.result.pack_exception",
        "no_output": "task.result.pack_no_output",
    }.get(str(reason_code or "").strip().lower())
    if key:
        return tr(key)
    return tr("task.result.pack_failed")


def classify_unpack_result_message(status, reason_code=""):
    if status == "success":
        return tr("task.result.unpack_success")
    if status == "partial":
        return tr("task.result.partial")

    key = {
        "password": "task.result.unpack_password",
        "cancelled": "task.result.unpack_cancelled",
        "onion": "task.result.unpack_onion",
        "volumes": "task.result.unpack_volumes",
        "source_missing": "task.result.unpack_source_missing",
        "timeout": "task.result.unpack_timeout",
        "exception": "task.result.unpack_exception",
        "no_output": "task.result.unpack_no_output",
    }.get(str(reason_code or "").strip().lower())
    if key:
        return tr(key)
    return tr("task.result.unpack_failed")
