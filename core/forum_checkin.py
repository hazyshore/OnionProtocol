from __future__ import annotations

import json
import os
import random
import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from app.i18n import tr

class CheckinError(RuntimeError):
    pass


class CheckinDependencyError(CheckinError):
    pass


SOURCE_HELPER_DIR = Path("D:/签到")  # i18n: ignore - legacy default filesystem path
ZOD_CONFIG_NAME = "config.json"
MGUAWU_CONFIG_NAME = "mguawu_config.json"
ZOD_LAST_RUN_NAME = ".zod_last_run"
MGUAWU_LAST_RUN_NAME = ".mguawu_last_run"
CHECKIN_CONFIG_KEY = "checkin"

HEADERS_ZOD = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/125.0.0.0 Safari/537.36"
    ),
    "Referer": "https://zodgame.xyz/plugin.php?id=dsu_paulsign:sign",
    "Origin": "https://zodgame.xyz",
}

HEADERS_MGUAWU = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/125.0.0.0 Safari/537.36"
    ),
    "X-Requested-With": "XMLHttpRequest",
}

RANDOM_SAY_KEYS = tuple(f"checkin.random_message.{index}" for index in range(1, 16))


def _require_requests():
    try:
        import requests
    except ImportError as exc:
        raise CheckinDependencyError(tr("checkin.dependency.requests")) from exc
    return requests


def _require_beautiful_soup():
    try:
        from bs4 import BeautifulSoup
    except ImportError as exc:
        raise CheckinDependencyError(tr("checkin.dependency.beautifulsoup")) from exc
    return BeautifulSoup


def user_checkin_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
    root = Path(base).expanduser() if base else Path.home() / "AppData" / "Local"
    return root / "OnionProtocol" / "checkin"


def checkin_paths() -> dict[str, Path]:
    root = user_checkin_dir()
    return {
        "root": root,
        "zod_config": root / ZOD_CONFIG_NAME,
        "mguawu_config": root / MGUAWU_CONFIG_NAME,
        "zod_last_run": root / ZOD_LAST_RUN_NAME,
        "mguawu_last_run": root / MGUAWU_LAST_RUN_NAME,
    }


def default_zod_config() -> dict[str, Any]:
    return {
        "site_url": "https://zodgame.xyz",
        "cookie": "",
        "mood": "kx",
        "todaysay": "random",
        "notify": {"enabled": False, "serverchan_key": "", "bark_url": ""},
    }


def default_mguawu_config() -> dict[str, Any]:
    return {
        "site_url": "https://mguawu.org",
        "cookie": "",
        "water_post": {"enabled": False, "url": "", "content": tr("checkin.water.default_content")},
        "notify": {"enabled": False, "serverchan_key": "", "bark_url": ""},
    }


def default_checkin_config() -> dict[str, Any]:
    return {
        "zod": default_zod_config(),
        "mguawu": default_mguawu_config(),
        "last_run": {"zod": "", "mguawu": ""},
    }


def normalize_site_config(config: dict[str, Any] | None, default: dict[str, Any]) -> dict[str, Any]:
    merged = dict(default)
    if isinstance(config, dict):
        merged.update(config)
    if isinstance(default.get("notify"), dict):
        notify_cfg = dict(default["notify"])
        if isinstance(merged.get("notify"), dict):
            notify_cfg.update(merged["notify"])
        merged["notify"] = notify_cfg
    if isinstance(default.get("water_post"), dict):
        water_cfg = dict(default["water_post"])
        if isinstance(merged.get("water_post"), dict):
            water_cfg.update(merged["water_post"])
        merged["water_post"] = water_cfg
    return merged


def normalize_checkin_config(config: dict[str, Any] | None) -> dict[str, Any]:
    default = default_checkin_config()
    source = config if isinstance(config, dict) else {}
    normalized = {
        "zod": normalize_site_config(source.get("zod"), default["zod"]),
        "mguawu": normalize_site_config(source.get("mguawu"), default["mguawu"]),
        "last_run": dict(default["last_run"]),
    }
    if isinstance(source.get("last_run"), dict):
        for key in ("zod", "mguawu"):
            normalized["last_run"][key] = str(source["last_run"].get(key, "") or "")
    return normalized


