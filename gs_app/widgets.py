from collections import deque
from io import BytesIO
from math import cos, radians, sin
from pathlib import Path
from tempfile import gettempdir
from typing import TYPE_CHECKING

import folium
from PyQt5.QtCore import QPointF, QRectF, Qt, QUrl
from PyQt5.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QPaintEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
)
from PyQt5.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

try:
    from PyQt5.QtWebEngineWidgets import QWebEngineView
    WEBENGINE_AVAILABLE = True
except ImportError:
    WEBENGINE_AVAILABLE = False

if TYPE_CHECKING:
    from PyQt5.QtWebEngineWidgets import QWebEngineView


class AttitudeWidget(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.pitch = 0.0
        self.roll = 0.0
        self.yaw = 0.0
        self.setMinimumSize(360, 340)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def set_attitude(self, pitch: float, roll: float, yaw: float) -> None:
        self.pitch = pitch
        self.roll = roll
        self.yaw = yaw
        self.update()

    def paintEvent(self, a0: QPaintEvent | None) -> None:  # noqa: N802
        _ = a0
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        bg = QColor("#101c28")
        panel = QColor("#132536")

        painter.fillRect(self.rect(), bg)

        margin = 10
        canvas = self.rect().adjusted(margin, margin, -margin, -margin)
        painter.fillRect(canvas, panel)

        # Keep the classic value list on the left side for fast operator reading.
        painter.setFont(QFont("Tahoma", 8))
        painter.setPen(QColor("#9ec7e5"))
        value_text = (
            f"Pitch: {self.pitch:6.2f}°\n"
            f"Roll:  {self.roll:6.2f}°\n"
            f"Yaw:   {self.yaw:6.2f}°"
        )
        painter.drawText(
            canvas.adjusted(10, 8, -10, -10),
            Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft,
            value_text,
        )

        model_center = QPointF(
            canvas.left() + canvas.width() * 0.60,
            canvas.top() + canvas.height() * 0.56,
        )
        world_anchor = QPointF(model_center.x(), canvas.bottom() - 20)

        # Yaw ve Roll eksenleri yer degistirildi: yaw X (roll) ekseninde, roll Z (yaw) ekseninde.
        # Sifir acida eksenleri EK-2'ye hizalamak icin baz rotasyon:
        # - Yaw ekseni asagi (dunya merkezine)
        # - Pitch ekseni saga
        base_rot = self._rotation_matrix(0.0, 0.0, -90.0)
        rot = self._mat_mul(base_rot, self._rotation_matrix(self.yaw, self.pitch, self.roll))

        # Cylindrical model (continuous 3D surface)
        seg_count = 48
        cyl_len = min(canvas.width()*1.74 , canvas.height() *2.46)
        cyl_rad = min(canvas.height()*0.48 , canvas.width()*0.40)
        proj_scale = min(canvas.width(), canvas.height()) * 0.78
        camera_dist = 720.0

        ring_a = []
        ring_b = []
        for i in range(seg_count):
            ang = (i / seg_count) * 2.0 * 3.141592653589793
            y = cyl_rad * cos(ang)
            z = cyl_rad * sin(ang)
            ring_a.append((-cyl_len / 2.0, y, z))
            ring_b.append((cyl_len / 2.0, y, z))

        ring_a_rot = [self._rotate_point(point, rot) for point in ring_a]
        ring_b_rot = [self._rotate_point(point, rot) for point in ring_b]

        proj_a = [self._project_point(point, model_center, proj_scale, camera_dist) for point in ring_a_rot]
        proj_b = [self._project_point(point, model_center, proj_scale, camera_dist) for point in ring_b_rot]

        pts_a = [p for p, _ in proj_a]
        pts_b = [p for p, _ in proj_b]
        avg_a = sum(depth for _, depth in proj_a) / len(proj_a)
        avg_b = sum(depth for _, depth in proj_b) / len(proj_b)

        far_pts = pts_a if avg_a < avg_b else pts_b
        near_pts = pts_b if avg_a < avg_b else pts_a

        side_faces: list[tuple[float, QPolygonF]] = []
        for idx in range(seg_count):
            nxt = (idx + 1) % seg_count
            face_depth = (
                ring_a_rot[idx][2]
                + ring_a_rot[nxt][2]
                + ring_b_rot[nxt][2]
                + ring_b_rot[idx][2]
            ) / 4.0
            side_faces.append(
                (
                    face_depth,
                    QPolygonF([pts_a[idx], pts_a[nxt], pts_b[nxt], pts_b[idx]]),
                )
            )

        side_faces.sort(key=lambda item: item[0])
        for _, poly in side_faces:
            edge_a = poly[1]
            edge_b = poly[2]
            shade = max(0.18, min(1.0, 0.44 + ((edge_a.y() + edge_b.y()) * 0.0012)))
            fill = QColor(
                int(155 * shade),
                int(74 * shade),
                int(92 * shade),
                210,
            )
            painter.setBrush(fill)
            painter.setPen(QPen(fill, 1))
            painter.drawPolygon(poly)

        back_cap = QPolygonF(far_pts)
        front_cap = QPolygonF(near_pts)
        painter.setPen(QPen(QColor("#6f8798"), 1))
        painter.setBrush(QColor(86, 64, 78, 190))
        painter.drawPolygon(back_cap)
        painter.setPen(QPen(QColor("#f0a0b2"), 2))
        painter.setBrush(QColor(214, 102, 129, 210))
        painter.drawPolygon(front_cap)

        c_a, _ = self._project_point(
            self._rotate_point((-cyl_len / 2.0, 0.0, 0.0), rot),
            model_center,
            proj_scale,
            camera_dist,
        )
        c_b, _ = self._project_point(
            self._rotate_point((cyl_len / 2.0, 0.0, 0.0), rot),
            model_center,
            proj_scale,
            camera_dist,
        )
        painter.setPen(QPen(QColor("#ff9ab2"), 3))
        painter.drawLine(c_a, c_b)
        mid = QPointF((c_a.x() + c_b.x()) * 0.5, (c_a.y() + c_b.y()) * 0.5)
        self._draw_tag(painter, mid, "Görev Yükü", fg=QColor("#fff7fa"))

        # Reference line to world-center label.
        origin_2d, _ = self._project_point((0.0, 0.0, 0.0), model_center, 250.0, 720.0)
        painter.setPen(QPen(QColor("#466279"), 1, Qt.PenStyle.DashLine))
        painter.drawLine(origin_2d, world_anchor)

    
        axis_len = (cyl_len / 2.0) + 50.0
        roll_end, _ = self._project_point(
            self._rotate_point((axis_len, 0.0, 0.0), rot),
            model_center,
            proj_scale,
            camera_dist,
        )
        pitch_end, _ = self._project_point(
            self._rotate_point((0.0, axis_len, 0.0), rot),
            model_center,
            proj_scale,
            camera_dist,
        )
        yaw_end, _ = self._project_point(
            self._rotate_point((0.0, 0.0, axis_len), rot),
            model_center,
            proj_scale,
            camera_dist,
        )

        self._draw_labeled_arrow(
            painter,
            origin_2d,
            roll_end,
            f"Yaw {self.yaw:+.1f}°",
            QColor("#6db4ea"),
        )
        self._draw_labeled_arrow(
            painter,
            origin_2d,
            pitch_end,
            f"Pitch {self.pitch:+.1f}°",
            QColor("#66b2ff"),
        )
        self._draw_labeled_arrow(
            painter,
            origin_2d,
            yaw_end,
            f"Roll {self.roll:+.1f}°",
            QColor("#58a8e0"),
        )

        # Center point indicator
        painter.setPen(QPen(QColor("#4a9ff5"), 2))
        painter.setBrush(QColor("#64b5f6"))
        painter.drawEllipse(origin_2d, 2, 2)

        self._draw_tag(
            painter,
            QPointF(world_anchor.x(), world_anchor.y() + 16),
            "Dünya Merkezi",
            fg=QColor("#dceaf5"),
        )

    @staticmethod
    def _draw_arrow(
        painter: QPainter, start: QPointF, end: QPointF, color: QColor
    ) -> None:
        painter.setPen(QPen(color, 2))
        painter.drawLine(start, end)

        angle = radians(28)
        arrow_size = 10.0
        dx = start.x() - end.x()
        dy = start.y() - end.y()

        length = (dx * dx + dy * dy) ** 0.5
        if length == 0:
            return

        ux, uy = dx / length, dy / length

        left = QPointF(
            end.x() + (ux * cos(angle) - uy * sin(angle)) * arrow_size,
            end.y() + (ux * sin(angle) + uy * cos(angle)) * arrow_size,
        )
        right = QPointF(
            end.x() + (ux * cos(-angle) - uy * sin(-angle)) * arrow_size,
            end.y() + (ux * sin(-angle) + uy * cos(-angle)) * arrow_size,
        )
        path = QPainterPath()
        path.moveTo(end)
        path.lineTo(left)
        path.lineTo(right)
        path.closeSubpath()
        painter.fillPath(path, color)

    @staticmethod
    def _draw_arrow_with_label(
        painter: QPainter,
        start: QPointF,
        end: QPointF,
        label: str,
        color: QColor,
    ) -> None:
        AttitudeWidget._draw_labeled_arrow(painter, start, end, label, color)

    @staticmethod
    def _draw_labeled_arrow(
        painter: QPainter,
        start: QPointF,
        end: QPointF,
        label: str,
        color: QColor,
    ) -> None:
        AttitudeWidget._draw_arrow(painter, start, end, color)

        dx = end.x() - start.x()
        dy = end.y() - start.y()
        length = (dx * dx + dy * dy) ** 0.5
        if length < 1e-6:
            label_anchor = QPointF(start.x() + 16, start.y() - 12)
        else:
            ux, uy = dx / length, dy/length
            label_anchor = QPointF(
                end.x() + (ux * 25),
                end.y() + (uy * 25),
            )

        AttitudeWidget._draw_tag(painter, label_anchor, label, fg=color)

    @staticmethod
    def _draw_ring(
        painter: QPainter,
        points: list[QPointF],
        color: QColor,
        width: int,
    ) -> None:
        if not points:
            return

        painter.setPen(QPen(color, width))
        ring = QPainterPath(points[0])
        for point in points[1:]:
            ring.lineTo(point)
        ring.closeSubpath()
        painter.drawPath(ring)

    @staticmethod
    def _rotation_matrix(
        roll_deg: float,
        pitch_deg: float,
        yaw_deg: float,
    ) -> tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]]:
        roll = radians(roll_deg)
        pitch = radians(pitch_deg)
        yaw = radians(yaw_deg)

        cr, sr = cos(roll), sin(roll)
        cp, sp = cos(pitch), sin(pitch)
        cy, sy = cos(yaw), sin(yaw)

        rx = ((1.0, 0.0, 0.0), (0.0, cr, -sr), (0.0, sr, cr))
        ry = ((cp, 0.0, sp), (0.0, 1.0, 0.0), (-sp, 0.0, cp))
        rz = ((cy, -sy, 0.0), (sy, cy, 0.0), (0.0, 0.0, 1.0))

        return AttitudeWidget._mat_mul(rz, AttitudeWidget._mat_mul(ry, rx))

    @staticmethod
    def _mat_mul(
        a: tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]],
        b: tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]],
    ) -> tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]]:
        return (
            (
                a[0][0] * b[0][0] + a[0][1] * b[1][0] + a[0][2] * b[2][0],
                a[0][0] * b[0][1] + a[0][1] * b[1][1] + a[0][2] * b[2][1],
                a[0][0] * b[0][2] + a[0][1] * b[1][2] + a[0][2] * b[2][2],
            ),
            (
                a[1][0] * b[0][0] + a[1][1] * b[1][0] + a[1][2] * b[2][0],
                a[1][0] * b[0][1] + a[1][1] * b[1][1] + a[1][2] * b[2][1],
                a[1][0] * b[0][2] + a[1][1] * b[1][2] + a[1][2] * b[2][2],
            ),
            (
                a[2][0] * b[0][0] + a[2][1] * b[1][0] + a[2][2] * b[2][0],
                a[2][0] * b[0][1] + a[2][1] * b[1][1] + a[2][2] * b[2][1],
                a[2][0] * b[0][2] + a[2][1] * b[1][2] + a[2][2] * b[2][2],
            ),
        )

    @staticmethod
    def _rotate_point(
        point: tuple[float, float, float],
        mat: tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]],
    ) -> tuple[float, float, float]:
        px, py, pz = point
        return (
            mat[0][0] * px + mat[0][1] * py + mat[0][2] * pz,
            mat[1][0] * px + mat[1][1] * py + mat[1][2] * pz,
            mat[2][0] * px + mat[2][1] * py + mat[2][2] * pz,
        )

    @staticmethod
    def _project_point(
        point: tuple[float, float, float],
        screen_center: QPointF,
        scale: float,
        camera_dist: float,
    ) -> tuple[QPointF, float]:
        px, py, pz = point
        k = scale / camera_dist
        sx = screen_center.x() + px * k
        sy = screen_center.y() - py * k
        return QPointF(sx, sy), pz

    @staticmethod
    def _draw_tag(
        painter: QPainter,
        anchor: QPointF,
        text: str,
        fg: QColor,
        bg: QColor | None = None,
    ) -> None:
        background = bg or QColor(8, 18, 26, 220)
        metrics = QFontMetrics(painter.font())
        pad_x, pad_y = 6, 3
        width = metrics.horizontalAdvance(text) + pad_x * 2
        height = metrics.height() + pad_y * 2

        rect = QRectF(
            anchor.x() - (width / 2),
            anchor.y() - (height / 2),
            width,
            height,
        )

        painter.setPen(QPen(QColor("#48667c"), 1))
        painter.setBrush(background)
        painter.drawRoundedRect(rect, 5, 5)
        painter.setPen(fg)
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)


