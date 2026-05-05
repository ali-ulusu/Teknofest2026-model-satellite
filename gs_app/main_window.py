import re
import time
from datetime import datetime
from collections import deque

import cv2
import pyqtgraph as pg
import serial.tools.list_ports
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QColor, QImage, QPixmap, QTextCharFormat, QTextCursor
from PyQt5.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from gs_app.constants import (
    APP_STYLESHEET,
    BAUD_RATES,
    MAX_GRAPH_POINTS,
    RAW_TEXT_MAX_LINES,
    TELEMETRY_HEADERS,
)
from gs_app.logging_utils import GroundStationCsvLogger
from gs_app.telemetry import TelemetryParseError, decode_alarm_state, parse_telemetry_line, status_to_label
from gs_app.telecommand import TelecommandPacker
from gs_app.widgets import ArasPanel, AttitudeWidget, GpsMapWidget, MetricCard
from gs_app.workers import SerialWorker, VideoWorker


RHRHRH_PATTERN = re.compile(r"^[0-2][Rr][0-2][Gg][0-2][Bb]$")
START_TELEMETRY_TEXT = "Telemetri Başlat"
STOP_TELEMETRY_TEXT = "Telemetri Durdur"
MANUAL_SEPARATION_LABEL = "AYRILMA"
EMERGENCY_PARACHUTE_LABEL = "PARASUT"
TIME_AXIS_LABEL = "zaman(s)"


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Teknofest 2026 Yer İstasyonu")
        self.resize(1360, 820)
        self.setStyleSheet(APP_STYLESHEET)

        self.csv_logger = GroundStationCsvLogger()
        self.serial_worker: SerialWorker | None = None
        self.video_worker: VideoWorker | None = None
        self._last_alarm_beep = 0.0
        self._live_follow_enabled = True
        self._internal_range_update = False
        self._graph_window_seconds = 45.0
        self._sample_index = 0

        self._x_data: deque[float] = deque(maxlen=MAX_GRAPH_POINTS)
        self._series: dict[str, deque[float]] = {
            "pressure": deque(maxlen=MAX_GRAPH_POINTS),
            "altitude": deque(maxlen=MAX_GRAPH_POINTS),
            "descent_speed": deque(maxlen=MAX_GRAPH_POINTS),
            "temperature": deque(maxlen=MAX_GRAPH_POINTS),
            "battery": deque(maxlen=MAX_GRAPH_POINTS),
        }

        self._build_ui()
        self.refresh_ports()
        self._show_status_message(
            f"CSV: {self.csv_logger.telemetry_csv_path.name} | Alarm: {self.csv_logger.alarm_csv_path.name}"
        )

    def _show_status_message(self, text: str, timeout_ms: int = 0) -> None:
        bar = self.statusBar()
        if bar is not None:
            bar.showMessage(text, timeout_ms)

    def _build_ui(self) -> None:
        content = QWidget()
        content.setObjectName("rootContent")
        root_layout = QVBoxLayout(content)
        root_layout.setContentsMargins(8, 8, 8, 8)
        root_layout.setSpacing(8)

        root_layout.addWidget(self._build_control_panel())

        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.addWidget(self._build_top_panel())
        splitter.addWidget(self._build_bottom_panel())
        splitter.setSizes([780, 220])
        splitter.setStretchFactor(0, 5)
        splitter.setStretchFactor(1, 1)
        splitter.setChildrenCollapsible(False)
        root_layout.addWidget(splitter)

        content.setMinimumSize(1120, 1000)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(content)
        self.setCentralWidget(scroll)

    def _build_control_panel(self) -> QWidget:
        panel = QGroupBox("Kontrol")
        layout = QVBoxLayout(panel)
        row1 = QHBoxLayout()
        row2 = QHBoxLayout()

        self.port_combo = QComboBox()
        self.port_combo.setMinimumWidth(170)

        self.baud_combo = QComboBox()
        self.baud_combo.setMinimumWidth(110)
        for baud in BAUD_RATES:
            self.baud_combo.addItem(str(baud))
        self.baud_combo.setCurrentText("115200")

        self.simulation_check = QCheckBox("Simülasyon")
        self.simulation_check.setChecked(True)

        self.competition_mode_check = QCheckBox("Yarışma Modu (1 Hz)")
        self.competition_mode_check.setChecked(True)
        self.simulation_check.toggled.connect(self.on_simulation_mode_toggled)

        self.team_no_edit = QLineEdit("0000")
        self.team_no_edit.setMaximumWidth(90)

        refresh_btn = QPushButton("Port Yenile")
        refresh_btn.clicked.connect(self.refresh_ports)

        self.connect_btn = QPushButton(START_TELEMETRY_TEXT)
        self.connect_btn.clicked.connect(self.toggle_serial_connection)

        self.live_follow_check = QCheckBox("Grafik Takip")
        self.live_follow_check.setChecked(True)
        self.live_follow_check.toggled.connect(self.on_live_follow_toggled)
        self.follow_status_label = QLabel("Takip: AÇIK")
        self.follow_status_label.setStyleSheet("color:#8fd3ff; font-weight:600;")

        self.command_edit = QLineEdit("2R0G1B")
        self.command_edit.setMaximumWidth(100)
        self.send_command_btn = QPushButton("RHRHRH Gönder")
        self.send_command_btn.clicked.connect(self.send_bonus_command)

        self.send_separation_btn = QPushButton("Manuel Ayrılma Gönder")
        self.send_separation_btn.clicked.connect(self.send_manual_separation_command)

        self.send_parachute_btn = QPushButton("Acil Paraşüt Aç Gönder")
        self.send_parachute_btn.clicked.connect(self.send_emergency_parachute_command)

        self.video_source_edit = QLineEdit("0")
        self.video_source_edit.setPlaceholderText("0 veya rtsp://...")
        self.video_source_edit.setMinimumWidth(190)

        self.video_toggle_btn = QPushButton("Video Başlat")
        self.video_toggle_btn.clicked.connect(self.toggle_video)

        row1.addWidget(QLabel("Port"))
        row1.addWidget(self.port_combo)
        row1.addWidget(QLabel("Baud"))
        row1.addWidget(self.baud_combo)
        row1.addWidget(self.simulation_check)
        row1.addWidget(self.competition_mode_check)
        row1.addWidget(QLabel("Takım"))
        row1.addWidget(self.team_no_edit)
        row1.addWidget(refresh_btn)
        row1.addWidget(self.connect_btn)
        row1.addWidget(self.live_follow_check)
        row1.addWidget(self.follow_status_label)
        row1.addStretch(1)

        row2.addWidget(QLabel("Bonus"))
        row2.addWidget(self.command_edit)
        row2.addWidget(self.send_command_btn)
        row2.addSpacing(14)
        row2.addWidget(self.send_separation_btn)
        row2.addSpacing(8)
        row2.addWidget(self.send_parachute_btn)
        row2.addStretch(1)

        row2.addSpacing(14)
        row2.addWidget(QLabel("Video Kaynağı"))
        row2.addWidget(self.video_source_edit)
        row2.addWidget(self.video_toggle_btn)
        row2.addStretch(1)

        layout.addLayout(row1)
        layout.addLayout(row2)

        self.on_simulation_mode_toggled(self.simulation_check.isChecked())

        return panel

    def _build_top_panel(self) -> QWidget:
        wrapper = QWidget()
        layout = QHBoxLayout(wrapper)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        left_container = QWidget()
        left_vbox = QVBoxLayout(left_container)
        left_vbox.setSpacing(4)
        left_vbox.setContentsMargins(0, 0, 0, 0)

        graph_group = QGroupBox("Gerçek Zamanlı Telemetri Grafikleri (Üst Bölüm)")
        graph_layout = QGridLayout(graph_group)
        graph_layout.setHorizontalSpacing(8)
        graph_layout.setVerticalSpacing(10)
        for column in range(6):
            graph_layout.setColumnStretch(column, 1)
        graph_layout.setRowStretch(0, 1)
        graph_layout.setRowStretch(1, 1)

        self.graph_curves: dict[str, pg.PlotDataItem] = {}
        self.graph_widgets: dict[str, pg.PlotWidget] = {}

        self._add_graph(graph_layout, 0, 0, "pressure", "BASINÇ", "hPa", (88, 166, 232), col_span=2)
        self._add_graph(graph_layout, 0, 2, "altitude", "YÜKSEKLİK", "m", (87, 204, 153), col_span=2)
        self._add_graph(graph_layout, 0, 4, "descent_speed", "İNİŞ HIZI", "m/s", (244, 162, 97), col_span=2)
        self._add_graph(graph_layout, 1, 0, "temperature", "SICAKLIK", "°C", (232, 104, 146), col_span=3)
        self._add_graph(
            graph_layout,
            1,
            3,
            "battery",
            "PİL GERİLİMİ",
            "V",
            (187, 136, 249),
            col_span=3,
        )

        map_group = QGroupBox("GPS Harita")
        map_layout = QVBoxLayout(map_group)
        self.map_widget = GpsMapWidget()
        self.map_widget.setMinimumHeight(180)
        map_layout.addWidget(self.map_widget)

        left_vbox.addWidget(graph_group, 3)
        left_vbox.addWidget(map_group, 1)

        side_container = QWidget()
        side_layout = QVBoxLayout(side_container)
        side_layout.setSpacing(6)
        side_layout.setContentsMargins(4, 4, 4, 4)

        self.packet_card = MetricCard("Paket No")
        self.status_card = MetricCard("Uydu Statüsü")
        self.time_card = MetricCard("Gönderme Saati")
        self.rhrhrh_card = MetricCard("RHRHRH")

        telemetry_group = QGroupBox("Anlık Telemetri")
        telemetry_layout = QGridLayout(telemetry_group)
        telemetry_layout.setHorizontalSpacing(6)
        telemetry_layout.setVerticalSpacing(6)
        self.pressure_card = MetricCard("Basınç")
        self.altitude_card = MetricCard("Yükseklik")
        self.descent_speed_card = MetricCard("İniş Hızı")
        self.temperature_card = MetricCard("Sıcaklık")
        self.battery_card = MetricCard("Pil Gerilimi")
        self.gps_lat_card = MetricCard("GPS Latitude")
        self.gps_lon_card = MetricCard("GPS Longitude")
        self.gps_alt_card = MetricCard("GPS Altitude")

        telemetry_cards = [
            self.packet_card,
            self.status_card,
            self.time_card,
            self.rhrhrh_card,
            self.pressure_card,
            self.altitude_card,
            self.descent_speed_card,
            self.temperature_card,
            self.battery_card,
            self.gps_lat_card,
            self.gps_lon_card,
            self.gps_alt_card,
        ]
        for index, card in enumerate(telemetry_cards):
            telemetry_layout.addWidget(card, index // 2, index % 2)

        attitude_group = QGroupBox("Yönelim")
        attitude_layout = QVBoxLayout(attitude_group)
        self.attitude_widget = AttitudeWidget()
        self.attitude_widget.setMinimumHeight(250)
        attitude_layout.addWidget(self.attitude_widget)

        aras_group = QGroupBox("ARAS")
        aras_layout = QVBoxLayout(aras_group)
        aras_group.setMinimumHeight(160)
        self.aras_panel = ArasPanel()
        self.aras_panel.setFrameShape(QFrame.NoFrame)
        aras_layout.addWidget(self.aras_panel)

        video_group = QGroupBox("Canlı Video")
        video_layout = QVBoxLayout(video_group)
        video_group.setMinimumHeight(180)
        self.video_label = QLabel("Video başlatılmadı")
        self.video_label.setMinimumSize(240, 140)
        self.video_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.video_label.setStyleSheet("background-color:#0a1219; border:1px solid #2f4759;")
        self.video_status_label = QLabel("Kayıt: -")
        video_layout.addWidget(self.video_label)
        video_layout.addWidget(self.video_status_label)

        side_layout.addWidget(telemetry_group, 2)
        side_layout.addWidget(attitude_group, 3)
        side_layout.addWidget(aras_group, 2)
        side_layout.addWidget(video_group, 2)

        side_scroll = QScrollArea()
        side_scroll.setWidgetResizable(True)
        side_scroll.setWidget(side_container)
        side_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        side_scroll.setMinimumWidth(320)

        side_group = QWidget()
        side_group_layout = QVBoxLayout(side_group)
        side_group_layout.setContentsMargins(0, 0, 0, 0)
        side_group_layout.setSpacing(0)
        side_group_layout.addWidget(side_scroll)

        layout.addWidget(left_container, 3)
        layout.addWidget(side_group, 2)
        return wrapper

    def _build_bottom_panel(self) -> QWidget:
        wrapper = QWidget()
        layout = QHBoxLayout(wrapper)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        telemetry_group = QGroupBox("Ham Telemetri Akışı (Alt Bölüm)")
        telemetry_layout = QVBoxLayout(telemetry_group)
        telemetry_header = QLabel(" | ".join(TELEMETRY_HEADERS))
        telemetry_header.setWordWrap(True)
        telemetry_header.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        telemetry_header.setStyleSheet(
            "color:#9ec3dd; background:#0f1f2c; border:1px solid #28465c;"
            "padding:6px; border-radius:6px; font-size:10px;"
        )

        self.raw_text = QPlainTextEdit()
        self.raw_text.setReadOnly(True)
        self.raw_text.setPlaceholderText("Ham telemetri satırı burada otomatik kayar")
        self.raw_text.setStyleSheet(
            "background:#09131c; color:#d8e8f4; border:1px solid #274152;"
            "font-family:'Menlo','Consolas','Courier New',monospace; font-size:11px;"
        )
        self.raw_text.setMinimumHeight(180)

        telemetry_layout.addWidget(telemetry_header)
        telemetry_layout.addWidget(self.raw_text)

        command_group = QGroupBox("Telekomut Akışı")
        command_layout = QVBoxLayout(command_group)
        command_header = QLabel("TARİH | SAAT | TELEKOMUT")
        command_header.setWordWrap(True)
        command_header.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        command_header.setStyleSheet(
            "color:#9ec3dd; background:#0f1f2c; border:1px solid #28465c;"
            "padding:6px; border-radius:6px; font-size:10px;"
        )

        self.command_text = QPlainTextEdit()
        self.command_text.setReadOnly(True)
        self.command_text.setPlaceholderText("Telekomutlar burada listelenir")
        self.command_text.setStyleSheet(
            "background:#09131c; color:#d8e8f4; border:1px solid #274152;"
            "font-family:'Menlo','Consolas','Courier New',monospace; font-size:11px;"
        )
        self.command_text.setMinimumHeight(180)
        self.command_text.setMinimumWidth(260)

        command_layout.addWidget(command_header)
        command_layout.addWidget(self.command_text)

        layout.addWidget(telemetry_group, 3)
        layout.addWidget(command_group, 1)
        return wrapper

    def _add_graph(
        self,
        layout: QGridLayout,
        row: int,
        col: int,
        key: str,
        title: str,
        y_unit: str,
        color: tuple[int, int, int],
        row_span: int = 1,
        col_span: int = 1,
    ) -> None:
        plot = pg.PlotWidget()
        plot.setBackground("#0c161f")
        plot.showGrid(x=True, y=True, alpha=0.2)
        plot.setMinimumSize(220, 176)
        plot.setMaximumHeight(300)
        plot.setTitle(f"{title} ({y_unit})", color="#9dc0d9", size="9pt")
        
        # Sol eksen (y) — birim parantezli ve eksene yakın.
        plot.setLabel("left", f"({y_unit})", color="#7fa6c2", size="8pt")
        plot.getAxis("left").setTextPen("#7fa6c2")
        plot.getAxis("left").setPen(pg.mkPen(color="#2e4f63", width=1))
        plot.getAxis("left").setStyle(tickTextOffset=0, autoExpandTextSpace=True)
        plot.getAxis("left").setWidth(70)

        # Alt eksen (x) — her grafikte gösterilir.
        bottom_axis = plot.getAxis("bottom")
        plot.setLabel("bottom", TIME_AXIS_LABEL, color="#7fa6c2", size="10pt")
        bottom_axis.showLabel(True)
        bottom_axis.setTextPen("#7fa6c2")
        bottom_axis.setPen(pg.mkPen(color="#2e4f63", width=1))
        bottom_axis.setStyle(
            tickLength=-5,
            tickTextOffset=1,
            showValues=True,
            autoExpandTextSpace=True,
        )
        bottom_axis.setHeight(32)
        plot.showAxis("bottom", True)

        plot_item = plot.getPlotItem()
        if plot_item is None:
            return
        view_box = plot_item.getViewBox()
        view_box.sigRangeChanged.connect(
            lambda *args, graph_key=key: self.on_graph_range_changed(graph_key, *args)
        )
        
        curve = plot.plot([], [], pen=pg.mkPen(color=color, width=2))
        self.graph_curves[key] = curve
        self.graph_widgets[key] = plot

        layout.addWidget(plot, row, col, row_span, col_span)

    def refresh_ports(self) -> None:
        current = self.port_combo.currentText()
        ports = [port.device for port in serial.tools.list_ports.comports()]
        self.port_combo.clear()
        self.port_combo.addItems(ports)
        if current in ports:
            self.port_combo.setCurrentText(current)

    def toggle_serial_connection(self) -> None:
        if self.serial_worker and self.serial_worker.isRunning():
            self.stop_serial_connection()
            return
        self.start_serial_connection()

    def start_serial_connection(self) -> None:
        simulation_mode = self.simulation_check.isChecked()
        competition_mode = self.competition_mode_check.isChecked()
        port_name = self.port_combo.currentText().strip()

        self._sample_index = 0
        self._x_data.clear()
        for series in self._series.values():
            series.clear()

        if not simulation_mode and not port_name:
            QMessageBox.warning(self, "Telemetri", "Port seçmeden bağlantı başlatılamaz")
            return

        baud = int(self.baud_combo.currentText())
        team_no = self.team_no_edit.text().strip() or "0000"

        self.serial_worker = SerialWorker(
            port_name=port_name,
            baud_rate=baud,
            simulation_mode=simulation_mode,
            competition_mode=competition_mode,
            team_no=team_no,
            parent=self,
        )
        self.serial_worker.line_received.connect(self.on_line_received)
        self.serial_worker.connection_state.connect(self.on_connection_state)
        self.serial_worker.error.connect(self.on_serial_error)
        self.serial_worker.command_sent.connect(self.on_command_sent)
        self.serial_worker.start()

        self.map_widget.set_telemetry_active(True)
        self.map_widget.prepare_new_track_segment()

        self.connect_btn.setText(STOP_TELEMETRY_TEXT)
        self.port_combo.setEnabled(False)
        self.baud_combo.setEnabled(False)
        self.simulation_check.setEnabled(False)
        self.competition_mode_check.setEnabled(False)

    def stop_serial_connection(self) -> None:
        if self.serial_worker:
            self.serial_worker.stop()
            self.serial_worker = None

        self.map_widget.set_telemetry_active(False)

        self.connect_btn.setText(START_TELEMETRY_TEXT)
        self.port_combo.setEnabled(True)
        self.baud_combo.setEnabled(True)
        self.simulation_check.setEnabled(True)
        self.on_simulation_mode_toggled(self.simulation_check.isChecked())

    def on_connection_state(self, connected: bool, message: str) -> None:
        self._show_status_message(message)
        if not connected and (not self.serial_worker or not self.serial_worker.isRunning()):
            self.connect_btn.setText(START_TELEMETRY_TEXT)
            self.port_combo.setEnabled(True)
            self.baud_combo.setEnabled(True)
            self.simulation_check.setEnabled(True)
            self.on_simulation_mode_toggled(self.simulation_check.isChecked())

    def on_simulation_mode_toggled(self, enabled: bool) -> None:
        self.competition_mode_check.setEnabled(enabled)

    def on_serial_error(self, text: str) -> None:
        self._show_status_message(text, 5000)
        self._append_raw_line(f"[SERIAL-ERROR] {text}")

    def on_command_sent(self, command: str) -> None:
        timestamp = datetime.now().strftime("%d/%m/%Y %H:%M:%S")
        self._append_raw_line(f"{timestamp} [CMD] {command}")
        self._append_command_line(f"{timestamp} [CMD] {command}")

    def _send_control_command(
        self,
        payload: bytes,
        title: str,
        iot_command: str | None = None,
        label_prefix: str | None = None,
    ) -> bool:
        if not payload:
            QMessageBox.warning(self, title, "Komut boş olamaz")
            return False

        if not self.serial_worker or not self.serial_worker.isRunning():
            QMessageBox.warning(self, title, "Önce telemetri bağlantısını başlatın")
            return False

        prefix = label_prefix or title
        label = f"{prefix}: {self._format_frame_label(payload, iot_command)}"
        self.serial_worker.queue_command(payload, label, iot_command=iot_command)
        self._show_status_message(f"{title} komutu gönderildi", 3500)
        return True

    def send_bonus_command(self) -> None:
        command = self.command_edit.text().strip().upper()
        if not RHRHRH_PATTERN.match(command):
            QMessageBox.warning(
                self,
                "Bonus Komut",
                "Komut formatı hatalı. Beklenen: [0-2]R[0-2]G[0-2]B (örn: 2R0G1B)",
            )
            return

        payload = TelecommandPacker.build_iot_packet(command)
        self._send_control_command(payload, "Bonus Komut", iot_command=command, label_prefix="BONUS RHRHRH")

    def send_manual_separation_command(self) -> None:
        payload = TelecommandPacker.build_disconnect_packet()
        self._send_control_command(payload, "Manuel Ayrılma", label_prefix="AYRILMA")

    def send_emergency_parachute_command(self) -> None:
        payload = TelecommandPacker.build_parachute_packet()
        self._send_control_command(payload, "Acil Paraşüt", label_prefix="PARASUT")

    @staticmethod
    def _format_frame_label(payload: bytes, iot_command: str | None) -> str:
        if len(payload) < 5:
            return " ".join(f"0x{byte:02X}" for byte in payload)

        sync1 = payload[0]
        sync2 = payload[1]
        opcode = payload[2]
        checksum = payload[-2]
        terminator = payload[-1]

        parts = [f"0x{sync1:02X}", f"0x{sync2:02X}", f"0x{opcode:02X}"]
        if iot_command:
            parts.append(iot_command)
        parts.append(f"0x{checksum:02X}")
        parts.append(f"0x{terminator:02X}")
        return " ".join(parts)

    def on_live_follow_toggled(self, enabled: bool) -> None:
        self._live_follow_enabled = enabled
        self.follow_status_label.setText("Takip: AÇIK" if enabled else "Takip: KAPALI")
        self._apply_live_follow_ranges()

    def on_graph_range_changed(self, key: str, *_args) -> None:
        if self._internal_range_update or not self._live_follow_enabled or not self._x_data:
            return

        plot = self.graph_widgets.get(key)
        if plot is None:
            return

        x_range = plot.getViewBox().viewRange()[0]
        latest_x = self._x_data[-1]
        if x_range[1] < latest_x - 0.5:
            self._live_follow_enabled = False
            self.live_follow_check.setChecked(False)
            self.follow_status_label.setText("Takip: KAPALI")

    def _apply_live_follow_ranges(self) -> None:
        if not self._x_data or not self._live_follow_enabled:
            return

        latest_x = self._x_data[-1]
        x_min = max(0.0, latest_x - self._graph_window_seconds)
        x_max = latest_x + 1.0

        self._internal_range_update = True
        try:
            for key, plot in self.graph_widgets.items():
                y_values = list(self._series[key])
                if not y_values:
                    continue

                visible_y = y_values[-min(len(y_values), int(self._graph_window_seconds) + 2):]
                y_min = min(visible_y)
                y_max = max(visible_y)
                if abs(y_max - y_min) < 1e-6:
                    y_min -= 0.5
                    y_max += 0.5
                margin = (y_max - y_min) * 0.12
                plot.setXRange(x_min, x_max)
                plot.setYRange(y_min - margin, y_max + margin)
        finally:
            self._internal_range_update = False

    def on_line_received(self, raw_line: str) -> None:
        self._append_raw_line(raw_line)

        try:
            packet = parse_telemetry_line(raw_line)
        except TelemetryParseError as exc:
            self.csv_logger.log_parse_error(raw_line, str(exc))
            self._append_raw_line(f"[PARSE-ERROR] {exc}")
            return

        alarms = decode_alarm_state(packet)
        self.csv_logger.log_packet(packet, alarms)

        self.packet_card.set_value(str(packet.packet_no))
        self.status_card.set_value(status_to_label(packet.status))
        self.time_card.set_value(packet.send_time)
        self.rhrhrh_card.set_value(packet.rhrhrh)
        self.pressure_card.set_value(f"{packet.pressure:.2f} Pa")
        self.altitude_card.set_value(f"{packet.altitude:.2f} m")
        self.descent_speed_card.set_value(f"{packet.descent_speed:.2f} m/s")
        self.temperature_card.set_value(f"{packet.temperature:.2f} C")
        self.battery_card.set_value(f"{packet.battery_voltage:.2f} V")
        self.gps_lat_card.set_value(f"{packet.gps_latitude:.6f}")
        self.gps_lon_card.set_value(f"{packet.gps_longitude:.6f}")
        self.gps_alt_card.set_value(f"{packet.gps_altitude:.2f} m")

        self.aras_panel.update_code(packet.error_code)
        self.attitude_widget.set_attitude(packet.pitch, packet.roll, packet.yaw)
        self.map_widget.update_position(
            packet.gps_latitude,
            packet.gps_longitude,
            packet.gps_altitude,
            auto_center=self._live_follow_enabled,
        )

        if alarms.any_alarm:
            now = time.time()
            if now - self._last_alarm_beep > 1.0:
                QApplication.beep()
                self._last_alarm_beep = now

        self._sample_index += 1
        self._x_data.append(float(self._sample_index))
        self._series["pressure"].append(packet.pressure)
        self._series["altitude"].append(packet.altitude)
        self._series["descent_speed"].append(packet.descent_speed)
        self._series["temperature"].append(packet.temperature)
        self._series["battery"].append(packet.battery_voltage)

        x = list(self._x_data)
        for key, curve in self.graph_curves.items():
            curve.setData(x, list(self._series[key]))

        self._apply_live_follow_ranges()

    def _append_raw_line(self, text: str) -> None:
        self._append_text_line(self.raw_text, text)

    def _append_command_line(self, text: str) -> None:
        self._append_text_line(self.command_text, text)

    def _append_text_line(self, target: QPlainTextEdit, text: str) -> None:
        clean_text = text.rstrip("\n")
        cursor = target.textCursor()
        cursor.movePosition(QTextCursor.End)

        fmt = self._format_for_raw_line(clean_text)
        default_fmt = QTextCharFormat()
        if fmt is None:
            cursor.insertText(clean_text)
            cursor.insertText("\n")
        else:
            cursor.insertText(clean_text, fmt)
            cursor.insertText("\n", default_fmt)

        cursor.setCharFormat(default_fmt)

        target.setTextCursor(cursor)
        target.ensureCursorVisible()

        while target.blockCount() > RAW_TEXT_MAX_LINES:
            cursor = target.textCursor()
            cursor.movePosition(QTextCursor.Start)
            cursor.select(QTextCursor.BlockUnderCursor)
            cursor.removeSelectedText()
            cursor.deleteChar()

    @staticmethod
    def _format_for_raw_line(text: str) -> QTextCharFormat | None:
        if "SIM-CMD>AYRILMA:" in text:
            color = QColor("#ff6b6b")
        elif "SIM-CMD>PARASUT:" in text:
            color = QColor("#f4d35e")
        elif "SIM-CMD>BONUS RHRHRH:" in text:
            color = QColor("#4da3ff")
        else:
            return None

        fmt = QTextCharFormat()
        fmt.setForeground(color)
        return fmt

    def toggle_video(self) -> None:
        if self.video_worker and self.video_worker.isRunning():
            self.stop_video()
            return
        self.start_video()

    def start_video(self) -> None:
        self.video_worker = VideoWorker(self.video_source_edit.text(), parent=self)
        self.video_worker.frame_ready.connect(self.on_video_frame)
        self.video_worker.status.connect(self.on_video_status)
        self.video_worker.error.connect(self.on_video_error)
        self.video_worker.start()
        self.video_toggle_btn.setText("Video Durdur")

    def stop_video(self) -> None:
        if self.video_worker:
            self.video_worker.stop()
            self.video_worker = None
        self.video_toggle_btn.setText("Video Başlat")

    def on_video_status(self, text: str) -> None:
        self.video_status_label.setText(text)
        self._show_status_message(text, 5000)

    def on_video_error(self, text: str) -> None:
        self.video_status_label.setText(text)
        self._show_status_message(text, 6000)
        self.stop_video()

    def on_video_frame(self, frame) -> None:
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        h, w, ch = rgb.shape
        bytes_per_line = ch * w
        image = QImage(rgb.data, w, h, bytes_per_line, QImage.Format_RGB888)
        pixmap = QPixmap.fromImage(image)
        pixmap = pixmap.scaled(
            self.video_label.size(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self.video_label.setPixmap(pixmap)

    def closeEvent(self, a0) -> None:  # noqa: N802
        self.stop_video()
        self.stop_serial_connection()
        self.csv_logger.close()
        super().closeEvent(a0)
