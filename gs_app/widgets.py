from collections import deque
from math import cos, radians, sin

from PyQt5.QtCore import QPointF, QRectF, Qt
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

        rot = self._rotation_matrix(self.roll, self.pitch, self.yaw)

        # Cylindrical model (continuous 3D surface)
        seg_count = 48
        cyl_len = min(canvas.width()*1.74 , canvas.height() *2.46)
        cyl_rad = min(canvas.height()*0.48 , canvas.width()*0.40)
        proj_scale = min(canvas.width(), canvas.height()) * 0.78
        camera_dist = 560.0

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
        origin_2d, _ = self._project_point((0.0, 0.0, 0.0), model_center, 250.0, 520.0)
        painter.setPen(QPen(QColor("#466279"), 1, Qt.PenStyle.DashLine))
        painter.drawLine(origin_2d, world_anchor)

        #axis_len = min(canvas.width() * 0.24, 108.0)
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
            f"Roll {self.roll:+.1f}°",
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
            f"Yaw {self.yaw:+.1f}°",
            QColor("#58a8e0"),
        )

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
            #nx, ny = -dy / length, dx / length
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
        depth = camera_dist - pz
        if depth < 1.0:
            depth = 1.0
        k = scale / camera_dist#depth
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
        self.setMinimumSize(320, 160)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def update_position(self, lat: float, lon: float, alt: float) -> None:
        self._points.append((lat, lon, alt))
        self.update()

    def paintEvent(self, a0: QPaintEvent | None) -> None:  # noqa: N802
        _ = a0
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        painter.fillRect(self.rect(), QColor("#0f1a24"))
        area = self.rect().adjusted(12, 12, -12, -12)
        painter.fillRect(area, QColor("#132536"))

        painter.setPen(QPen(QColor("#224258"), 1))
        for i in range(1, 8):
            x = area.left() + area.width() * i / 8.0
            y = area.top() + area.height() * i / 8.0
            painter.drawLine(int(x), area.top(), int(x), area.bottom())
            painter.drawLine(area.left(), int(y), area.right(), int(y))

        painter.setPen(QColor("#8db3cc"))
        painter.drawText(
            area.adjusted(8, 8, -8, -8),
            Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft,
            "GPS Harita",
        )

        if len(self._points) < 2:
            painter.setPen(QColor("#90a9bc"))
            painter.drawText(
                area,
                Qt.AlignmentFlag.AlignCenter,
                "Harita bekleniyor...\nTelemetri geldikçe iz çizilecek",
            )
            return

        lat_values = [p[0] for p in self._points]
        lon_values = [p[1] for p in self._points]

        lat_min, lat_max = min(lat_values), max(lat_values)
        lon_min, lon_max = min(lon_values), max(lon_values)

        if abs(lat_max - lat_min) < 1e-9:
            lat_min -= 0.0005
            lat_max += 0.0005
        if abs(lon_max - lon_min) < 1e-9:
            lon_min -= 0.0005
            lon_max += 0.0005

        def to_xy(lat: float, lon: float) -> QPointF:
            x_norm = (lon - lon_min) / (lon_max - lon_min)
            y_norm = 1.0 - (lat - lat_min) / (lat_max - lat_min)
            return QPointF(
                area.left() + (x_norm * area.width()),
                area.top() + (y_norm * area.height()),
            )

        path = QPainterPath()
        first = to_xy(self._points[0][0], self._points[0][1])
        path.moveTo(first)
        for lat, lon, _ in list(self._points)[1:]:
            path.lineTo(to_xy(lat, lon))

        painter.setPen(QPen(QColor("#58a8e0"), 2))
        painter.drawPath(path)

        curr_lat, curr_lon, curr_alt = self._points[-1]
        last = to_xy(curr_lat, curr_lon)
        painter.setBrush(QColor("#ff6b7f"))
        painter.setPen(QPen(QColor("#ffc0cb"), 1))
        painter.drawEllipse(last, 5, 5)

        painter.setPen(QColor("#b4d2e6"))
        painter.drawText(
            area.adjusted(8, 0, -8, -10),
            Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignLeft,
            f"LAT: {curr_lat:.6f}  LON: {curr_lon:.6f}  ALT: {curr_alt:.2f} m",
        )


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
