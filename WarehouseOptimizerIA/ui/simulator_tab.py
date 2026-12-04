# ui/simulator_tab.py
import math
import os
from typing import Callable, Dict, List, Optional, Set, Tuple

import cv2
import numpy as np
from PySide6.QtCore import QPoint, QPointF, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QImage, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGraphicsEllipseItem,
    QGraphicsPixmapItem,
    QGraphicsScene,
    QGraphicsSimpleTextItem,
    QGraphicsView,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from config.constants import (
    ALGORITHM_METADATA,
    CELL_DESTINATION,
    CELL_FREE,
    CELL_OBSTACLE_EXTRA,
    CELL_OBSTACLE_IMAGE,
    CELL_ORIGIN,
    CELL_WAYPOINT,
    DEFAULT_ALGORITHM,
    DEFAULT_ROUTE_MODE,
    HEURISTIC_LABELS,
    HEURISTIC_OCTILE,
    ROUTE_MODE_DEST_PRIORITY,
    ROUTE_MODE_LABELS,
)
from models.employee import Employee
from models.warehouse_grid import WarehouseGrid
from services.image_scanner import ImageScanner
from services.scenario_io import load_scenario, save_scenario
from services.simulation_engine import SimulationEngine, SimulationResult
from ui.employee_manager_dialog import EmployeeManagerDialog
from ui.report_console import ReportConsoleWidget
from ui.sidebar_employees import SidebarEmployeesWidget

CELL_NAMES = {
    CELL_FREE: "Libre",
    CELL_OBSTACLE_IMAGE: "Obstáculo (Imagen)",
    CELL_OBSTACLE_EXTRA: "Obstáculo (Manual)",
    CELL_ORIGIN: "Origen",
    CELL_DESTINATION: "Destino",
    CELL_WAYPOINT: "Parada Picking",
}


