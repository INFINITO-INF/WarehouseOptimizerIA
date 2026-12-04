# services/pathfinder.py
from collections import deque
from dataclasses import dataclass, field
import heapq
import math
import time
from typing import Callable, Dict, List, Optional, Set, Tuple

import cv2
import numpy as np

from config.constants import (
    ALGO_ASTAR,
    ALGO_BFS,
    ALGO_DFS,
    ALGO_DIJKSTRA,
    ALGO_GREEDY,
    ALGO_WEIGHTED_ASTAR,
    ALGORITHM_METADATA,
    CELL_OBSTACLE_EXTRA,
    CELL_OBSTACLE_IMAGE,
    DEFAULT_ALGORITHM,
    HEURISTIC_EUCLIDEAN,
    HEURISTIC_MANHATTAN,
    HEURISTIC_OCTILE,
    MAX_NODE_EXPANSIONS,
    MAX_TIME_STEPS,
)
from models.warehouse_grid import WarehouseGrid

SQRT2 = math.sqrt(2.0)
OCTILE_DIAG_DELTA = SQRT2 - 1.0

DIRS_4: Tuple[Tuple[int, int, float], ...] = (
    (-1, 0, 1.0),
    (1, 0, 1.0),
    (0, -1, 1.0),
    (0, 1, 1.0),
)

DIRS_8: Tuple[Tuple[int, int, float], ...] = (
    (-1, 0, 1.0),
    (1, 0, 1.0),
    (0, -1, 1.0),
    (0, 1, 1.0),
    (-1, -1, SQRT2),
    (-1, 1, SQRT2),
    (1, -1, SQRT2),
    (1, 1, SQRT2),
)


@dataclass
class SearchConfig:
    algorithm: str = DEFAULT_ALGORITHM
    heuristic: str = HEURISTIC_OCTILE
    allow_diagonals: bool = True
    clearance: int = 0
    avoid_employee_collisions: bool = True
    disallow_same_route: bool = False
    start_time_step: int = 0
    max_expansions: int = MAX_NODE_EXPANSIONS
    weighted_astar_weight: float = 1.5


@dataclass
class PathResult:
    path: List[Tuple[int, int]] = field(default_factory=list)
    found: bool = False
    algorithm: str = DEFAULT_ALGORITHM
    nodes_expanded: int = 0
    nodes_generated: int = 0
    max_frontier_size: int = 0
    compute_time_ms: float = 0.0
    path_cost_cells: float = 0.0
    explored_cells: Set[Tuple[int, int]] = field(default_factory=set)
    hit_expansion_limit: bool = False


