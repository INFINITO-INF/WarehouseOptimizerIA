# ui/sidebar_employees.py
from typing import Callable, List, Tuple

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from models.employee import Employee
from models.package import Package
from models.warehouse_grid import WarehouseGrid


class AddPackageDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Agregar Paquete a Empleado")
        self.setFixedWidth(340)
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        form = QFormLayout()
        form.setSpacing(10)

        self.input_name = QLineEdit("Caja Estándar")

        self.spin_width = QDoubleSpinBox()
        self.spin_width.setRange(0.1, 3.0)
        self.spin_width.setSingleStep(0.1)
        self.spin_width.setValue(0.5)
        self.spin_width.setSuffix(" m")

        self.spin_length = QDoubleSpinBox()
        self.spin_length.setRange(0.1, 3.0)
        self.spin_length.setSingleStep(0.1)
        self.spin_length.setValue(0.4)
        self.spin_length.setSuffix(" m")

        self.spin_height = QDoubleSpinBox()
        self.spin_height.setRange(0.1, 3.0)
        self.spin_height.setSingleStep(0.1)
        self.spin_height.setValue(0.4)
        self.spin_height.setSuffix(" m")

        self.spin_weight = QDoubleSpinBox()
        self.spin_weight.setRange(0.1, 150.0)
        self.spin_weight.setSingleStep(1.0)
        self.spin_weight.setValue(8.0)
        self.spin_weight.setSuffix(" kg")

        form.addRow("Descripción:", self.input_name)
        form.addRow("Ancho (X):", self.spin_width)
        form.addRow("Largo (Y):", self.spin_length)
        form.addRow("Alto (Z):", self.spin_height)
        form.addRow("Peso:", self.spin_weight)

        layout.addLayout(form)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def get_package(self) -> Package:
        return Package(
            name=self.input_name.text().strip() or "Paquete",
            width=self.spin_width.value(),
            length=self.spin_length.value(),
            height=self.spin_height.value(),
            weight=self.spin_weight.value(),
        )


