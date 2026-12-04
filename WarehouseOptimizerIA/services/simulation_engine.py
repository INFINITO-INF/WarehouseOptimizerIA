# services/simulation_engine.py
from dataclasses import dataclass, field
from itertools import permutations
import math
from typing import Dict, List, Optional, Set, Tuple

from config.constants import (
    ALGORITHM_METADATA,
    DEFAULT_ALGORITHM,
    DEFAULT_ROUTE_MODE,
    HEURISTIC_LABELS,
    HEURISTIC_OCTILE,
    PRIORITY_LABELS,
    ROUTE_MODE_DEST_PRIORITY,
    ROUTE_MODE_GLOBAL,
    ROUTE_MODE_LABELS,
    ROUTE_MODE_ROUND_TRIP,
    ROUTE_MODE_STOPS_FIRST,
)
from models.employee import Employee
from models.warehouse_grid import WarehouseGrid
from services.pathfinder import MultiAgentPathfinder, SearchConfig


@dataclass
class SimulationResult:
    algorithm_id: str
    algorithm_name: str
    employees: List[Employee] = field(default_factory=list)
    routes_found: int = 0
    total_employees: int = 0
    total_distance_m: float = 0.0
    total_steps: int = 0
    makespan_sec: float = 0.0
    avg_time_sec: float = 0.0
    total_nodes_expanded: int = 0
    total_nodes_generated: int = 0
    peak_frontier_size: int = 0
    total_compute_ms: float = 0.0
    all_explored_cells: Set[Tuple[int, int]] = field(default_factory=set)
    report_text: str = ""


