import math
import queue
import random
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import cv2
import serial
from PyQt5.QtCore import QThread, pyqtSignal

from gs_app.constants import VIDEO_LOG_DIR
from gs_app.telemetry import RHRHRH_PATTERN


@dataclass(frozen=True)
class CommandEnvelope:
    payload: bytes
    label: str
    iot_command: str | None = None


class SerialWorker(QThread):
    line_received = pyqtSignal(str)
    connection_state = pyqtSignal(bool, str)
    error = pyqtSignal(str)
    command_sent = pyqtSignal(str)

    def __init__(
        self,
        port_name: str,
        baud_rate: int,
        simulation_mode: bool,
        competition_mode: bool,
        team_no: str,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.port_name = port_name
        self.baud_rate = baud_rate
        self.simulation_mode = simulation_mode
        self.competition_mode = competition_mode
        self.team_no = team_no
        self.simulation_period_s = 1.0 if self.competition_mode else 0.25
        self._running = True
        self._command_queue: queue.Queue[CommandEnvelope] = queue.Queue()
        self._serial = None
        self._last_sim_command = "1R1G1B"

    def run(self) -> None:
        if self.simulation_mode:
            self._run_simulation()
            return

        try:
            self._serial = serial.Serial(self.port_name, self.baud_rate, timeout=0.25)
            self.connection_state.emit(True, f"Bağlandı: {self.port_name} @ {self.baud_rate}")
        except serial.SerialException as exc:
            self.error.emit(f"Seri port açılamadı: {exc}")
            self.connection_state.emit(False, "Bağlantı başarısız")
            return

        try:
            while self._running:
                self._flush_outgoing_commands()

                try:
                    raw = self._serial.readline().decode("utf-8", errors="ignore").strip()
                except serial.SerialException as exc:
                    self.error.emit(f"Seri okuma hatası: {exc}")
                    break

                if raw:
                    self.line_received.emit(raw)
        finally:
            if self._serial and self._serial.is_open:
                self._serial.close()
            self.connection_state.emit(False, "Seri bağlantı kapatıldı")

    def stop(self) -> None:
        self._running = False
        self.wait(1500)

    def queue_command(self, payload: bytes, label: str, iot_command: str | None = None) -> None:
        if not payload:
            return
        self._command_queue.put(CommandEnvelope(payload=payload, label=label, iot_command=iot_command))

    def _flush_outgoing_commands(self) -> None:
        if self.simulation_mode:
            while not self._command_queue.empty():
                envelope = self._command_queue.get_nowait()
                if envelope.iot_command:
                    normalized = envelope.iot_command.strip().upper()
                    if RHRHRH_PATTERN.match(normalized):
                        self._last_sim_command = normalized
                self.command_sent.emit(f"SIM-CMD>{envelope.label}")
            return

        if not self._serial or not self._serial.is_open:
            return

        while not self._command_queue.empty():
            envelope = self._command_queue.get_nowait()
            self._serial.write(envelope.payload)
            self.command_sent.emit(envelope.label)

    def _run_simulation(self) -> None:
        hz = 1.0 / self.simulation_period_s
        self.connection_state.emit(True, f"Simülasyon modu aktif ({hz:.1f} Hz)")
        packet_no = 1
        t = 0.0
        dt = self.simulation_period_s

        base_lat = 41.2527
        base_lon = 29.0420
        drift_radius = 0.0010
        last_gps_lat = base_lat
        last_gps_lon = base_lon
        last_gps_alt = 0.0

        release_altitude = random.uniform(1600.0, 1800.0)
        altitude = 0.0
        phase = "ready"
        ready_remaining = 5.0
        separation_done = False
        separation_delay_remaining = 0.0
        station_keep_remaining = 0.0
        gps_drop_remaining = 0.0
        descent_alarm_remaining = 0.0
        emergency_triggered = False

        def sim_pitch(time_s: float, altitude_m: float) -> float:
            return (6.0 * math.sin(time_s / 5.5)) + (1.2 * math.sin(altitude_m / 180.0))

        def sim_roll(time_s: float, altitude_m: float) -> float:
            return (5.0 * math.cos(time_s / 6.5)) + (1.0 * math.sin(altitude_m / 200.0))

        def sim_yaw(time_s: float) -> float:
            return (time_s * 2.0 + 12.0 * math.sin(time_s / 9.0)) % 360.0

        while self._running:
            t += dt

            if phase == "ready":
                status = 0
                descent_speed = 0.0
                altitude = 0.0
                ready_remaining -= dt
                if ready_remaining <= 0:
                    phase = "ascent"
            elif phase == "ascent":
                status = 1
                climb_rate = 28.0 + (2.0 * math.sin(t / 3.0))
                altitude = min(release_altitude, altitude + (climb_rate * dt))
                descent_speed = -climb_rate
                if altitude >= release_altitude:
                    phase = "carrier"
            elif phase == "carrier":
                status = 2
                descent_speed = 14.0 + (1.5 * math.sin(t / 5.0))
                altitude = max(1000.0, altitude - (descent_speed * dt))
                if altitude <= 1000.0:
                    phase = "separation"
                    separation_delay_remaining = 4.0
            elif phase == "separation":
                status = 3
                descent_speed = 0.8 + (0.4 * math.sin(t / 2.0))
                altitude = max(995.0, altitude - (descent_speed * dt))
                separation_delay_remaining -= dt
                if separation_delay_remaining <= 0:
                    separation_done = True
                    phase = "payload"
            elif phase == "payload":
                status = 4
                descent_speed = 9.0 + (1.0 * math.sin(t / 4.5))
                if descent_alarm_remaining <= 0 and 560.0 <= altitude <= 620.0:
                    descent_alarm_remaining = 6.0
                if descent_alarm_remaining > 0:
                    descent_speed = 11.5
                    descent_alarm_remaining -= dt
                altitude = max(200.0, altitude - (descent_speed * dt))
                if gps_drop_remaining <= 0 and 760.0 <= altitude <= 820.0:
                    gps_drop_remaining = 5.0
                if altitude <= 200.0:
                    phase = "station"
                    station_keep_remaining = 10.0
            elif phase == "station":
                status = 4
                descent_speed = 0.3 + (0.3 * math.sin(t / 3.0))
                altitude = 200.0 + (0.6 * math.sin(t / 4.0))
                station_keep_remaining -= dt
                if station_keep_remaining <= 0:
                    phase = "final"
            elif phase == "final":
                status = 4
                descent_speed = 9.0 + (0.8 * math.sin(t / 3.7))
                altitude = max(0.0, altitude - (descent_speed * dt))
                if not emergency_triggered and altitude <= 40.0:
                    emergency_triggered = True
                if altitude <= 0.0:
                    phase = "landed"
            else:
                status = 5
                descent_speed = 0.0
                altitude = 0.0

            gps_valid = True
            if gps_drop_remaining > 0:
                gps_valid = False
                gps_drop_remaining -= dt

            if gps_valid:
                drift = drift_radius * (0.2 + (altitude / 1800.0))
                lat = base_lat + (drift * math.cos(t / 18.0))
                lon = base_lon + (drift * math.sin(t / 18.0))
                gps_alt = altitude + random.uniform(-2.0, 2.0)
                last_gps_lat = lat
                last_gps_lon = lon
                last_gps_alt = gps_alt
            else:
                lat = last_gps_lat
                lon = last_gps_lon
                gps_alt = last_gps_alt

            pressure = (101325.0 * math.exp(-altitude / 8434.5)) + random.uniform(-12.0, 12.0)
            temperature = 15.0 - (0.0065 * altitude) + random.uniform(-0.4, 0.4)
            battery = max(8.6, 12.1 - (packet_no * 0.0012))

            # Keep the satellite upright by default; yaw sweeps 0-360 at 1 deg/sec.
            # pitch = 0.0
            # roll = 0.0
            # yaw = (t * 1.0) % 360.0
            pitch = sim_pitch(t, altitude)
            roll = sim_roll(t, altitude)
            yaw = sim_yaw(t)


            payload_active = separation_done and phase in {"payload", "station", "final", "landed"}
            descent_ok = True if phase == "station" else 8.0 <= descent_speed <= 10.0
            bit1 = "1" if payload_active and not descent_ok else "0"
            bit2 = "1" if not gps_valid else "0"
            separation_expected = phase in {"separation", "payload", "station", "final", "landed"}
            bit3 = "1" if separation_expected and not separation_done else "0"
            bit4 = "1" if emergency_triggered else "0"
            error_code = f"{bit1}{bit2}{bit3}{bit4}"

            rhrhrh = self._last_sim_command

            send_time = datetime.now().strftime("%d/%m/%Y %H:%M:%S")

            simulated_line = ",".join(
                [
                    str(packet_no),
                    str(status),
                    error_code,
                    send_time,
                    f"{pressure:.2f}",
                    f"{altitude:.2f}",
                    f"{descent_speed:.2f}",
                    f"{temperature:.2f}",
                    f"{battery:.2f}",
                    f"{lat:.6f}",
                    f"{lon:.6f}",
                    f"{gps_alt:.2f}",
                    f"{pitch:.2f}",
                    f"{roll:.2f}",
                    f"{yaw:.2f}",
                    rhrhrh,
                    self.team_no,
                ]
            )

            self._flush_outgoing_commands()
            self.line_received.emit(simulated_line)
            packet_no += 1
            time.sleep(dt)

        self.connection_state.emit(False, "Simülasyon durduruldu")


class VideoWorker(QThread):
    frame_ready = pyqtSignal(object)
    status = pyqtSignal(str)
    error = pyqtSignal(str)

    def __init__(self, source: str, parent=None) -> None:
        super().__init__(parent)
        self.source = source.strip() or "0"
        self._running = True

    def run(self) -> None:
        src = int(self.source) if self.source.isdigit() else self.source
        cap = cv2.VideoCapture(src)

        if not cap.isOpened():
            self.error.emit(f"Video kaynağı açılamadı: {self.source}")
            return

        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 640)
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 480)
        fps = cap.get(cv2.CAP_PROP_FPS)
        if not fps or fps < 1:
            fps = 25.0

        VIDEO_LOG_DIR.mkdir(parents=True, exist_ok=True)
        filename = VIDEO_LOG_DIR / f"video_{datetime.now().strftime('%Y%m%d_%H%M%S')}.mp4"

        writer = cv2.VideoWriter(
            str(filename),
            cv2.VideoWriter.fourcc(*"mp4v"),
            fps,
            (width, height),
        )
        self.status.emit(f"Video kaydı başlatıldı: {filename}")

        try:
            fail_count = 0
            while self._running:
                ok, frame = cap.read()
                if not ok:
                    fail_count += 1
                    if fail_count > 30:
                        self.error.emit("Video akışı kesildi")
                        break
                    time.sleep(0.02)
                    continue

                fail_count = 0
                writer.write(frame)
                self.frame_ready.emit(frame)
        finally:
            writer.release()
            cap.release()
            self.status.emit("Video kaydı durduruldu")

    def stop(self) -> None:
        self._running = False
        self.wait(1500)
