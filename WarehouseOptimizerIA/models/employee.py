# models/employee.py
from typing import List, Tuple, Set, Optional, Dict, Any
from models.package import Package
from config.constants import (
    LARGE_LOAD_VOLUME_THRESHOLD,
    MIN_SPEED_RATIO,
    ROUTE_MODE_GLOBAL,
    VOLUME_PENALTY_FACTOR,
    WEIGHT_PENALTY_FACTOR,
)


class Employee:
    def __init__(
        self,
        emp_id: int,
        name: str,
        base_speed: float,
        origin: Tuple[int, int],
        destination: Tuple[int, int],
        waypoints: Optional[List[Tuple[int, int]]] = None,
        base_radius_m: float = 0.35,
        priority: int = 2,
        route_mode: str = ROUTE_MODE_GLOBAL,
        start_delay_steps: int = 0,
        waypoint_dwell_s: float = 0.0,
    ):
        self.emp_id = emp_id
        self.name = name
        self.base_speed = base_speed
        self.origin = origin
        self.destination = destination
        self.waypoints: List[Tuple[int, int]] = list(waypoints) if waypoints else []
        self.base_radius_m = base_radius_m
        self.priority = max(1, min(3, int(priority)))
        self.route_mode = route_mode or ROUTE_MODE_GLOBAL
        self.start_delay_steps = max(0, int(start_delay_steps))
        self.waypoint_dwell_s = max(0.0, float(waypoint_dwell_s))
        self.packages: List[Package] = []

        # Resultados tras calcular ruta
        self.path: List[Tuple[int, int]] = []
        self.timestamps: List[float] = []
        self.explored_cells: Set[Tuple[int, int]] = set()
        self.effective_itinerary: List[Tuple[int, int]] = []
        self.nodes_expanded: int = 0
        self.nodes_generated: int = 0
        self.max_frontier_size: int = 0
        self.compute_time_ms: float = 0.0
        self.path_distance_m: float = 0.0
        self.algorithm_used: str = ""
        self.route_found: bool = False
        self.return_leg_start_idx: Optional[int] = None
        self.effective_start_step: int = 0

    def reset_results(self) -> None:
        self.path = []
        self.timestamps = []
        self.explored_cells = set()
        self.effective_itinerary = []
        self.nodes_expanded = 0
        self.nodes_generated = 0
        self.max_frontier_size = 0
        self.compute_time_ms = 0.0
        self.path_distance_m = 0.0
        self.algorithm_used = ""
        self.route_found = False
        self.return_leg_start_idx = None
        self.effective_start_step = 0

    def add_package(self, package: Package) -> None:
        self.packages.append(package)

    @property
    def full_itinerary(self) -> List[Tuple[int, int]]:
        """Retorna la secuencia completa: [Origen, Parada 1, Parada 2, ..., Destino]."""
        return [self.origin] + self.waypoints + [self.destination]

    @property
    def total_weight(self) -> float:
        return round(sum(p.weight for p in self.packages), 2)

    @property
    def total_volume(self) -> float:
        return round(sum(p.volume for p in self.packages), 4)

    @property
    def effective_speed(self) -> float:
        penalty = (self.total_weight * WEIGHT_PENALTY_FACTOR) + (self.total_volume * VOLUME_PENALTY_FACTOR)
        multiplier = max(MIN_SPEED_RATIO, 1.0 - penalty)
        return round(self.base_speed * multiplier, 3)

    @property
    def effective_radius_m(self) -> float:
        extra_radius = sum(p.footprint_area for p in self.packages) * 0.25
        return round(self.base_radius_m + extra_radius, 3)

    @property
    def clearance_cells(self) -> int:
        return 1 if self.total_volume >= LARGE_LOAD_VOLUME_THRESHOLD else 0

    def clone(self) -> "Employee":
        cloned = Employee(
            emp_id=self.emp_id,
            name=self.name,
            base_speed=self.base_speed,
            origin=self.origin,
            destination=self.destination,
            waypoints=list(self.waypoints),
            base_radius_m=self.base_radius_m,
            priority=self.priority,
            route_mode=self.route_mode,
            start_delay_steps=self.start_delay_steps,
            waypoint_dwell_s=self.waypoint_dwell_s,
        )
        for p in self.packages:
            cloned.add_package(Package(p.name, p.width, p.length, p.height, p.weight))
        return cloned

    def to_dict(self) -> Dict[str, Any]:
        return {
            "emp_id": self.emp_id,
            "name": self.name,
            "base_speed": self.base_speed,
            "origin": list(self.origin),
            "destination": list(self.destination),
            "waypoints": [list(wp) for wp in self.waypoints],
            "base_radius_m": self.base_radius_m,
            "priority": self.priority,
            "route_mode": self.route_mode,
            "start_delay_steps": self.start_delay_steps,
            "waypoint_dwell_s": self.waypoint_dwell_s,
            "packages": [p.to_dict() for p in self.packages],
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Employee":
        emp = cls(
            emp_id=int(data["emp_id"]),
            name=str(data.get("name", f"Operador {data['emp_id']}")),
            base_speed=float(data.get("base_speed", 1.5)),
            origin=(int(data["origin"][0]), int(data["origin"][1])),
            destination=(int(data["destination"][0]), int(data["destination"][1])),
            waypoints=[(int(w[0]), int(w[1])) for w in data.get("waypoints", [])],
            base_radius_m=float(data.get("base_radius_m", 0.35)),
            priority=int(data.get("priority", 2)),
            route_mode=str(data.get("route_mode", ROUTE_MODE_GLOBAL)),
            start_delay_steps=int(data.get("start_delay_steps", 0)),
            waypoint_dwell_s=float(data.get("waypoint_dwell_s", 0.0)),
        )
        for p_data in data.get("packages", []):
            emp.add_package(Package.from_dict(p_data))
        return emp