class GpsMapWidget(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._points: deque[tuple[float, float, float]] = deque(maxlen=500)
        self._map_file: str | None = None
        self._center_lat: float = 39.0
        self._center_lon: float = 35.0
        self._map_view: "QWebEngineView | None" = None
        self._telemetry_active: bool = False
        self._start_new_segment_pending: bool = False
        
        self.setMinimumSize(320, 160)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        
        # QWebEngineView varsa, harita için onu kullan
        if WEBENGINE_AVAILABLE:
            layout = QVBoxLayout(self)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(0)
            
            self._map_view = QWebEngineView()
            layout.addWidget(self._map_view)
            # İlk harita HTML'ini oluşturup yükle (sadece bir kez)
            self._build_initial_map()
            # overlay label: lat/lon/alt bilgisi (üstünde göster)
            self._overlay_label = QLabel(self)
            self._overlay_label.setStyleSheet(
                "background-color: rgba(10, 18, 25, 0.7); color: #e6f4ff; padding:6px; border-radius:6px;"
            )
            # use getattr to avoid static type-checker errors if attribute not exposed
            attr = getattr(Qt, 'WA_TransparentForMouseEvents', None)
            if attr is not None:
                self._overlay_label.setAttribute(attr)
            self._overlay_label.setText("LAT: -\nLON: -\nALT: - m")
            self._overlay_label.adjustSize()
        else:
            # Fallback: Basit metin göster
            layout = QVBoxLayout(self)
            label = QLabel(
                "PyQtWebEngine yüklenmedi.\n"
                "Kurulum için: pip install PyQtWebEngine folium"
            )
            label.setStyleSheet("color: #aaa; background: #0f1a24;")
            layout.addWidget(label)

    def set_telemetry_active(self, active: bool) -> None:
        self._telemetry_active = active
        if active:
            self._start_new_segment_pending = True

    def prepare_new_track_segment(self) -> None:
        self._start_new_segment_pending = True

    def update_position(self, lat: float, lon: float, alt: float, auto_center: bool = True) -> None:
        """Enlem, boylam ve yükseklik verisini güncelle, overlay'i güncelle ve
        haritaya JS ile nokta ekle. Harita yeniden yüklenmez, böylece zoom/pan korunur."""
        if not self._telemetry_active:
            return

        self._points.append((lat, lon, alt))
        self._center_lat = lat
        self._center_lon = lon

        # Update overlay label text
        try:
            if hasattr(self, '_overlay_label') and self._overlay_label:
                self._overlay_label.setText(f"LAT: {lat:.6f}\nLON: {lon:.6f}\nALT: {alt:.2f} m")
                self._overlay_label.adjustSize()
                margin = 10
                w = self._overlay_label.width()
                self._overlay_label.move(self.width() - w - margin, margin)
        except Exception:
            pass

        # Send JS to the page to add/move marker and extend polyline (None-safe)
        if WEBENGINE_AVAILABLE and self._map_view is not None:
            js = f"(function(){{ if(window.updatePosition) window.updatePosition({lat}, {lon}, {alt}, {'true' if auto_center else 'false'}, {'true' if self._start_new_segment_pending else 'false'}); }})();"
            try:
                page = self._map_view.page()
                if page is not None and hasattr(page, 'runJavaScript'):
                    page.runJavaScript(js)
                self._start_new_segment_pending = False
            except Exception:
                pass

    def clear_track(self) -> None:
        self._points.clear()

        if WEBENGINE_AVAILABLE and self._map_view is not None:
            js = """
(function(){
    if(window.__track_polyline) { window.__track_polyline.setLatLngs([]); }
    if(window.__track_marker) { window.map.removeLayer(window.__track_marker); window.__track_marker = null; }
    window.__last_latlng = null;
})();
"""
            try:
                page = self._map_view.page()
                if page is not None and hasattr(page, 'runJavaScript'):
                    page.runJavaScript(js)
            except Exception:
                pass

    def _render_map(self) -> None:
        """Deprecated: kept for compatibility. Use _build_initial_map + JS updates instead."""
        pass

    def _build_initial_map(self) -> None:
        """Build initial folium map once and inject JS helpers for runtime updates.

        The produced HTML defines window.updatePosition(lat, lon, alt, autoCenter) which will
        create/move a marker and extend a polyline without reloading the page.
        """
        if not self._map_view or not WEBENGINE_AVAILABLE:
            return

        try:
            m = folium.Map(location=[self._center_lat, self._center_lon], zoom_start=13, tiles="CartoDB positron")

            # Save to temp file
            temp_dir = Path(gettempdir())
            self._map_file = str(temp_dir / "gps_map.html")
            m.save(self._map_file)

            # Read HTML and append helper JS
            html = Path(self._map_file).read_text(encoding='utf8')

            helpers_js = r"""
<script>
  (function(){
    var waitForMap = function(cb){
      if (window.map) { cb(); return; }
      if (typeof L !== 'undefined' && document.querySelector('.leaflet-container')){
        for (var k in window){ if (window[k] && window[k] instanceof L.Map){ window.map = window[k]; break; }}
      }
      if (window.map){ cb(); return; }
      setTimeout(function(){ waitForMap(cb); }, 250);
    };
    waitForMap(function(){
            if (!window.__track_polyline){
                window.__track_polyline = L.polyline([], {color:'blue', weight:2, opacity:0.8}).addTo(window.map);
      }
                        window.__last_latlng = null;
                        window.updatePosition = function(lat, lon, alt, autoCenter, startNewSegment){
        try{
          var latlng = [lat, lon];
                    if (startNewSegment || !window.__track_polyline) {
                        window.__track_polyline = L.polyline([], {color:'blue', weight:2, opacity:0.8}).addTo(window.map);
                        window.__last_latlng = null;
                    }
          if (!window.__track_marker){
            window.__track_marker = L.circleMarker(latlng, {radius:2, color:'red', fill:true, fillColor:'red', fillOpacity:0.9}).addTo(window.map);
          } else { window.__track_marker.setLatLng(latlng); }
          window.__track_polyline.addLatLng(latlng);
                    window.__last_latlng = latlng;
                    if (autoCenter) { window.map.panTo(latlng); }
        }catch(e){ console.error('updatePosition error', e); }
      };
    });
  })();
</script>
"""

            BODY_CLOSE = '</body>'
            if BODY_CLOSE in html:
                html = html.replace(BODY_CLOSE, helpers_js + BODY_CLOSE)
            else:
                html = html + helpers_js

            Path(self._map_file).write_text(html, encoding='utf8')
            self._map_view.load(QUrl.fromLocalFile(self._map_file))

        except Exception as e:
            if self._map_view:
                self._map_view.setHtml(f"<html><body><pre>Map build error: {e}</pre></body></html>")

    def resizeEvent(self, a0):
        # Position overlay label at top-right corner with margin
        try:
            if hasattr(self, '_overlay_label') and self._overlay_label:
                margin = 10
                w = self._overlay_label.width()
                self._overlay_label.move(self.width() - w - margin, margin)
        except Exception:
            pass
        return super().resizeEvent(a0)


class ArasPanel(QFrame):
    BIT_LABELS = [
        "Bit-1 İniş Hızı (8-10 m/s)",
        "Bit-2 Payload GPS",
        "Bit-3 Ayrılma",
        "Bit-4 Acil Paraşüt",
    ]

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setFrameShape(QFrame.StyledPanel)
        self._code_label = QLabel("HATA KODU: ----")
        self._code_label.setStyleSheet("font-weight: 700; color: #d6ecff;")

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.addWidget(self._code_label)

        grid = QGridLayout()
        self._indicators: list[QLabel] = []

        for row, label in enumerate(self.BIT_LABELS):
            indicator = QLabel()
            indicator.setFixedSize(16, 16)
            indicator.setStyleSheet(
                "background:#2a9d5d; border-radius:8px; border:1px solid #95d5b2;"
            )
            text = QLabel(label)
            grid.addWidget(indicator, row, 0)
            grid.addWidget(text, row, 1)
            self._indicators.append(indicator)

        root.addLayout(grid)

    def update_code(self, error_code: str) -> None:
        self._code_label.setText(f"HATA KODU: {error_code}")

        for idx, indicator in enumerate(self._indicators):
            bit = error_code[idx] if idx < len(error_code) else "0"
            if bit == "1":
                indicator.setStyleSheet(
                    "background:#c53a3a; border-radius:8px; border:1px solid #f2a3a3;"
                )
            else:
                indicator.setStyleSheet(
                    "background:#2a9d5d; border-radius:8px; border:1px solid #95d5b2;"
                )


class MetricCard(QFrame):
    def __init__(self, title: str, initial_value: str = "--", parent=None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(48)
        self.setStyleSheet(
            "QFrame{background:#102433; border:1px solid #28465c; border-radius:8px;}"
        )
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 6)

        self.title_label = QLabel(title)
        self.title_label.setProperty("role", "metric")
        self.value_label = QLabel(initial_value)
        self.value_label.setStyleSheet("font-weight: 700; color: #dcf2ff;")

        layout.addWidget(self.title_label)
        layout.addStretch(1)
        layout.addWidget(self.value_label)

    def set_value(self, text: str) -> None:
        self.value_label.setText(text)
