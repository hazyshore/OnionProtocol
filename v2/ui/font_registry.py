"""主题包内置字体的注册表。

当前应用从不加载字体文件，只用系统已装的 family 名。主题包可携带 .ttf/.otf，
这里用 QFontDatabase 注册它们，并管理生命周期：切换主题时回收上一个主题注册的
字体，避免 font id 泄漏与 family 冲突。

addApplicationFont 注册后，文件内的真实 family 名常与文件名不同（例如 SmileySans
对应 "得意黑"），需用 applicationFontFamilies(id) 取回真实 family 回填到主题。

注意：所有 Qt 调用都做了容错——注册失败（返回 -1）只记日志、跳过，绝不抛异常。
"""

from pathlib import Path

from PySide6.QtGui import QFontDatabase


class FontRegistry:
    _instance: "FontRegistry | None" = None

    def __init__(self):
        # ref -> list[font_id]
        self._registered: dict[str, list[int]] = {}
        # ref -> {family_file/mono_family_file: real Qt family name}
        self._families: dict[str, dict[str, str]] = {}
        self._active_ref: str | None = None

    @classmethod
    def instance(cls) -> "FontRegistry":
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    def register(self, ref: str, font_files) -> dict[str, str]:
        """注册一组字体文件，返回 {声明键: 真实 family 名}。已注册过的 ref 直接跳过。"""
        if not ref:
            return {}
        if ref in self._registered:
            return dict(self._families.get(ref, {}))
        ids: list[int] = []
        families: dict[str, str] = {}
        for key, path in font_files or ():
            try:
                font_id = QFontDatabase.addApplicationFont(str(path))
            except Exception:
                font_id = -1
            if font_id == -1:
                continue
            ids.append(font_id)
            try:
                names = QFontDatabase.applicationFontFamilies(font_id)
            except Exception:
                names = []
            if names:
                families[key] = names[0]
        self._registered[ref] = ids
        self._families[ref] = dict(families)
        return dict(families)

    def release(self, ref: str) -> None:
        ids = self._registered.pop(ref, None)
        self._families.pop(ref, None)
        if not ids:
            return
        for font_id in ids:
            try:
                QFontDatabase.removeApplicationFont(font_id)
            except Exception:
                pass
        if self._active_ref == ref:
            self._active_ref = None

    def switch(self, new_ref: str, font_files) -> dict[str, str]:
        """切到新主题：先回收上一个激活主题的字体，再注册新主题字体。"""
        if self._active_ref and self._active_ref != new_ref:
            self.release(self._active_ref)
        families = self.register(new_ref, font_files)
        if new_ref:
            self._active_ref = new_ref
        return families
