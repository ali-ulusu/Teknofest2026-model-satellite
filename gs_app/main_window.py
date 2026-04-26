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
from gs_app.widgets import ArasPanel, AttitudeWidget, GpsMapWidget, MetricCard
from gs_app.workers import SerialWorker, VideoWorker


RHRHRH_PATTERN = re.compile(r"^[0-2][Rr][0-2][Gg][0-2][Bb]$")
START_TELEMETRY_TEXT = "Telemetri Başlat"
STOP_TELEMETRY_TEXT = "Telemetri Durdur"
MANUAL_SEPARATION_COMMAND = "AYRIL"
EMERGENCY_PARACHUTE_COMMAND = "PARASUT"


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
        self._manual_separation_sent = False
        self._emergency_parachute_sent = False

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
        splitter.setSizes([700, 240])
        splitter.setStretchFactor(0, 4)
        splitter.setStretchFactor(1, 2)
        splitter.setChildrenCollapsible(False)
        root_layout.addWidget(splitter)

        content.setMinimumSize(1120, 920)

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
        self.port_combo.setMinimumWidth(130)

        self.baud_combo = QComboBox()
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

        graph_group = QGroupBox("Gerçek Zamanlı Telemetri Grafikleri (Üst Bölüm)")
        graph_layout = QGridLayout(graph_group)
        graph_layout.setSpacing(4)

        self.graph_curves: dict[str, pg.PlotDataItem] = {}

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
        self.map_widget.setMinimumHeight(150)
        map_layout.addWidget(self.map_widget)
        graph_layout.addWidget(map_group, 3, 0, 1, 3)
        graph_layout.setRowStretch(3, 1)

        side_group = QGroupBox("Yönelim, ARAS ve Video")
        side_layout = QVBoxLayout(side_group)
        side_layout.setSpacing(6)

        metrics_grid = QGridLayout()
        self.packet_card = MetricCard("Paket No")
        self.status_card = MetricCard("Uydu Statüsü")
        self.time_card = MetricCard("Gönderme Saati")
        self.rhrhrh_card = MetricCard("RHRHRH")
        metrics_grid.addWidget(self.packet_card, 0, 0)
        metrics_grid.addWidget(self.status_card, 0, 1)
        metrics_grid.addWidget(self.time_card, 1, 0)
        metrics_grid.addWidget(self.rhrhrh_card, 1, 1)

        attitude_group = QGroupBox("Yönelim")
        attitude_layout = QVBoxLayout(attitude_group)
        self.attitude_widget = AttitudeWidget()
        self.attitude_widget.setMinimumHeight(220)
        attitude_layout.addWidget(self.attitude_widget)

        aras_group = QGroupBox("ARAS")
        aras_layout = QVBoxLayout(aras_group)
        self.aras_panel = ArasPanel()
        self.aras_panel.setFrameShape(QFrame.NoFrame)
        aras_layout.addWidget(self.aras_panel)

        video_group = QGroupBox("Canlı Video")
        video_layout = QVBoxLayout(video_group)
        self.video_label = QLabel("Video başlatılmadı")
        
        # 1. ADIM: Minimum boyutları biraz daha esnetiyoruz.
        # Eğer çok büyük olursa layout esnemeye yer bulamaz.
        self.video_label.setMinimumSize(240, 120) # Daha esnek bir boyut
        self.video_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.video_label.setStyleSheet("background-color:#0a1219; border:1px solid #2f4759;")
        self.video_status_label = QLabel("Kayıt: -")
        video_layout.addWidget(self.video_label)
        video_layout.addWidget(self.video_status_label)

        side_layout.addLayout(metrics_grid)
        
        # 2. ADIM: Stretch katsayılarını koruyabilirsin, layout artık bunlara uyacaktır.
        side_layout.addWidget(attitude_group, 3)
        side_layout.addWidget(aras_group, 2)
        side_layout.addWidget(video_group, 2)

        layout.addWidget(graph_group, 3)
        layout.addWidget(side_group, 2)
        
        # 3. ADIM (EN ÖNEMLİSİ): Aşağıdaki iki satırı SİLMELİSİN.
        # layout.setAlignment(graph_group, Qt.AlignmentFlag.AlignTop)
        # layout.setAlignment(side_group, Qt.AlignmentFlag.AlignTop)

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
        plot.setMinimumSize(210, 150)
        plot.setMaximumHeight(200)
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
        competition_mode = self.competition_mode_check.isChecked()
        port_name = self.port_combo.currentText().strip()

        self._manual_separation_sent = False
        self._emergency_parachute_sent = False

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

        self.connect_btn.setText(STOP_TELEMETRY_TEXT)
        self.port_combo.setEnabled(False)
        self.baud_combo.setEnabled(False)
        self.simulation_check.setEnabled(False)
        self.competition_mode_check.setEnabled(False)

    def stop_serial_connection(self) -> None:
        if self.serial_worker:
            self.serial_worker.stop()
            self.serial_worker = None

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
        self._append_raw_line(f"[CMD] {command}")

    def _send_control_command(self, command: str, title: str) -> bool:
        if not command:
            QMessageBox.warning(self, title, "Komut boş olamaz")
            return False

        if not self.serial_worker or not self.serial_worker.isRunning():
            QMessageBox.warning(self, title, "Önce telemetri bağlantısını başlatın")
            return False

        self.serial_worker.queue_command(command)
        self._show_status_message(f"{title} komutu gönderildi: {command}", 3500)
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

        self._send_control_command(command, "Bonus Komut")

    def send_manual_separation_command(self) -> None:
        sent = self._send_control_command(MANUAL_SEPARATION_COMMAND, "Manuel Ayrılma")
        if sent:
            self._manual_separation_sent = True

    def send_emergency_parachute_command(self) -> None:
        sent = self._send_control_command(EMERGENCY_PARACHUTE_COMMAND, "Acil Paraşüt")
        if sent:
            self._emergency_parachute_sent = True

    def on_line_received(self, raw_line: str) -> None:
        self._append_raw_line(raw_line)

        try:
            packet = parse_telemetry_line(raw_line)
        except TelemetryParseError as exc:
            self.csv_logger.log_parse_error(raw_line, str(exc))
            self._append_raw_line(f"[PARSE-ERROR] {exc}")
            return

        packet.error_code = self._build_effective_error_code(packet)
        packet.raw_line = self._rewrite_packet_error_code(packet.raw_line, packet.error_code)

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

    def _build_effective_error_code(self, packet) -> str:
        # Bit ordering from left-to-right in the 4-char string:
        # [0]=descent speed alarm (sagdan 4), [1]=GPS alarm (sagdan 3),
        # [2]=separation alarm (sagdan 2), [3]=emergency parachute (sagdan 1).
        bits = list(packet.error_code)

        bits[0] = "1" if not (8.0 <= packet.descent_speed <= 10.0) else "0"
        bits[1] = "0" if self._has_valid_gps(packet.gps_latitude, packet.gps_longitude) else "1"

        if self._manual_separation_sent:
            bits[2] = "0"

        if self._emergency_parachute_sent:
            bits[3] = "1"

        return "".join(bits)

    @staticmethod
    def _has_valid_gps(lat: float, lon: float) -> bool:
        if abs(lat) < 1e-6 and abs(lon) < 1e-6:
            return False
        if not (-90.0 <= lat <= 90.0):
            return False
        if not (-180.0 <= lon <= 180.0):
            return False
        return True

    @staticmethod
    def _rewrite_packet_error_code(raw_line: str, error_code: str) -> str:
        line = (raw_line or "").strip()
        has_frame = line.startswith("<") and line.endswith(">")
        if has_frame:
            line = line[1:-1].strip()

        parts = [part.strip() for part in line.split(",")]
        if len(parts) != 17:
            return raw_line

        parts[2] = error_code
        rewritten = ",".join(parts)
        return f"<{rewritten}>" if has_frame else rewritten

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
