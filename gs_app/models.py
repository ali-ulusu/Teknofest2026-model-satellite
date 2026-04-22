from dataclasses import dataclass, field
from datetime import datetime


@dataclass(slots=True)
class TelemetryPacket:
    packet_no: int
    status: int
    error_code: str
    send_time: str
    pressure: float
    altitude: float
    descent_speed: float
    temperature: float
    battery_voltage: float
    gps_latitude: float
    gps_longitude: float
    gps_altitude: float
    pitch: float
    roll: float
    yaw: float
    rhrhrh: str
    team_no: str
    raw_line: str
    received_at: datetime = field(default_factory=datetime.now)

    def to_csv_row(self) -> list[str]:
        return [
            str(self.packet_no),
            str(self.status),
            self.error_code,
            self.send_time,
            f"{self.pressure:.2f}",
            f"{self.altitude:.2f}",
            f"{self.descent_speed:.2f}",
            f"{self.temperature:.2f}",
            f"{self.battery_voltage:.2f}",
            f"{self.gps_latitude:.6f}",
            f"{self.gps_longitude:.6f}",
            f"{self.gps_altitude:.2f}",
            f"{self.pitch:.2f}",
            f"{self.roll:.2f}",
            f"{self.yaw:.2f}",
            self.rhrhrh,
            self.team_no,
        ]
