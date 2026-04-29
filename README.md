# Teknofest 2026 Ground Station GUI

Teknofest Model Uydu icin tek sayfa yer istasyonu arayuzu. Gercek telemetriyi alir, anlik gorsellestirir ve loglar.

## Ozellikler

- Gercek zamanli telemetri grafik paneli
- Canli video ve GPS harita
- Ham telemetri satir akisi
- EK-2 uyumlu 3D eksen durus (Pitch / Roll / Yaw)
- ARAS 4-bit hata kodu icin gorsel + sesli alarm
- Telemetri, alarm ve ham satir loglama
- RHRHRH bonus komut gonderimi (format: `2R0G1B`)

## Gereksinimler

- Python 3.10+
- PyQt5 + PyQtWebEngine (harita icin)
- Folium (harita)
- PyQtGraph (grafikler)

Kurulum icin tum bagimliliklar [requirements.txt](requirements.txt) icinde.

## Calistirma

```bash
source bin/activate
pip install -r requirements.txt
python main.py
```

## Ucus / Simulasyon Modu

- **Simulasyon acik**: Yer istasyonu dahili telemetri uretir. Port secmeye gerek yoktur.
- **Simulasyon kapali**: Gercek telemetri icin port + baud secilir.
	- Port: RF alici / USB-serial cihazi
	- Baud: ucus yazilimi ile ayni deger (genelde 115200)

## Telemetri Formati

`PAKET NUMARASI, UYDU STATÜSÜ, HATA KODU, GÖNDERME SAATİ, BASINÇ, YÜKSEKLİK, İNİŞ HIZI, SICAKLIK, PİL GERİLİMİ, GPS LATITUDE, GPS LONGITUDE, GPS ALTITUDE, PITCH, ROLL, YAW, RHRHRH, TAKIM NO`

Notlar:

- HATA KODU 4 bit olmalidir (orn: 0101).
- GÖNDERME SAATİ alaninda virgül kullanilmaz. Bosluk veya altcizgi olmali.
- RHRHRH formati: `^[0-2]R[0-2]G[0-2]B$`.

ARAS bit anlamlari:

- Bit-1: Inis hizi (8-10 m/s disinda = alarm)
- Bit-2: Payload GPS (alinmiyorsa alarm)
- Bit-3: Ayrilma (ayrilma yoksa alarm)
- Bit-4: Acil parasut (aktifse alarm)

## Kayitlar

Uygulama acildiginda `logs/` altinda yeni dosyalar olusur ve ayni oturum boyunca yazilmaya devam eder:

- `telemetry_*.csv` (telemetri verisi + birimler)
- `alarms_*.csv` (bit bazli alarm kaydi)
- `raw_telemetry_*.log` (ham satirlar)
- `parse_errors_*.log` (parse hatalari)
- `video/video_*.mp4` (video kaydi)
