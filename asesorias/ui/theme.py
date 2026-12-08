"""Paleta y hoja de estilos para los dos modos de apariencia."""

from PySide6.QtGui import QColor, QPalette

LIGHT = {
    "bg": "#f4f7f9", "surface": "#ffffff", "alternate": "#f2f6f7", "text": "#182d39",
    "muted": "#526674", "line": "#cfdbdf", "accent": "#006e60", "accent_hover": "#00594e",
    "highlight": "#d9f1ea", "nav": "#122733", "nav_hover": "#223b47", "nav_active": "#17584e",
}
DARK = {
    "bg": "#17232a", "surface": "#202e36", "alternate": "#263741", "text": "#edf5f5",
    "muted": "#aec1c9", "line": "#3d535f", "accent": "#58d7b7", "accent_hover": "#76e6ca",
    "highlight": "#284b46", "nav": "#101c23", "nav_hover": "#23404b", "nav_active": "#1e5048",
}


def apply_theme(app, appearance):
    c = DARK if appearance == "Oscuro" else LIGHT
    on_accent = "#102923" if appearance == "Oscuro" else "#ffffff"
    p = QPalette()
    colors = {
        "Window": c["bg"], "WindowText": c["text"], "Base": c["surface"],
        "Text": c["text"], "AlternateBase": c["alternate"], "Button": c["surface"],
        "ButtonText": c["text"], "Highlight": c["highlight"], "HighlightedText": c["text"],
        "Link": c["accent"], "PlaceholderText": c["muted"], "ToolTipBase": c["surface"],
        "ToolTipText": c["text"],
    }
    for role, color in colors.items():
        p.setColor(getattr(QPalette.ColorRole, role), QColor(color))
    app.setPalette(p)
    app.setStyleSheet(f"""
        QMainWindow, QDialog {{ background: {c['bg']}; }}
        QWidget#workArea {{ background: {c['bg']}; }}
        QFrame#SideNav {{ background: {c['nav']}; }}
        QLabel#Brand {{ color: #f0ffff; font-size: 24px; font-weight: 700; }}
        QLabel#NavFooter {{ color: #b3c7ce; font-size: 11px; }}
        QListWidget#Sections {{
            outline: 0; border: 0; background: transparent; color: #d9e8eb;
            font-size: 13px;
        }}
        QListWidget#Sections::item {{ border-radius: 7px; margin: 2px 0; padding: 9px 10px; }}
        QListWidget#Sections::item:hover {{ background: {c['nav_hover']}; }}
        QListWidget#Sections::item:selected {{ background: {c['nav_active']}; color: #ffffff; font-weight: 700; }}
        QLabel#PageTitle {{ font-size: 25px; font-weight: 700; }}
        QLabel#SectionTitle {{ font-size: 15px; font-weight: 700; }}
        QLabel#Muted, QLabel#MetricLabel {{ color: {c['muted']}; }}
        QFrame#MetricCard {{
            background: {c['surface']}; border: 1px solid {c['line']}; border-radius: 10px;
        }}
        QLabel#MetricValue {{ font-size: 22px; font-weight: 700; }}
        QPushButton {{
            border: 1px solid {c['line']}; border-radius: 6px; padding: 6px 10px;
            background: {c['surface']}; color: {c['text']};
        }}
        QPushButton:hover {{ border-color: {c['accent']}; }}
        QPushButton:pressed {{ background: {c['highlight']}; }}
        QPushButton:disabled {{ color: {c['muted']}; background: {c['alternate']}; }}
        QPushButton[primary="true"] {{
            color: {on_accent}; background: {c['accent']}; border-color: {c['accent']}; font-weight: 700;
        }}
        QPushButton[primary="true"]:hover {{ background: {c['accent_hover']}; }}
        QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox, QDateEdit, QDateTimeEdit, QTimeEdit, QComboBox {{
            background: {c['surface']}; border: 1px solid {c['line']}; border-radius: 5px; padding: 4px 6px;
        }}
        QLineEdit:focus, QComboBox:focus, QDateEdit:focus, QPlainTextEdit:focus {{ border-color: {c['accent']}; }}
        QComboBox::drop-down {{ border: 0; width: 20px; }}
        QGroupBox {{ border: 1px solid {c['line']}; border-radius: 8px; margin-top: 12px; padding: 8px; }}
        QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 4px; font-weight: 700; }}
        QTableView, QTreeView, QListView {{
            border: 1px solid {c['line']}; border-radius: 5px; gridline-color: {c['line']};
        }}
        QHeaderView::section {{
            padding: 6px; background: {c['alternate']}; border: 0; border-bottom: 1px solid {c['line']};
            font-weight: 600; color: {c['text']};
        }}
        QTabWidget::pane {{ border: 1px solid {c['line']}; border-radius: 6px; padding: 4px; }}
        QTabBar::tab {{ padding: 8px 12px; color: {c['muted']}; border-bottom: 2px solid transparent; }}
        QTabBar::tab:selected {{ color: {c['text']}; border-bottom-color: {c['accent']}; }}
        QStatusBar {{ color: {c['muted']}; }}
    """)
