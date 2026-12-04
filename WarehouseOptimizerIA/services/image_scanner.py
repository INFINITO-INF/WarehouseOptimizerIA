# services/image_scanner.py
from dataclasses import dataclass
import os
from typing import Optional, Tuple
import cv2
import numpy as np

from config.constants import (
    DEFAULT_CELL_SIZE_M,
    DEFAULT_TARGET_RESOLUTION,
    MAX_GRID_CELLS,
    MIN_GRID_CELLS,
    SCAN_MODE_ADAPTIVE,
    SCAN_MODE_ALPHA,
    SCAN_MODE_AUTO,
    SCAN_MODE_EDGES,
    SCAN_MODE_GRAYSCALE,
    SCAN_MODE_OTSU,
    SCAN_MODE_UNIFORM_BG,
)
from models.warehouse_grid import WarehouseGrid


@dataclass
class ScanConfig:
    mode: str = SCAN_MODE_AUTO
    sizing_mode: str = "resolution"       # "resolution" (auto-adapta a proporción) | "physical" (metros)
    target_max_cells: int = DEFAULT_TARGET_RESOLUTION
    real_width_m: float = 30.0
    real_length_m: float = 20.0
    cell_size_m: float = DEFAULT_CELL_SIZE_M
    preserve_aspect_ratio: bool = True
    tolerance: int = 24                   # Delta-E en fondo uniforme / umbral gris (0..255) / alfa
    grayscale_threshold: int = 180        # Umbral dedicado para modo escala de grises manual
    custom_bg_bgr: Optional[Tuple[int, int, int]] = None
    only_exterior_bg: bool = True         # Evita falsos huecos dentro de siluetas (ej. ropa blanca)
    fill_internal_holes: bool = False     # Rellena cavidades internas cerradas en obstáculos
    morph_cleanup: bool = True            # Limpieza morfológica de ruido y micro-huecos
    dilation_px: int = 0                  # >0 engrosa obstáculos, <0 adelgaza obstáculos
    cell_occupancy_threshold: float = 0.25  # Fracción mínima de píxeles obstáculo por celda (0.05..0.95)
    border_padding_cells: int = 0         # Margen transitable alrededor de toda la cuadrícula
    invert_mask: bool = False             # Invierte obstáculos y zona transitable
    invert_grayscale: bool = True         # Obstáculos oscuros sobre fondo claro en modos gris/otsu/adaptativo


@dataclass
class ScanResult:
    grid: WarehouseGrid
    detected_mode: str
    image_size: Tuple[int, int]           # (width_px, height_px)
    detected_bg_rgb: Optional[Tuple[int, int, int]]
    pixel_mask: np.ndarray                # Máscara binaria de píxeles (0=libre, 255=obstáculo)
    original_rgb: np.ndarray              # Imagen RGB para previsualización


