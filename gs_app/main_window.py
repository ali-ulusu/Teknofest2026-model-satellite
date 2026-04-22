import re
import time
from collections import deque

import cv2
import pyqtgraph as pg
import serial.tools.list_ports
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QImage, QPixmap, QTextCursor
from PyQt5.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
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
from gs_app.widgets import ArasPanel, AttitudeWidget, GpsMapWidget, MetricCard
from gs_app.workers import SerialWorker, VideoWorker


RHRHRH_PATTERN = re.compile(r"^[0-2][Rr][0-2][Gg][0-2][Bb]$")
START_TELEMETRY_TEXT = "Telemetri Başlat"
STOP_TELEMETRY_TEXT = "Telemetri Durdur"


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

        self._x_data: deque[int] = deque(maxlen=MAX_GRAPH_POINTS)
        self._series: dict[str, deque[float]] = {
            "pressure": deque(maxlen=MAX_GRAPH_POINTS),
            "altitude": deque(maxlen=MAX_GRAPH_POINTS),
            "descent_speed": deque(maxlen=MAX_GRAPH_POINTS),
            "temperature": deque(maxlen=MAX_GRAPH_POINTS),
            "battery": deque(maxlen=MAX_GRAPH_POINTS),
            "gps_altitude": deque(maxlen=MAX_GRAPH_POINTS),
            "pitch": deque(maxlen=MAX_GRAPH_POINTS),
            "roll": deque(maxlen=MAX_GRAPH_POINTS),
            "yaw": deque(maxlen=MAX_GRAPH_POINTS),
        }

        self._build_ui()
        self.refresh_ports()
        self.statusBar().showMessage(
            f"CSV: {self.csv_logger.telemetry_csv_path.name} | Alarm: {self.csv_logger.alarm_csv_path.name}"
        )

    def _build_ui(self) -> None:
        root = QWidget()
        root_layout = QVBoxLayout(root)
        root_layout.setContentsMargins(8, 8, 8, 8)
        root_layout.setSpacing(8)

        root_layout.addWidget(self._build_control_panel())

        splitter = QSplitter(Qt.Vertical)
        splitter.addWidget(self._build_top_panel())
        splitter.addWidget(self._build_bottom_panel())
        splitter.setSizes([570, 220])
        root_layout.addWidget(splitter)

        self.setCentralWidget(root)

    def _build_control_panel(self) -> QWidget:
        panel = QGroupBox("Kontrol")
        layout = QHBoxLayout(panel)

        self.port_combo = QComboBox()
        self.port_combo.setMinimumWidth(130)

        self.baud_combo = QComboBox()
        for baud in BAUD_RATES:
            self.baud_combo.addItem(str(baud))
        self.baud_combo.setCurrentText("115200")

        self.simulation_check = QCheckBox("Simülasyon")
        self.simulation_check.setChecked(True)

        self.team_no_edit = QLineEdit("0000")
        self.team_no_edit.setMaximumWidth(90)

        refresh_btn = QPushButton("Port Yenile")
        refresh_btn.clicked.connect(self.refresh_ports)

        self.connect_btn = QPushButton(START_TELEMETRY_TEXT)
        self.connect_btn.clicked.connect(self.toggle_serial_connection)

        self.command_edit = QLineEdit("2R0G1B")
        self.command_edit.setMaximumWidth(100)
        self.send_command_btn = QPushButton("RHRHRH Gönder")
        self.send_command_btn.clicked.connect(self.send_bonus_command)

        self.video_source_edit = QLineEdit("0")
        self.video_source_edit.setPlaceholderText("0 veya rtsp://...")
        self.video_source_edit.setMinimumWidth(190)

        self.video_toggle_btn = QPushButton("Video Başlat")
        self.video_toggle_btn.clicked.connect(self.toggle_video)

        layout.addWidget(QLabel("Port"))
        layout.addWidget(self.port_combo)
        layout.addWidget(QLabel("Baud"))
        layout.addWidget(self.baud_combo)
        layout.addWidget(self.simulation_check)
        layout.addWidget(QLabel("Takım"))
        layout.addWidget(self.team_no_edit)
        layout.addWidget(refresh_btn)
        layout.addWidget(self.connect_btn)
        layout.addSpacing(12)
        layout.addWidget(QLabel("Bonus"))
        layout.addWidget(self.command_edit)
        layout.addWidget(self.send_command_btn)
        layout.addSpacing(12)
        layout.addWidget(QLabel("Video Kaynağı"))
        layout.addWidget(self.video_source_edit)
        layout.addWidget(self.video_toggle_btn)
        layout.addStretch(1)

        return panel

    def _build_top_panel(self) -> QWidget:
        wrapper = QWidget()
        layout = QHBoxLayout(wrapper)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        graph_group = QGroupBox("Gerçek Zamanlı Telemetri Grafikleri (Üst Bölüm)")
        graph_layout = QGridLayout(graph_group)
        graph_layout.setSpacing(4)
        graph_group.setMaximumHeight(560)

        self.graph_curves: dict[str, object] = {}
        self.graph_curves2: dict[str, object] = {}

        self._add_graph(graph_layout, 0, 0, "pressure", "Basınç (Pa)", (88, 166, 232))
        self._add_graph(graph_layout, 0, 1, "altitude", "Yükseklik (m)", (87, 204, 153))
        self._add_graph(
            graph_layout,
            0,
            2,
            "descent_speed",
            "İniş Hızı (m/s)",
            (244, 162, 97),
        )
        self._add_graph(graph_layout, 1, 0, "temperature", "Sıcaklık (C)", (232, 104, 146))
        self._add_graph(
            graph_layout,
            1,
            1,
            "battery",
            "Pil Gerilimi (V)",
            (187, 136, 249),
        )
        self._add_graph(
            graph_layout,
            1,
            2,
            "gps_altitude",
            "GPS Altitude (m)",
            (107, 205, 215),
        )
        self._add_graph(graph_layout, 2, 0, "pitch", "Pitch (deg)", (90, 197, 205))
        self._add_graph(graph_layout, 2, 1, "roll", "Roll (deg)", (246, 126, 125))
        self._add_graph(graph_layout, 2, 2, "yaw", "Yaw (deg)", (255, 198, 109))

        map_group = QGroupBox("GPS Harita")
        map_layout = QVBoxLayout(map_group)
        self.map_widget = GpsMapWidget()
        self.map_widget.setMinimumSize(320, 140)
        self.map_widget.setMaximumHeight(180)
        map_layout.addWidget(self.map_widget)
        graph_layout.addWidget(map_group, 3, 0, 1, 3)
        graph_layout.setRowStretch(3, 1)

        side_group = QGroupBox("Yönelim, ARAS ve Video")
        side_layout = QVBoxLayout(side_group)

        metrics_grid = QGridLayout()
        self.packet_card = MetricCard("Paket No")
        self.status_card = MetricCard("Uydu Statüsü")
        self.time_card = MetricCard("Gönderme Saati")
        self.rhrhrh_card = MetricCard("RHRHRH")
        metrics_grid.addWidget(self.packet_card, 0, 0)
        metrics_grid.addWidget(self.status_card, 0, 1)
        metrics_grid.addWidget(self.time_card, 1, 0)
        metrics_grid.addWidget(self.rhrhrh_card, 1, 1)

        self.attitude_widget = AttitudeWidget()
        self.attitude_widget.setMinimumSize(250, 240)
        self.attitude_widget.setMaximumHeight(315)
        self.aras_panel = ArasPanel()

        video_group = QGroupBox("Canlı Video")
        video_layout = QVBoxLayout(video_group)
        self.video_label = QLabel("Video başlatılmadı")
        self.video_label.setMinimumSize(280, 150)
        self.video_label.setMaximumHeight(220)
        self.video_label.setAlignment(Qt.AlignCenter)
        self.video_label.setStyleSheet("background-color:#0a1219; border:1px solid #2f4759;")
        self.video_status_label = QLabel("Kayıt: -")
        video_layout.addWidget(self.video_label)
        video_layout.addWidget(self.video_status_label)

        side_layout.addLayout(metrics_grid)
        side_layout.addWidget(self.attitude_widget, 3)
        side_layout.addWidget(self.aras_panel, 2)
        side_layout.addWidget(video_group, 3)

        layout.addWidget(graph_group, 3)
        layout.addWidget(side_group, 2)
        layout.setAlignment(graph_group, Qt.AlignTop)
        layout.setAlignment(side_group, Qt.AlignTop)

        return wrapper

    def _build_bottom_panel(self) -> QWidget:
        wrapper = QWidget()
        layout = QVBoxLayout(wrapper)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        telemetry_group = QGroupBox("Ham Telemetri Akışı (Alt Bölüm)")
        telemetry_layout = QVBoxLayout(telemetry_group)
        telemetry_header = QLabel(" | ".join(TELEMETRY_HEADERS))
        telemetry_header.setWordWrap(True)
        telemetry_header.setTextInteractionFlags(Qt.TextSelectableByMouse)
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

        layout.addWidget(telemetry_group, 1)
        return wrapper

    def _add_graph(
        self,
        layout: QGridLayout,
        row: int,
        col: int,
        key: str,
        title: str,
        color: tuple[int, int, int],
    ) -> None:
        plot = pg.PlotWidget()
        plot.setBackground("#0c161f")
        plot.showGrid(x=True, y=True, alpha=0.2)
        plot.setMinimumSize(160, 110)
        plot.setMaximumHeight(145)
        plot.setTitle(title, color="#9dc0d9", size="8pt")
        plot.getAxis("left").setTextPen("#7fa6c2")
        plot.getAxis("bottom").setTextPen("#5f7f97")

        curve = plot.plot([], [], pen=pg.mkPen(color=color, width=2))
        self.graph_curves[key] = curve

        layout.addWidget(plot, row, col)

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
        port_name = self.port_combo.currentText().strip()

        if not simulation_mode and not port_name:
            QMessageBox.warning(self, "Telemetri", "Port seçmeden bağlantı başlatılamaz")
            return

        baud = int(self.baud_combo.currentText())
        team_no = self.team_no_edit.text().strip() or "0000"

        self.serial_worker = SerialWorker(
            port_name=port_name,
            baud_rate=baud,
            simulation_mode=simulation_mode,
            team_no=team_no,
            parent=self,
        )
        self.serial_worker.line_received.connect(self.on_line_received)
        self.serial_worker.connection_state.connect(self.on_connection_state)
        self.serial_worker.error.connect(self.on_serial_error)
        self.serial_worker.command_sent.connect(self.on_command_sent)
        self.serial_worker.start()

        self.connect_btn.setText(STOP_TELEMETRY_TEXT)
        self.port_combo.setEnabled(False)
        self.baud_combo.setEnabled(False)
        self.simulation_check.setEnabled(False)

    def stop_serial_connection(self) -> None:
        if self.serial_worker:
            self.serial_worker.stop()
            self.serial_worker = None

        self.connect_btn.setText(START_TELEMETRY_TEXT)
        self.port_combo.setEnabled(True)
        self.baud_combo.setEnabled(True)
        self.simulation_check.setEnabled(True)

    def on_connection_state(self, connected: bool, message: str) -> None:
        self.statusBar().showMessage(message)
        if not connected and (not self.serial_worker or not self.serial_worker.isRunning()):
            self.connect_btn.setText(START_TELEMETRY_TEXT)
            self.port_combo.setEnabled(True)
            self.baud_combo.setEnabled(True)
            self.simulation_check.setEnabled(True)

    def on_serial_error(self, text: str) -> None:
        self.statusBar().showMessage(text, 5000)
        self._append_raw_line(f"[SERIAL-ERROR] {text}")

    def on_command_sent(self, command: str) -> None:
        self._append_raw_line(f"[BONUS-CMD] {command}")

    def send_bonus_command(self) -> None:
        command = self.command_edit.text().strip().upper()
        if not RHRHRH_PATTERN.match(command):
            QMessageBox.warning(
                self,
                "Bonus Komut",
                "Komut formatı hatalı. Beklenen: [0-2]R[0-2]G[0-2]B (örn: 2R0G1B)",
            )
            return

        if not self.serial_worker or not self.serial_worker.isRunning():
            QMessageBox.warning(self, "Bonus Komut", "Önce telemetri bağlantısını başlatın")
            return

        self.serial_worker.queue_command(command)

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

        self.aras_panel.update_code(packet.error_code)
        self.attitude_widget.set_attitude(packet.pitch, packet.roll, packet.yaw)
        self.map_widget.update_position(packet.gps_latitude, packet.gps_longitude, packet.gps_altitude)

        if alarms.any_alarm:
            now = time.time()
            if now - self._last_alarm_beep > 1.0:
                QApplication.beep()
                self._last_alarm_beep = now

        self._x_data.append(packet.packet_no)
        self._series["pressure"].append(packet.pressure)
        self._series["altitude"].append(packet.altitude)
        self._series["descent_speed"].append(packet.descent_speed)
        self._series["temperature"].append(packet.temperature)
        self._series["battery"].append(packet.battery_voltage)
        self._series["gps_altitude"].append(packet.gps_altitude)
        self._series["pitch"].append(packet.pitch)
        self._series["roll"].append(packet.roll)
        self._series["yaw"].append(packet.yaw)

        x = list(self._x_data)
        for key, curve in self.graph_curves.items():
            curve.setData(x, list(self._series[key]))

    def _append_raw_line(self, text: str) -> None:
        self.raw_text.appendPlainText(text)
        cursor = self.raw_text.textCursor()
        cursor.movePosition(QTextCursor.End)
        self.raw_text.setTextCursor(cursor)
        self.raw_text.ensureCursorVisible()

        while self.raw_text.blockCount() > RAW_TEXT_MAX_LINES:
            cursor = self.raw_text.textCursor()
            cursor.movePosition(QTextCursor.Start)
            cursor.select(QTextCursor.BlockUnderCursor)
            cursor.removeSelectedText()
            cursor.deleteChar()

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
        self.statusBar().showMessage(text, 5000)

    def on_video_error(self, text: str) -> None:
        self.video_status_label.setText(text)
        self.statusBar().showMessage(text, 6000)
        self.stop_video()

    def on_video_frame(self, frame) -> None:
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        h, w, ch = rgb.shape
        bytes_per_line = ch * w
        image = QImage(rgb.data, w, h, bytes_per_line, QImage.Format_RGB888)
        pixmap = QPixmap.fromImage(image)
        pixmap = pixmap.scaled(
            self.video_label.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation
        )
        self.video_label.setPixmap(pixmap)

    def closeEvent(self, event) -> None:  # noqa: N802
        self.stop_video()
        self.stop_serial_connection()
        self.csv_logger.close()
        super().closeEvent(event)