def legacy_checkin_config(source_dir: Path | str = SOURCE_HELPER_DIR) -> tuple[dict[str, Any], list[str]]:
    paths = checkin_paths()
    source = Path(source_dir)
    migrated: list[str] = []
    zod_source = paths["zod_config"] if paths["zod_config"].is_file() else source / ZOD_CONFIG_NAME
    mguawu_source = paths["mguawu_config"] if paths["mguawu_config"].is_file() else source / MGUAWU_CONFIG_NAME
    zod_last_source = paths["zod_last_run"] if paths["zod_last_run"].is_file() else source / ZOD_LAST_RUN_NAME
    mguawu_last_source = paths["mguawu_last_run"] if paths["mguawu_last_run"].is_file() else source / MGUAWU_LAST_RUN_NAME

    config = default_checkin_config()
    if zod_source.is_file():
        config["zod"] = normalize_site_config(load_json(zod_source, default_zod_config()), default_zod_config())
        migrated.append(str(zod_source))
    if mguawu_source.is_file():
        config["mguawu"] = normalize_site_config(load_json(mguawu_source, default_mguawu_config()), default_mguawu_config())
        migrated.append(str(mguawu_source))
    for key, path in (("zod", zod_last_source), ("mguawu", mguawu_last_source)):
        if path.is_file():
            try:
                config["last_run"][key] = path.read_text(encoding="utf-8").strip()
                migrated.append(str(path))
            except Exception:
                pass
    return normalize_checkin_config(config), migrated


def ensure_checkin_files(source_dir: Path | str = SOURCE_HELPER_DIR) -> list[str]:
    paths = checkin_paths()
    root = paths["root"]
    root.mkdir(parents=True, exist_ok=True)
    source = Path(source_dir)
    migrated: list[str] = []

    copy_pairs = (
        (source / ZOD_CONFIG_NAME, paths["zod_config"], default_zod_config),
        (source / MGUAWU_CONFIG_NAME, paths["mguawu_config"], default_mguawu_config),
    )
    for src, dst, default_factory in copy_pairs:
        if dst.exists():
            continue
        if src.is_file():
            shutil.copy2(src, dst)
            migrated.append(dst.name)
        else:
            save_json(dst, default_factory())

    for name, dst in ((ZOD_LAST_RUN_NAME, paths["zod_last_run"]), (MGUAWU_LAST_RUN_NAME, paths["mguawu_last_run"])):
        src = source / name
        if not dst.exists() and src.is_file():
            shutil.copy2(src, dst)
            migrated.append(dst.name)
    return migrated


def load_json(path: Path, default: dict[str, Any] | None = None) -> dict[str, Any]:
    if not path.exists():
        return dict(default or {})
    with path.open("r", encoding="utf-8-sig") as handle:
        data = json.load(handle)
    return data if isinstance(data, dict) else dict(default or {})


def save_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=4), encoding="utf-8")


def load_zod_config() -> dict[str, Any]:
    ensure_checkin_files()
    cfg = default_zod_config()
    cfg.update(load_json(checkin_paths()["zod_config"], cfg))
    cfg.setdefault("notify", {})
    return cfg


def save_zod_config(cfg: dict[str, Any]) -> None:
    save_json(checkin_paths()["zod_config"], cfg)


def load_mguawu_config() -> dict[str, Any]:
    ensure_checkin_files()
    cfg = default_mguawu_config()
    cfg.update(load_json(checkin_paths()["mguawu_config"], cfg))
    cfg.setdefault("water_post", {})
    cfg.setdefault("notify", {})
    return cfg


def save_mguawu_config(cfg: dict[str, Any]) -> None:
    save_json(checkin_paths()["mguawu_config"], cfg)


def today_text() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def already_ran_date(value: str) -> bool:
    return str(value or "").strip() == today_text()


def already_ran_today(path: Path) -> bool:
    if not path.exists():
        return False
    try:
        return path.read_text(encoding="utf-8").strip() == today_text()
    except Exception:
        return False


