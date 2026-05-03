from pathlib import Path

TELEMETRY_HEADERS = [
    "PAKET NUMARASI",
    "UYDU STATÜSÜ",
    "HATA KODU",
    "GÖNDERME SAATİ",
    "BASINÇ",
    "YÜKSEKLİK",
    "İNİŞ HIZI",
    "SICAKLIK",
    "PİL GERİLİMİ",
    "GPS LATITUDE",
    "GPS LONGITUDE",
    "GPS ALTITUDE",
    "PITCH",
    "ROLL",
    "YAW",
    "RHRHRH",
    "TAKIM NO",
]

# NOTE:
# - Header names are kept exactly aligned with telemetry format names.
# - Units row is written as a second CSV row to satisfy the competition note.
TELEMETRY_UNITS = [
    "adet",
    "kod",
    "bit",
    "gün/ay/yıl saat:dakika:saniye",
    "Pa",
    "m",
    "m/s",
    "C",
    "V",
    "derece",
    "derece",
    "m",
    "derece",
    "derece",
    "derece",
    "kod",
    "kod",
]

STATUS_LABELS = {
    0: "Uçuşa Hazır",
    1: "Yükselme",
    2: "Model Uydu İniş",
    3: "Ayrılma",
    4: "Görev Yükü İniş",
    5: "Kurtarma",
}

BAUD_RATES = [1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200]

LOG_DIR = Path("logs")
VIDEO_LOG_DIR = LOG_DIR / "video"

MAX_GRAPH_POINTS = 300
RAW_TEXT_MAX_LINES = 1500

APP_STYLESHEET = """
QMainWindow {
    background-color: #0f1720;
}
QScrollArea {
    border: none;
    background-color: #0f1720;
}
QScrollArea > QWidget > QWidget {
    background-color: #0f1720;
}
QWidget {
    color: #dce8ef;
    font-family: "Helvetica Neue", "Helvetica", "Arial", sans-serif;
    font-size: 11px;
}
QGroupBox {
    border: 1px solid #2a3a47;
    border-radius: 8px;
    margin-top: 8px;
    background-color: #13202b;
}
QGroupBox::title {
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 10px;
    padding: 0 4px;
    color: #90b4ce;
    font-weight: 600;
}
QPushButton {
    background-color: #1f6aa5;
    border: 1px solid #2e81c2;
    border-radius: 6px;
    padding: 5px 10px;
    color: #f0f7fd;
}
QPushButton:hover {
    background-color: #2679bb;
}
QPushButton:disabled {
    background-color: #324452;
    border-color: #324452;
    color: #a9b8c2;
}
QLineEdit, QComboBox, QPlainTextEdit {
    background-color: #0d1821;
    border: 1px solid #274152;
    border-radius: 6px;
    padding: 4px 10px 4px 6px;
    color: #e2edf5;
}
QComboBox {
    padding-right: 26px;
    min-height: 22px;
}
QComboBox::drop-down {
    width: 22px;
    border-left: 1px solid #274152;
}
QComboBox QAbstractItemView {
    background-color: #ffffff;
    color: #000000;
    selection-background-color: #cfe8ff;
    selection-color: #000000;
}
QComboBox QAbstractItemView::item {
    color: #000000;
}
QMessageBox {
    background-color: #ffffff;
    color: #000000;
}
QMessageBox QLabel {
    color: #000000;
}
QLabel[role='metric'] {
    color: #8eb2c9;
}
QSplitter::handle {
    background-color: #0f1720;
}
QSplitter::handle:horizontal {
    height: 6px;
}
QSplitter::handle:vertical {
    width: 6px;
}
"""