class MultiAgentPathfinder:
    """
    Motor modular de búsqueda de rutas compatible con múltiples algoritmos
    (A*, Weighted A*, Dijkstra, BFS, DFS, Greedy Best-First), heurísticas
    configurables, movimiento 4/8-direccional y reservas espacio-temporales.
    """

    @staticmethod
    def get_available_algorithms() -> Dict[str, dict]:
        return ALGORITHM_METADATA

    @staticmethod
    def heuristic(
        a: Tuple[int, int],
        b: Tuple[int, int],
        mode: str = HEURISTIC_OCTILE,
    ) -> float:
        dr = abs(a[0] - b[0])
        dc = abs(a[1] - b[1])
        if mode == HEURISTIC_MANHATTAN:
            return float(dr + dc)
        if mode == HEURISTIC_EUCLIDEAN:
            return math.hypot(dr, dc)
        # Octile (por defecto)
        if dr > dc:
            return dr + OCTILE_DIAG_DELTA * dc
        return dc + OCTILE_DIAG_DELTA * dr

    @staticmethod
    def _build_walkable_tables(
        grid: WarehouseGrid,
        clearance: int,
    ) -> Tuple[List[List[bool]], List[List[bool]]]:
        """
        Precalcula tablas booleanas rápidas O(1) para celdas transitables
        con margen 0 y con margen `clearance`.
        """
        obs = (grid.grid == CELL_OBSTACLE_IMAGE) | (grid.grid == CELL_OBSTACLE_EXTRA)
        walk_base = (~obs)

        if clearance <= 0:
            base_list = walk_base.tolist()
            return base_list, base_list

        k_size = 2 * clearance + 1
        kernel = np.ones((k_size, k_size), dtype=np.uint8)
        dilated_obs = cv2.dilate(obs.astype(np.uint8), kernel, iterations=1) > 0
        walk_cleared = ~dilated_obs
        # Respetar también los límites del mapa con clearance
        walk_cleared[:clearance, :] = False
        walk_cleared[-clearance:, :] = False
        walk_cleared[:, :clearance] = False
        walk_cleared[:, -clearance:] = False

        return walk_base.tolist(), walk_cleared.tolist()

    @staticmethod
    def _compute_path_cost(path: List[Tuple[int, int]]) -> float:
        if len(path) < 2:
            return 0.0
        total = 0.0
        for i in range(1, len(path)):
            r1, c1 = path[i - 1]
            r2, c2 = path[i]
            total += math.hypot(r2 - r1, c2 - c1)
        return round(total, 4)

    @classmethod
    def _neighbors(
        cls,
        r: int,
        c: int,
        t: int,
        rows: int,
        cols: int,
        start: Tuple[int, int],
        goal: Tuple[int, int],
        walk_base: List[List[bool]],
        walk_cleared: List[List[bool]],
        directions: Tuple[Tuple[int, int, float], ...],
        use_spacetime: bool,
        disallow_same_route: bool,
        reserved_spacetime: Set[Tuple[int, int, int]],
        reserved_edges: Set[Tuple[int, int, int, int, int]],
        blocked_route_cells: Set[Tuple[int, int]],
    ):
        nt = t + 1
        for dr, dc, step_cost in directions:
            nr = r + dr
            nc = c + dc
            if nr < 0 or nr >= rows or nc < 0 or nc >= cols:
                continue

            # Permitir inicio y destino aunque tengan margen de carga amplio
            if (nr, nc) == goal or (nr, nc) == start:
                if not walk_base[nr][nc]:
                    continue
            else:
                if not walk_cleared[nr][nc]:
                    continue

            # Evitar cortar esquinas en movimientos diagonales
            if dr != 0 and dc != 0:
                if not (walk_base[r + dr][c] and walk_base[r][c + dc]):
                    continue

            if disallow_same_route and (nr, nc) != start and (nr, nc) != goal:
                if (nr, nc) in blocked_route_cells:
                    continue

            if use_spacetime:
                if (nr, nc, nt) in reserved_spacetime:
                    continue
                if (nr, nc, r, c, nt) in reserved_edges:
                    continue

            yield nr, nc, nt, step_cost

        # Acción de espera (0, 0) solo cuando el modo espacio-tiempo está activo
        if use_spacetime:
            if (r, c, nt) not in reserved_spacetime:
                yield r, c, nt, 1.05

    @classmethod
    def search(
        cls,
        grid: WarehouseGrid,
        start: Tuple[int, int],
        goal: Tuple[int, int],
        config: Optional[SearchConfig] = None,
        reserved_spacetime: Optional[Set[Tuple[int, int, int]]] = None,
        reserved_edges: Optional[Set[Tuple[int, int, int, int, int]]] = None,
        blocked_route_cells: Optional[Set[Tuple[int, int]]] = None,
    ) -> PathResult:
        cfg = config or SearchConfig()
        algo = cfg.algorithm if cfg.algorithm in ALGORITHM_METADATA else DEFAULT_ALGORITHM
        reserved_st = reserved_spacetime or set()
        reserved_ed = reserved_edges or set()
        blocked_cells = blocked_route_cells or set()

        t0 = time.perf_counter()
        result = PathResult(algorithm=algo)

        if not grid.in_bounds(*start) or not grid.in_bounds(*goal):
            result.compute_time_ms = round((time.perf_counter() - t0) * 1000.0, 3)
            return result

        if grid.is_obstacle(*start) or grid.is_obstacle(*goal):
            result.compute_time_ms = round((time.perf_counter() - t0) * 1000.0, 3)
            return result

        if start == goal:
            result.path = [start]
            result.found = True
            result.explored_cells = {start}
            result.compute_time_ms = round((time.perf_counter() - t0) * 1000.0, 3)
            return result

        walk_base, walk_cleared = cls._build_walkable_tables(grid, cfg.clearance)
        directions = DIRS_8 if cfg.allow_diagonals else DIRS_4
        use_spacetime = bool(cfg.avoid_employee_collisions and (reserved_st or reserved_ed))
        max_time = max(MAX_TIME_STEPS, grid.rows * grid.cols * 2)

        if algo == ALGO_BFS:
            cls._run_bfs(
                result, grid.rows, grid.cols, start, goal, cfg,
                walk_base, walk_cleared, directions, use_spacetime, max_time,
                reserved_st, reserved_ed, blocked_cells,
            )
        elif algo == ALGO_DFS:
            cls._run_dfs(
                result, grid.rows, grid.cols, start, goal, cfg,
                walk_base, walk_cleared, directions, use_spacetime, max_time,
                reserved_st, reserved_ed, blocked_cells,
            )
        else:
            cls._run_best_first(
                result, algo, grid.rows, grid.cols, start, goal, cfg,
                walk_base, walk_cleared, directions, use_spacetime, max_time,
                reserved_st, reserved_ed, blocked_cells,
            )

        result.path_cost_cells = cls._compute_path_cost(result.path)
        result.compute_time_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        return result

    @classmethod
    def _reconstruct_path(
        cls,
        came_from: Dict[tuple, tuple],
        goal_state: tuple,
    ) -> List[Tuple[int, int]]:
        path: List[Tuple[int, int]] = []
        curr = goal_state
        while curr is not None:
            path.append((curr[0], curr[1]))
            curr = came_from.get(curr)
        path.reverse()
        return path

    @classmethod
    def _run_best_first(
        cls,
        result: PathResult,
        algo: str,
        rows: int,
        cols: int,
        start: Tuple[int, int],
        goal: Tuple[int, int],
        cfg: SearchConfig,
        walk_base: List[List[bool]],
        walk_cleared: List[List[bool]],
        directions: Tuple[Tuple[int, int, float], ...],
        use_spacetime: bool,
        max_time: int,
        reserved_st: Set[Tuple[int, int, int]],
        reserved_ed: Set[Tuple[int, int, int, int, int]],
        blocked_cells: Set[Tuple[int, int]],
    ) -> None:
        h_mode = cfg.heuristic
        weight = cfg.weighted_astar_weight if algo == ALGO_WEIGHTED_ASTAR else 1.0

        def eval_priority(g_val: float, node: Tuple[int, int]) -> float:
            if algo == ALGO_DIJKSTRA:
                return g_val
            h_val = cls.heuristic(node, goal, h_mode)
            if algo == ALGO_GREEDY:
                return h_val + 1e-6 * g_val
            # A* / Weighted A* con desempate ligero hacia la meta
            return g_val + weight * h_val + 1e-5 * h_val

        start_state = (start[0], start[1], cfg.start_time_step) if use_spacetime else (start[0], start[1])
        open_heap = [(eval_priority(0.0, start), 0.0, cfg.start_time_step, start[0], start[1])]
        came_from: Dict[tuple, Optional[tuple]] = {start_state: None}
        g_score: Dict[tuple, float] = {start_state: 0.0}
        closed: Set[tuple] = set()

        result.nodes_generated = 1
        result.max_frontier_size = 1

        while open_heap:
            if len(open_heap) > result.max_frontier_size:
                result.max_frontier_size = len(open_heap)

            _, g, t, r, c = heapq.heappop(open_heap)
            state = (r, c, t) if use_spacetime else (r, c)

            if state in closed:
                continue
            closed.add(state)

            result.nodes_expanded += 1
            result.explored_cells.add((r, c))

            if (r, c) == goal:
                result.path = cls._reconstruct_path(came_from, state)
                result.found = True
                return

            if result.nodes_expanded >= cfg.max_expansions:
                result.hit_expansion_limit = True
                return

            if use_spacetime and t >= max_time:
                continue

            for nr, nc, nt, step_cost in cls._neighbors(
                r, c, t, rows, cols, start, goal,
                walk_base, walk_cleared, directions,
                use_spacetime, cfg.disallow_same_route,
                reserved_st, reserved_ed, blocked_cells,
            ):
                n_state = (nr, nc, nt) if use_spacetime else (nr, nc)
                if n_state in closed:
                    continue

                tentative_g = g + step_cost
                if algo == ALGO_GREEDY:
                    if n_state not in g_score:
                        g_score[n_state] = tentative_g
                        came_from[n_state] = state
                        result.nodes_generated += 1
                        heapq.heappush(open_heap, (eval_priority(tentative_g, (nr, nc)), tentative_g, nt, nr, nc))
                else:
                    if tentative_g < g_score.get(n_state, float("inf")):
                        g_score[n_state] = tentative_g
                        came_from[n_state] = state
                        result.nodes_generated += 1
                        heapq.heappush(open_heap, (eval_priority(tentative_g, (nr, nc)), tentative_g, nt, nr, nc))

    @classmethod
    def _run_bfs(
        cls,
        result: PathResult,
        rows: int,
        cols: int,
        start: Tuple[int, int],
        goal: Tuple[int, int],
        cfg: SearchConfig,
        walk_base: List[List[bool]],
        walk_cleared: List[List[bool]],
        directions: Tuple[Tuple[int, int, float], ...],
        use_spacetime: bool,
        max_time: int,
        reserved_st: Set[Tuple[int, int, int]],
        reserved_ed: Set[Tuple[int, int, int, int, int]],
        blocked_cells: Set[Tuple[int, int]],
    ) -> None:
        start_state = (start[0], start[1], cfg.start_time_step) if use_spacetime else (start[0], start[1])
        queue = deque([(start[0], start[1], cfg.start_time_step)])
        came_from: Dict[tuple, Optional[tuple]] = {start_state: None}
        visited: Set[tuple] = {start_state}

        result.nodes_generated = 1
        result.max_frontier_size = 1

        while queue:
            if len(queue) > result.max_frontier_size:
                result.max_frontier_size = len(queue)

            r, c, t = queue.popleft()
            state = (r, c, t) if use_spacetime else (r, c)

            result.nodes_expanded += 1
            result.explored_cells.add((r, c))

            if (r, c) == goal:
                result.path = cls._reconstruct_path(came_from, state)
                result.found = True
                return

            if result.nodes_expanded >= cfg.max_expansions:
                result.hit_expansion_limit = True
                return

            if use_spacetime and t >= max_time:
                continue

            for nr, nc, nt, _ in cls._neighbors(
                r, c, t, rows, cols, start, goal,
                walk_base, walk_cleared, directions,
                use_spacetime, cfg.disallow_same_route,
                reserved_st, reserved_ed, blocked_cells,
            ):
                n_state = (nr, nc, nt) if use_spacetime else (nr, nc)
                if n_state not in visited:
                    visited.add(n_state)
                    came_from[n_state] = state
                    result.nodes_generated += 1
                    queue.append((nr, nc, nt))

    @classmethod
    def _run_dfs(
        cls,
        result: PathResult,
        rows: int,
        cols: int,
        start: Tuple[int, int],
        goal: Tuple[int, int],
        cfg: SearchConfig,
        walk_base: List[List[bool]],
        walk_cleared: List[List[bool]],
        directions: Tuple[Tuple[int, int, float], ...],
        use_spacetime: bool,
        max_time: int,
        reserved_st: Set[Tuple[int, int, int]],
        reserved_ed: Set[Tuple[int, int, int, int, int]],
        blocked_cells: Set[Tuple[int, int]],
    ) -> None:
        start_state = (start[0], start[1], cfg.start_time_step) if use_spacetime else (start[0], start[1])
        stack: List[Tuple[int, int, int]] = [(start[0], start[1], cfg.start_time_step)]
        came_from: Dict[tuple, Optional[tuple]] = {start_state: None}
        visited: Set[tuple] = {start_state}

        result.nodes_generated = 1
        result.max_frontier_size = 1

        while stack:
            if len(stack) > result.max_frontier_size:
                result.max_frontier_size = len(stack)

            r, c, t = stack.pop()
            state = (r, c, t) if use_spacetime else (r, c)

            result.nodes_expanded += 1
            result.explored_cells.add((r, c))

            if (r, c) == goal:
                result.path = cls._reconstruct_path(came_from, state)
                result.found = True
                return

            if result.nodes_expanded >= cfg.max_expansions:
                result.hit_expansion_limit = True
                return

            if use_spacetime and t >= max_time:
                continue

            nbrs = list(
                cls._neighbors(
                    r, c, t, rows, cols, start, goal,
                    walk_base, walk_cleared, directions,
                    use_spacetime, cfg.disallow_same_route,
                    reserved_st, reserved_ed, blocked_cells,
                )
            )
            # Empujar en orden inverso para explorar en el orden natural de direcciones
            for nr, nc, nt, _ in reversed(nbrs):
                n_state = (nr, nc, nt) if use_spacetime else (nr, nc)
                if n_state not in visited:
                    visited.add(n_state)
                    came_from[n_state] = state
                    result.nodes_generated += 1
                    stack.append((nr, nc, nt))

    @classmethod
    def find_path(
        cls,
        grid: WarehouseGrid,
        start: Tuple[int, int],
        goal: Tuple[int, int],
        clearance: int = 0,
        avoid_employee_collisions: bool = True,
        disallow_same_route: bool = False,
        reserved_spacetime: Optional[Set[Tuple[int, int, int]]] = None,
        reserved_edges: Optional[Set[Tuple[int, int, int, int, int]]] = None,
        blocked_route_cells: Optional[Set[Tuple[int, int]]] = None,
        start_time_step: int = 0,
        algorithm: str = DEFAULT_ALGORITHM,
        heuristic: str = HEURISTIC_OCTILE,
        allow_diagonals: bool = True,
    ) -> List[Tuple[int, int]]:
        """Método de compatibilidad que devuelve solo la lista de coordenadas."""
        cfg = SearchConfig(
            algorithm=algorithm,
            heuristic=heuristic,
            allow_diagonals=allow_diagonals,
            clearance=clearance,
            avoid_employee_collisions=avoid_employee_collisions,
            disallow_same_route=disallow_same_route,
            start_time_step=start_time_step,
        )
        res = cls.search(
            grid=grid,
            start=start,
            goal=goal,
            config=cfg,
            reserved_spacetime=reserved_spacetime,
            reserved_edges=reserved_edges,
            blocked_route_cells=blocked_route_cells,
        )
        return res.path