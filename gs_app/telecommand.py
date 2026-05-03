from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class TelecommandPacker:
    SYNC1: int = 0xAA
    SYNC2: int = 0x55
    TERMINATOR: int = 0xEF

    OPCODE_DISCONNECT: int = 0x10
    OPCODE_PARACHUTE: int = 0x20
    OPCODE_IOT_COMMAND: int = 0x30

    @classmethod
    def _xor_checksum(cls, opcode: int, payload: bytes) -> int:
        checksum = opcode & 0xFF
        for byte in payload:
            checksum ^= byte
        return checksum & 0xFF

    @classmethod
    def _build_frame(cls, opcode: int, payload: bytes = b"") -> bytes:
        checksum = cls._xor_checksum(opcode, payload)
        frame = bytes([cls.SYNC1, cls.SYNC2, opcode]) + payload + bytes([checksum, cls.TERMINATOR])
        return frame

    @classmethod
    def build_disconnect_packet(cls) -> bytes:
        return cls._build_frame(cls.OPCODE_DISCONNECT)

    @classmethod
    def build_parachute_packet(cls) -> bytes:
        return cls._build_frame(cls.OPCODE_PARACHUTE)

    @classmethod
    def build_iot_packet(cls, iot_command: str) -> bytes:
        if len(iot_command) != 6:
            raise ValueError("IOT komutu tam olarak 6 karakter olmalıdır (örn: 2R0G1B)")
        try:
            payload = iot_command.encode("ascii")
        except UnicodeEncodeError as exc:
            raise ValueError("IOT komutu yalnizca ASCII karakterler icermelidir") from exc
        return cls._build_frame(cls.OPCODE_IOT_COMMAND, payload)


if __name__ == "__main__":
    def to_hex(data: bytes) -> str:
        return " ".join(f"{b:02X}" for b in data)

    print("DISCONNECT:", to_hex(TelecommandPacker.build_disconnect_packet()))
    print("PARACHUTE:", to_hex(TelecommandPacker.build_parachute_packet()))
    print("IOT_COMMAND:", to_hex(TelecommandPacker.build_iot_packet("2R0G1B")))
