APP_NAME = "OnionProtocol"
APP_DISPLAY_NAME = APP_NAME

APP_VERSION = "2.2.4-alpha"
APP_VERSION_DISPLAY = "2.2.4 Alpha"
APP_VERSION_SHORT = "2.2.4"
APP_RELEASE_DATE = "2026/7/26"
APP_RELEASE_CHANNEL = "alpha"

from app.i18n import tr


def app_display_name() -> str:
    return tr("app.display_name")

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
    return f"{app_display_name()} V{APP_VERSION_DISPLAY}"


def release_channel_label(channel: str | None = None) -> str:
    value = str(channel or APP_RELEASE_CHANNEL or "").strip().lower()
    labels = {
        "alpha": tr("release.channel.alpha"),
        "beta": tr("release.channel.beta"),
        "stable": tr("release.channel.stable"),
    }
    return labels.get(value, value or tr("release.channel.unknown"))
