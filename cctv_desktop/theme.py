"""Shared Qt styling for the live monitor, playback and settings."""
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QPalette
from PySide6.QtWidgets import QApplication, QLabel

from .config import APP_DIR

ASSETS = APP_DIR / 'assets'


def icon(name: str) -> QIcon:
    return QIcon(str(ASSETS / 'icons' / f'{name}.svg'))


def heading(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName('heading')
    return label


def apply_theme(app: QApplication) -> None:
    app.setStyle('Fusion')
    for path in (ASSETS / 'fonts').glob('*.ttf'):
        QFontDatabase.addApplicationFont(str(path))
    font = QFont('Sarabun')
    font.setPointSizeF(10.5)
    app.setFont(font)

    pal = app.palette()
    for role, value in {
        QPalette.Window: '#13171e', QPalette.WindowText: '#e8edf5',
        QPalette.Base: '#191e27', QPalette.AlternateBase: '#202631',
        QPalette.Text: '#e8edf5', QPalette.Button: '#222a36', QPalette.ButtonText: '#e8edf5',
        QPalette.Highlight: '#295697', QPalette.HighlightedText: '#ffffff',
        QPalette.ToolTipBase: '#202938', QPalette.ToolTipText: '#edf3fd',
        QPalette.PlaceholderText: '#98a5b8', QPalette.Link: '#85b1ff',
    }.items():
        pal.setColor(role, QColor(value))
    for role in (QPalette.Text, QPalette.ButtonText, QPalette.WindowText):
        pal.setColor(QPalette.Disabled, role, QColor('#8491a5'))
    app.setPalette(pal)
    app.setStyleSheet(STYLE.replace('@icons', (ASSETS / 'icons').as_posix()))


STYLE = """
QToolBar { background: #191e27; border: 0; border-bottom: 1px solid #303845;
           padding: 5px 10px; spacing: 5px; }
QToolBar#navigation { padding: 6px 12px; background: #151a22; }
QToolBar::separator { background: #364050; width: 1px; margin: 5px 5px; }
QLabel#heading, QDockWidget::title { font-family: Kanit; font-weight: 500; font-size: 16px; }
QLabel#brand { font-family: Kanit; font-weight: 500; font-size: 19px; padding-left: 4px; }
QLabel#heading { padding-right: 5px; }
QLabel#muted, QLabel#eventCount { color: #aab7ca; }
QLabel#eventCount { padding: 3px 0; font-weight: 600; }
QToolButton, QPushButton { border: 1px solid transparent; border-radius: 6px; padding: 4px 8px; }
QPushButton { background: #252c38; border-color: #3b4657; }
QPushButton:hover, QToolButton:hover { background: #303b4c; border-color: #50627a; }
QPushButton:pressed, QToolButton:pressed { background: #354a67; }
QToolButton:checked { color: #bfd6ff; background: #233854; border-color: #405f89; }
QPushButton#primary { background: #305eab; color: white; border-color: #4c79c4; font-weight: 600; }
QPushButton#primary:hover { background: #376cbd; }
QPushButton:disabled, QPushButton#primary:disabled { color: #8491a5; background: #202632; border-color: #303845; }
QComboBox, QLineEdit, QAbstractSpinBox { background: #202631; border: 1px solid #3b4655;
                                        border-radius: 5px; padding: 3px 7px; }
QComboBox { padding-right: 21px; }
QComboBox::drop-down, QDateEdit[calendarPopup="true"]::drop-down { width: 19px; border: 0; }
QComboBox::down-arrow, QDateEdit[calendarPopup="true"]::down-arrow {
    width: 12px; height: 12px; image: url("@icons/chevron-down.svg"); }
QComboBox:editable QLineEdit, QAbstractSpinBox QLineEdit { background: transparent; border: 0; padding: 0; }
QComboBox:hover, QLineEdit:hover, QAbstractSpinBox:hover { border-color: #566780; }
QComboBox:focus, QLineEdit:focus, QAbstractSpinBox:focus, QToolButton:focus,
QPushButton:focus, QPushButton#primary:focus { border-color: #82aeff; }
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button { width: 17px; border: 0; }
QAbstractSpinBox::up-arrow { width: 12px; height: 10px; image: url("@icons/chevron-up.svg"); }
QAbstractSpinBox::down-arrow { width: 12px; height: 10px; image: url("@icons/chevron-down.svg"); }
QCheckBox, QRadioButton { spacing: 6px; }
QCheckBox::indicator { width: 14px; height: 14px; border: 1px solid #59667a;
                       border-radius: 3px; background: #202631; }
QCheckBox::indicator:checked { background: #305eab; border-color: #6396e0; image: url("@icons/check.svg"); }
QCheckBox::indicator:disabled { border-color: #394251; background: #303744; }
QRadioButton::indicator { width: 12px; height: 12px; border: 1px solid #7a889d; border-radius: 7px; background: #202631; }
QRadioButton::indicator:checked { border: 4px solid #6396e0; width: 6px; height: 6px; background: #ffffff; }
QToolButton[popupMode="2"] { padding-right: 20px; }
QToolButton::menu-indicator { subcontrol-origin: padding; subcontrol-position: right center; right: 5px;
                              width: 12px; height: 12px; image: url("@icons/chevron-down.svg"); }
QDockWidget::title { background: #1b212b; padding: 8px 12px; text-align: left; }
QMainWindow::separator { background: #2d3643; width: 3px; height: 3px; }
QMainWindow::separator:hover { background: #638ac2; }
QWidget#eventsPanel, QWidget#eventEmpty { background: #191e27; }
QWidget#cameraWall { background: #0d1016; }
QLabel#snapshot { background: #0d1117; border: 1px solid #313947; border-radius: 6px; }
QListWidget, QTableWidget { background: #171c24; border: 1px solid #313947; border-radius: 6px;
                            gridline-color: #313947; }
QListWidget::item { padding: 6px; border-bottom: 1px solid #29313e; }
QListWidget::item:hover { background: #232e3e; }
QListWidget::item:selected { background: #243b59; color: #edf4ff; }
QHeaderView::section { border: 0; border-right: 1px solid #35404f; padding: 4px 8px; background: #252d39; }
QTabWidget::pane { border: 1px solid #35404f; border-radius: 7px; padding: 5px; }
QTabBar::tab { padding: 7px 14px; color: #b0bdce; border-bottom: 2px solid transparent; }
QTabBar::tab:hover { background: #202937; }
QTabBar::tab:selected { border-bottom-color: #70a6ff; color: #edf4ff; background: #202b3b; }
QMenu { background: #202631; border: 1px solid #3b4655; padding: 4px; }
QMenu::item { padding: 5px 20px; border-radius: 4px; }
QMenu::item:selected { background: #294261; }
QMenu::separator { height: 1px; background: #374150; margin: 4px; }
QStatusBar { background: #191e27; border-top: 1px solid #303845; }
QStatusBar::item { border: 0; }
QLabel#engineStatus { padding: 2px 9px; }
"""