class SimulationEngine:
    def __init__(self, grid: WarehouseGrid):
        self.grid = grid
        self.employees: List[Employee] = []
        self.avoid_collisions: bool = True
        self.disallow_same_route: bool = False
        self.algorithm: str = DEFAULT_ALGORITHM
        self.heuristic: str = HEURISTIC_OCTILE
        self.allow_diagonals: bool = True
        self.optimize_waypoint_order: bool = False
        self.route_mode: str = DEFAULT_ROUTE_MODE
        self.last_result: Optional[SimulationResult] = None

    def add_employee(self, employee: Employee) -> None:
        if self.grid.in_bounds(*employee.origin) and not self.grid.is_obstacle(*employee.origin):
            self.grid.set_origin(*employee.origin)
        for wp in employee.waypoints:
            if self.grid.in_bounds(*wp) and not self.grid.is_obstacle(*wp):
                self.grid.set_waypoint(*wp)
        if self.grid.in_bounds(*employee.destination) and not self.grid.is_obstacle(*employee.destination):
            self.grid.set_destination(*employee.destination)
        self.employees.append(employee)

    @staticmethod
    def _optimize_itinerary(
        origin: Tuple[int, int],
        waypoints: List[Tuple[int, int]],
        destination: Tuple[int, int],
    ) -> List[Tuple[int, int]]:
        """Reordena las paradas intermedias (Picking List) para minimizar la distancia aproximada."""
        if len(waypoints) <= 1:
            return [origin] + list(waypoints) + [destination]

        def seg_dist(a: Tuple[int, int], b: Tuple[int, int]) -> float:
            return math.hypot(a[0] - b[0], a[1] - b[1])

        def total_len(order: Tuple[Tuple[int, int], ...]) -> float:
            d = seg_dist(origin, order[0])
            for i in range(len(order) - 1):
                d += seg_dist(order[i], order[i + 1])
            d += seg_dist(order[-1], destination)
            return d

        if len(waypoints) <= 7:
            best_order = min(permutations(waypoints), key=total_len)
            return [origin] + list(best_order) + [destination]

        # Vecino más cercano + mejora 2-opt para listas largas
        remaining = list(waypoints)
        ordered: List[Tuple[int, int]] = []
        curr = origin
        while remaining:
            nxt = min(remaining, key=lambda p: seg_dist(curr, p))
            ordered.append(nxt)
            remaining.remove(nxt)
            curr = nxt

        improved = True
        while improved:
            improved = False
            for i in range(len(ordered) - 1):
                for j in range(i + 1, len(ordered)):
                    candidate = ordered[:i] + ordered[i:j + 1][::-1] + ordered[j + 1:]
                    if total_len(tuple(candidate)) + 1e-6 < total_len(tuple(ordered)):
                        ordered = candidate
                        improved = True
        return [origin] + ordered + [destination]

    def _resolve_employee_route_mode(self, emp: Employee) -> str:
        if emp.route_mode and emp.route_mode != ROUTE_MODE_GLOBAL and emp.route_mode in ROUTE_MODE_LABELS:
            return emp.route_mode
        return self.route_mode

    def _build_itinerary(self, emp: Employee) -> Tuple[List[Tuple[int, int]], bool]:
        """
        Construye el itinerario según el modo de ruta efectivo del empleado (propio o global):
        - dest_priority : [Origen, Destino] (ignora paradas)
        - stops_first   : [Origen, Parada 1, ..., Parada N, Destino]
        - round_trip    : [Origen, Parada 1, ..., Parada N, Destino, Origen]
        """
        active_mode = self._resolve_employee_route_mode(emp)
        if active_mode == ROUTE_MODE_DEST_PRIORITY:
            return [emp.origin, emp.destination], False

        # Limpiar duplicados consecutivos accidentales en paradas
        clean_wps: List[Tuple[int, int]] = []
        for wp in emp.waypoints:
            if not clean_wps or clean_wps[-1] != wp:
                clean_wps.append(wp)

        if self.optimize_waypoint_order and len(clean_wps) > 1:
            itinerary = self._optimize_itinerary(emp.origin, clean_wps, emp.destination)
        else:
            itinerary = [emp.origin] + clean_wps + [emp.destination]

        if active_mode == ROUTE_MODE_ROUND_TRIP:
            return itinerary + [emp.origin], True
        return itinerary, False

    def execute(self) -> SimulationResult:
        reserved_spacetime: Set[Tuple[int, int, int]] = set()
        reserved_edges: Set[Tuple[int, int, int, int, int]] = set()
        blocked_route_cells: Set[Tuple[int, int]] = set()
        origin_next_free_t: Dict[Tuple[int, int], int] = {}

        algo_meta = ALGORITHM_METADATA.get(self.algorithm, ALGORITHM_METADATA[DEFAULT_ALGORITHM])
        all_explored: Set[Tuple[int, int]] = set()

        routes_found = 0
        total_distance_m = 0.0
        total_steps = 0
        total_nodes_expanded = 0
        total_nodes_generated = 0
        peak_frontier = 0
        total_compute_ms = 0.0
        completion_times: List[float] = []

        # Planificar primero agentes con mayor prioridad (1=Alta -> 3=Baja) y menor retraso de salida
        ordered_employees = sorted(
            self.employees,
            key=lambda e: (e.priority, e.start_delay_steps, e.emp_id),
        )

        for emp in ordered_employees:
            emp.reset_results()
            emp.algorithm_used = self.algorithm

            # Salida escalonada automática cuando varios empleados comparten el mismo origen
            start_t = max(0, emp.start_delay_steps)
            if self.avoid_collisions:
                start_t = max(start_t, origin_next_free_t.get(emp.origin, 0))
                while (emp.origin[0], emp.origin[1], start_t) in reserved_spacetime:
                    start_t += 1
                origin_next_free_t[emp.origin] = start_t + 1
            emp.effective_start_step = start_t

            itinerary, has_return_leg = self._build_itinerary(emp)
            emp.effective_itinerary = list(itinerary)

            combined_path: List[Tuple[int, int]] = []
            current_t = start_t
            route_broken = False
            last_seg_idx = len(itinerary) - 2

            for i in range(len(itinerary) - 1):
                seg_start = itinerary[i]
                seg_goal = itinerary[i + 1]

                if has_return_leg and i == last_seg_idx and combined_path:
                    emp.return_leg_start_idx = len(combined_path) - 1

                cfg = SearchConfig(
                    algorithm=self.algorithm,
                    heuristic=self.heuristic,
                    allow_diagonals=self.allow_diagonals,
                    clearance=emp.clearance_cells,
                    avoid_employee_collisions=self.avoid_collisions,
                    disallow_same_route=self.disallow_same_route,
                    start_time_step=current_t,
                )

                seg_res = MultiAgentPathfinder.search(
                    grid=self.grid,
                    start=seg_start,
                    goal=seg_goal,
                    config=cfg,
                    reserved_spacetime=reserved_spacetime,
                    reserved_edges=reserved_edges,
                    blocked_route_cells=blocked_route_cells,
                )

                emp.nodes_expanded += seg_res.nodes_expanded
                emp.nodes_generated += seg_res.nodes_generated
                emp.max_frontier_size = max(emp.max_frontier_size, seg_res.max_frontier_size)
                emp.compute_time_ms = round(emp.compute_time_ms + seg_res.compute_time_ms, 3)
                emp.explored_cells.update(seg_res.explored_cells)
                all_explored.update(seg_res.explored_cells)

                if not seg_res.found or not seg_res.path:
                    route_broken = True
                    break

                if i == 0:
                    combined_path.extend(seg_res.path)
                else:
                    combined_path.extend(seg_res.path[1:])

                current_t = start_t + len(combined_path) - 1

            emp.route_found = not route_broken and bool(combined_path)
            emp.path = combined_path if emp.route_found else []
            self._calculate_real_timestamps_and_distance(emp)

            total_nodes_expanded += emp.nodes_expanded
            total_nodes_generated += emp.nodes_generated
            peak_frontier = max(peak_frontier, emp.max_frontier_size)
            total_compute_ms += emp.compute_time_ms

            if emp.route_found:
                routes_found += 1
                total_distance_m += emp.path_distance_m
                total_steps += max(0, len(emp.path) - 1)
                if emp.timestamps:
                    completion_times.append(emp.timestamps[-1])

                special_nodes = set(itinerary)
                for t_idx, (r, c) in enumerate(emp.path):
                    t_abs = start_t + t_idx
                    reserved_spacetime.add((r, c, t_abs))
                    if t_idx > 0:
                        prev_r, prev_c = emp.path[t_idx - 1]
                        reserved_edges.add((prev_r, prev_c, r, c, t_abs))
                    if (r, c) not in special_nodes:
                        blocked_route_cells.add((r, c))

        makespan = max(completion_times, default=0.0)
        avg_time = round(sum(completion_times) / len(completion_times), 2) if completion_times else 0.0

        result = SimulationResult(
            algorithm_id=self.algorithm,
            algorithm_name=algo_meta["name"],
            employees=list(self.employees),
            routes_found=routes_found,
            total_employees=len(self.employees),
            total_distance_m=round(total_distance_m, 2),
            total_steps=total_steps,
            makespan_sec=round(makespan, 2),
            avg_time_sec=avg_time,
            total_nodes_expanded=total_nodes_expanded,
            total_nodes_generated=total_nodes_generated,
            peak_frontier_size=peak_frontier,
            total_compute_ms=round(total_compute_ms, 3),
            all_explored_cells=all_explored,
        )
        self.last_result = result
        result.report_text = self.generate_text_report()
        return result

    def run_simulation(self) -> str:
        return self.execute().report_text

    def compare_algorithms(
        self,
        algorithms: List[str],
    ) -> Tuple[List[SimulationResult], str]:
        """
        Ejecuta el mismo escenario (mapa, reglas, empleados y paquetes) bajo múltiples
        algoritmos de búsqueda para comparar su eficiencia con total objetividad.
        """
        results: List[SimulationResult] = []
        for algo_id in algorithms:
            if algo_id not in ALGORITHM_METADATA:
                continue
            sub_grid = self.grid.clone()
            sub_engine = SimulationEngine(sub_grid)
            sub_engine.avoid_collisions = self.avoid_collisions
            sub_engine.disallow_same_route = self.disallow_same_route
            sub_engine.algorithm = algo_id
            sub_engine.heuristic = self.heuristic
            sub_engine.allow_diagonals = self.allow_diagonals
            sub_engine.optimize_waypoint_order = self.optimize_waypoint_order
            sub_engine.route_mode = self.route_mode

            for emp in self.employees:
                sub_engine.add_employee(emp.clone())

            results.append(sub_engine.execute())

        report = self.format_comparison_report(results)
        return results, report

    @staticmethod
    def format_comparison_report(results: List[SimulationResult]) -> str:
        lines = []
        lines.append("=" * 94)
        lines.append("   COMPARATIVA DE EFICIENCIA DE ALGORITMOS DE BÚSQUEDA DE RUTAS")
        lines.append("=" * 94)
        if not results:
            lines.append("  No se ejecutaron algoritmos para comparar.")
            return "\n".join(lines)

        header = (
            f"  {'Algoritmo':<26} | {'Rutas':>6} | {'Dist (m)':>9} | "
            f"{'Tiempo(s)':>9} | {'Nodos Exp.':>10} | {'Frontera':>8} | {'Cómputo(ms)':>11}"
        )
        lines.append(header)
        lines.append("-" * 94)

        for r in results:
            short = ALGORITHM_METADATA.get(r.algorithm_id, {}).get("name", r.algorithm_id)[:26]
            routes_str = f"{r.routes_found}/{r.total_employees}"
            dist_str = f"{r.total_distance_m:.2f}" if r.routes_found > 0 else "N/A"
            time_str = f"{r.makespan_sec:.2f}" if r.routes_found > 0 else "N/A"
            lines.append(
                f"  {short:<26} | {routes_str:>6} | {dist_str:>9} | "
                f"{time_str:>9} | {r.total_nodes_expanded:>10,} | "
                f"{r.peak_frontier_size:>8,} | {r.total_compute_ms:>11.3f}"
            )

        lines.append("-" * 94)
        valid = [r for r in results if r.routes_found == r.total_employees and r.total_employees > 0]
        if valid:
            best_dist = min(valid, key=lambda x: x.total_distance_m)
            best_nodes = min(valid, key=lambda x: x.total_nodes_expanded)
            best_speed = min(valid, key=lambda x: x.total_compute_ms)
            lines.append(f"  * Ruta más corta      : {best_dist.algorithm_name} ({best_dist.total_distance_m:.2f} m)")
            lines.append(f"  * Menor exploración   : {best_nodes.algorithm_name} ({best_nodes.total_nodes_expanded:,} nodos)")
            lines.append(f"  * Cómputo más rápido  : {best_speed.algorithm_name} ({best_speed.total_compute_ms:.3f} ms)")
        lines.append("=" * 94)
        return "\n".join(lines)

    def _calculate_real_timestamps_and_distance(self, emp: Employee) -> None:
        emp.timestamps = []
        emp.path_distance_m = 0.0
        if not emp.path:
            return

        step_unit_s = self.grid.cell_size_m / emp.effective_speed
        current_time = emp.effective_start_step * step_unit_s
        total_dist_m = 0.0
        emp.timestamps.append(round(current_time, 2))

        pending_wps = set(emp.waypoints) if emp.waypoint_dwell_s > 0 else set()
        for i in range(1, len(emp.path)):
            r1, c1 = emp.path[i - 1]
            r2, c2 = emp.path[i]
            dist_cells = math.hypot(r2 - r1, c2 - c1)

            if dist_cells == 0:
                step_time = step_unit_s
            else:
                dist_meters = dist_cells * self.grid.cell_size_m
                total_dist_m += dist_meters
                step_time = dist_meters / emp.effective_speed

            current_time += step_time
            if (r2, c2) in pending_wps:
                current_time += emp.waypoint_dwell_s
                pending_wps.remove((r2, c2))
            emp.timestamps.append(round(current_time, 2))

        emp.path_distance_m = round(total_dist_m, 2)

    def generate_text_report(self) -> str:
        algo_meta = ALGORITHM_METADATA.get(self.algorithm, ALGORITHM_METADATA[DEFAULT_ALGORITHM])
        heur_label = HEURISTIC_LABELS.get(self.heuristic, self.heuristic)
        route_label = ROUTE_MODE_LABELS.get(self.route_mode, self.route_mode)
        mov_label = "8 direcciones (con diagonales)" if self.allow_diagonals else "4 direcciones (ortogonal)"

        lines = []
        lines.append("=" * 80)
        lines.append("   REPORTE DE SIMULACIÓN IA - OPTIMIZACIÓN MODULAR DE RUTAS EN ALMACÉN")
        lines.append("=" * 80)

        lines.append("\n[1] PARÁMETROS DEL ESPACIO Y CUADRÍCULA:")
        lines.append(f"  - Dimensiones reales             : {self.grid.real_width_m}m (Ancho) x {self.grid.real_length_m}m (Largo)")
        lines.append(f"  - Tamaño por celda               : {self.grid.cell_size_m}m x {self.grid.cell_size_m}m")
        lines.append(f"  - Resolución de la matriz        : {self.grid.rows} filas x {self.grid.cols} columnas ({self.grid.rows * self.grid.cols:,} celdas)")
        if self.grid.source_image_size:
            iw, ih = self.grid.source_image_size
            lines.append(f"  - Imagen origen                  : {iw}x{ih} px (proporción {round(iw / max(1, ih), 2)}:1)")
        lines.append(f"  - Obstáculos / Zona libre        : {self.grid.obstacle_percentage}% obstáculos ({self.grid.walkable_count:,} celdas transitables)")

        lines.append("\n[2] MODELO DE BÚSQUEDA Y REGLAS DE NAVEGACIÓN:")
        lines.append(f"  - Algoritmo seleccionado         : {algo_meta['name']}")
        if algo_meta.get("uses_heuristic"):
            lines.append(f"  - Heurística                     : {heur_label}")
        lines.append(f"  - Conectividad de movimiento     : {mov_label}")
        lines.append(f"  - Modo de ruta                   : {route_label}")
        lines.append(f"  - Evitar colisión entre agentes  : {'ACTIVADO' if self.avoid_collisions else 'DESACTIVADO'}")
        lines.append(f"  - Prohibir repetir la misma ruta : {'ACTIVADO' if self.disallow_same_route else 'DESACTIVADO'}")
        lines.append(f"  - Optimizar orden de paradas     : {'ACTIVADO' if self.optimize_waypoint_order else 'DESACTIVADO'}")

        if self.last_result:
            r = self.last_result
            lines.append("\n[3] RESUMEN DE EFICIENCIA DEL ALGORITMO:")
            lines.append(f"  - Rutas resueltas                : {r.routes_found} / {r.total_employees}")
            lines.append(f"  - Distancia total acumulada      : {r.total_distance_m:.2f} m ({r.total_steps} pasos)")
            lines.append(f"  - Tiempo total (Makespan)        : {r.makespan_sec:.2f} s (Promedio: {r.avg_time_sec:.2f} s)")
            lines.append(f"  - Nodos expandidos / generados   : {r.total_nodes_expanded:,} / {r.total_nodes_generated:,}")
            lines.append(f"  - Frontera máxima (memoria)      : {r.peak_frontier_size:,} estados")
            lines.append(f"  - Tiempo de cómputo total        : {r.total_compute_ms:.3f} ms")

        lines.append("\n[4] MAPA DISCRETIZADO (# = Obstáculo, O = Origen, P = Parada, D = Meta):")
        lines.append(self._render_ascii_map())

        lines.append("\n[5] DETALLE DE AGENTES, CARGA, PICKING LIST Y RUTAS:")
        for emp in self.employees:
            lines.append("-" * 80)
            prio_lbl = PRIORITY_LABELS.get(emp.priority, str(emp.priority))
            emp_mode_lbl = ROUTE_MODE_LABELS.get(self._resolve_employee_route_mode(emp), self.route_mode)
            lines.append(f"  AGENTE #{emp.emp_id}: {emp.name}  [Prioridad: {prio_lbl} | Modo: {emp_mode_lbl}]")
            itin = emp.effective_itinerary or emp.full_itinerary
            itinerary_str = " -> ".join(str(pt) for pt in itin)
            lines.append(f"  - Secuencia de Visita     : {itinerary_str} ({len(emp.waypoints)} paradas intermedias)")
            if emp.effective_start_step > 0 or emp.waypoint_dwell_s > 0:
                lines.append(
                    f"  - Desfase Salida / Parada : Paso inicial t={emp.effective_start_step} | "
                    f"Tiempo en parada: {emp.waypoint_dwell_s} s"
                )
            lines.append(f"  - Velocidad Base / Real   : {emp.base_speed} m/s -> {emp.effective_speed} m/s")
            lines.append(f"  - Carga ({len(emp.packages)} paq.)         : {emp.total_weight} kg | {emp.total_volume} m³ | Radio: {emp.effective_radius_m} m (Margen: {emp.clearance_cells} celdas)")
            if emp.packages:
                for p in emp.packages:
                    lines.append(f"      * {p.name}: {p.width}x{p.length}x{p.height} m (Vol: {p.volume} m³) | {p.weight} kg")

            lines.append(
                f"  - Eficiencia Búsqueda     : {emp.nodes_expanded:,} nodos expandidos | "
                f"Frontera máx: {emp.max_frontier_size:,} | Cómputo: {emp.compute_time_ms:.3f} ms"
            )

            if emp.route_found and emp.path:
                lines.append(f"  - Distancia / Tiempo      : {emp.path_distance_m:.2f} m ({len(emp.path)} nodos) | {emp.timestamps[-1]} s")
                if len(emp.path) <= 45:
                    formatted_path = " -> ".join([f"{coord}[{t}s]" for coord, t in zip(emp.path, emp.timestamps)])
                else:
                    head = " -> ".join([f"{coord}[{t}s]" for coord, t in zip(emp.path[:18], emp.timestamps[:18])])
                    tail = " -> ".join([f"{coord}[{t}s]" for coord, t in zip(emp.path[-10:], emp.timestamps[-10:])])
                    formatted_path = f"{head} -> ... ({len(emp.path) - 28} nodos) ... -> {tail}"
                lines.append(f"  - Ruta Paso a Paso        : {formatted_path}")
            else:
                lines.append("  - ESTADO DE RUTA          : ¡RUTA BLOQUEADA! Alguna parada o meta es inaccesible.")

        lines.append("=" * 80)
        return "\n".join(lines)

    def _render_ascii_map(self) -> str:
        symbols = {0: ".", 1: "#", 2: "X", 3: "O", 4: "D", 5: "P"}
        max_rows, max_cols = 36, 60
        if self.grid.rows <= max_rows and self.grid.cols <= max_cols:
            canvas = [
                [symbols.get(int(self.grid.grid[r, c]), ".") for c in range(self.grid.cols)]
                for r in range(self.grid.rows)
            ]
            for emp in self.employees:
                for r, c in emp.path:
                    if canvas[r][c] == ".":
                        canvas[r][c] = str(emp.emp_id % 10)
            return "\n".join(["    " + " ".join(row) for row in canvas])

        # Vista resumida escalada para matrices grandes
        step_r = max(1, math.ceil(self.grid.rows / max_rows))
        step_c = max(1, math.ceil(self.grid.cols / max_cols))
        out_rows = []
        out_rows.append(
            f"    [Vista ASCII resumida 1:{step_r}x{step_c} de matriz {self.grid.rows}x{self.grid.cols}]"
        )
        path_lookup = {}
        for emp in self.employees:
            for r, c in emp.path:
                path_lookup[(r // step_r, c // step_c)] = str(emp.emp_id % 10)

        for r in range(0, self.grid.rows, step_r):
            row_chars = []
            for c in range(0, self.grid.cols, step_c):
                block = self.grid.grid[r:r + step_r, c:c + step_c]
                if 3 in block:
                    ch = "O"
                elif 4 in block:
                    ch = "D"
                elif 5 in block:
                    ch = "P"
                elif (r // step_r, c // step_c) in path_lookup:
                    ch = path_lookup[(r // step_r, c // step_c)]
                elif 1 in block or 2 in block:
                    ch = "#"
                else:
                    ch = "."
                row_chars.append(ch)
            out_rows.append("    " + "".join(row_chars))
        return "\n".join(out_rows)