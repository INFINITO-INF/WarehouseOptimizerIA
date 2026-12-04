# services/scenario_io.py
import csv
import json
import os
from typing import Any, Dict, List, Tuple

from models.employee import Employee
from models.warehouse_grid import WarehouseGrid
from services.simulation_engine import SimulationResult


def save_scenario(
    file_path: str,
    grid: WarehouseGrid,
    employees: List[Employee],
    settings: Dict[str, Any],
) -> None:
    """Guarda un escenario completo (cuadrícula, obstáculos, empleados y configuración) en JSON."""
    parent = os.path.dirname(file_path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    payload = {
        "version": 2,
        "grid": grid.to_dict(),
        "employees": [emp.to_dict() for emp in employees],
        "settings": settings,
    }
    with open(file_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)


def load_scenario(file_path: str) -> Tuple[WarehouseGrid, List[Employee], Dict[str, Any]]:
    """Carga un escenario guardado desde un archivo JSON."""
    with open(file_path, "r", encoding="utf-8") as f:
        payload = json.load(f)

    grid = WarehouseGrid.from_dict(payload["grid"])
    employees = [Employee.from_dict(e) for e in payload.get("employees", [])]
    settings = payload.get("settings", {})
    return grid, employees, settings


def export_comparison_csv(file_path: str, results: List[SimulationResult]) -> None:
    """Exporta los resultados de la comparativa de algoritmos a CSV."""
    parent = os.path.dirname(file_path)
    if parent:
        os.makedirs(parent, exist_ok=True)

    with open(file_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow([
            "Algoritmo_ID",
            "Algoritmo",
            "Rutas_Resueltas",
            "Total_Empleados",
            "Distancia_Total_m",
            "Pasos_Totales",
            "Makespan_s",
            "Tiempo_Promedio_s",
            "Nodos_Expandidos",
            "Nodos_Generados",
            "Frontera_Maxima",
            "Tiempo_Computo_ms",
        ])
        for r in results:
            writer.writerow([
                r.algorithm_id,
                r.algorithm_name,
                r.routes_found,
                r.total_employees,
                r.total_distance_m,
                r.total_steps,
                r.makespan_sec,
                r.avg_time_sec,
                r.total_nodes_expanded,
                r.total_nodes_generated,
                r.peak_frontier_size,
                r.total_compute_ms,
            ])

