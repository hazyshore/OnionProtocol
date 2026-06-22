APP_NAME = "OnionProtocol"
APP_DISPLAY_NAME = "洋葱协议(Onion Protocol)"

APP_VERSION = "2.0.10-alpha"
APP_VERSION_DISPLAY = "2.0.10 Alpha"
APP_VERSION_SHORT = "2.0.10"
APP_RELEASE_DATE = "2026/6/22"
APP_RELEASE_CHANNEL = "alpha"

UPDATE_MANIFEST_URLS = {
    "alpha": "https://onionprotocol-update.oss-cn-beijing.aliyuncs.com/updates/latest-alpha.json",
    "stable": "https://onionprotocol-update.oss-cn-beijing.aliyuncs.com/updates/latest-stable.json",
}

UPDATE_FALLBACK_MANIFEST_URLS = {
    "alpha": [
        "https://raw.githubusercontent.com/hazyshore/OnionProtocol/main/updates/latest-alpha.json",
    ],
    "stable": [
        "https://raw.githubusercontent.com/hazyshore/OnionProtocol/main/updates/latest-stable.json",
    ],
}


def app_title_with_version() -> str:
    return f"{APP_DISPLAY_NAME} V{APP_VERSION_DISPLAY}"


def release_channel_label(channel: str | None = None) -> str:
    value = str(channel or APP_RELEASE_CHANNEL or "").strip().lower()
    labels = {
        "alpha": "Alpha 内测",
        "beta": "Beta 测试",
        "stable": "正式版",
    }
    return labels.get(value, value or "未知通道")
