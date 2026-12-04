# models/warehouse_grid.py
from collections import deque
import numpy as np
from typing import Tuple, List, Optional, Dict, Any
from config.constants import (
    CELL_FREE,
    CELL_OBSTACLE_IMAGE,
    CELL_OBSTACLE_EXTRA,
    CELL_ORIGIN,
    CELL_DESTINATION,
    CELL_WAYPOINT,
)


class WarehouseGrid:
    def __init__(
        self,
        real_width_m: float,
        real_length_m: float,
        cell_size_m: float = 1.0,
        rows: Optional[int] = None,
        cols: Optional[int] = None,
        source_image_path: str = "",
        source_image_size: Optional[Tuple[int, int]] = None,
        border_padding_cells: int = 0,
    ):
        self.cell_size_m = max(0.05, float(cell_size_m))
        if rows is not None and cols is not None:
            self.rows = max(1, int(rows))
            self.cols = max(1, int(cols))
            self.real_width_m = round(float(real_width_m), 3) if real_width_m > 0 else round(self.cols * self.cell_size_m, 3)
            self.real_length_m = round(float(real_length_m), 3) if real_length_m > 0 else round(self.rows * self.cell_size_m, 3)
        else:
            self.real_width_m = round(max(self.cell_size_m, float(real_width_m)), 3)
            self.real_length_m = round(max(self.cell_size_m, float(real_length_m)), 3)
            self.cols = max(1, int(round(self.real_width_m / self.cell_size_m)))
            self.rows = max(1, int(round(self.real_length_m / self.cell_size_m)))

        self.source_image_path: str = source_image_path or ""
        self.source_image_size: Optional[Tuple[int, int]] = source_image_size  # (width_px, height_px)
        self.border_padding_cells: int = max(0, int(border_padding_cells))

        self.grid = np.zeros((self.rows, self.cols), dtype=np.int8)
        self.origins: List[Tuple[int, int]] = []
        self.destinations: List[Tuple[int, int]] = []
        self.waypoints: List[Tuple[int, int]] = []

    @classmethod
    def from_dimensions(
        cls,
        rows: int,
        cols: int,
        cell_size_m: float = 1.0,
        source_image_path: str = "",
        source_image_size: Optional[Tuple[int, int]] = None,
        border_padding_cells: int = 0,
    ) -> "WarehouseGrid":
        real_w = round(cols * cell_size_m, 3)
        real_h = round(rows * cell_size_m, 3)
        return cls(
            real_width_m=real_w,
            real_length_m=real_h,
            cell_size_m=cell_size_m,
            rows=rows,
            cols=cols,
            source_image_path=source_image_path,
            source_image_size=source_image_size,
            border_padding_cells=border_padding_cells,
        )

    def load_from_binary_matrix(self, binary_matrix: np.ndarray) -> None:
        if binary_matrix.shape != (self.rows, self.cols):
            raise ValueError(
                f"Las dimensiones de la matriz escaneada ({binary_matrix.shape}) "
                f"no coinciden con la cuadrícula ({self.rows}, {self.cols})."
            )
        self.grid = np.where(binary_matrix > 0, CELL_OBSTACLE_IMAGE, CELL_FREE).astype(np.int8)
        self.origins.clear()
        self.destinations.clear()
        self.waypoints.clear()

    def _remove_from_point_lists(self, row: int, col: int) -> None:
        pt = (row, col)
        if pt in self.origins:
            self.origins.remove(pt)
        if pt in self.destinations:
            self.destinations.remove(pt)
        if pt in self.waypoints:
            self.waypoints.remove(pt)

    def add_extra_obstacle(self, row: int, col: int) -> None:
        if self.in_bounds(row, col):
            self._remove_from_point_lists(row, col)
            self.grid[row, col] = CELL_OBSTACLE_EXTRA

    def clear_cell(self, row: int, col: int) -> None:
        if self.in_bounds(row, col):
            self._remove_from_point_lists(row, col)
            self.grid[row, col] = CELL_FREE

    def set_origin(self, row: int, col: int) -> None:
        if self.in_bounds(row, col) and not self.is_obstacle(row, col):
            self._remove_from_point_lists(row, col)
            self.grid[row, col] = CELL_ORIGIN
            self.origins.append((row, col))

    def set_destination(self, row: int, col: int) -> None:
        if self.in_bounds(row, col) and not self.is_obstacle(row, col):
            self._remove_from_point_lists(row, col)
            self.grid[row, col] = CELL_DESTINATION
            self.destinations.append((row, col))

    def set_waypoint(self, row: int, col: int) -> None:
        if self.in_bounds(row, col) and not self.is_obstacle(row, col):
            self._remove_from_point_lists(row, col)
            self.grid[row, col] = CELL_WAYPOINT
            self.waypoints.append((row, col))

    def clear_extra_obstacles(self) -> None:
        self.grid[self.grid == CELL_OBSTACLE_EXTRA] = CELL_FREE

    def in_bounds(self, row: int, col: int) -> bool:
        return 0 <= row < self.rows and 0 <= col < self.cols

    def is_obstacle(self, row: int, col: int) -> bool:
        val = int(self.grid[row, col])
        return val == CELL_OBSTACLE_IMAGE or val == CELL_OBSTACLE_EXTRA

    def is_walkable(self, row: int, col: int, clearance: int = 0) -> bool:
        if not self.in_bounds(row, col) or self.is_obstacle(row, col):
            return False

        if clearance > 0:
            r_min = row - clearance
            r_max = row + clearance
            c_min = col - clearance
            c_max = col + clearance
            if r_min < 0 or c_min < 0 or r_max >= self.rows or c_max >= self.cols:
                return False
            sub = self.grid[r_min:r_max + 1, c_min:c_max + 1]
            if np.any((sub == CELL_OBSTACLE_IMAGE) | (sub == CELL_OBSTACLE_EXTRA)):
                return False
        return True

    def find_largest_walkable_component(self) -> List[Tuple[int, int]]:
        """Encuentra la región conexa transitable más grande (4-conectividad)."""
        walkable_mask = (self.grid != CELL_OBSTACLE_IMAGE) & (self.grid != CELL_OBSTACLE_EXTRA)
        visited = np.zeros((self.rows, self.cols), dtype=bool)
        largest: List[Tuple[int, int]] = []

        for r in range(self.rows):
            for c in range(self.cols):
                if walkable_mask[r, c] and not visited[r, c]:
                    comp: List[Tuple[int, int]] = []
                    queue = deque([(r, c)])
                    visited[r, c] = True
                    while queue:
                        cr, cc = queue.popleft()
                        comp.append((cr, cc))
                        for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                            nr, nc = cr + dr, cc + dc
                            if 0 <= nr < self.rows and 0 <= nc < self.cols:
                                if walkable_mask[nr, nc] and not visited[nr, nc]:
                                    visited[nr, nc] = True
                                    queue.append((nr, nc))
                    if len(comp) > len(largest):
                        largest = comp
        return largest

    def place_smart_default_points(self) -> None:
        """
        Coloca puntos por defecto (Origen, Destino, Parada) dentro de la mayor región
        conexa transitable para garantizar conectividad incluso con siluetas complejas.
        """
        if self.origins and self.destinations and self.waypoints:
            return

        comp = self.find_largest_walkable_component()
        if not comp:
            return

        # Elegir esquinas opuestas aproximadas dentro de la componente conectada
        if not self.origins:
            origin = min(comp, key=lambda p: p[0] + p[1])
            self.set_origin(*origin)

        if not self.destinations:
            ref = self.origins[0] if self.origins else comp[0]
            candidates = [p for p in comp if p != ref and self.grid[p[0], p[1]] == CELL_FREE]
            if candidates:
                dest = max(candidates, key=lambda p: (p[0] - ref[0]) ** 2 + (p[1] - ref[1]) ** 2)
                self.set_destination(*dest)

        if not self.waypoints and self.origins and self.destinations:
            o = self.origins[0]
            d = self.destinations[0]
            mid_r = (o[0] + d[0]) / 2.0
            mid_c = (o[1] + d[1]) / 2.0
            candidates = [
                p for p in comp
                if p not in self.origins and p not in self.destinations and self.grid[p[0], p[1]] == CELL_FREE
            ]
            if candidates:
                wp = min(candidates, key=lambda p: (p[0] - mid_r) ** 2 + (p[1] - mid_c) ** 2)
                self.set_waypoint(*wp)

    @property
    def aspect_ratio(self) -> float:
        return round(self.cols / max(1, self.rows), 4)

    @property
    def obstacle_count(self) -> int:
        return int(np.count_nonzero((self.grid == CELL_OBSTACLE_IMAGE) | (self.grid == CELL_OBSTACLE_EXTRA)))

    @property
    def walkable_count(self) -> int:
        return int(self.rows * self.cols) - self.obstacle_count

    @property
    def obstacle_percentage(self) -> float:
        total = max(1, self.rows * self.cols)
        return round((self.obstacle_count / total) * 100.0, 2)

    def clone(self) -> "WarehouseGrid":
        copy_grid = WarehouseGrid(
            real_width_m=self.real_width_m,
            real_length_m=self.real_length_m,
            cell_size_m=self.cell_size_m,
            rows=self.rows,
            cols=self.cols,
            source_image_path=self.source_image_path,
            source_image_size=self.source_image_size,
            border_padding_cells=self.border_padding_cells,
        )
        copy_grid.grid = self.grid.copy()
        copy_grid.origins = list(self.origins)
        copy_grid.destinations = list(self.destinations)
        copy_grid.waypoints = list(self.waypoints)
        return copy_grid

    def to_dict(self) -> Dict[str, Any]:
        return {
            "real_width_m": self.real_width_m,
            "real_length_m": self.real_length_m,
            "cell_size_m": self.cell_size_m,
            "rows": self.rows,
            "cols": self.cols,
            "source_image_path": self.source_image_path,
            "source_image_size": list(self.source_image_size) if self.source_image_size else None,
            "border_padding_cells": self.border_padding_cells,
            "grid": self.grid.tolist(),
            "origins": [list(p) for p in self.origins],
            "destinations": [list(p) for p in self.destinations],
            "waypoints": [list(p) for p in self.waypoints],
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "WarehouseGrid":
        src_size = data.get("source_image_size")
        wg = cls(
            real_width_m=float(data["real_width_m"]),
            real_length_m=float(data["real_length_m"]),
            cell_size_m=float(data.get("cell_size_m", 1.0)),
            rows=int(data["rows"]),
            cols=int(data["cols"]),
            source_image_path=str(data.get("source_image_path", "")),
            source_image_size=(int(src_size[0]), int(src_size[1])) if src_size else None,
            border_padding_cells=int(data.get("border_padding_cells", 0)),
        )
        wg.grid = np.array(data["grid"], dtype=np.int8)
        wg.origins = [(int(p[0]), int(p[1])) for p in data.get("origins", [])]
        wg.destinations = [(int(p[0]), int(p[1])) for p in data.get("destinations", [])]
        wg.waypoints = [(int(p[0]), int(p[1])) for p in data.get("waypoints", [])]
        return wg