class SidebarEmployeesWidget(QWidget):
    def __init__(self, on_employees_changed: Callable, on_open_manager: Callable = None, parent=None):
        super().__init__(parent)
        self.setFixedWidth(375)
        self.on_employees_changed = on_employees_changed
        self.on_open_manager = on_open_manager
        self.employees: List[Employee] = []
        self.draft_packages: List[Package] = []
        self.draft_waypoints: List[Tuple[int, int]] = []
        self.available_waypoints: List[Tuple[int, int]] = []
        self._next_id = 1
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.setSpacing(8)

        self.btn_open_manager = QPushButton("👥 Gestor Modular de Empleados y Orígenes...")
        self.btn_open_manager.setObjectName("AccentButton")
        self.btn_open_manager.setMinimumHeight(34)
        self.btn_open_manager.setToolTip(
            "Abre la interfaz completa para asignar múltiples empleados a múltiples orígenes, "
            "destinos, paradas, prioridades y escenarios rápidos."
        )
        if self.on_open_manager is not None:
            self.btn_open_manager.clicked.connect(self.on_open_manager)
        layout.addWidget(self.btn_open_manager)

        group_new = QGroupBox("AGREGAR AGENTE RÁPIDO")
        form_layout = QVBoxLayout(group_new)
        form_layout.setSpacing(6)

        form = QFormLayout()
        form.setSpacing(6)

        self.input_emp_name = QLineEdit("Operador 1")

        self.spin_speed = QDoubleSpinBox()
        self.spin_speed.setRange(0.3, 6.0)
        self.spin_speed.setSingleStep(0.1)
        self.spin_speed.setValue(1.5)
        self.spin_speed.setSuffix(" m/s")

        self.combo_origin = QComboBox()
        self.combo_dest = QComboBox()

        form.addRow("Identificador:", self.input_emp_name)
        form.addRow("Velocidad Base:", self.spin_speed)
        form.addRow("Punto Origen:", self.combo_origin)
        form.addRow("Destino Final:", self.combo_dest)
        form_layout.addLayout(form)

        # Sub-sección: Paradas Intermedias (Picking List)
        wp_header = QHBoxLayout()
        wp_label = QLabel("Paradas Intermedias (doble clic quita):")
        wp_label.setStyleSheet("color: #94A3B8; font-size: 11px;")
        self.lbl_wp_count = QLabel("0 en lista")
        self.lbl_wp_count.setStyleSheet("color: #A78BFA; font-size: 11px; font-weight: bold;")
        wp_header.addWidget(wp_label)
        wp_header.addStretch()
        wp_header.addWidget(self.lbl_wp_count)
        form_layout.addLayout(wp_header)

        wp_row = QHBoxLayout()
        wp_row.setSpacing(4)
        self.combo_waypoint = QComboBox()
        self.btn_add_wp = QPushButton("+ Parada")
        self.btn_add_wp.setFixedWidth(72)
        self.btn_add_wp.setToolTip("Agrega la parada seleccionada a la lista y avanza a la siguiente.")
        self.btn_add_wp.clicked.connect(self.add_draft_waypoint)

        self.btn_add_all_wps = QPushButton("+ Todas")
        self.btn_add_all_wps.setFixedWidth(64)
        self.btn_add_all_wps.setToolTip("Agrega todas las paradas violetas del mapa a la lista.")
        self.btn_add_all_wps.clicked.connect(self.add_all_map_waypoints)

        self.btn_clear_wp = QPushButton("Limpiar")
        self.btn_clear_wp.setFixedWidth(58)
        self.btn_clear_wp.clicked.connect(self.clear_draft_waypoints)

        wp_row.addWidget(self.combo_waypoint, 1)
        wp_row.addWidget(self.btn_add_wp)
        wp_row.addWidget(self.btn_add_all_wps)
        wp_row.addWidget(self.btn_clear_wp)
        form_layout.addLayout(wp_row)

        self.list_draft_wps = QListWidget()
        self.list_draft_wps.setFixedHeight(58)
        self.list_draft_wps.setToolTip("Haz doble clic en una parada para eliminarla de la lista.")
        self.list_draft_wps.itemDoubleClicked.connect(self._remove_draft_waypoint_item)
        form_layout.addWidget(self.list_draft_wps)

        # Sub-sección: Paquetes
        pkg_header = QHBoxLayout()
        pkg_label = QLabel("Paquetes asignados:")
        pkg_label.setStyleSheet("color: #94A3B8; font-size: 11px;")
        self.btn_add_pkg = QPushButton("+ Paquete")
        self.btn_add_pkg.clicked.connect(self.open_add_package_dialog)
        self.btn_clear_pkgs = QPushButton("Limpiar")
        self.btn_clear_pkgs.setFixedWidth(58)
        self.btn_clear_pkgs.clicked.connect(self.clear_draft_packages)
        pkg_header.addWidget(pkg_label)
        pkg_header.addStretch()
        pkg_header.addWidget(self.btn_add_pkg)
        pkg_header.addWidget(self.btn_clear_pkgs)
        form_layout.addLayout(pkg_header)

        self.list_draft_pkgs = QListWidget()
        self.list_draft_pkgs.setFixedHeight(50)
        form_layout.addWidget(self.list_draft_pkgs)

        emp_action_row = QHBoxLayout()
        emp_action_row.setSpacing(6)
        self.btn_add_emp = QPushButton("+ Agregar empleado")
        self.btn_add_emp.setObjectName("PrimaryButton")
        self.btn_add_emp.setMinimumHeight(32)
        self.btn_add_emp.clicked.connect(lambda: self.create_employee(auto_include_all_waypoints=False))

        self.btn_update_emp = QPushButton("Actualizar selec.")
        self.btn_update_emp.setMinimumHeight(32)
        self.btn_update_emp.setToolTip(
            "Actualiza el empleado seleccionado abajo con el origen, destino, paradas y velocidad actuales."
        )
        self.btn_update_emp.clicked.connect(self.update_selected_employee)

        emp_action_row.addWidget(self.btn_add_emp, 3)
        emp_action_row.addWidget(self.btn_update_emp, 2)
        form_layout.addLayout(emp_action_row)

        # Grupo 2: Lista de Empleados Activos
        group_active = QGroupBox("EMPLEADOS ACTIVOS EN SIMULACIÓN")
        active_layout = QVBoxLayout(group_active)
        active_layout.setSpacing(6)

        self.list_employees = QListWidget()
        self.list_employees.setToolTip("Haz doble clic en un empleado para cargar sus datos en el formulario.")
        self.list_employees.itemDoubleClicked.connect(self._load_selected_employee_to_form)
        active_layout.addWidget(self.list_employees)

        btn_row = QHBoxLayout()
        self.btn_sync_wps = QPushButton("Asignar todas las paradas")
        self.btn_sync_wps.setToolTip("Asigna todas las paradas violetas del mapa al empleado seleccionado (o a todos si no hay selección).")
        self.btn_sync_wps.clicked.connect(self.assign_all_map_waypoints_to_active)
        self.btn_remove_emp = QPushButton("Eliminar")
        self.btn_remove_emp.clicked.connect(self.remove_selected_employee)
        self.btn_clear_emps = QPushButton("Vaciar")
        self.btn_clear_emps.clicked.connect(self.clear_all_employees)
        btn_row.addWidget(self.btn_sync_wps, 2)
        btn_row.addWidget(self.btn_remove_emp, 1)
        btn_row.addWidget(self.btn_clear_emps, 1)
        active_layout.addLayout(btn_row)

        layout.addWidget(group_new)
        layout.addWidget(group_active, 1)

    def update_endpoints(
        self,
        origins: List[Tuple[int, int]],
        destinations: List[Tuple[int, int]],
        waypoints: List[Tuple[int, int]],
    ):
        self.available_waypoints = list(waypoints)
        curr_orig = self.combo_origin.currentData()
        curr_dest = self.combo_dest.currentData()
        curr_wp = self.combo_waypoint.currentData()

        self.combo_origin.clear()
        for idx, (r, c) in enumerate(origins, start=1):
            self.combo_origin.addItem(f"O{idx} ({r}, {c})", (r, c))

        self.combo_dest.clear()
        for idx, (r, c) in enumerate(destinations, start=1):
            self.combo_dest.addItem(f"D{idx} ({r}, {c})", (r, c))

        self.combo_waypoint.clear()
        for idx, (r, c) in enumerate(waypoints, start=1):
            self.combo_waypoint.addItem(f"P{idx} ({r}, {c})", (r, c))

        if curr_orig in origins:
            self.combo_origin.setCurrentIndex(origins.index(curr_orig))
        if curr_dest in destinations:
            self.combo_dest.setCurrentIndex(destinations.index(curr_dest))
        if curr_wp in waypoints:
            self.combo_waypoint.setCurrentIndex(waypoints.index(curr_wp))

        # Limpiar paradas borradas del mapa en la lista borrador
        filtered = [wp for wp in self.draft_waypoints if wp in waypoints]
        if len(filtered) != len(self.draft_waypoints):
            self.draft_waypoints = filtered
            self._refresh_draft_waypoints_list()

    def validate_against_grid(self, grid: WarehouseGrid) -> None:
        """Elimina empleados cuyas coordenadas quedaron fuera de límites o sobre obstáculos tras cambiar el mapa."""
        valid: List[Employee] = []
        for emp in self.employees:
            if not grid.in_bounds(*emp.origin) or grid.is_obstacle(*emp.origin):
                continue
            if not grid.in_bounds(*emp.destination) or grid.is_obstacle(*emp.destination):
                continue
            emp.waypoints = [wp for wp in emp.waypoints if grid.in_bounds(*wp) and not grid.is_obstacle(*wp)]
            emp.reset_results()
            valid.append(emp)

        if len(valid) != len(self.employees):
            self.employees = valid
            self._next_id = max((e.emp_id for e in self.employees), default=0) + 1
            self.input_emp_name.setText(f"Operador {self._next_id}")
            self.clear_draft_waypoints()
        self._refresh_employee_list()

    def set_employees(self, employees: List[Employee]) -> None:
        self.employees = list(employees)
        self._next_id = max((e.emp_id for e in self.employees), default=0) + 1
        self.input_emp_name.setText(f"Operador {self._next_id}")
        self._refresh_employee_list()

    def _refresh_draft_waypoints_list(self):
        self.list_draft_wps.clear()
        for idx, wp in enumerate(self.draft_waypoints, start=1):
            self.list_draft_wps.addItem(f"Parada #{idx}: Celda {wp}")
        self.lbl_wp_count.setText(f"{len(self.draft_waypoints)} en lista")

    def add_draft_waypoint(self):
        wp = self.combo_waypoint.currentData()
        if wp is None:
            QMessageBox.information(
                self,
                "Sin paradas en el mapa",
                "Selecciona el pincel 'Parada' en la barra superior "
                "y haz clic en la cuadrícula para marcar puntos de recogida.",
            )
            return
        if self.draft_waypoints and self.draft_waypoints[-1] == wp:
            # Evitar duplicar exactamente la misma parada consecutiva
            self._advance_waypoint_combo()
            return

        self.draft_waypoints.append(wp)
        self._refresh_draft_waypoints_list()
        self._advance_waypoint_combo()

    def _advance_waypoint_combo(self):
        """Avanza automáticamente el selector a la siguiente parada no agregada aún."""
        count = self.combo_waypoint.count()
        if count <= 1:
            return
        curr = self.combo_waypoint.currentIndex()
        for offset in range(1, count + 1):
            idx = (curr + offset) % count
            if self.combo_waypoint.itemData(idx) not in self.draft_waypoints:
                self.combo_waypoint.setCurrentIndex(idx)
                return
        self.combo_waypoint.setCurrentIndex((curr + 1) % count)

    def add_all_map_waypoints(self):
        if not self.available_waypoints:
            QMessageBox.information(
                self,
                "Sin paradas en el mapa",
                "Primero pinta paradas violetas sobre la cuadrícula.",
            )
            return
        added = 0
        for wp in self.available_waypoints:
            if wp not in self.draft_waypoints:
                self.draft_waypoints.append(wp)
                added += 1
        if added > 0:
            self._refresh_draft_waypoints_list()

    def _remove_draft_waypoint_item(self, item):
        row = self.list_draft_wps.row(item)
        if 0 <= row < len(self.draft_waypoints):
            self.draft_waypoints.pop(row)
            self._refresh_draft_waypoints_list()

    def clear_draft_waypoints(self):
        self.draft_waypoints.clear()
        self._refresh_draft_waypoints_list()

    def open_add_package_dialog(self):
        dlg = AddPackageDialog(self)
        if dlg.exec() == QDialog.Accepted:
            pkg = dlg.get_package()
            self.draft_packages.append(pkg)
            self.list_draft_pkgs.addItem(
                f"{pkg.name} ({pkg.width}x{pkg.length}x{pkg.height}m | {pkg.weight}kg)"
            )

    def clear_draft_packages(self):
        self.draft_packages.clear()
        self.list_draft_pkgs.clear()

    def create_employee(self, auto_include_all_waypoints: bool = False):
        origin = self.combo_origin.currentData()
        destination = self.combo_dest.currentData()

        if origin is None or destination is None:
            QMessageBox.warning(
                self,
                "Faltan puntos en el mapa",
                "Señala al menos un Punto de Origen (Verde) y un Punto de Destino (Azul) en la cuadrícula.",
            )
            return

        wps = list(self.draft_waypoints)
        if auto_include_all_waypoints and not wps and self.available_waypoints:
            wps = list(self.available_waypoints)

        name = self.input_emp_name.text().strip() or f"Operador {self._next_id}"
        emp = Employee(
            emp_id=self._next_id,
            name=name,
            base_speed=self.spin_speed.value(),
            origin=origin,
            destination=destination,
            waypoints=wps,
        )
        for p in self.draft_packages:
            emp.add_package(p)

        self.employees.append(emp)
        self._next_id += 1
        self.input_emp_name.setText(f"Operador {self._next_id}")
        self.clear_draft_packages()
        self.clear_draft_waypoints()
        self._refresh_employee_list()
        self.on_employees_changed()

    def _load_selected_employee_to_form(self, _item=None):
        row = self.list_employees.currentRow()
        if not (0 <= row < len(self.employees)):
            return
        emp = self.employees[row]
        self.input_emp_name.setText(emp.name)
        self.spin_speed.setValue(emp.base_speed)
        idx_o = self.combo_origin.findData(emp.origin)
        if idx_o >= 0:
            self.combo_origin.setCurrentIndex(idx_o)
        idx_d = self.combo_dest.findData(emp.destination)
        if idx_d >= 0:
            self.combo_dest.setCurrentIndex(idx_d)
        self.draft_waypoints = list(emp.waypoints)
        self._refresh_draft_waypoints_list()

    def update_selected_employee(self):
        row = self.list_employees.currentRow()
        if not (0 <= row < len(self.employees)):
            if len(self.employees) == 1:
                row = 0
            else:
                QMessageBox.information(
                    self,
                    "Selecciona un empleado",
                    "Selecciona un empleado en la lista inferior para actualizar sus paradas y parámetros.",
                )
                return

        origin = self.combo_origin.currentData()
        destination = self.combo_dest.currentData()
        if origin is None or destination is None:
            return

        emp = self.employees[row]
        emp.origin = origin
        emp.destination = destination
        emp.base_speed = self.spin_speed.value()
        emp.waypoints = list(self.draft_waypoints)
        if self.draft_packages:
            for p in self.draft_packages:
                emp.add_package(p)
            self.clear_draft_packages()
        emp.reset_results()
        self.clear_draft_waypoints()
        self._refresh_employee_list()
        self.on_employees_changed()

    def assign_all_map_waypoints_to_active(self):
        if not self.employees or not self.available_waypoints:
            return
        row = self.list_employees.currentRow()
        targets = [self.employees[row]] if 0 <= row < len(self.employees) else self.employees
        for emp in targets:
            emp.waypoints = list(self.available_waypoints)
            emp.reset_results()
        self._refresh_employee_list()
        self.on_employees_changed()

    def remove_selected_employee(self):
        row = self.list_employees.currentRow()
        if 0 <= row < len(self.employees):
            self.employees.pop(row)
            self._refresh_employee_list()
            self.on_employees_changed()

    def clear_all_employees(self):
        self.employees.clear()
        self._next_id = 1
        self.input_emp_name.setText("Operador 1")
        self._refresh_employee_list()
        self.on_employees_changed()

    def refresh_metrics(self):
        self._refresh_employee_list()

    def _refresh_employee_list(self):
        self.list_employees.clear()
        for emp in self.employees:
            if emp.waypoints:
                wp_preview = " -> ".join(f"{w}" for w in emp.waypoints[:3])
                if len(emp.waypoints) > 3:
                    wp_preview += f" (+{len(emp.waypoints) - 3})"
                stops_txt = f" | {len(emp.waypoints)} paradas: {wp_preview}"
            else:
                stops_txt = " | Sin paradas"

            route_txt = ""
            if emp.algorithm_used:
                if emp.route_found:
                    route_txt = f" | {emp.path_distance_m:.1f}m ({emp.nodes_expanded} nodos)"
                else:
                    route_txt = " | BLOQUEADA"

            prio_tag = {1: "P-Alta", 2: "P-Norm", 3: "P-Baja"}.get(emp.priority, f"P{emp.priority}")
            delay_tag = f" | t+{emp.effective_start_step}" if emp.effective_start_step > 0 else (
                f" | t+{emp.start_delay_steps}" if emp.start_delay_steps > 0 else ""
            )
            item_text = (
                f"#{emp.emp_id} {emp.name} [{prio_tag}{delay_tag}]: {emp.origin} -> {emp.destination}{stops_txt}\n"
                f"   Vel: {emp.effective_speed} m/s | Paq: {len(emp.packages)} ({emp.total_weight}kg){route_txt}"
            )
            self.list_employees.addItem(item_text)