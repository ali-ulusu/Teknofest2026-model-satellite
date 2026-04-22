import csv
from datetime import datetime
from pathlib import Path

from gs_app.constants import LOG_DIR, TELEMETRY_HEADERS, TELEMETRY_UNITS, VIDEO_LOG_DIR
from gs_app.models import TelemetryPacket
from gs_app.telemetry import AlarmState


class GroundStationCsvLogger:
    def __init__(self, log_dir: Path | None = None) -> None:
        self.log_dir = log_dir or LOG_DIR
        self.log_dir.mkdir(parents=True, exist_ok=True)
        VIDEO_LOG_DIR.mkdir(parents=True, exist_ok=True)

        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.telemetry_csv_path = self.log_dir / f"telemetry_{stamp}.csv"
        self.alarm_csv_path = self.log_dir / f"alarms_{stamp}.csv"
        self.raw_log_path = self.log_dir / f"raw_telemetry_{stamp}.log"
        self.error_log_path = self.log_dir / f"parse_errors_{stamp}.log"

        self._telemetry_file = self.telemetry_csv_path.open("w", newline="", encoding="utf-8")
        self._alarm_file = self.alarm_csv_path.open("w", newline="", encoding="utf-8")
        self._raw_file = self.raw_log_path.open("a", encoding="utf-8")
        self._error_file = self.error_log_path.open("a", encoding="utf-8")

        self._telemetry_writer = csv.writer(self._telemetry_file)
        self._alarm_writer = csv.writer(self._alarm_file)

        self._telemetry_writer.writerow(TELEMETRY_HEADERS)
        self._telemetry_writer.writerow(TELEMETRY_UNITS)

        self._alarm_writer.writerow(
            [
                "TIMESTAMP",
                "PAKET NUMARASI",
                "HATA KODU",
                "BIT1_INIS_HIZI",
                "BIT2_PAYLOAD_GPS",
                "BIT3_AYRILMA",
                "BIT4_ACIL_PARASUT",
            ]
        )

    def log_packet(self, packet: TelemetryPacket, alarms: AlarmState) -> None:
        self._telemetry_writer.writerow(packet.to_csv_row())
        self._alarm_writer.writerow(
            [
                packet.received_at.isoformat(timespec="seconds"),
                packet.packet_no,
                packet.error_code,
                int(alarms.descent_speed_alarm),
                int(alarms.gps_alarm),
                int(alarms.separation_alarm),
                int(alarms.emergency_parachute_alarm),
            ]
        )
        self._raw_file.write(f"{packet.received_at.isoformat()} | {packet.raw_line.strip()}\n")
        self._flush()

    def log_parse_error(self, raw_line: str, error_text: str) -> None:
        now = datetime.now().isoformat(timespec="seconds")
        self._error_file.write(f"{now} | {error_text} | {raw_line.strip()}\n")
        self._error_file.flush()

    def _flush(self) -> None:
        self._telemetry_file.flush()
        self._alarm_file.flush()
        self._raw_file.flush()

    def close(self) -> None:
        self._telemetry_file.close()
        self._alarm_file.close()
        self._raw_file.close()
        self._error_file.close()
