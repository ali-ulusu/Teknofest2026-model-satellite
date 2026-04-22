import re
from dataclasses import dataclass

from gs_app.constants import STATUS_LABELS
from gs_app.models import TelemetryPacket


class TelemetryParseError(ValueError):
    pass


RHRHRH_PATTERN = re.compile(r"^[0-2][Rr][0-2][Gg][0-2][Bb]$")
ERROR_CODE_PATTERN = re.compile(r"^[01]{4}$")


@dataclass(slots=True)
class AlarmState:
    descent_speed_alarm: bool
    gps_alarm: bool
    separation_alarm: bool
    emergency_parachute_alarm: bool

    @property
    def any_alarm(self) -> bool:
        return (
            self.descent_speed_alarm
            or self.gps_alarm
            or self.separation_alarm
            or self.emergency_parachute_alarm
        )


def parse_telemetry_line(raw_line: str) -> TelemetryPacket:
    line = (raw_line or "").strip()
    if not line:
        raise TelemetryParseError("Boş telemetri satırı alındı")

    # Allow optional wrappers in case a firmware sends '<...>' as a frame.
    if line.startswith("<") and line.endswith(">"):
        line = line[1:-1].strip()

    parts = [part.strip() for part in line.split(",")]
    if len(parts) != 17:
        raise TelemetryParseError(
            f"Beklenen alan sayısı 17, gelen alan sayısı {len(parts)}"
        )

    packet_no = _to_int(parts[0], "PAKET NUMARASI")
    status = _to_int(parts[1], "UYDU STATÜSÜ")
    error_code = parts[2]
    send_time = parts[3]

    if status not in STATUS_LABELS:
        raise TelemetryParseError("UYDU STATÜSÜ 0-5 aralığında olmalıdır")

    if not ERROR_CODE_PATTERN.match(error_code):
        raise TelemetryParseError("HATA KODU 4 bit ikili formatta olmalıdır (örn: 0101)")

    # Comma is disallowed in this field due CSV split rules. Teams use space/underscore.
    if "," in send_time:
        raise TelemetryParseError("GÖNDERME SAATİ alanında virgül kullanılamaz")
    if " " not in send_time and "_" not in send_time:
        raise TelemetryParseError(
            "GÖNDERME SAATİ alanında tarih-saat ayırıcı olarak boşluk veya altçizgi kullanılmalıdır"
        )

    rhrhrh = parts[15]
    if not RHRHRH_PATTERN.match(rhrhrh):
        raise TelemetryParseError(
            "RHRHRH formatı geçersiz. Beklenen format: [0-2]R[0-2]G[0-2]B (örn: 2R0G1B)"
        )

    return TelemetryPacket(
        packet_no=packet_no,
        status=status,
        error_code=error_code,
        send_time=send_time,
        pressure=_to_float(parts[4], "BASINÇ"),
        altitude=_to_float(parts[5], "YÜKSEKLİK"),
        descent_speed=_to_float(parts[6], "İNİŞ HIZI"),
        temperature=_to_float(parts[7], "SICAKLIK"),
        battery_voltage=_to_float(parts[8], "PİL GERİLİMİ"),
        gps_latitude=_to_float(parts[9], "GPS LATITUDE"),
        gps_longitude=_to_float(parts[10], "GPS LONGITUDE"),
        gps_altitude=_to_float(parts[11], "GPS ALTITUDE"),
        pitch=_to_float(parts[12], "PITCH"),
        roll=_to_float(parts[13], "ROLL"),
        yaw=_to_float(parts[14], "YAW"),
        rhrhrh=rhrhrh.upper(),
        team_no=parts[16],
        raw_line=raw_line,
    )


def decode_alarm_state(packet: TelemetryPacket) -> AlarmState:
    return AlarmState(
        descent_speed_alarm=packet.error_code[0] == "1",
        gps_alarm=packet.error_code[1] == "1",
        separation_alarm=packet.error_code[2] == "1",
        emergency_parachute_alarm=packet.error_code[3] == "1",
    )


def status_to_label(status_code: int) -> str:
    return STATUS_LABELS.get(status_code, "Bilinmiyor")


def rhrhrh_to_led_state(rhrhrh: str) -> dict[str, str]:
    code = rhrhrh.upper()
    mode_map = {"0": "OPEN", "1": "CLOSE", "2": "FLASHING"}
    return {
        "R": mode_map.get(code[0], "UNKNOWN"),
        "G": mode_map.get(code[2], "UNKNOWN"),
        "B": mode_map.get(code[4], "UNKNOWN"),
    }


def _to_float(value: str, field_name: str) -> float:
    try:
        return float(value)
    except ValueError as exc:
        raise TelemetryParseError(f"{field_name} sayısal olmalıdır") from exc


def _to_int(value: str, field_name: str) -> int:
    try:
        return int(value)
    except ValueError as exc:
        raise TelemetryParseError(f"{field_name} tamsayı olmalıdır") from exc