class ImageScanner:
    @staticmethod
    def read_image_unicode(image_path: str) -> np.ndarray:
        """Lee imágenes de forma segura en Windows incluso con rutas con tildes, eñes o espacios."""
        if not os.path.exists(image_path):
            raise FileNotFoundError(f"No se encontró la imagen en la ruta: {image_path}")
        raw_bytes = np.fromfile(image_path, dtype=np.uint8)
        img = cv2.imdecode(raw_bytes, cv2.IMREAD_UNCHANGED)
        if img is None:
            raise ValueError("El archivo de imagen está corrupto o el formato no es compatible.")
        return img

    @staticmethod
    def write_image_unicode(output_path: str, img: np.ndarray) -> str:
        """Guarda una imagen soportando rutas Unicode en Windows."""
        parent = os.path.dirname(output_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        ext = os.path.splitext(output_path)[1] or ".png"
        ok, encoded = cv2.imencode(ext, img)
        if not ok:
            raise IOError(f"No se pudo codificar la imagen para guardar en {output_path}")
        encoded.tofile(output_path)
        return output_path

    @staticmethod
    def get_image_dimensions(image_path: str) -> Tuple[int, int]:
        """Retorna (width_px, height_px) de una imagen."""
        img = ImageScanner.read_image_unicode(image_path)
        h, w = img.shape[:2]
        return w, h

    @staticmethod
    def _to_bgr_and_alpha(img: np.ndarray) -> Tuple[np.ndarray, Optional[np.ndarray]]:
        if img.ndim == 2:
            return cv2.cvtColor(img, cv2.COLOR_GRAY2BGR), None
        channels = img.shape[2]
        if channels == 4:
            return img[:, :, :3].copy(), img[:, :, 3].copy()
        if channels == 3:
            return img.copy(), None
        return cv2.cvtColor(img[:, :, 0], cv2.COLOR_GRAY2BGR), None

    @staticmethod
    def _bgr_to_cielab_std(bgr: np.ndarray) -> np.ndarray:
        """Convierte imagen BGR uint8 a CIELAB estándar float32: L in [0,100], a/b in [-128,127]."""
        lab_u8 = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB).astype(np.float32)
        lab_std = np.empty_like(lab_u8)
        lab_std[:, :, 0] = lab_u8[:, :, 0] * (100.0 / 255.0)
        lab_std[:, :, 1] = lab_u8[:, :, 1] - 128.0
        lab_std[:, :, 2] = lab_u8[:, :, 2] - 128.0
        return lab_std

    @classmethod
    def _sample_border_bgr(cls, bgr: np.ndarray) -> Tuple[Tuple[int, int, int], float]:
        """
        Estima el color de fondo dominante muestreando los 4 bordes de la imagen.
        Retorna (bgr_mediano, percentil_75_delta_e_en_bordes).
        """
        h, w = bgr.shape[:2]
        band = max(1, min(6, min(h, w) // 40))

        top = bgr[:band, :, :].reshape(-1, 3)
        bottom = bgr[h - band:, :, :].reshape(-1, 3)
        left = bgr[:, :band, :].reshape(-1, 3)
        right = bgr[:, w - band:, :].reshape(-1, 3)
        border_bgr = np.vstack([top, bottom, left, right])

        # Convertir píxeles de borde a CIELAB estándar para medir uniformidad perceptual
        border_img = border_bgr.reshape(-1, 1, 3)
        border_lab = cls._bgr_to_cielab_std(border_img).reshape(-1, 3)
        median_lab = np.median(border_lab, axis=0)
        dists = np.linalg.norm(border_lab - median_lab, axis=1)
        p75_delta_e = float(np.percentile(dists, 75))

        # Elegir el color BGR del píxel de borde más cercano al LAB mediano
        closest_idx = int(np.argmin(dists))
        bg_bgr = tuple(int(v) for v in border_bgr[closest_idx])
        return bg_bgr, p75_delta_e

    @classmethod
    def _resolve_auto_mode(
        cls,
        bgr: np.ndarray,
        alpha: Optional[np.ndarray],
        config: ScanConfig,
    ) -> str:
        if config.custom_bg_bgr is not None:
            return SCAN_MODE_UNIFORM_BG

        if alpha is not None:
            transparent_ratio = float(np.count_nonzero(alpha < 235)) / max(1, alpha.size)
            if transparent_ratio >= 0.02:
                return SCAN_MODE_ALPHA

        bg_bgr, p75_de = cls._sample_border_bgr(bgr)
        # Verificar si el borde es visualmente uniforme
        if p75_de <= 20.0:
            # Distinguir un plano con marco negro alrededor de una imagen con fondo uniforme
            bg_lab = cls._bgr_to_cielab_std(np.array([[bg_bgr]], dtype=np.uint8))[0, 0]
            chroma = float(np.hypot(bg_lab[1], bg_lab[2]))
            is_very_dark_neutral = (bg_lab[0] < 22.0 and chroma < 8.0)

            # Verificar si la imagen tiene suficiente contraste interior respecto al borde
            if not is_very_dark_neutral:
                return SCAN_MODE_UNIFORM_BG

            # Incluso si el fondo es negro uniforme (ej. figura sobre fondo negro),
            # si >15% de la imagen coincide con el borde, uniform_bg sigue siendo excelente.
            lab_full = cls._bgr_to_cielab_std(bgr)
            de_full = np.linalg.norm(lab_full - bg_lab, axis=2)
            bg_fraction = float(np.count_nonzero(de_full <= max(15, config.tolerance))) / max(1, de_full.size)
            if bg_fraction >= 0.15:
                return SCAN_MODE_UNIFORM_BG

        # Si el fondo no es uniforme (ej. foto con sombras o plano complejo), usar Otsu o Adaptativo
        gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        std_illum = float(np.std(cv2.GaussianBlur(gray, (31, 31), 0)))
        if std_illum > 35.0:
            return SCAN_MODE_ADAPTIVE
        return SCAN_MODE_OTSU

    @classmethod
    def _mask_uniform_bg(
        cls,
        bgr: np.ndarray,
        config: ScanConfig,
    ) -> Tuple[np.ndarray, Tuple[int, int, int]]:
        if config.custom_bg_bgr is not None:
            bg_bgr = config.custom_bg_bgr
        else:
            bg_bgr, _ = cls._sample_border_bgr(bgr)

        # Suavizado ligero que preserva bordes nítidos (ideal para anime/siluetas/planos)
        smooth_bgr = cv2.bilateralFilter(bgr, d=5, sigmaColor=25, sigmaSpace=25)
        lab = cls._bgr_to_cielab_std(smooth_bgr)
        bg_lab = cls._bgr_to_cielab_std(np.array([[bg_bgr]], dtype=np.uint8))[0, 0]

        delta_e = np.linalg.norm(lab - bg_lab, axis=2)
        bg_candidate = (delta_e <= float(config.tolerance)).astype(np.uint8)

        if config.only_exterior_bg:
            num_labels, labels = cv2.connectedComponents(bg_candidate, connectivity=4)
            if num_labels > 1:
                border_labels = set(np.unique(labels[0, :]).tolist())
                border_labels.update(np.unique(labels[-1, :]).tolist())
                border_labels.update(np.unique(labels[:, 0]).tolist())
                border_labels.update(np.unique(labels[:, -1]).tolist())
                border_labels.discard(0)

                if border_labels:
                    exterior_bg = np.isin(labels, list(border_labels))
                    obstacle_mask = np.where(exterior_bg, 0, 255).astype(np.uint8)
                else:
                    obstacle_mask = np.where(bg_candidate > 0, 0, 255).astype(np.uint8)
            else:
                obstacle_mask = np.where(bg_candidate > 0, 0, 255).astype(np.uint8)
        else:
            obstacle_mask = np.where(bg_candidate > 0, 0, 255).astype(np.uint8)

        bg_rgb = (int(bg_bgr[2]), int(bg_bgr[1]), int(bg_bgr[0]))
        return obstacle_mask, bg_rgb

    @staticmethod
    def _mask_alpha(alpha: Optional[np.ndarray], config: ScanConfig) -> np.ndarray:
        if alpha is None:
            raise ValueError(
                "Esta imagen no contiene canal alfa (transparencia). "
                "Usa el modo 'Automático' o 'Fondo Uniforme / Color'."
            )
        # Píxeles opacos (alfa > umbral) = obstáculo; transparentes = zona libre
        alpha_cutoff = max(1, min(254, int(config.tolerance * 2.5)))
        return np.where(alpha > alpha_cutoff, 255, 0).astype(np.uint8)

    @staticmethod
    def _mask_grayscale(bgr: np.ndarray, config: ScanConfig, use_otsu: bool = False) -> np.ndarray:
        gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        blurred = cv2.GaussianBlur(gray, (5, 5), 0)
        thresh_type = cv2.THRESH_BINARY_INV if config.invert_grayscale else cv2.THRESH_BINARY
        if use_otsu:
            _, binary = cv2.threshold(blurred, 0, 255, thresh_type | cv2.THRESH_OTSU)
        else:
            _, binary = cv2.threshold(blurred, config.grayscale_threshold, 255, thresh_type)
        return binary

    @staticmethod
    def _mask_adaptive(bgr: np.ndarray, config: ScanConfig) -> np.ndarray:
        gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        blurred = cv2.GaussianBlur(gray, (5, 5), 0)
        h, w = gray.shape
        block_size = max(11, (min(h, w) // 20) | 1)
        block_size = min(block_size, 51)
        c_val = max(2, min(25, int(config.tolerance // 3) + 2))
        thresh_type = cv2.THRESH_BINARY_INV if config.invert_grayscale else cv2.THRESH_BINARY
        return cv2.adaptiveThreshold(
            blurred, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, thresh_type, block_size, c_val
        )

    @staticmethod
    def _mask_edges(bgr: np.ndarray, config: ScanConfig) -> np.ndarray:
        gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        blurred = cv2.GaussianBlur(gray, (5, 5), 0)
        low_t = max(10, min(150, config.tolerance * 2))
        high_t = min(255, low_t * 2 + 20)
        edges = cv2.Canny(blurred, low_t, high_t)
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
        closed = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, kernel, iterations=2)
        return cv2.dilate(closed, kernel, iterations=1)

    @staticmethod
    def _postprocess_mask(mask: np.ndarray, config: ScanConfig) -> np.ndarray:
        out = mask.copy()
        h, w = out.shape[:2]
        k_size = 3 if min(h, w) < 500 else 5
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k_size, k_size))

        if config.morph_cleanup:
            # Cierre elimina micro-grietas; apertura elimina puntos de ruido aislados
            out = cv2.morphologyEx(out, cv2.MORPH_CLOSE, kernel, iterations=1)
            out = cv2.morphologyEx(out, cv2.MORPH_OPEN, kernel, iterations=1)

        if config.fill_internal_holes:
            # Rellenar cavidades cerradas dentro de obstáculos mediante flood-fill desde el borde ampliado
            padded = cv2.copyMakeBorder(out, 1, 1, 1, 1, cv2.BORDER_CONSTANT, value=0)
            flood = padded.copy()
            ff_mask = np.zeros((padded.shape[0] + 2, padded.shape[1] + 2), np.uint8)
            cv2.floodFill(flood, ff_mask, (0, 0), 255)
            holes = cv2.bitwise_not(flood)[1:-1, 1:-1]
            out = cv2.bitwise_or(out, holes)

        if config.dilation_px > 0:
            dk = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
            out = cv2.dilate(out, dk, iterations=config.dilation_px)
        elif config.dilation_px < 0:
            ek = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
            out = cv2.erode(out, ek, iterations=abs(config.dilation_px))

        if config.invert_mask:
            out = cv2.bitwise_not(out)

        return out

    @staticmethod
    def compute_grid_dimensions(
        img_w: int,
        img_h: int,
        config: ScanConfig,
    ) -> Tuple[int, int, float, float]:
        """
        Calcula (inner_rows, inner_cols, real_width_m, real_length_m) adaptándose
        modularmente a la forma y tamaño de la imagen.
        """
        aspect = img_w / max(1.0, float(img_h))
        cell_size = max(0.05, float(config.cell_size_m))

        if config.sizing_mode == "resolution":
            max_cells = max(MIN_GRID_CELLS, min(MAX_GRID_CELLS, int(config.target_max_cells)))
            if img_w >= img_h:
                inner_cols = max_cells
                inner_rows = max(MIN_GRID_CELLS, int(round(max_cells / aspect)))
            else:
                inner_rows = max_cells
                inner_cols = max(MIN_GRID_CELLS, int(round(max_cells * aspect)))
            real_w = round(inner_cols * cell_size, 3)
            real_h = round(inner_rows * cell_size, 3)
        else:
            real_w = max(cell_size * MIN_GRID_CELLS, float(config.real_width_m))
            if config.preserve_aspect_ratio:
                real_h = round(real_w / aspect, 3)
            else:
                real_h = max(cell_size * MIN_GRID_CELLS, float(config.real_length_m))
            inner_cols = max(MIN_GRID_CELLS, min(MAX_GRID_CELLS, int(round(real_w / cell_size))))
            inner_rows = max(MIN_GRID_CELLS, min(MAX_GRID_CELLS, int(round(real_h / cell_size))))
            real_w = round(inner_cols * cell_size, 3)
            real_h = round(inner_rows * cell_size, 3)

        return inner_rows, inner_cols, real_w, real_h

    @classmethod
    def scan_image(cls, image_path: str, config: Optional[ScanConfig] = None) -> ScanResult:
        """
        Escanea cualquier imagen (planos de almacén, siluetas sobre fondo uniforme, PNGs
        transparentes, laberintos, etc.) y genera un WarehouseGrid modular adaptado a su forma.
        """
        cfg = config or ScanConfig()
        raw_img = cls.read_image_unicode(image_path)
        bgr, alpha = cls._to_bgr_and_alpha(raw_img)
        img_h, img_w = bgr.shape[:2]

        # Componer previsualización RGB (si tiene alfa, sobre tablero neutro)
        if alpha is not None:
            rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB).astype(np.float32)
            a_norm = (alpha.astype(np.float32) / 255.0)[:, :, None]
            bg_canvas = np.full_like(rgb, 240.0)
            original_rgb = np.clip(rgb * a_norm + bg_canvas * (1.0 - a_norm), 0, 255).astype(np.uint8)
        else:
            original_rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)

        active_mode = cfg.mode
        if active_mode == SCAN_MODE_AUTO:
            active_mode = cls._resolve_auto_mode(bgr, alpha, cfg)

        detected_bg_rgb: Optional[Tuple[int, int, int]] = None
        if active_mode == SCAN_MODE_UNIFORM_BG:
            raw_mask, detected_bg_rgb = cls._mask_uniform_bg(bgr, cfg)
        elif active_mode == SCAN_MODE_ALPHA:
            raw_mask = cls._mask_alpha(alpha, cfg)
        elif active_mode == SCAN_MODE_OTSU:
            raw_mask = cls._mask_grayscale(bgr, cfg, use_otsu=True)
        elif active_mode == SCAN_MODE_ADAPTIVE:
            raw_mask = cls._mask_adaptive(bgr, cfg)
        elif active_mode == SCAN_MODE_EDGES:
            raw_mask = cls._mask_edges(bgr, cfg)
        else:
            raw_mask = cls._mask_grayscale(bgr, cfg, use_otsu=False)

        pixel_mask = cls._postprocess_mask(raw_mask, cfg)

        # Calcular dimensiones de cuadrícula respetando forma/proporción
        inner_rows, inner_cols, _, _ = cls.compute_grid_dimensions(img_w, img_h, cfg)

        # Discretización precisa por cobertura fraccional de cada celda
        mask_f = (pixel_mask > 127).astype(np.float32)
        interp = cv2.INTER_AREA if (img_w >= inner_cols and img_h >= inner_rows) else cv2.INTER_LINEAR
        cell_coverage = cv2.resize(mask_f, (inner_cols, inner_rows), interpolation=interp)

        occ_thresh = max(0.05, min(0.95, float(cfg.cell_occupancy_threshold)))
        obstacle_matrix = (cell_coverage >= occ_thresh).astype(np.int8)

        # Agregar margen libre alrededor si se solicitó (útil cuando la figura toca bordes)
        pad = max(0, int(cfg.border_padding_cells))
        if pad > 0:
            obstacle_matrix = np.pad(obstacle_matrix, pad_width=pad, mode="constant", constant_values=0)

        total_rows, total_cols = obstacle_matrix.shape
        warehouse = WarehouseGrid.from_dimensions(
            rows=total_rows,
            cols=total_cols,
            cell_size_m=cfg.cell_size_m,
            source_image_path=image_path,
            source_image_size=(img_w, img_h),
            border_padding_cells=pad,
        )
        warehouse.load_from_binary_matrix(obstacle_matrix)

        return ScanResult(
            grid=warehouse,
            detected_mode=active_mode,
            image_size=(img_w, img_h),
            detected_bg_rgb=detected_bg_rgb,
            pixel_mask=pixel_mask,
            original_rgb=original_rgb,
        )

    @classmethod
    def scan_image_to_grid(
        cls,
        image_path: str,
        real_width_m: float,
        real_length_m: float,
        cell_size_m: float = 1.0,
        threshold_val: int = 180,
        invert_colors: bool = True,
    ) -> WarehouseGrid:
        """Método de compatibilidad con la firma anterior."""
        cfg = ScanConfig(
            mode=SCAN_MODE_GRAYSCALE,
            sizing_mode="physical",
            real_width_m=real_width_m,
            real_length_m=real_length_m,
            cell_size_m=cell_size_m,
            preserve_aspect_ratio=False,
            grayscale_threshold=threshold_val,
            invert_grayscale=invert_colors,
        )
        return cls.scan_image(image_path, cfg).grid

    PRESET_OPTIONS = {
        "square": "Ejemplo 1: Cuadrado en el centro",
        "triangle": "Ejemplo 2: Triángulo en el centro",
        "cross_x": "Ejemplo 3: Equis (X) en el centro",
    }

    @classmethod
    def generate_preset_image(cls, preset_id: str, output_path: str) -> str:
        """
        Genera una imagen predeterminada (rectángulo blanco 600x400 px) con una
        figura geométrica oscura centrada: 'square', 'triangle' o 'cross_x'.
        """
        width, height = 600, 400
        img = np.full((height, width, 3), 255, dtype=np.uint8)
        shape_color = (35, 40, 50)
        cx, cy = width // 2, height // 2

        if preset_id == "square":
            half = 95
            cv2.rectangle(img, (cx - half, cy - half), (cx + half, cy + half), shape_color, -1)
        elif preset_id == "triangle":
            pts = np.array(
                [
                    [cx, cy - 115],
                    [cx - 125, cy + 100],
                    [cx + 125, cy + 100],
                ],
                dtype=np.int32,
            )
            cv2.fillPoly(img, [pts], shape_color)
        elif preset_id == "cross_x":
            arm = 105
            thickness = 42
            cv2.line(img, (cx - arm, cy - arm), (cx + arm, cy + arm), shape_color, thickness, cv2.LINE_AA)
            cv2.line(img, (cx - arm, cy + arm), (cx + arm, cy - arm), shape_color, thickness, cv2.LINE_AA)
        else:
            raise ValueError(f"Ejemplo predeterminado no reconocido: {preset_id}")

        return cls.write_image_unicode(output_path, img)