def mark_ran(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(today_text(), encoding="utf-8")


def format_last_run(path: Path) -> str:
    if not path.exists():
        return tr("checkin.last.never")
    try:
        value = path.read_text(encoding="utf-8").strip()
    except Exception:
        return tr("checkin.last.read_failed")
    return value or tr("checkin.last.never")


def format_last_run_value(value: str) -> str:
    text = str(value or "").strip()
    return text or tr("checkin.last.never")


def notify(title: str, content: str, cfg: dict[str, Any]) -> None:
    nc = cfg.get("notify", {})
    if not isinstance(nc, dict) or not nc.get("enabled"):
        return
    requests = _require_requests()
    key = str(nc.get("serverchan_key", "") or "").strip()
    if key:
        try:
            requests.post(f"https://sctapi.ftqq.com/{key}.send", data={"title": title, "desp": content}, timeout=10)
        except Exception:
            pass
    bark = str(nc.get("bark_url", "") or "").strip()
    if bark:
        try:
            requests.post(bark, json={"title": title, "body": content}, timeout=10)
        except Exception:
            pass


def _cookie_domain(site_url: str, fallback: str) -> str:
    host = urlparse(str(site_url or "")).hostname
    return host or fallback


def _set_cookies(session, raw: str, domain: str) -> None:
    for pair in str(raw or "").split(";"):
        pair = pair.strip()
        if "=" not in pair:
            continue
        name, value = pair.split("=", 1)
        session.cookies.set(name.strip(), value.strip(), domain=domain)


class ZodSigner:
    def __init__(self, cfg: dict[str, Any]):
        requests = _require_requests()
        self.cfg = cfg
        self.site = str(cfg.get("site_url") or "https://zodgame.xyz").rstrip("/")
        self.session = requests.Session()
        self.session.headers.update(HEADERS_ZOD)
        self.last_error = ""
        _set_cookies(self.session, str(cfg.get("cookie", "")), _cookie_domain(self.site, "zodgame.xyz"))

    def verify_login(self) -> bool:
        try:
            resp = self.session.get(f"{self.site}/plugin.php?id=dsu_paulsign:sign", timeout=15, allow_redirects=True)
            if "member.php?mod=logging" in resp.url:
                return False
            return "formhash" in resp.text
        except Exception as exc:
            self.last_error = str(exc)
            return False

    def _get_formhash(self) -> str:
        resp = self.session.get(f"{self.site}/plugin.php?id=dsu_paulsign:sign", timeout=30)
        resp.raise_for_status()

        match = re.search(r'name=["\']formhash["\']\s+value=["\']([0-9a-f]+)["\']', resp.text)
        if match:
            return match.group(1)

        BeautifulSoup = _require_beautiful_soup()
        try:
            soup = BeautifulSoup(resp.text, "lxml")
        except Exception:
            soup = BeautifulSoup(resp.text, "html.parser")
        tag = soup.find("input", {"name": "formhash"})
        if tag and tag.get("value"):
            return str(tag["value"])
        raise CheckinError(tr("checkin.error.formhash"))

    def sign(self) -> dict[str, Any]:
        try:
            formhash = self._get_formhash()
        except Exception as exc:
            return {"success": False, "message": tr("checkin.error.formhash_request", error=exc)}

        mood = str(self.cfg.get("mood", "kx") or "kx")
        todaysay = str(self.cfg.get("todaysay", "") or "")
        if todaysay == "random" or not todaysay.strip():
            todaysay = tr(random.choice(RANDOM_SAY_KEYS))

        try:
            resp = self.session.post(
                f"{self.site}/plugin.php?id=dsu_paulsign:sign&operation=qiandao&infloat=1&inajax=1",
                data={
                    "formhash": formhash,
                    "qdxq": mood,
                    "qdmode": "3",
                    "todaysay": todaysay,
                    "faession": "1",
                },
                timeout=30,
            )
        except Exception as exc:
            return {"success": False, "message": tr("checkin.error.sign_request", error=exc)}

        text = resp.text
        # i18n: ignore - Chinese phrases are protocol signatures in the ZODGame response.
        if any(ind in text for ind in ("您今日已经签到", "已经签到", "今日已签到", "已经签过了")):
            return {"success": True, "message": tr("checkin.result.already_signed")}
        # i18n: ignore - Chinese phrases are protocol signatures in the ZODGame response.
        if any(ind in text for ind in ("签到成功", "恭喜你签到成功", "签到已得")):
            score = re.search(r"(\d+)\s*个积分", text)  # i18n: ignore - forum response signature
            return {
                "success": True,
                "message": tr("checkin.result.points", points=score.group(1)) if score else tr("checkin.result.signed"),
            }
        if "succeedhandle" in text:
            return {"success": True, "message": tr("checkin.result.request_sent")}
        return {"success": False, "message": tr("checkin.result.uncertain", response=text[:200])}


class MguawuClient:
    def __init__(self, cfg: dict[str, Any]):
        requests = _require_requests()
        self.cfg = cfg
        self.site = str(cfg.get("site_url") or "https://mguawu.org").rstrip("/")
        self.session = requests.Session()
        self.session.headers.update(HEADERS_MGUAWU)
        _set_cookies(self.session, str(cfg.get("cookie", "")), _cookie_domain(self.site, "mguawu.org"))

    def check_login(self) -> bool:
        try:
            resp = self.session.get(self.site, timeout=20)
            if "退出" in resp.text or "user-menu" in resp.text or "wp-admin-bar" in resp.text:  # i18n: ignore - forum login response signature
                return True
            if "signin" in resp.url.lower() or "login" in resp.url.lower():
                return False
        except Exception:
            return False
        return False

    def sign(self) -> dict[str, Any]:
        try:
            resp = self.session.post(f"{self.site}/wp-admin/admin-ajax.php", data={"action": "user_checkin"}, timeout=30)
            result = resp.json()
        except Exception as exc:
            return {"success": False, "message": tr("checkin.error.sign_request", error=exc)}

        msg = str(result.get("msg", "") or "")
        # i18n: ignore - Chinese phrases are protocol signatures in the Mguawu response.
        if "已签到" in msg:
            return {"success": True, "message": msg}
        # i18n: ignore - Chinese phrase is a protocol signature in the Mguawu response.
        if result.get("error") in (0, False) or "成功" in msg:
            return {"success": True, "message": msg}
        return {"success": False, "message": tr("checkin.result.sign_error", message=msg)}

    def water_post(self) -> dict[str, Any]:
        wp_cfg = self.cfg.get("water_post", {})
        if not isinstance(wp_cfg, dict) or not wp_cfg.get("enabled"):
            return {"success": True, "message": tr("checkin.water.disabled")}

        water_url = str(wp_cfg.get("url", "") or "").strip()
        content = str(wp_cfg.get("content", "") or tr("checkin.water.default_content")).strip()
        if not water_url:
            return {"success": False, "message": tr("checkin.water.url_missing")}

        today = today_text()
        if "{date}" in content:
            content = content.replace("{date}", today)
        elif today not in content:
            content = f"{content} {today}"

        try:
            page = self.session.get(water_url, timeout=30).text
        except Exception as exc:
            return {"success": False, "message": tr("checkin.water.open_failed", error=exc)}

        match = re.search(r"name=['\"]comment_post_ID['\"]\s+value=['\"](\d+)['\"]", page)
        if not match:
            match = re.search(r"comment_post_ID.*?value=['\"](\d+)['\"]", page)
        if not match:
            return {"success": False, "message": tr("checkin.water.post_id_missing")}
        post_id = match.group(1)

        try:
            resp = self.session.post(
                f"{self.site}/wp-comments-post.php",
                data={
                    "comment": content,
                    "submit": "发布评论",  # i18n: ignore - form value expected by the Chinese site.
                    "comment_post_ID": post_id,
                    "comment_parent": "0",
                },
                timeout=30,
                allow_redirects=False,
                headers={"Referer": water_url},
            )
        except Exception as exc:
            return {"success": False, "message": tr("checkin.water.submit_failed", error=exc)}

        if resp.status_code == 302:
            cid = re.search(r"#comment-(\d+)", resp.headers.get("Location", ""))
            return {
                "success": True,
                "message": tr("checkin.water.published_id", id=cid.group(1)) if cid else tr("checkin.water.published"),
            }
        if resp.status_code == 409:
            detail = re.sub(r"\s+", " ", resp.text).strip()[:120]
            return {
                "success": False,
                "message": tr("checkin.water.duplicate_detail", detail=detail) if detail else tr("checkin.water.duplicate"),
            }
        return {"success": False, "message": tr("checkin.water.http_error", status=resp.status_code)}