class InteractiveGridCanvas(QGraphicsView):
    """
    Lienzo interactivo de alto rendimiento basado en pixmap NumPy para soportar
    cuadrículas grandes (hasta 240x240) con zoom, paneo, etiquetas de puntos (O/P/D),
    flechas de dirección, diferenciación de tramo de retorno y mapa de nodos explorados.
    """

    cellHovered = Signal(int, int, float, float, str)

    AGENT_COLORS = [
        "#38BDF8", "#F59E0B", "#C084FC", "#F472B6",
        "#34D399", "#FB923C", "#818CF8", "#2DD4BF",
    ]

    def __init__(self, on_grid_modified: Callable, parent=None):
        super().__init__(parent)
        self.scene = QGraphicsScene(self)
        self.setScene(self.scene)
        self.setRenderHint(QPainter.Antialiasing, True)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.AnchorUnderMouse)
        self.setMouseTracking(True)
        self.setStyleSheet("background-color: #0B1120; border: 1px solid #263248; border-radius: 8px;")

        self.grid: Optional[WarehouseGrid] = None
        self.cell_px: int = 20
        self.edit_mode: int = CELL_ORIGIN
        self.on_grid_modified = on_grid_modified

        self.show_bg_image: bool = False
        self.show_explored: bool = True
        self._source_rgb_cache: Optional[np.ndarray] = None

        self.explored_cells: Set[Tuple[int, int]] = set()
        self.agent_items: Dict[int, QGraphicsEllipseItem] = {}
        self.agent_labels: Dict[int, QGraphicsSimpleTextItem] = {}
        self._pixmap_item: Optional[QGraphicsPixmapItem] = None

        self._panning: bool = False
        self._pan_start: QPoint = QPoint()
        self._last_painted_cell: Optional[Tuple[int, int]] = None

    def set_warehouse_grid(self, grid: WarehouseGrid):
        self.grid = grid
        self.explored_cells = set()
        max_dim = max(1, grid.cols, grid.rows)
        self.cell_px = max(10, min(34, int(780 / max_dim)))
        self._load_source_image_cache()
        self.resetTransform()
        self.redraw_static_grid()
        self.fit_to_view()

    def _load_source_image_cache(self):
        self._source_rgb_cache = None
        if self.grid and self.grid.source_image_path and os.path.exists(self.grid.source_image_path):
            try:
                raw = ImageScanner.read_image_unicode(self.grid.source_image_path)
                bgr, alpha = ImageScanner._to_bgr_and_alpha(raw)
                if alpha is not None:
                    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB).astype(np.float32)
                    a = (alpha.astype(np.float32) / 255.0)[:, :, None]
                    bg = np.full_like(rgb, 24.0)
                    self._source_rgb_cache = np.clip(rgb * a + bg * (1.0 - a), 0, 255).astype(np.uint8)
                else:
                    self._source_rgb_cache = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
            except Exception:
                self._source_rgb_cache = None

    def fit_to_view(self):
        if self.grid is None:
            return
        self.fitInView(self.scene.sceneRect(), Qt.KeepAspectRatio)

    def _build_grid_pixmap(self) -> QPixmap:
        rows, cols = self.grid.rows, self.grid.cols
        px = self.cell_px
        out_h, out_w = rows * px, cols * px

        # Paleta moderna de alto contraste
        palette = np.array(
            [
                [18, 25, 39],    # 0: CELL_FREE (Midnight slate)
                [92, 107, 130],  # 1: CELL_OBSTACLE_IMAGE (Acero claro visible)
                [217, 119, 6],   # 2: CELL_OBSTACLE_EXTRA (Ámbar vibrante)
                [16, 185, 129],  # 3: CELL_ORIGIN (Esmeralda)
                [37, 99, 235],   # 4: CELL_DESTINATION (Azul eléctrico)
                [139, 92, 246],  # 5: CELL_WAYPOINT (Violeta brillante)
            ],
            dtype=np.uint8,
        )
        clipped = np.clip(self.grid.grid, 0, len(palette) - 1)
        base_rgb = palette[clipped]

        # Nodos explorados por el algoritmo (halo azul-cian suave)
        if self.show_explored and self.explored_cells:
            for r, c in self.explored_cells:
                if 0 <= r < rows and 0 <= c < cols and int(self.grid.grid[r, c]) == CELL_FREE:
                    base_rgb[r, c] = [24, 62, 92]

        img_large = cv2.resize(base_rgb, (out_w, out_h), interpolation=cv2.INTER_NEAREST)

        # Superposición opcional de imagen original
        if self.show_bg_image and self._source_rgb_cache is not None:
            pad = self.grid.border_padding_cells
            inner_w = max(1, (cols - 2 * pad) * px)
            inner_h = max(1, (rows - 2 * pad) * px)
            resized_src = cv2.resize(self._source_rgb_cache, (inner_w, inner_h), interpolation=cv2.INTER_AREA)
            y0, x0 = pad * px, pad * px
            if y0 + inner_h <= out_h and x0 + inner_w <= out_w:
                region = img_large[y0:y0 + inner_h, x0:x0 + inner_w].astype(np.float32)
                blended = region * 0.58 + resized_src.astype(np.float32) * 0.42
                img_large[y0:y0 + inner_h, x0:x0 + inner_w] = np.clip(blended, 0, 255).astype(np.uint8)

        # Líneas de cuadrícula nítidas
        if px >= 7:
            line_col = (30, 41, 59)
            img_large[::px, :, :] = line_col
            img_large[:, ::px, :] = line_col
            img_large[-1, :, :] = line_col
            img_large[:, -1, :] = line_col

        qimg = QImage(img_large.data, out_w, out_h, 3 * out_w, QImage.Format_RGB888).copy()
        return QPixmap.fromImage(qimg)

    def _draw_cell_badge(self, r: int, c: int, label: str, border_hex: str):
        """Dibuja una etiqueta nítida centrada (O1, P1, D1) sobre los puntos especiales."""
        if self.cell_px < 10:
            return
        x = c * self.cell_px
        y = r * self.cell_px
        pen = QPen(QColor(border_hex), max(1.2, self.cell_px * 0.08))
        rect_item = self.scene.addRect(x + 1, y + 1, self.cell_px - 2, self.cell_px - 2, pen)
        rect_item.setZValue(3)

        font_pt = max(6, min(9, int(self.cell_px * 0.34)))
        txt = QGraphicsSimpleTextItem(label)
        txt.setBrush(QBrush(QColor("#FFFFFF")))
        txt.setFont(QFont("Segoe UI", font_pt, QFont.Bold))
        br = txt.boundingRect()
        txt.setPos(x + (self.cell_px - br.width()) / 2.0, y + (self.cell_px - br.height()) / 2.0)
        txt.setZValue(4)
        self.scene.addItem(txt)

    def _draw_path_segment(
        self,
        points: List[Tuple[int, int]],
        color: QColor,
        dashed: bool = False,
        z_base: float = 5.0,
    ):
        if len(points) < 2:
            return

        path_obj = QPainterPath()
        r0, c0 = points[0]
        path_obj.moveTo((c0 + 0.5) * self.cell_px, (r0 + 0.5) * self.cell_px)
        for r, c in points[1:]:
            path_obj.lineTo((c + 0.5) * self.cell_px, (r + 0.5) * self.cell_px)

        base_w = max(2.0, min(3.8, self.cell_px * 0.16))

        # Halo suave de contraste detrás de la línea
        glow_col = QColor(color)
        glow_col.setAlpha(65)
        glow_pen = QPen(glow_col, base_w + 3.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        glow_item = self.scene.addPath(path_obj, glow_pen)
        glow_item.setZValue(z_base)

        style = Qt.DashLine if dashed else Qt.SolidLine
        main_pen = QPen(color, base_w, style, Qt.RoundCap, Qt.RoundJoin)
        line_item = self.scene.addPath(path_obj, main_pen)
        line_item.setZValue(z_base + 0.5)

        # Flechas de dirección periódicas para visualizar sentido de recorrido (y retorno)
        step_interval = max(4, len(points) // 10)
        arrow_size = max(4.5, min(8.0, self.cell_px * 0.30))
        for i in range(step_interval, len(points), step_interval):
            pr, pc = points[i - 1]
            cr, cc = points[i]
            if pr == cr and pc == cc:
                continue
            x1, y1 = (pc + 0.5) * self.cell_px, (pr + 0.5) * self.cell_px
            x2, y2 = (cc + 0.5) * self.cell_px, (cr + 0.5) * self.cell_px
            angle = math.atan2(y2 - y1, x2 - x1)
            mx, my = (x1 + x2) / 2.0, (y1 + y2) / 2.0

            p_tip = QPointF(mx + arrow_size * 0.5 * math.cos(angle), my + arrow_size * 0.5 * math.sin(angle))
            p_left = QPointF(
                mx - arrow_size * 0.5 * math.cos(angle - 0.55),
                my - arrow_size * 0.5 * math.sin(angle - 0.55),
            )
            p_right = QPointF(
                mx - arrow_size * 0.5 * math.cos(angle + 0.55),
                my - arrow_size * 0.5 * math.sin(angle + 0.55),
            )
            poly = QPolygonF([p_tip, p_left, p_right])
            arrow = self.scene.addPolygon(poly, QPen(Qt.NoPen), QBrush(color))
            arrow.setZValue(z_base + 0.8)

    def redraw_static_grid(
        self,
        employees: Optional[List[Employee]] = None,
        explored_cells: Optional[Set[Tuple[int, int]]] = None,
    ):
        if explored_cells is not None:
            self.explored_cells = set(explored_cells)

        self.scene.clear()
        self.agent_items.clear()
        self.agent_labels.clear()
        self._pixmap_item = None

        if self.grid is None:
            msg = QGraphicsSimpleTextItem(
                "Simulador en blanco\n\n"
                "Sube una imagen o elige un ejemplo en el Escáner\n"
                "y pulsa 'Transferir Cuadrícula al Simulador ->'"
            )
            msg.setBrush(QBrush(QColor("#64748B")))
            msg.setFont(QFont("Segoe UI", 11))
            self.scene.addItem(msg)
            br = msg.boundingRect()
            self.scene.setSceneRect(br.adjusted(-40, -40, 40, 40))
            return

        pix = self._build_grid_pixmap()
        self._pixmap_item = self.scene.addPixmap(pix)
        self._pixmap_item.setZValue(0)

        # Dibujar etiquetas O1/P1/D1 para visibilidad inmediata
        for idx, (r, c) in enumerate(self.grid.origins, start=1):
            self._draw_cell_badge(r, c, f"O{idx}", "#6EE7B7")
        for idx, (r, c) in enumerate(self.grid.waypoints, start=1):
            self._draw_cell_badge(r, c, f"P{idx}", "#DDD6FE")
        for idx, (r, c) in enumerate(self.grid.destinations, start=1):
            self._draw_cell_badge(r, c, f"D{idx}", "#93C5FD")

        # Dibujar rutas y agentes encima
        if employees:
            origin_slot_counts: Dict[Tuple[int, int], int] = {}
            for idx, emp in enumerate(employees):
                color = QColor(self.AGENT_COLORS[idx % len(self.AGENT_COLORS)])
                if len(emp.path) > 1:
                    ret_idx = emp.return_leg_start_idx
                    if ret_idx is not None and 0 < ret_idx < len(emp.path) - 1:
                        # Ida (sólida) + Retorno al origen (discontinua resaltada)
                        self._draw_path_segment(emp.path[:ret_idx + 1], color, dashed=False, z_base=5.0)
                        return_col = QColor("#FDE047")  # Amarillo brillante para tramo de retorno
                        self._draw_path_segment(emp.path[ret_idx:], return_col, dashed=True, z_base=6.0)
                    else:
                        self._draw_path_segment(emp.path, color, dashed=False, z_base=5.0)

                radius_ratio = min(0.95, max(0.50, emp.effective_radius_m / self.grid.cell_size_m))
                radius_px = max(9.0, radius_ratio * self.cell_px)
                start_r, start_c = emp.origin
                slot = origin_slot_counts.get(emp.origin, 0)
                origin_slot_counts[emp.origin] = slot + 1
                offset = min(6.0, self.cell_px * 0.16) * slot
                cx = (start_c + 0.5) * self.cell_px + offset
                cy = (start_r + 0.5) * self.cell_px - offset

                circle = QGraphicsEllipseItem(-radius_px / 2, -radius_px / 2, radius_px, radius_px)
                circle.setPos(cx, cy)
                circle.setBrush(QBrush(color))
                circle.setPen(QPen(QColor("#F8FAFC"), 1.8))
                circle.setZValue(10)
                self.scene.addItem(circle)

                lbl = QGraphicsSimpleTextItem(f"E{emp.emp_id}")
                lbl.setBrush(QBrush(QColor("#0B1120")))
                font_pt = max(6, min(9, int(self.cell_px * 0.32)))
                lbl.setFont(QFont("Segoe UI", font_pt, QFont.Bold))
                br = lbl.boundingRect()
                lbl.setPos(cx - br.width() / 2.0, cy - br.height() / 2.0)
                lbl.setZValue(11)
                self.scene.addItem(lbl)

                self.agent_items[emp.emp_id] = circle
                self.agent_labels[emp.emp_id] = lbl

        self.scene.setSceneRect(0, 0, self.grid.cols * self.cell_px, self.grid.rows * self.cell_px)

    def update_agent_position(self, emp_id: int, row_float: float, col_float: float):
        if emp_id in self.agent_items:
            cx = (col_float + 0.5) * self.cell_px
            cy = (row_float + 0.5) * self.cell_px
            self.agent_items[emp_id].setPos(QPointF(cx, cy))
            br = self.agent_labels[emp_id].boundingRect()
            self.agent_labels[emp_id].setPos(QPointF(cx - br.width() / 2.0, cy - br.height() / 2.0))

    def wheelEvent(self, event):
        if self.grid is None:
            return
        factor = 1.15 if event.angleDelta().y() > 0 else 1.0 / 1.15
        self.scale(factor, factor)

    def mousePressEvent(self, event):
        if event.button() in (Qt.RightButton, Qt.MiddleButton):
            self._panning = True
            self._pan_start = event.position().toPoint()
            self.setCursor(Qt.ClosedHandCursor)
            event.accept()
            return

        if event.button() == Qt.LeftButton:
            self._last_painted_cell = None
            self._apply_brush(event.position().toPoint())
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._panning:
            delta = event.position().toPoint() - self._pan_start
            self._pan_start = event.position().toPoint()
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - delta.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - delta.y())
            event.accept()
            return

        if self.grid is not None:
            scene_pt = self.mapToScene(event.position().toPoint())
            c = int(scene_pt.x() // self.cell_px)
            r = int(scene_pt.y() // self.cell_px)
            if self.grid.in_bounds(r, c):
                val = int(self.grid.grid[r, c])
                self.cellHovered.emit(
                    r, c,
                    round(c * self.grid.cell_size_m, 2),
                    round(r * self.grid.cell_size_m, 2),
                    CELL_NAMES.get(val, "Libre"),
                )

        if event.buttons() & Qt.LeftButton:
            self._apply_brush(event.position().toPoint())
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() in (Qt.RightButton, Qt.MiddleButton) and self._panning:
            self._panning = False
            self.setCursor(Qt.ArrowCursor)
            event.accept()
            return
        self._last_painted_cell = None
        super().mouseReleaseEvent(event)

    def _apply_brush(self, pos: QPoint):
        if self.grid is None:
            return
        scene_pt = self.mapToScene(pos)
        c = int(scene_pt.x() // self.cell_px)
        r = int(scene_pt.y() // self.cell_px)

        if not self.grid.in_bounds(r, c):
            return
        if self._last_painted_cell == (r, c):
            return
        self._last_painted_cell = (r, c)

        if self.grid.grid[r, c] == CELL_OBSTACLE_IMAGE and self.edit_mode != CELL_FREE:
            return

        if self.edit_mode == CELL_ORIGIN:
            self.grid.set_origin(r, c)
        elif self.edit_mode == CELL_DESTINATION:
            self.grid.set_destination(r, c)
        elif self.edit_mode == CELL_WAYPOINT:
            self.grid.set_waypoint(r, c)
        elif self.edit_mode == CELL_OBSTACLE_EXTRA:
            self.grid.add_extra_obstacle(r, c)
        elif self.edit_mode == CELL_FREE:
            self.grid.clear_cell(r, c)

        self.explored_cells.clear()
        self.on_grid_modified()


class SimulatorTabWidget(QWidget):
    requestComparison = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.grid: Optional[WarehouseGrid] = None
        self.sim_engine: Optional[SimulationEngine] = None
        self.last_result: Optional[SimulationResult] = None

        self.anim_timer = QTimer(self)
        self.anim_timer.setInterval(33)
        self.anim_timer.timeout.connect(self._on_animation_tick)
        self.elapsed_sim_sec: float = 0.0
        self.max_sim_sec: float = 0.0
        self.is_paused: bool = False

        self._setup_ui()

    def _make_brush_button(self, text: str, accent_hex: str, checked: bool = False) -> QPushButton:
        btn = QPushButton(text)
        btn.setCheckable(True)
        btn.setChecked(checked)
        btn.setStyleSheet(
            f"QPushButton {{ background-color: #111827; border: 1px solid #2A364D; border-radius: 6px; "
            f"padding: 5px 10px; color: #CBD5E1; font-weight: 600; }}"
            f"QPushButton:hover {{ border-color: {accent_hex}; color: #F8FAFC; }}"
            f"QPushButton:checked {{ background-color: {accent_hex}; border: 1px solid #F8FAFC; color: #0B1120; font-weight: 700; }}"
        )
        return btn

    def _setup_ui(self):
        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(10, 8, 10, 8)
        root_layout.setSpacing(8)

        # --- Barra de herramientas moderna (2 filas limpias) ---
        toolbar = QFrame()
        toolbar.setStyleSheet("QFrame { background-color: #151E2E; border: 1px solid #263248; border-radius: 8px; }")
        tb_vbox = QVBoxLayout(toolbar)
        tb_vbox.setContentsMargins(12, 8, 12, 8)
        tb_vbox.setSpacing(8)

        # Fila 1: Pinceles de color + Capas + Escenarios
        row1 = QHBoxLayout()
        row1.setSpacing(6)

        lbl_mode = QLabel("PINCELES:")
        lbl_mode.setStyleSheet("font-weight: 700; color: #94A3B8; font-size: 11px; border: none;")
        row1.addWidget(lbl_mode)

        self.mode_group = QButtonGroup(self)
        self.mode_group.setExclusive(True)
        btn_origin = self._make_brush_button("● Origen", "#10B981", checked=True)
        btn_wp = self._make_brush_button("● Parada", "#A78BFA")
        btn_dest = self._make_brush_button("● Destino", "#3B82F6")
        btn_extra = self._make_brush_button("● Obstáculo", "#F59E0B")
        btn_erase = self._make_brush_button("✕ Borrar", "#94A3B8")

        self.mode_group.addButton(btn_origin, CELL_ORIGIN)
        self.mode_group.addButton(btn_wp, CELL_WAYPOINT)
        self.mode_group.addButton(btn_dest, CELL_DESTINATION)
        self.mode_group.addButton(btn_extra, CELL_OBSTACLE_EXTRA)
        self.mode_group.addButton(btn_erase, CELL_FREE)
        self.mode_group.idClicked.connect(self._change_brush_mode)

        for b in (btn_origin, btn_wp, btn_dest, btn_extra, btn_erase):
            row1.addWidget(b)

        row1.addWidget(self._make_vsep())

        self.chk_show_bg = QCheckBox("Imagen fondo")
        self.chk_show_bg.setChecked(False)
        self.chk_show_bg.toggled.connect(self._on_layer_toggled)
        self.chk_show_explored = QCheckBox("Nodos explorados")
        self.chk_show_explored.setChecked(True)
        self.chk_show_explored.toggled.connect(self._on_layer_toggled)
        row1.addWidget(self.chk_show_bg)
        row1.addWidget(self.chk_show_explored)

        self.btn_fit = QPushButton("Ajustar Vista")
        self.btn_fit.clicked.connect(lambda: self.canvas.fit_to_view())
        row1.addWidget(self.btn_fit)

        self.btn_clear_extra = QPushButton("Limpiar Obstáculos")
        self.btn_clear_extra.clicked.connect(self._clear_manual_obstacles)
        row1.addWidget(self.btn_clear_extra)

        row1.addStretch()

        self.btn_save_scenario = QPushButton("Guardar JSON")
        self.btn_save_scenario.clicked.connect(self.save_scenario_dialog)
        self.btn_load_scenario = QPushButton("Cargar JSON")
        self.btn_load_scenario.clicked.connect(self.load_scenario_dialog)

        self.btn_reset_zero = QPushButton("↺ Reiniciar")
        self.btn_reset_zero.setToolTip("Limpia rutas, empleados o reinicia todo el simulador.")
        self.btn_reset_zero.setStyleSheet(
            "QPushButton { background-color: #2A1620; border: 1px solid #BE123C; border-radius: 6px; "
            "padding: 6px 11px; color: #FDA4AF; font-weight: 700; }"
            "QPushButton:hover { background-color: #4C1D30; border-color: #FB7185; color: #FFFFFF; }"
        )
        self.btn_reset_zero.clicked.connect(self.reset_simulation_dialog)

        row1.addWidget(self.btn_save_scenario)
        row1.addWidget(self.btn_load_scenario)
        row1.addWidget(self.btn_reset_zero)

        # Fila 2: Modelo IA + Modo de Ruta + Reglas + Reproducción
        row2 = QHBoxLayout()
        row2.setSpacing(8)

        lbl_algo = QLabel("MODELO:")
        lbl_algo.setStyleSheet("font-weight: 700; color: #94A3B8; font-size: 11px; border: none;")
        self.combo_algorithm = QComboBox()
        for algo_id, meta in ALGORITHM_METADATA.items():
            self.combo_algorithm.addItem(meta["name"], algo_id)
        self.combo_algorithm.currentIndexChanged.connect(self._on_algorithm_changed)
        self.combo_algorithm.setMinimumWidth(175)

        self.combo_heuristic = QComboBox()
        for h_id, h_label in HEURISTIC_LABELS.items():
            self.combo_heuristic.addItem(h_label, h_id)
        self.combo_heuristic.setFixedWidth(135)

        self.combo_movement = QComboBox()
        self.combo_movement.addItem("8-Dir (Diagonales)", True)
        self.combo_movement.addItem("4-Dir (Ortogonal)", False)
        self.combo_movement.setFixedWidth(128)

        lbl_route = QLabel("RUTA:")
        lbl_route.setStyleSheet("font-weight: 700; color: #94A3B8; font-size: 11px; border: none;")
        self.combo_route_mode = QComboBox()
        for r_id, r_label in ROUTE_MODE_LABELS.items():
            self.combo_route_mode.addItem(r_label, r_id)
        self.combo_route_mode.setMinimumWidth(215)
        self.combo_route_mode.currentIndexChanged.connect(self._on_route_mode_changed)

        row2.addWidget(lbl_algo)
        row2.addWidget(self.combo_algorithm)
        row2.addWidget(self.combo_heuristic)
        row2.addWidget(self.combo_movement)
        row2.addWidget(self._make_vsep())
        row2.addWidget(lbl_route)
        row2.addWidget(self.combo_route_mode)
        row2.addWidget(self._make_vsep())

        self.chk_avoid_collisions = QCheckBox("Evitar choques")
        self.chk_avoid_collisions.setChecked(True)
        self.chk_disallow_same_route = QCheckBox("No repetir ruta")
        self.chk_disallow_same_route.setChecked(False)
        self.chk_opt_waypoints = QCheckBox("Optimizar paradas")
        self.chk_opt_waypoints.setChecked(False)
        self.chk_opt_waypoints.setToolTip(
            "Reordena las paradas intermedias de cada empleado para acortar la distancia total."
        )

        row2.addWidget(self.chk_avoid_collisions)
        row2.addWidget(self.chk_disallow_same_route)
        row2.addWidget(self.chk_opt_waypoints)
        row2.addStretch()

        self.combo_speed = QComboBox()
        self.combo_speed.addItem("1.0x", 1.0)
        self.combo_speed.addItem("2.5x", 2.5)
        self.combo_speed.addItem("5.0x", 5.0)
        self.combo_speed.addItem("10.0x", 10.0)
        self.combo_speed.setCurrentIndex(1)
        self.combo_speed.setFixedWidth(64)

        self.lbl_clock = QLabel("0.0 / 0.0 s")
        self.lbl_clock.setStyleSheet(
            "font-family: Consolas; font-weight: bold; color: #38BDF8; font-size: 12px; "
            "background-color: #0B1120; border: 1px solid #263248; border-radius: 5px; padding: 4px 8px;"
        )

        self.btn_run = QPushButton("▶ Simular")
        self.btn_run.setObjectName("PrimaryButton")
        self.btn_run.setMinimumHeight(32)
        self.btn_run.clicked.connect(self.start_simulation)

        self.btn_pause = QPushButton("⏸")
        self.btn_pause.setFixedWidth(34)
        self.btn_pause.setMinimumHeight(32)
        self.btn_pause.setToolTip("Pausar / Reanudar animación")
        self.btn_pause.clicked.connect(self.toggle_pause)

        self.btn_compare = QPushButton("⚖ Comparar")
        self.btn_compare.setObjectName("AccentButton")
        self.btn_compare.setMinimumHeight(32)
        self.btn_compare.clicked.connect(self.requestComparison.emit)

        row2.addWidget(self.combo_speed)
        row2.addWidget(self.lbl_clock)
        row2.addWidget(self.btn_run)
        row2.addWidget(self.btn_pause)
        row2.addWidget(self.btn_compare)

        tb_vbox.addLayout(row1)
        tb_vbox.addLayout(row2)
        root_layout.addWidget(toolbar)

        # --- Cuerpo principal ---
        v_splitter = QSplitter(Qt.Vertical)

        top_container = QWidget()
        top_layout = QHBoxLayout(top_container)
        top_layout.setContentsMargins(0, 0, 0, 0)
        top_layout.setSpacing(10)

        canvas_wrapper = QWidget()
        cw_layout = QVBoxLayout(canvas_wrapper)
        cw_layout.setContentsMargins(0, 0, 0, 0)
        cw_layout.setSpacing(5)

        self.canvas = InteractiveGridCanvas(on_grid_modified=self._sync_endpoints)
        self.canvas.cellHovered.connect(self._on_cell_hovered)

        # Barra inferior del lienzo: Leyenda visual + Coordenadas + KPIs rápidos
        status_bar = QFrame()
        status_bar.setStyleSheet("QFrame { background-color: #151E2E; border: 1px solid #263248; border-radius: 6px; }")
        sb_layout = QHBoxLayout(status_bar)
        sb_layout.setContentsMargins(10, 4, 10, 4)
        sb_layout.setSpacing(10)

        legend_items = [
            ("#10B981", "Origen"),
            ("#8B5CF6", "Parada"),
            ("#2563EB", "Destino"),
            ("#5C6B82", "Obstáculo"),
            ("#183E5C", "Explorado"),
            ("#FDE047", "Retorno"),
        ]
        for hex_col, name in legend_items:
            dot = QLabel("■")
            dot.setStyleSheet(f"color: {hex_col}; font-size: 13px; border: none;")
            lbl = QLabel(name)
            lbl.setStyleSheet("color: #94A3B8; font-size: 11px; border: none;")
            sb_layout.addWidget(dot)
            sb_layout.addWidget(lbl)

        sb_layout.addStretch()

        self.lbl_kpi_badge = QLabel("Listo para simular")
        self.lbl_kpi_badge.setStyleSheet("color: #38BDF8; font-size: 11px; font-weight: 600; border: none;")
        sb_layout.addWidget(self.lbl_kpi_badge)

        sb_layout.addWidget(self._make_vsep())

        self.lbl_canvas_status = QLabel("Rueda: Zoom | Clic der.: Pan")
        self.lbl_canvas_status.setStyleSheet("color: #CBD5E1; font-size: 11px; font-family: Consolas; border: none;")
        sb_layout.addWidget(self.lbl_canvas_status)

        cw_layout.addWidget(self.canvas, 1)
        cw_layout.addWidget(status_bar)

        self.sidebar = SidebarEmployeesWidget(
            on_employees_changed=self._on_employees_updated,
            on_open_manager=self.open_employee_manager,
        )

        top_layout.addWidget(canvas_wrapper, 1)
        top_layout.addWidget(self.sidebar)

        self.report_console = ReportConsoleWidget()

        v_splitter.addWidget(top_container)
        v_splitter.addWidget(self.report_console)
        v_splitter.setStretchFactor(0, 3)
        v_splitter.setStretchFactor(1, 2)

        root_layout.addWidget(v_splitter, 1)
        self._on_algorithm_changed()
        self._on_route_mode_changed()

    @staticmethod
    def _make_vsep() -> QFrame:
        sep = QFrame()
        sep.setFrameShape(QFrame.VLine)
        sep.setStyleSheet("color: #2A364D; border: none;")
        return sep

    def _on_algorithm_changed(self):
        algo_id = self.combo_algorithm.currentData()
        meta = ALGORITHM_METADATA.get(algo_id, {})
        self.combo_heuristic.setEnabled(bool(meta.get("uses_heuristic", False)))
        self.combo_algorithm.setToolTip(meta.get("description", ""))

    def _on_route_mode_changed(self):
        route_mode = self.combo_route_mode.currentData()
        self.chk_opt_waypoints.setEnabled(route_mode != ROUTE_MODE_DEST_PRIORITY)

    def _on_layer_toggled(self):
        self.canvas.show_bg_image = self.chk_show_bg.isChecked()
        self.canvas.show_explored = self.chk_show_explored.isChecked()
        self.canvas.redraw_static_grid(self.sidebar.employees)

    def _on_cell_hovered(self, r: int, c: int, xm: float, ym: float, cell_name: str):
        self.lbl_canvas_status.setText(f"({r}, {c}) | {xm:.1f}m, {ym:.1f}m | {cell_name}")

    def _clear_manual_obstacles(self):
        if self.grid is None:
            return
        self.grid.clear_extra_obstacles()
        self.canvas.explored_cells.clear()
        self._sync_endpoints()

    def open_employee_manager(self):
        if self.grid is None:
            QMessageBox.information(
                self,
                "Sin cuadrícula cargada",
                "Primero transfiere una imagen o ejemplo desde el Escáner (o carga un JSON).",
            )
            return

        dlg = EmployeeManagerDialog(self.grid, self.sidebar.employees, self)
        if dlg.exec() == EmployeeManagerDialog.Accepted:
            saved_emps = dlg.get_employees()
            self.sidebar.set_employees(saved_emps)
            self.canvas.explored_cells.clear()
            self.canvas.redraw_static_grid(self.sidebar.employees)
            self.lbl_kpi_badge.setText(
                f"Flota guardada: {len(saved_emps)} empleado(s) listos para simular"
            )

    def reset_simulation_dialog(self):
        """Permite limpiar rutas, reiniciar mapa/empleados o dejar todo en blanco desde 0."""
        msg = QMessageBox(self)
        msg.setWindowTitle("Reiniciar Simulación")
        msg.setText("¿Qué nivel de reinicio deseas aplicar al simulador?")
        msg.setInformativeText(
            "• Solo rutas y animación: mantiene mapa, puntos y empleados.\n"
            "• Limpiar empleados y puntos: conserva la cuadrícula escaneada.\n"
            "• Reiniciar todo desde 0: deja el simulador completamente en blanco."
        )
        btn_routes = msg.addButton("Solo rutas", QMessageBox.ActionRole)
        btn_keep_grid = msg.addButton("Limpiar empleados y puntos", QMessageBox.ActionRole)
        btn_full = msg.addButton("Reiniciar todo desde 0", QMessageBox.DestructiveRole)
        msg.addButton("Cancelar", QMessageBox.RejectRole)
        msg.exec()

        clicked = msg.clickedButton()
        if clicked == btn_routes:
            self.reset_routes_only()
        elif clicked == btn_keep_grid:
            self.reset_keep_scanned_grid()
        elif clicked == btn_full:
            self.clear_simulator()

    def reset_routes_only(self):
        self.anim_timer.stop()
        self.is_paused = False
        self.btn_pause.setText("⏸")
        self.last_result = None
        self.elapsed_sim_sec = 0.0
        self.max_sim_sec = 0.0
        for emp in self.sidebar.employees:
            emp.reset_results()
        self.sidebar.refresh_metrics()
        self.canvas.explored_cells.clear()
        self.canvas.redraw_static_grid(self.sidebar.employees)
        self.lbl_clock.setText("0.0 / 0.0 s")
        self.lbl_kpi_badge.setText("Rutas reiniciadas — listo para simular")
        self.report_console.text_area.clear()

    def reset_keep_scanned_grid(self):
        if self.grid is None:
            self.clear_simulator()
            return
        self.anim_timer.stop()
        self.is_paused = False
        self.btn_pause.setText("⏸")
        self.last_result = None
        self.elapsed_sim_sec = 0.0
        self.max_sim_sec = 0.0

        # Conservar solo obstáculos de la imagen original y limpiar todo lo demás
        self.grid.clear_extra_obstacles()
        for pt in list(self.grid.origins) + list(self.grid.destinations) + list(self.grid.waypoints):
            self.grid.clear_cell(*pt)

        self.sidebar.clear_all_employees()
        self.canvas.explored_cells.clear()
        self._sync_endpoints()
        self.lbl_clock.setText("0.0 / 0.0 s")
        self.lbl_kpi_badge.setText("Mapa limpio — pinta nuevos Orígenes, Paradas y Destinos")
        self.report_console.text_area.clear()

    def clear_simulator(self):
        """Deja el simulador completamente en blanco hasta que se transfiera una cuadrícula o cargue JSON."""
        self.anim_timer.stop()
        self.is_paused = False
        self.grid = None
        self.sim_engine = None
        self.last_result = None
        self.elapsed_sim_sec = 0.0
        self.max_sim_sec = 0.0

        self.sidebar.clear_all_employees()
        self.sidebar.update_endpoints([], [], [])
        self.canvas.grid = None
        self.canvas.explored_cells.clear()
        self.canvas.resetTransform()
        self.canvas.redraw_static_grid()
        self.lbl_clock.setText("0.0 / 0.0 s")
        self.lbl_kpi_badge.setText("Sin cuadrícula cargada")
        self.report_console.text_area.clear()

    def load_warehouse_grid(self, grid: WarehouseGrid):
        self.anim_timer.stop()
        self.is_paused = False
        self.grid = grid
        self.last_result = None
        self.lbl_kpi_badge.setText(f"Cuadrícula {grid.rows}×{grid.cols} cargada")

        self.grid.place_smart_default_points()
        self.sidebar.validate_against_grid(self.grid)
        self.canvas.set_warehouse_grid(self.grid)
        self._sync_endpoints()

    def _change_brush_mode(self, mode_id: int):
        self.canvas.edit_mode = mode_id

    def _sync_endpoints(self):
        if self.grid:
            self.sidebar.update_endpoints(
                self.grid.origins,
                self.grid.destinations,
                self.grid.waypoints,
            )
            self.canvas.redraw_static_grid(self.sidebar.employees)

    def _on_employees_updated(self):
        self.canvas.redraw_static_grid(self.sidebar.employees)

    def build_configured_engine(self) -> Optional[SimulationEngine]:
        if self.grid is None:
            return None

        if not self.sidebar.employees:
            if self.grid.origins and self.grid.destinations:
                self.sidebar.create_employee(auto_include_all_waypoints=True)
            else:
                return None
        elif len(self.sidebar.employees) == 1 and self.sidebar.draft_waypoints:
            # Si el usuario agregó paradas en la lista borrador para su único operador y pulsó Simular,
            # sincronizarlas automáticamente para que no se pierdan.
            self.sidebar.employees[0].waypoints = list(self.sidebar.draft_waypoints)
            self.sidebar.clear_draft_waypoints()
            self.sidebar.refresh_metrics()

        engine = SimulationEngine(self.grid)
        engine.avoid_collisions = self.chk_avoid_collisions.isChecked()
        engine.disallow_same_route = self.chk_disallow_same_route.isChecked()
        engine.algorithm = self.combo_algorithm.currentData() or DEFAULT_ALGORITHM
        engine.heuristic = self.combo_heuristic.currentData() or HEURISTIC_OCTILE
        engine.allow_diagonals = bool(self.combo_movement.currentData())
        engine.optimize_waypoint_order = self.chk_opt_waypoints.isChecked()
        engine.route_mode = self.combo_route_mode.currentData() or DEFAULT_ROUTE_MODE

        for emp in self.sidebar.employees:
            engine.add_employee(emp)
        return engine

    def start_simulation(self):
        engine = self.build_configured_engine()
        if engine is None:
            QMessageBox.warning(
                self,
                "Escenario incompleto",
                "Asegúrate de tener al menos un Origen, un Destino y un empleado configurado.",
            )
            return

        self.anim_timer.stop()
        self.is_paused = False
        self.btn_pause.setText("⏸")
        self.sim_engine = engine
        result = self.sim_engine.execute()
        self.apply_simulation_result(result, sync_sidebar_employees=False)

    def apply_simulation_result(self, result: SimulationResult, sync_sidebar_employees: bool = True):
        """Muestra un SimulationResult (de simulación directa o de la pestaña Comparativa) en el lienzo."""
        self.anim_timer.stop()
        self.is_paused = False
        self.btn_pause.setText("⏸")
        self.last_result = result

        idx = self.combo_algorithm.findData(result.algorithm_id)
        if idx >= 0:
            self.combo_algorithm.blockSignals(True)
            self.combo_algorithm.setCurrentIndex(idx)
            self.combo_algorithm.blockSignals(False)
            self._on_algorithm_changed()

        if sync_sidebar_employees and result.employees:
            self.sidebar.set_employees([e for e in result.employees])
        else:
            self.sidebar.refresh_metrics()

        self.report_console.set_report(result.report_text)
        self.canvas.redraw_static_grid(self.sidebar.employees, explored_cells=result.all_explored_cells)

        short_algo = ALGORITHM_METADATA.get(result.algorithm_id, {}).get("short_name", result.algorithm_id)
        self.lbl_kpi_badge.setText(
            f"{short_algo} | Dist: {result.total_distance_m:.1f}m | "
            f"Nodos: {result.total_nodes_expanded:,} | {result.total_compute_ms:.2f}ms"
        )

        self.elapsed_sim_sec = 0.0
        self.max_sim_sec = max(
            (emp.timestamps[-1] for emp in self.sidebar.employees if emp.timestamps),
            default=0.0,
        )
        self.lbl_clock.setText(f"0.0 / {self.max_sim_sec:.1f} s")

        if self.max_sim_sec > 0:
            self.anim_timer.start()

    def toggle_pause(self):
        if self.max_sim_sec <= 0:
            return
        if self.anim_timer.isActive():
            self.anim_timer.stop()
            self.is_paused = True
            self.btn_pause.setText("▶")
        else:
            if self.elapsed_sim_sec >= self.max_sim_sec:
                self.elapsed_sim_sec = 0.0
            self.is_paused = False
            self.btn_pause.setText("⏸")
            self.anim_timer.start()

    def _on_animation_tick(self):
        speed_mult = float(self.combo_speed.currentData() or 2.5)
        self.elapsed_sim_sec += 0.033 * speed_mult
        if self.elapsed_sim_sec >= self.max_sim_sec:
            self.elapsed_sim_sec = self.max_sim_sec
            self.anim_timer.stop()
            self.btn_pause.setText("▶")

        self.lbl_clock.setText(f"{self.elapsed_sim_sec:.1f} / {self.max_sim_sec:.1f} s")

        for emp in self.sidebar.employees:
            if not emp.path or not emp.timestamps:
                continue

            t = self.elapsed_sim_sec
            if t <= emp.timestamps[0]:
                r, c = emp.path[0]
                self.canvas.update_agent_position(emp.emp_id, float(r), float(c))
                continue
            if t >= emp.timestamps[-1]:
                r, c = emp.path[-1]
                self.canvas.update_agent_position(emp.emp_id, float(r), float(c))
                continue

            for i in range(len(emp.timestamps) - 1):
                t0, t1 = emp.timestamps[i], emp.timestamps[i + 1]
                if t0 <= t <= t1:
                    ratio = 0.0 if (t1 - t0) == 0 else (t - t0) / (t1 - t0)
                    r0, c0 = emp.path[i]
                    r1, c1 = emp.path[i + 1]
                    curr_r = r0 + (r1 - r0) * ratio
                    curr_c = c0 + (c1 - c0) * ratio
                    self.canvas.update_agent_position(emp.emp_id, curr_r, curr_c)
                    break

    def save_scenario_dialog(self):
        if self.grid is None:
            return
        os.makedirs("outputs", exist_ok=True)
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Guardar Escenario Completo",
            os.path.join("outputs", "escenario_almacen.json"),
            "Escenario JSON (*.json)",
        )
        if not path:
            return
        settings = {
            "algorithm": self.combo_algorithm.currentData(),
            "heuristic": self.combo_heuristic.currentData(),
            "allow_diagonals": bool(self.combo_movement.currentData()),
            "route_mode": self.combo_route_mode.currentData(),
            "avoid_collisions": self.chk_avoid_collisions.isChecked(),
            "disallow_same_route": self.chk_disallow_same_route.isChecked(),
            "optimize_waypoint_order": self.chk_opt_waypoints.isChecked(),
        }
        try:
            save_scenario(path, self.grid, self.sidebar.employees, settings)
            QMessageBox.information(self, "Escenario guardado", f"Guardado correctamente en:\n{path}")
        except Exception as e:
            QMessageBox.critical(self, "Error al guardar", str(e))

    def load_scenario_dialog(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Cargar Escenario JSON",
            "outputs" if os.path.exists("outputs") else "",
            "Escenario JSON (*.json)",
        )
        if not path:
            return
        try:
            grid, employees, settings = load_scenario(path)
            self.load_warehouse_grid(grid)
            self.sidebar.set_employees(employees)

            if "algorithm" in settings:
                idx = self.combo_algorithm.findData(settings["algorithm"])
                if idx >= 0:
                    self.combo_algorithm.setCurrentIndex(idx)
            if "heuristic" in settings:
                idx = self.combo_heuristic.findData(settings["heuristic"])
                if idx >= 0:
                    self.combo_heuristic.setCurrentIndex(idx)
            if "allow_diagonals" in settings:
                idx = self.combo_movement.findData(bool(settings["allow_diagonals"]))
                if idx >= 0:
                    self.combo_movement.setCurrentIndex(idx)
            if "route_mode" in settings:
                idx = self.combo_route_mode.findData(settings["route_mode"])
                if idx >= 0:
                    self.combo_route_mode.setCurrentIndex(idx)
            self.chk_avoid_collisions.setChecked(bool(settings.get("avoid_collisions", True)))
            self.chk_disallow_same_route.setChecked(bool(settings.get("disallow_same_route", False)))
            self.chk_opt_waypoints.setChecked(bool(settings.get("optimize_waypoint_order", False)))

            self._sync_endpoints()
            QMessageBox.information(self, "Escenario cargado", f"Escenario restaurado desde:\n{path}")
        except Exception as e:
            QMessageBox.critical(self, "Error al cargar", str(e))