from PySide6.QtWidgets import QLabel, QPlainTextEdit, QDialogButtonBox

from app.i18n import tr
from core.koi_loader.author_rules import parse_author_rules
from ui.dialogs import ThemedDialog


class AuthorRulesDialog(ThemedDialog):
    def __init__(self, rules: str, parent=None):
        super().__init__(parent, title=tr("share.cleanup.author_rules.title"))
        self.resize(560, 440)
        hint = QLabel(tr("share.cleanup.author_rules.hint"), self)
        hint.setWordWrap(True)
        self.content_layout.addWidget(hint)
        self.editor = QPlainTextEdit(self)
        self.editor.setPlainText(rules)
        self.content_layout.addWidget(self.editor)
        self.error_label = QLabel(self)
        self.error_label.setWordWrap(True)
        self.content_layout.addWidget(self.error_label)
        buttons = QDialogButtonBox(self)
        buttons.addButton(tr("common.save"), QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton(tr("common.cancel"), QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.content_layout.addWidget(buttons)

    def accept(self):
        try:
            parse_author_rules(self.editor.toPlainText())
        except ValueError as exc:
            self.error_label.setText(str(exc))
            return
        super().accept()
