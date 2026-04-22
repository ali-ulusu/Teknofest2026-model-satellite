# Teknofest 2026 Ground Station GUI

Bu proje, Teknofest Model Uydu için tek sayfa yer istasyonu arayüzüdür.

## Özellikler

- Üst bölümde gerçek zamanlı telemetri grafikleri
- Alt bölümde canlı video ve GPS harita
- Ham telemetri satırının akan metin kutusunda gösterimi
- EK-2 uyumlu 2D eksen duruş gösterimi (Pitch / Roll / Yaw)
- ARAS 4-bit hata kodu için görsel ve sesli alarm
- Telemetri ve alarm kayıtlarının yerel dosyaya yazılması
- Bonus RHRHRH komut gönderimi (format: `2R0G1B`)

## Telemetri Formatı

`PAKET NUMARASI, UYDU STATÜSÜ, HATA KODU, GÖNDERME SAATİ, BASINÇ, YÜKSEKLİK, İNİŞ HIZI, SICAKLIK, PİL GERİLİMİ, GPS LATITUDE, GPS LONGITUDE, GPS ALTITUDE, PITCH, ROLL, YAW, RHRHRH, TAKIM NO`

Not:

- HATA KODU 4 bit beklenir.
- GÖNDERME SAATİ alanı içinde virgül kullanılmaz. Boşluk veya altçizgi kullanılmalıdır.
- RHRHRH formatı `^[0-2]R[0-2]G[0-2]B$` şeklindedir.

## Çalıştırma

```bash
source bin/activate
pip install -r requirements.txt
python main.py
```

## Kayıtlar

`logs/` altında aşağıdaki dosyalar üretilir:

- `telemetry_*.csv`
- `alarms_*.csv`
- `raw_telemetry_*.log`
- `parse_errors_*.log`
- `video/video_*.mp4`
