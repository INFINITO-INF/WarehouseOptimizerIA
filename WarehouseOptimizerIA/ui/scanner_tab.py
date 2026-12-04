# ui/scanner_tab.py
import os
from typing import Callable, Optional, Tuple

import cv2
import numpy as np
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from config.constants import (
    DEFAULT_TARGET_RESOLUTION,
    MAX_GRID_CELLS,
    MIN_GRID_CELLS,
    SCAN_MODE_ADAPTIVE,
    SCAN_MODE_ALPHA,
    SCAN_MODE_AUTO,
    SCAN_MODE_EDGES,
    SCAN_MODE_GRAYSCALE,
    SCAN_MODE_LABELS,
    SCAN_MODE_OTSU,
    SCAN_MODE_UNIFORM_BG,
)
from models.warehouse_grid import WarehouseGrid
from services.image_scanner import ImageScanner, ScanConfig, ScanResult


class ClickableImageLabel(QLabel):
    """QLabel que permite hacer clic sobre la imagen original para muestrear el color de fondo."""

    colorPicked = Signal(int, int, int)  # (b, g, r)

    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self.setAlignment(Qt.AlignCenter)
        self.setCursor(Qt.CrossCursor)
        self._source_rgb: Optional[np.ndarray] = None
        self._displayed_size: Tuple[int, int] = (0, 0)

    def set_source_rgb(self, rgb: Optional[np.ndarray]) -> None:
        self._source_rgb = rgb
        self.refresh_pixmap()

    def refresh_pixmap(self) -> None:
        if self._source_rgb is None:
            return
        h, w, ch = self._source_rgb.shape
        qimg = QImage(self._source_rgb.data, w, h, ch * w, QImage.Format_RGB888).copy()
        pix = QPixmap.fromImage(qimg)
        target_w = max(220, self.width() - 12)
        target_h = max(180, self.height() - 12)
        scaled = pix.scaled(target_w, target_h, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self._displayed_size = (scaled.width(), scaled.height())
        self.setPixmap(scaled)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self._source_rgb is not None and self._displayed_size[0] > 0:
            disp_w, disp_h = self._displayed_size
            offset_x = (self.width() - disp_w) / 2.0
            offset_y = (self.height() - disp_h) / 2.0
            rel_x = event.position().x() - offset_x
            rel_y = event.position().y() - offset_y

            if 0 <= rel_x < disp_w and 0 <= rel_y < disp_h:
                src_h, src_w = self._source_rgb.shape[:2]
                px = min(src_w - 1, max(0, int(rel_x * src_w / disp_w)))
                py = min(src_h - 1, max(0, int(rel_y * src_h / disp_h)))
                r, g, b = [int(v) for v in self._source_rgb[py, px]]
                self.colorPicked.emit(b, g, r)
        super().mousePressEvent(event)


class ScannerTabWidget(QWidget):
    def __init__(self, on_grid_ready: Callable[[WarehouseGrid], None], parent=None):
        super().__init__(parent)
        self.on_grid_ready = on_grid_ready
        self.current_image_path: str = ""
        self.current_image_size: Optional[Tuple[int, int]] = None
        self.custom_bg_bgr: Optional[Tuple[int, int, int]] = None
        self.last_scan_result: Optional[ScanResult] = None
        self.scanned_grid: Optional[WarehouseGrid] = None
        self._updating_controls: bool = False
        self._setup_ui()

    def _setup_ui(self):
        main_layout = QHBoxLayout(self)
        main_layout.setContentsMargins(12, 12, 12, 12)
        main_layout.setSpacing(14)

        # Panel izquierdo con scroll para soportar cualquier altura de pantalla
        scroll_area = QScrollArea()
        scroll_area.setWidgetResizable(True)
        scroll_area.setFixedWidth(390)
        scroll_area.setFrameShape(QScrollArea.NoFrame)

        controls_container = QWidget()
        c_layout = QVBoxLayout(controls_container)
        c_layout.setContentsMargins(0, 0, 6, 0)
        c_layout.setSpacing(10)

        # --- Grupo 1: Fuente de Imagen ---
        grp_source = QGroupBox("1. ORIGEN DE IMAGEN / PLANO")
        s_layout = QVBoxLayout(grp_source)
        s_layout.setSpacing(8)

        self.btn_browse = QPushButton("Subir Imagen (PNG, JPG, BMP, WEBP)...")
        self.btn_browse.setObjectName("PrimaryButton")
        self.btn_browse.clicked.connect(self.browse_image)
        s_layout.addWidget(self.btn_browse)

        demo_row = QHBoxLayout()
        self.combo_demo = QComboBox()
        self.combo_demo.addItem("(En blanco — elegir ejemplo...)", None)
        for preset_id, preset_label in ImageScanner.PRESET_OPTIONS.items():
            self.combo_demo.addItem(preset_label, preset_id)
        self.combo_demo.currentIndexChanged.connect(self._on_demo_selection_changed)

        self.btn_clear_scanner = QPushButton("Limpiar")
        self.btn_clear_scanner.setFixedWidth(72)
        self.btn_clear_scanner.setToolTip("Deja el escáner en blanco.")
        self.btn_clear_scanner.clicked.connect(self.clear_scanner)
        demo_row.addWidget(self.combo_demo, 1)
        demo_row.addWidget(self.btn_clear_scanner)
        s_layout.addLayout(demo_row)

        self.lbl_path = QLabel("Ningún archivo seleccionado")
        self.lbl_path.setStyleSheet("color: #94A3B8; font-size: 11px;")
        self.lbl_path.setWordWrap(True)
        s_layout.addWidget(self.lbl_path)
        c_layout.addWidget(grp_source)

        # --- Grupo 2: Dimensionamiento Modular de Cuadrícula ---
        grp_size = QGroupBox("2. CUADRÍCULA MODULAR Y PROPORCIÓN")
        size_form = QFormLayout(grp_size)
        size_form.setSpacing(8)

        self.combo_sizing = QComboBox()
        self.combo_sizing.addItem("Adaptar a proporción (Resolución máx.)", "resolution")
        self.combo_sizing.addItem("Medidas físicas en metros (X / Y)", "physical")
        self.combo_sizing.currentIndexChanged.connect(self._on_sizing_mode_changed)

        self.spin_resolution = QSpinBox()
        self.spin_resolution.setRange(MIN_GRID_CELLS, MAX_GRID_CELLS)
        self.spin_resolution.setValue(DEFAULT_TARGET_RESOLUTION)
        self.spin_resolution.setSuffix(" celdas (lado mayor)")
        self.spin_resolution.valueChanged.connect(self.preview_scan)

        self.chk_keep_aspect = QCheckBox("Mantener relación de aspecto original")
        self.chk_keep_aspect.setChecked(True)
        self.chk_keep_aspect.toggled.connect(self._on_aspect_toggled)

        self.spin_width = QDoubleSpinBox()
        self.spin_width.setRange(2.0, 500.0)
        self.spin_width.setValue(30.0)
        self.spin_width.setSuffix(" m")
        self.spin_width.valueChanged.connect(self._on_width_changed)

        self.spin_length = QDoubleSpinBox()
        self.spin_length.setRange(2.0, 500.0)
        self.spin_length.setValue(20.0)
        self.spin_length.setSuffix(" m")
        self.spin_length.valueChanged.connect(self.preview_scan)

        self.spin_cell = QDoubleSpinBox()
        self.spin_cell.setRange(0.1, 5.0)
        self.spin_cell.setSingleStep(0.25)
        self.spin_cell.setValue(1.0)
        self.spin_cell.setSuffix(" m")
        self.spin_cell.valueChanged.connect(self.preview_scan)

        self.spin_padding = QSpinBox()
        self.spin_padding.setRange(0, 12)
        self.spin_padding.setValue(1)
        self.spin_padding.setSuffix(" celdas libres")
        self.spin_padding.setToolTip(
            "Añade un borde transitable alrededor de toda la imagen para poder rodear siluetas que tocan los bordes."
        )
        self.spin_padding.valueChanged.connect(self.preview_scan)

        self.lbl_res_row = QLabel("Resolución objetivo:")
        self.lbl_w_row = QLabel("Ancho real (X):")
        self.lbl_h_row = QLabel("Largo real (Y):")

        size_form.addRow("Modo de escala:", self.combo_sizing)
        size_form.addRow(self.lbl_res_row, self.spin_resolution)
        size_form.addRow("", self.chk_keep_aspect)
        size_form.addRow(self.lbl_w_row, self.spin_width)
        size_form.addRow(self.lbl_h_row, self.spin_length)
        size_form.addRow("Tamaño por celda:", self.spin_cell)
        size_form.addRow("Margen exterior:", self.spin_padding)
        c_layout.addWidget(grp_size)

        # --- Grupo 3: Detección de Obstáculos de Alta Precisión ---
        grp_detect = QGroupBox("3. DETECCIÓN DE OBSTÁCULOS Y PRECISIÓN")
        d_layout = QVBoxLayout(grp_detect)
        d_layout.setSpacing(8)

        d_form = QFormLayout()
        d_form.setSpacing(8)

        self.combo_mode = QComboBox()
        for mode_id, label in SCAN_MODE_LABELS.items():
            self.combo_mode.addItem(label, mode_id)
        self.combo_mode.currentIndexChanged.connect(self._on_scan_mode_changed)

        # Tolerancia / Sensibilidad
        tol_row = QHBoxLayout()
        self.slider_tolerance = QSlider(Qt.Horizontal)
        self.slider_tolerance.setRange(4, 100)
        self.slider_tolerance.setValue(24)
        self.slider_tolerance.valueChanged.connect(self._on_slider_changed)
        self.lbl_tol_val = QLabel("24")
        self.lbl_tol_val.setFixedWidth(36)
        self.lbl_tol_val.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        tol_row.addWidget(self.slider_tolerance, 1)
        tol_row.addWidget(self.lbl_tol_val)

        # Umbral escala de grises manual
        gray_row = QHBoxLayout()
        self.slider_gray = QSlider(Qt.Horizontal)
        self.slider_gray.setRange(10, 245)
        self.slider_gray.setValue(180)
        self.slider_gray.valueChanged.connect(self._on_slider_changed)
        self.lbl_gray_val = QLabel("180")
        self.lbl_gray_val.setFixedWidth(36)
        self.lbl_gray_val.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        gray_row.addWidget(self.slider_gray, 1)
        gray_row.addWidget(self.lbl_gray_val)

        # Ocupación mínima por celda (%)
        occ_row = QHBoxLayout()
        self.slider_occupancy = QSlider(Qt.Horizontal)
        self.slider_occupancy.setRange(5, 95)
        self.slider_occupancy.setValue(25)
        self.slider_occupancy.valueChanged.connect(self._on_slider_changed)
        self.lbl_occ_val = QLabel("25%")
        self.lbl_occ_val.setFixedWidth(36)
        self.lbl_occ_val.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        occ_row.addWidget(self.slider_occupancy, 1)
        occ_row.addWidget(self.lbl_occ_val)

        # Dilatación / Erosión de contorno
        self.spin_dilation = QSpinBox()
        self.spin_dilation.setRange(-5, 5)
        self.spin_dilation.setValue(0)
        self.spin_dilation.setSuffix(" px")
        self.spin_dilation.setToolTip("Positivo engrosa obstáculos; negativo los adelgaza.")
        self.spin_dilation.valueChanged.connect(self.preview_scan)

        self.lbl_tol_title = QLabel("Tolerancia color (ΔE):")
        self.lbl_gray_title = QLabel("Umbral grises:")

        d_form.addRow("Modo de escaneo:", self.combo_mode)
        d_form.addRow(self.lbl_tol_title, tol_row)
        d_form.addRow(self.lbl_gray_title, gray_row)
        d_form.addRow("Ocupación celda:", occ_row)
        d_form.addRow("Ajuste contorno:", self.spin_dilation)
        d_layout.addLayout(d_form)

        # Indicador de color de fondo muestreado (cuentagotas)
        bg_row = QHBoxLayout()
        self.lbl_bg_swatch = QLabel("  ")
        self.lbl_bg_swatch.setFixedSize(22, 22)
        self.lbl_bg_swatch.setStyleSheet("background-color: #FFFFFF; border: 1px solid #64748B; border-radius: 3px;")
        self.lbl_bg_info = QLabel("Fondo: Automático (clic en imagen para elegir)")
        self.lbl_bg_info.setStyleSheet("color: #94A3B8; font-size: 11px;")
        self.btn_reset_bg = QPushButton("Auto")
        self.btn_reset_bg.setFixedWidth(52)
        self.btn_reset_bg.clicked.connect(self.reset_custom_bg)
        bg_row.addWidget(self.lbl_bg_swatch)
        bg_row.addWidget(self.lbl_bg_info, 1)
        bg_row.addWidget(self.btn_reset_bg)
        d_layout.addLayout(bg_row)

        self.chk_exterior_bg = QCheckBox("Solo fondo conectado al borde (ideal siluetas)")
        self.chk_exterior_bg.setChecked(True)
        self.chk_exterior_bg.setToolTip(
            "Evita que áreas blancas o claras dentro de una figura (ej. ropa u ojos) se detecten como pasillos."
        )
        self.chk_exterior_bg.toggled.connect(self.preview_scan)

        self.chk_morph = QCheckBox("Limpieza morfológica de ruido y grietas")
        self.chk_morph.setChecked(True)
        self.chk_morph.toggled.connect(self.preview_scan)

        self.chk_fill_holes = QCheckBox("Rellenar cavidades internas cerradas")
        self.chk_fill_holes.setChecked(False)
        self.chk_fill_holes.toggled.connect(self.preview_scan)

        self.chk_invert_gray = QCheckBox("Obstáculos oscuros sobre fondo claro (Grises)")
        self.chk_invert_gray.setChecked(True)
        self.chk_invert_gray.toggled.connect(self.preview_scan)

        self.chk_invert_mask = QCheckBox("Invertir máscara final (Obstáculo ↔ Libre)")
        self.chk_invert_mask.setChecked(False)
        self.chk_invert_mask.toggled.connect(self.preview_scan)

        d_layout.addWidget(self.chk_exterior_bg)
        d_layout.addWidget(self.chk_morph)
        d_layout.addWidget(self.chk_fill_holes)
        d_layout.addWidget(self.chk_invert_gray)
        d_layout.addWidget(self.chk_invert_mask)
        c_layout.addWidget(grp_detect)

        # Estadísticas del escaneo
        self.lbl_stats = QLabel("Esperando escaneo...")
        self.lbl_stats.setStyleSheet(
            "color: #CBD5E1; background: #0B1120; padding: 10px; "
            "border: 1px solid #263248; border-radius: 6px; font-size: 11px;"
        )
        self.lbl_stats.setWordWrap(True)
        c_layout.addWidget(self.lbl_stats)

        self.btn_send_sim = QPushButton("Transferir Cuadrícula al Simulador ->")
        self.btn_send_sim.setObjectName("PrimaryButton")
        self.btn_send_sim.setMinimumHeight(40)
        self.btn_send_sim.setEnabled(False)
        self.btn_send_sim.clicked.connect(self.confirm_and_transfer)
        c_layout.addWidget(self.btn_send_sim)
        c_layout.addStretch()

        scroll_area.setWidget(controls_container)

        # --- Panel derecho: Previsualización Comparativa ---
        preview_panel = QGroupBox("PREVISUALIZACIÓN INTERACTIVA DE DETECCIÓN Y CUADRÍCULA")
        p_vbox = QVBoxLayout(preview_panel)
        p_vbox.setSpacing(8)

        preview_bar = QHBoxLayout()
        lbl_hint = QLabel("Tip: Haz clic sobre la imagen original para muestrear un color de fondo personalizado.")
        lbl_hint.setStyleSheet("color: #94A3B8; font-size: 11px;")
        self.combo_preview_mode = QComboBox()
        self.combo_preview_mode.addItem("Vista: Cuadrícula Discretizada", "grid")
        self.combo_preview_mode.addItem("Vista: Superposición sobre Imagen", "overlay")
        self.combo_preview_mode.addItem("Vista: Máscara de Píxeles (Alta Precisión)", "mask")
        self.combo_preview_mode.setFixedWidth(250)
        self.combo_preview_mode.currentIndexChanged.connect(self._render_previews)
        preview_bar.addWidget(lbl_hint, 1)
        preview_bar.addWidget(self.combo_preview_mode)
        p_vbox.addLayout(preview_bar)

        p_hbox = QHBoxLayout()
        p_hbox.setSpacing(10)

        self.lbl_orig_img = ClickableImageLabel("Imagen Original")
        self.lbl_orig_img.setStyleSheet("background-color: #0B1120; border: 1px solid #263248; border-radius: 6px;")
        self.lbl_orig_img.colorPicked.connect(self._on_bg_color_picked)

        self.lbl_grid_img = QLabel("Cuadrícula Detectada")
        self.lbl_grid_img.setAlignment(Qt.AlignCenter)
        self.lbl_grid_img.setStyleSheet("background-color: #0B1120; border: 1px solid #263248; border-radius: 6px;")

        p_hbox.addWidget(self.lbl_orig_img, 1)
        p_hbox.addWidget(self.lbl_grid_img, 1)
        p_vbox.addLayout(p_hbox, 1)

        main_layout.addWidget(scroll_area)
        main_layout.addWidget(preview_panel, 1)

        self._on_sizing_mode_changed()
        self._on_scan_mode_changed()

    def _on_sizing_mode_changed(self):
        is_res = self.combo_sizing.currentData() == "resolution"
        self.lbl_res_row.setVisible(is_res)
        self.spin_resolution.setVisible(is_res)
        self.chk_keep_aspect.setVisible(not is_res)
        self.lbl_w_row.setVisible(not is_res)
        self.spin_width.setVisible(not is_res)
        self.lbl_h_row.setVisible(not is_res)
        self.spin_length.setVisible(not is_res)
        self.spin_length.setEnabled(not self.chk_keep_aspect.isChecked())
        self.preview_scan()

    def _on_aspect_toggled(self, checked: bool):
        self.spin_length.setEnabled(not checked)
        if checked and self.current_image_size:
            self._sync_length_from_aspect()
        self.preview_scan()

    def _on_width_changed(self):
        if self._updating_controls:
            return
        if self.chk_keep_aspect.isChecked() and self.current_image_size:
            self._sync_length_from_aspect()
        self.preview_scan()

    def _sync_length_from_aspect(self):
        if not self.current_image_size:
            return
        img_w, img_h = self.current_image_size
        aspect = img_w / max(1.0, float(img_h))
        self._updating_controls = True
        self.spin_length.setValue(round(self.spin_width.value() / aspect, 2))
        self._updating_controls = False

    def _on_scan_mode_changed(self):
        mode = self.combo_mode.currentData()
        is_gray_manual = (mode == SCAN_MODE_GRAYSCALE)
        is_gray_family = mode in (SCAN_MODE_GRAYSCALE, SCAN_MODE_OTSU, SCAN_MODE_ADAPTIVE)
        is_uniform_family = mode in (SCAN_MODE_AUTO, SCAN_MODE_UNIFORM_BG)

        self.lbl_gray_title.setVisible(is_gray_manual)
        self.slider_gray.setVisible(is_gray_manual)
        self.lbl_gray_val.setVisible(is_gray_manual)

        self.lbl_tol_title.setVisible(not is_gray_manual and mode != SCAN_MODE_OTSU)
        self.slider_tolerance.setVisible(not is_gray_manual and mode != SCAN_MODE_OTSU)
        self.lbl_tol_val.setVisible(not is_gray_manual and mode != SCAN_MODE_OTSU)

        if mode == SCAN_MODE_ALPHA:
            self.lbl_tol_title.setText("Corte opacidad:")
        elif mode == SCAN_MODE_EDGES:
            self.lbl_tol_title.setText("Sensibilidad bordes:")
        elif mode == SCAN_MODE_ADAPTIVE:
            self.lbl_tol_title.setText("Sensibilidad local:")
        else:
            self.lbl_tol_title.setText("Tolerancia color (ΔE):")

        self.chk_exterior_bg.setEnabled(is_uniform_family)
        self.chk_invert_gray.setVisible(is_gray_family)
        self.preview_scan()

    def _on_slider_changed(self):
        self.lbl_tol_val.setText(str(self.slider_tolerance.value()))
        self.lbl_gray_val.setText(str(self.slider_gray.value()))
        self.lbl_occ_val.setText(f"{self.slider_occupancy.value()}%")
        self.preview_scan()

    def _on_bg_color_picked(self, b: int, g: int, r: int):
        self.custom_bg_bgr = (b, g, r)
        self.lbl_bg_swatch.setStyleSheet(
            f"background-color: rgb({r}, {g}, {b}); border: 1px solid #94A3B8; border-radius: 3px;"
        )
        self.lbl_bg_info.setText(f"Fondo manual: RGB({r}, {g}, {b})")
        idx = self.combo_mode.findData(SCAN_MODE_UNIFORM_BG)
        if idx >= 0 and self.combo_mode.currentData() not in (SCAN_MODE_AUTO, SCAN_MODE_UNIFORM_BG):
            self.combo_mode.setCurrentIndex(idx)
        else:
            self.preview_scan()

    def reset_custom_bg(self):
        self.custom_bg_bgr = None
        self.lbl_bg_info.setText("Fondo: Automático (clic en imagen para elegir)")
        self.preview_scan()

    def browse_image(self):
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Seleccionar Imagen o Plano de Almacén",
            "",
            "Imágenes (*.png *.jpg *.jpeg *.bmp *.webp);;Todos los archivos (*.*)",
        )
        if file_path:
            self.custom_bg_bgr = None
            self.lbl_bg_info.setText("Fondo: Automático (clic en imagen para elegir)")
            self.combo_demo.blockSignals(True)
            self.combo_demo.setCurrentIndex(0)
            self.combo_demo.blockSignals(False)
            self._load_image_path(file_path, label_prefix="Archivo")

    def _on_demo_selection_changed(self):
        preset_id = self.combo_demo.currentData()
        if preset_id is None:
            self.clear_scanner()
        else:
            self.load_preset_image(preset_id)

    def load_preset_image(self, preset_id: str):
        self.custom_bg_bgr = None
        self.lbl_bg_info.setText("Fondo: Automático (clic en imagen para elegir)")
        path = os.path.join("outputs", f"ejemplo_{preset_id}.png")
        ImageScanner.generate_preset_image(preset_id, path)
        label = ImageScanner.PRESET_OPTIONS.get(preset_id, preset_id)
        self._load_image_path(path, label_prefix=label)

    def clear_scanner(self):
        """Deja el escáner completamente en blanco sin imagen ni cuadrícula cargada."""
        self.current_image_path = ""
        self.current_image_size = None
        self.custom_bg_bgr = None
        self.last_scan_result = None
        self.scanned_grid = None

        self.combo_demo.blockSignals(True)
        self.combo_demo.setCurrentIndex(0)
        self.combo_demo.blockSignals(False)

        self.lbl_path.setText("Ningún archivo seleccionado")
        self.lbl_bg_swatch.setStyleSheet(
            "background-color: #FFFFFF; border: 1px solid #64748B; border-radius: 3px;"
        )
        self.lbl_bg_info.setText("Fondo: Automático (clic en imagen para elegir)")
        self.lbl_stats.setText(
            "Sin imagen cargada.\nSube una imagen o elige un ejemplo predeterminado en la lista desplegable."
        )
        self.lbl_orig_img.set_source_rgb(None)
        self.lbl_orig_img.setPixmap(QPixmap())
        self.lbl_orig_img.setText("Imagen Original\n\n(En blanco — sube una imagen o elige un ejemplo)")
        self.lbl_grid_img.setPixmap(QPixmap())
        self.lbl_grid_img.setText("Cuadrícula Detectada\n\n(En blanco)")
        self.btn_send_sim.setEnabled(False)

    def _load_image_path(self, path: str, label_prefix: str = "Archivo"):
        self.current_image_path = path
        self.lbl_path.setText(f"{label_prefix}: {os.path.basename(path)}")
        try:
            self.current_image_size = ImageScanner.get_image_dimensions(path)
            if self.chk_keep_aspect.isChecked():
                self._sync_length_from_aspect()
        except Exception:
            self.current_image_size = None
        self.preview_scan()

    def _build_scan_config(self) -> ScanConfig:
        return ScanConfig(
            mode=self.combo_mode.currentData(),
            sizing_mode=self.combo_sizing.currentData(),
            target_max_cells=self.spin_resolution.value(),
            real_width_m=self.spin_width.value(),
            real_length_m=self.spin_length.value(),
            cell_size_m=self.spin_cell.value(),
            preserve_aspect_ratio=self.chk_keep_aspect.isChecked(),
            tolerance=self.slider_tolerance.value(),
            grayscale_threshold=self.slider_gray.value(),
            custom_bg_bgr=self.custom_bg_bgr,
            only_exterior_bg=self.chk_exterior_bg.isChecked(),
            fill_internal_holes=self.chk_fill_holes.isChecked(),
            morph_cleanup=self.chk_morph.isChecked(),
            dilation_px=self.spin_dilation.value(),
            cell_occupancy_threshold=self.slider_occupancy.value() / 100.0,
            border_padding_cells=self.spin_padding.value(),
            invert_mask=self.chk_invert_mask.isChecked(),
            invert_grayscale=self.chk_invert_gray.isChecked(),
        )

    def preview_scan(self):
        if self._updating_controls or not self.current_image_path or not os.path.exists(self.current_image_path):
            return

        try:
            cfg = self._build_scan_config()
            result = ImageScanner.scan_image(self.current_image_path, cfg)
            self.last_scan_result = result
            self.scanned_grid = result.grid
            self.current_image_size = result.image_size

            if result.detected_bg_rgb and self.custom_bg_bgr is None:
                r, g, b = result.detected_bg_rgb
                self.lbl_bg_swatch.setStyleSheet(
                    f"background-color: rgb({r}, {g}, {b}); border: 1px solid #94A3B8; border-radius: 3px;"
                )
                self.lbl_bg_info.setText(f"Fondo detectado: RGB({r}, {g}, {b})")

            self._render_previews()
            self.btn_send_sim.setEnabled(True)

            iw, ih = result.image_size
            mode_label = SCAN_MODE_LABELS.get(result.detected_mode, result.detected_mode)
            g = result.grid
            self.lbl_stats.setText(
                f"Imagen original : {iw} × {ih} px (proporción {round(iw / max(1, ih), 2)}:1)\n"
                f"Modo aplicado   : {mode_label}\n"
                f"Cuadrícula      : {g.rows} filas × {g.cols} columnas ({g.rows * g.cols:,} celdas)\n"
                f"Escala física   : {g.real_width_m} m × {g.real_length_m} m (celda {g.cell_size_m} m)\n"
                f"Obstáculos      : {g.obstacle_percentage}% ({g.walkable_count:,} celdas libres)"
            )
        except Exception as e:
            QMessageBox.critical(self, "Error de Escaneo", str(e))

    def _render_previews(self):
        if self.last_scan_result is None or self.scanned_grid is None:
            return

        res = self.last_scan_result
        self.lbl_orig_img.set_source_rgb(res.original_rgb)

        view_mode = self.combo_preview_mode.currentData()
        target_w = max(240, self.lbl_grid_img.width() - 12)
        target_h = max(200, self.lbl_grid_img.height() - 12)

        if view_mode == "mask":
            rgb_mask = np.zeros((res.pixel_mask.shape[0], res.pixel_mask.shape[1], 3), dtype=np.uint8)
            rgb_mask[res.pixel_mask == 0] = [30, 35, 45]
            rgb_mask[res.pixel_mask > 0] = [56, 189, 248]
            h, w, ch = rgb_mask.shape
            qimg = QImage(rgb_mask.data, w, h, ch * w, QImage.Format_RGB888).copy()
            pix = QPixmap.fromImage(qimg).scaled(target_w, target_h, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            self.lbl_grid_img.setPixmap(pix)
            return

        rows, cols = self.scanned_grid.rows, self.scanned_grid.cols
        scale = max(4, min(target_w // max(1, cols), target_h // max(1, rows)))
        out_w, out_h = cols * scale, rows * scale

        if view_mode == "overlay":
            # Superponer cuadrícula de obstáculos sobre la imagen original (teniendo en cuenta el padding)
            pad = self.scanned_grid.border_padding_cells
            canvas = np.full((out_h, out_w, 3), 26, dtype=np.uint8)
            inner_w = max(1, (cols - 2 * pad) * scale)
            inner_h = max(1, (rows - 2 * pad) * scale)
            resized_orig = cv2.resize(res.original_rgb, (inner_w, inner_h), interpolation=cv2.INTER_AREA)
            y0, x0 = pad * scale, pad * scale
            canvas[y0:y0 + inner_h, x0:x0 + inner_w] = resized_orig

            obs_mask = cv2.resize(
                (self.scanned_grid.grid > 0).astype(np.uint8),
                (out_w, out_h),
                interpolation=cv2.INTER_NEAREST,
            ) > 0
            tint = np.array([239, 68, 68], dtype=np.float32)  # Rojo traslúcido sobre obstáculos
            canvas_f = canvas.astype(np.float32)
            canvas_f[obs_mask] = canvas_f[obs_mask] * 0.45 + tint * 0.55
            vis_large = np.clip(canvas_f, 0, 255).astype(np.uint8)
        else:
            vis = np.zeros((rows, cols, 3), dtype=np.uint8)
            vis[self.scanned_grid.grid == 0] = [34, 39, 50]
            vis[self.scanned_grid.grid > 0] = [100, 116, 139]
            vis_large = cv2.resize(vis, (out_w, out_h), interpolation=cv2.INTER_NEAREST)

        if scale >= 6:
            line_color = (22, 26, 34)
            for r in range(rows + 1):
                y = min(out_h - 1, r * scale)
                cv2.line(vis_large, (0, y), (out_w - 1, y), line_color, 1)
            for c in range(cols + 1):
                x = min(out_w - 1, c * scale)
                cv2.line(vis_large, (x, 0), (x, out_h - 1), line_color, 1)

        h, w, ch = vis_large.shape
        qimg = QImage(vis_large.data, w, h, ch * w, QImage.Format_RGB888).copy()
        self.lbl_grid_img.setPixmap(QPixmap.fromImage(qimg))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._render_previews()

    def confirm_and_transfer(self):
        if self.scanned_grid is None:
            QMessageBox.information(
                self,
                "Sin imagen cargada",
                "Primero sube una imagen o selecciona uno de los 3 ejemplos predeterminados.",
            )
            return
        self.on_grid_ready(self.scanned_grid.clone())
