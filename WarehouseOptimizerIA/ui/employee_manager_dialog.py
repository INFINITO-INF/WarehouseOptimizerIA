# ui/employee_manager_dialog.py
from typing import Dict, List, Optional, Tuple

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from config.constants import (
    EMPLOYEE_ROUTE_MODE_LABELS,
    PRIORITY_LABELS,
    ROUTE_MODE_GLOBAL,
)
from models.employee import Employee
from models.package import Package
from models.warehouse_grid import WarehouseGrid
from ui.sidebar_employees import AddPackageDialog


class EmployeeManagerDialog(QDialog):
    """
    Interfaz modular dedicada para administrar la flota de empleados:
    - Asignación libre de múltiples empleados a múltiples orígenes, destinos y paradas.
    - Configuración de prioridad, modo de ruta individual, retraso de salida y tiempo en parada.
    - Generadores rápidos de escenarios multi-origen / origen compartido / cruce opuesto.
    - Guardado explícito de la flota para ejecutar la simulación.
    """

    def __init__(
        self,
        grid: WarehouseGrid,
        employees: List[Employee],
        parent=None,
    ):
        super().__init__(parent)
        self.setWindowTitle("Gestor Modular de Empleados, Orígenes y Escenarios")
        self.resize(1120, 700)
        self.grid = grid
        # Trabajar sobre copias hasta que el usuario pulse "Guardar Flota"
        self.employees: List[Employee] = [e.clone() for e in employees]
        self._next_id = max((e.emp_id for e in self.employees), default=0) + 1
        self.draft_waypoints: List[Tuple[int, int]] = []
        self.draft_packages: List[Package] = []
        self._editing_row: Optional[int] = None

        self._origin_labels: Dict[Tuple[int, int], str] = {
            pt: f"O{idx}" for idx, pt in enumerate(grid.origins, start=1)
        }
        self._dest_labels: Dict[Tuple[int, int], str] = {
            pt: f"D{idx}" for idx, pt in enumerate(grid.destinations, start=1)
        }
        self._wp_labels: Dict[Tuple[int, int], str] = {
            pt: f"P{idx}" for idx, pt in enumerate(grid.waypoints, start=1)
        }

        self._setup_ui()
        self._populate_point_combos()
        self._refresh_table()
        self._reset_form_for_new()

    def _setup_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        # Cabecera informativa del mapa
        header = QFrame()
        header.setStyleSheet("QFrame { background-color: #151E2E; border: 1px solid #263248; border-radius: 8px; }")
        h_layout = QHBoxLayout(header)
        h_layout.setContentsMargins(12, 8, 12, 8)
        lbl_map_info = QLabel(
            f"Mapa actual ({self.grid.rows}×{self.grid.cols}) — "
            f"Orígenes: {len(self.grid.origins)}  |  "
            f"Paradas: {len(self.grid.waypoints)}  |  "
            f"Destinos: {len(self.grid.destinations)}"
        )
        lbl_map_info.setStyleSheet("color: #38BDF8; font-weight: 700; font-size: 12px; border: none;")
        lbl_tip = QLabel("Asigna uno o varios empleados a cada origen, parada o destino y guarda la flota.")
        lbl_tip.setStyleSheet("color: #94A3B8; font-size: 11px; border: none;")
        h_layout.addWidget(lbl_map_info)
        h_layout.addStretch()
        h_layout.addWidget(lbl_tip)
        root.addWidget(header)

        # Cuerpo de 2 paneles
        body = QHBoxLayout()
        body.setSpacing(12)

        # --- PANEL IZQUIERDO: Editor de empleado ---
        editor_group = QGroupBox("EDITOR DE EMPLEADO Y ASIGNACIÓN MODULAR")
        editor_group.setFixedWidth(410)
        e_layout = QVBoxLayout(editor_group)
        e_layout.setSpacing(8)

        form = QFormLayout()
        form.setSpacing(7)

        self.input_name = QLineEdit()
        self.combo_origin = QComboBox()
        self.combo_dest = QComboBox()

        self.combo_route_mode = QComboBox()
        for r_id, r_label in EMPLOYEE_ROUTE_MODE_LABELS.items():
            self.combo_route_mode.addItem(r_label, r_id)

        self.combo_priority = QComboBox()
        for p_val, p_label in PRIORITY_LABELS.items():
            self.combo_priority.addItem(p_label, p_val)
        self.combo_priority.setCurrentIndex(1)  # Normal

        speed_row = QHBoxLayout()
        self.spin_speed = QDoubleSpinBox()
        self.spin_speed.setRange(0.3, 6.0)
        self.spin_speed.setSingleStep(0.1)
        self.spin_speed.setValue(1.5)
        self.spin_speed.setSuffix(" m/s")

        self.spin_delay = QSpinBox()
        self.spin_delay.setRange(0, 100)
        self.spin_delay.setValue(0)
        self.spin_delay.setSuffix(" pasos")
        self.spin_delay.setToolTip("Retraso inicial manual antes de salir del origen.")

        self.spin_dwell = QDoubleSpinBox()
        self.spin_dwell.setRange(0.0, 60.0)
        self.spin_dwell.setSingleStep(0.5)
        self.spin_dwell.setValue(0.0)
        self.spin_dwell.setSuffix(" s/parada")
        self.spin_dwell.setToolTip("Tiempo detenido recogiendo ítems en cada parada intermedia.")

        speed_row.addWidget(self.spin_speed)
        speed_row.addWidget(self.spin_delay)
        speed_row.addWidget(self.spin_dwell)

        form.addRow("Nombre:", self.input_name)
        form.addRow("Origen:", self.combo_origin)
        form.addRow("Destino:", self.combo_dest)
        form.addRow("Modo de Ruta:", self.combo_route_mode)
        form.addRow("Prioridad:", self.combo_priority)
        form.addRow("Vel / Desfase / Parada:", speed_row)
        e_layout.addLayout(form)

        # Paradas asignadas
        wp_hdr = QHBoxLayout()
        lbl_wp = QLabel("Paradas asignadas (en orden de visita):")
        lbl_wp.setStyleSheet("color: #CBD5E1; font-size: 11px; font-weight: 600;")
        self.lbl_wp_badge = QLabel("0 paradas")
        self.lbl_wp_badge.setStyleSheet("color: #A78BFA; font-size: 11px; font-weight: 700;")
        wp_hdr.addWidget(lbl_wp)
        wp_hdr.addStretch()
        wp_hdr.addWidget(self.lbl_wp_badge)
        e_layout.addLayout(wp_hdr)

        wp_ctrl = QHBoxLayout()
        wp_ctrl.setSpacing(4)
        self.combo_wp = QComboBox()
        btn_add_wp = QPushButton("+ Parada")
        btn_add_wp.setFixedWidth(72)
        btn_add_wp.clicked.connect(self._add_draft_wp)
        btn_all_wp = QPushButton("+ Todas")
        btn_all_wp.setFixedWidth(64)
        btn_all_wp.clicked.connect(self._add_all_wps)
        btn_clr_wp = QPushButton("Limpiar")
        btn_clr_wp.setFixedWidth(60)
        btn_clr_wp.clicked.connect(self._clear_draft_wps)
        wp_ctrl.addWidget(self.combo_wp, 1)
        wp_ctrl.addWidget(btn_add_wp)
        wp_ctrl.addWidget(btn_all_wp)
        wp_ctrl.addWidget(btn_clr_wp)
        e_layout.addLayout(wp_ctrl)

        wp_list_row = QHBoxLayout()
        self.list_wps = QListWidget()
        self.list_wps.setFixedHeight(84)
        self.list_wps.itemDoubleClicked.connect(self._remove_selected_wp)

        wp_order_col = QVBoxLayout()
        wp_order_col.setSpacing(4)
        btn_up = QPushButton("↑")
        btn_up.setFixedWidth(30)
        btn_up.clicked.connect(lambda: self._move_wp(-1))
        btn_down = QPushButton("↓")
        btn_down.setFixedWidth(30)
        btn_down.clicked.connect(lambda: self._move_wp(1))
        btn_del_wp = QPushButton("✕")
        btn_del_wp.setFixedWidth(30)
        btn_del_wp.clicked.connect(self._remove_selected_wp)
        wp_order_col.addWidget(btn_up)
        wp_order_col.addWidget(btn_down)
        wp_order_col.addWidget(btn_del_wp)
        wp_order_col.addStretch()

        wp_list_row.addWidget(self.list_wps, 1)
        wp_list_row.addLayout(wp_order_col)
        e_layout.addLayout(wp_list_row)

        # Paquetes
        pkg_hdr = QHBoxLayout()
        lbl_pkg = QLabel("Paquetes asignados:")
        lbl_pkg.setStyleSheet("color: #CBD5E1; font-size: 11px; font-weight: 600;")
        btn_add_pkg = QPushButton("+ Agregar paquete")
        btn_add_pkg.clicked.connect(self._open_add_package)
        btn_clr_pkg = QPushButton("Limpiar")
        btn_clr_pkg.setFixedWidth(60)
        btn_clr_pkg.clicked.connect(self._clear_draft_pkgs)
        pkg_hdr.addWidget(lbl_pkg)
        pkg_hdr.addStretch()
        pkg_hdr.addWidget(btn_add_pkg)
        pkg_hdr.addWidget(btn_clr_pkg)
        e_layout.addLayout(pkg_hdr)

        self.list_pkgs = QListWidget()
        self.list_pkgs.setFixedHeight(66)
        e_layout.addWidget(self.list_pkgs)

        # Botones de edición
        edit_btns = QHBoxLayout()
        self.btn_add_new = QPushButton("+ Agregar Empleado")
        self.btn_add_new.setObjectName("PrimaryButton")
        self.btn_add_new.setMinimumHeight(34)
        self.btn_add_new.clicked.connect(self._add_new_employee)

        self.btn_apply_edit = QPushButton("Actualizar Seleccionado")
        self.btn_apply_edit.setMinimumHeight(34)
        self.btn_apply_edit.setEnabled(False)
        self.btn_apply_edit.clicked.connect(self._apply_edit_employee)

        edit_btns.addWidget(self.btn_add_new, 1)
        edit_btns.addWidget(self.btn_apply_edit, 1)
        e_layout.addLayout(edit_btns)

        # --- PANEL DERECHO: Escenarios rápidos + Tabla de flota ---
        fleet_group = QGroupBox("FLOTA DE EMPLEADOS Y ESCENARIOS RÁPIDOS")
        f_layout = QVBoxLayout(fleet_group)
        f_layout.setSpacing(8)

        scen_row = QHBoxLayout()
        lbl_scen = QLabel("Escenarios rápidos:")
        lbl_scen.setStyleSheet("color: #94A3B8; font-size: 11px; font-weight: 700;")

        btn_sc_multi = QPushButton("Distribuir por Orígenes")
        btn_sc_multi.setToolTip("Crea 1 empleado por cada Origen del mapa, repartiendo destinos y paradas.")
        btn_sc_multi.clicked.connect(self._generate_scenario_per_origin)

        btn_sc_shared = QPushButton("Mismo Origen (3 Escalonados)")
        btn_sc_shared.setToolTip("Asigna 3 empleados al origen actual con salida escalonada automática.")
        btn_sc_shared.clicked.connect(self._generate_scenario_shared_origin)

        btn_sc_cross = QPushButton("Cruce Opuesto")
        btn_sc_cross.setToolTip("Crea rutas cruzadas entre múltiples orígenes y destinos para probar evasión de choques.")
        btn_sc_cross.clicked.connect(self._generate_scenario_crossing)

        scen_row.addWidget(lbl_scen)
        scen_row.addWidget(btn_sc_multi)
        scen_row.addWidget(btn_sc_shared)
        scen_row.addWidget(btn_sc_cross)
        scen_row.addStretch()
        f_layout.addLayout(scen_row)

        self.table = QTableWidget(0, 9)
        self.table.setHorizontalHeaderLabels([
            "ID", "Nombre", "Origen", "Paradas", "Destino", "Modo Ruta", "Prioridad", "Vel/Desf.", "Carga",
        ])
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.SingleSelection)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        for col in (0, 2, 4, 5, 6, 7, 8):
            self.table.horizontalHeader().setSectionResizeMode(col, QHeaderView.ResizeToContents)
        self.table.setStyleSheet(
            "QTableWidget { background-color: #0B1120; gridline-color: #1E293B; border: 1px solid #263248; border-radius: 6px; }"
            "QTableWidget::item:selected { background-color: #1E3A5F; color: #F8FAFC; }"
            "QHeaderView::section { background-color: #151E2E; color: #CBD5E1; padding: 6px; border: 1px solid #263248; font-weight: bold; }"
        )
        self.table.itemSelectionChanged.connect(self._on_table_selection_changed)
        f_layout.addWidget(self.table, 1)

        tbl_actions = QHBoxLayout()
        btn_dup = QPushButton("Duplicar Seleccionado")
        btn_dup.clicked.connect(self._duplicate_selected)
        btn_del = QPushButton("Eliminar Seleccionado")
        btn_del.clicked.connect(self._delete_selected)
        btn_clear_all = QPushButton("Vaciar Flota")
        btn_clear_all.clicked.connect(self._clear_all_employees)
        tbl_actions.addWidget(btn_dup)
        tbl_actions.addWidget(btn_del)
        tbl_actions.addStretch()
        tbl_actions.addWidget(btn_clear_all)
        f_layout.addLayout(tbl_actions)

        body.addWidget(editor_group)
        body.addWidget(fleet_group, 1)
        root.addLayout(body, 1)

        # Barra inferior Guardar / Cancelar
        footer = QHBoxLayout()
        self.lbl_summary = QLabel("")
        self.lbl_summary.setStyleSheet("color: #94A3B8; font-size: 11px;")

        btn_cancel = QPushButton("Cancelar")
        btn_cancel.setMinimumHeight(36)
        btn_cancel.clicked.connect(self.reject)

        self.btn_save = QPushButton("💾 Guardar Flota y Aplicar al Simulador")
        self.btn_save.setObjectName("PrimaryButton")
        self.btn_save.setMinimumHeight(36)
        self.btn_save.clicked.connect(self.accept)

        footer.addWidget(self.lbl_summary, 1)
        footer.addWidget(btn_cancel)
        footer.addWidget(self.btn_save)
        root.addLayout(footer)

    def _populate_point_combos(self):
        self.combo_origin.clear()
        for pt in self.grid.origins:
            self.combo_origin.addItem(f"{self._origin_labels[pt]} {pt}", pt)

        self.combo_dest.clear()
        for pt in self.grid.destinations:
            self.combo_dest.addItem(f"{self._dest_labels[pt]} {pt}", pt)

        self.combo_wp.clear()
        for pt in self.grid.waypoints:
            self.combo_wp.addItem(f"{self._wp_labels[pt]} {pt}", pt)

    def _reset_form_for_new(self):
        self._editing_row = None
        self.input_name.setText(f"Operador {self._next_id}")
        self.spin_speed.setValue(1.5)
        self.spin_delay.setValue(0)
        self.spin_dwell.setValue(0.0)
        self.combo_priority.setCurrentIndex(1)
        self.combo_route_mode.setCurrentIndex(0)
        self.draft_waypoints = []
        self.draft_packages = []
        self._refresh_wp_list()
        self._refresh_pkg_list()
        self.btn_apply_edit.setEnabled(False)

    def _refresh_wp_list(self):
        self.list_wps.clear()
        for idx, pt in enumerate(self.draft_waypoints, start=1):
            tag = self._wp_labels.get(pt, "P?")
            self.list_wps.addItem(f"#{idx}: {tag} {pt}")
        self.lbl_wp_badge.setText(f"{len(self.draft_waypoints)} paradas")

    def _refresh_pkg_list(self):
        self.list_pkgs.clear()
        for p in self.draft_packages:
            self.list_pkgs.addItem(f"{p.name} ({p.width}×{p.length}×{p.height}m | {p.weight}kg)")

    def _add_draft_wp(self):
        pt = self.combo_wp.currentData()
        if pt is None:
            return
        if not self.draft_waypoints or self.draft_waypoints[-1] != pt:
            self.draft_waypoints.append(pt)
            self._refresh_wp_list()
        # Auto-avanzar al siguiente waypoint
        if self.combo_wp.count() > 1:
            curr = self.combo_wp.currentIndex()
            for offset in range(1, self.combo_wp.count() + 1):
                nxt = (curr + offset) % self.combo_wp.count()
                if self.combo_wp.itemData(nxt) not in self.draft_waypoints:
                    self.combo_wp.setCurrentIndex(nxt)
                    return

    def _add_all_wps(self):
        for pt in self.grid.waypoints:
            if pt not in self.draft_waypoints:
                self.draft_waypoints.append(pt)
        self._refresh_wp_list()

    def _clear_draft_wps(self):
        self.draft_waypoints.clear()
        self._refresh_wp_list()

    def _remove_selected_wp(self, _item=None):
        row = self.list_wps.currentRow()
        if 0 <= row < len(self.draft_waypoints):
            self.draft_waypoints.pop(row)
            self._refresh_wp_list()

    def _move_wp(self, delta: int):
        row = self.list_wps.currentRow()
        target = row + delta
        if 0 <= row < len(self.draft_waypoints) and 0 <= target < len(self.draft_waypoints):
            self.draft_waypoints[row], self.draft_waypoints[target] = (
                self.draft_waypoints[target],
                self.draft_waypoints[row],
            )
            self._refresh_wp_list()
            self.list_wps.setCurrentRow(target)

    def _open_add_package(self):
        dlg = AddPackageDialog(self)
        if dlg.exec() == QDialog.Accepted:
            self.draft_packages.append(dlg.get_package())
            self._refresh_pkg_list()

    def _clear_draft_pkgs(self):
        self.draft_packages.clear()
        self._refresh_pkg_list()

    def _build_employee_from_form(self, emp_id: int) -> Optional[Employee]:
        origin = self.combo_origin.currentData()
        dest = self.combo_dest.currentData()
        if origin is None or dest is None:
            QMessageBox.warning(
                self,
                "Faltan puntos en el mapa",
                "Debe existir al menos un Origen (Verde) y un Destino (Azul) en la cuadrícula.",
            )
            return None

        emp = Employee(
            emp_id=emp_id,
            name=self.input_name.text().strip() or f"Operador {emp_id}",
            base_speed=self.spin_speed.value(),
            origin=origin,
            destination=dest,
            waypoints=list(self.draft_waypoints),
            priority=int(self.combo_priority.currentData() or 2),
            route_mode=self.combo_route_mode.currentData() or ROUTE_MODE_GLOBAL,
            start_delay_steps=self.spin_delay.value(),
            waypoint_dwell_s=self.spin_dwell.value(),
        )
        for p in self.draft_packages:
            emp.add_package(Package(p.name, p.width, p.length, p.height, p.weight))
        return emp

    def _add_new_employee(self):
        emp = self._build_employee_from_form(self._next_id)
        if emp is None:
            return
        self.employees.append(emp)
        self._next_id += 1
        self._refresh_table()
        self._reset_form_for_new()

    def _apply_edit_employee(self):
        if self._editing_row is None or not (0 <= self._editing_row < len(self.employees)):
            return
        old_id = self.employees[self._editing_row].emp_id
        updated = self._build_employee_from_form(old_id)
        if updated is None:
            return
        self.employees[self._editing_row] = updated
        self._refresh_table()
        self.table.selectRow(self._editing_row)

    def _on_table_selection_changed(self):
        row = self.table.currentRow()
        if not (0 <= row < len(self.employees)):
            self._editing_row = None
            self.btn_apply_edit.setEnabled(False)
            return

        self._editing_row = row
        self.btn_apply_edit.setEnabled(True)
        emp = self.employees[row]
        self.input_name.setText(emp.name)
        self.spin_speed.setValue(emp.base_speed)
        self.spin_delay.setValue(emp.start_delay_steps)
        self.spin_dwell.setValue(emp.waypoint_dwell_s)

        idx_o = self.combo_origin.findData(emp.origin)
        if idx_o >= 0:
            self.combo_origin.setCurrentIndex(idx_o)
        idx_d = self.combo_dest.findData(emp.destination)
        if idx_d >= 0:
            self.combo_dest.setCurrentIndex(idx_d)
        idx_m = self.combo_route_mode.findData(emp.route_mode)
        if idx_m >= 0:
            self.combo_route_mode.setCurrentIndex(idx_m)
        idx_p = self.combo_priority.findData(emp.priority)
        if idx_p >= 0:
            self.combo_priority.setCurrentIndex(idx_p)

        self.draft_waypoints = list(emp.waypoints)
        self.draft_packages = [Package(p.name, p.width, p.length, p.height, p.weight) for p in emp.packages]
        self._refresh_wp_list()
        self._refresh_pkg_list()

    def _duplicate_selected(self):
        row = self.table.currentRow()
        if 0 <= row < len(self.employees):
            cloned = self.employees[row].clone()
            cloned.emp_id = self._next_id
            cloned.name = f"Operador {self._next_id}"
            self._next_id += 1
            self.employees.append(cloned)
            self._refresh_table()

    def _delete_selected(self):
        row = self.table.currentRow()
        if 0 <= row < len(self.employees):
            self.employees.pop(row)
            self._refresh_table()
            self._reset_form_for_new()

    def _clear_all_employees(self):
        self.employees.clear()
        self._next_id = 1
        self._refresh_table()
        self._reset_form_for_new()

    # --- Generadores de Escenarios Rápidos ---
    def _generate_scenario_per_origin(self):
        if not self.grid.origins or not self.grid.destinations:
            QMessageBox.warning(self, "Faltan puntos", "Pinta al menos un Origen y un Destino en el mapa.")
            return
        self.employees.clear()
        self._next_id = 1
        n_orig = len(self.grid.origins)
        n_dest = len(self.grid.destinations)
        wps = list(self.grid.waypoints)

        for i, orig in enumerate(self.grid.origins):
            dest = self.grid.destinations[i % n_dest]
            assigned_wps = [wps[j] for j in range(i, len(wps), n_orig)] if wps else []
            emp = Employee(
                emp_id=self._next_id,
                name=f"Operador O{i + 1}",
                base_speed=1.5,
                origin=orig,
                destination=dest,
                waypoints=assigned_wps,
                priority=2,
            )
            self.employees.append(emp)
            self._next_id += 1
        self._refresh_table()
        self._reset_form_for_new()

    def _generate_scenario_shared_origin(self):
        origin = self.combo_origin.currentData()
        if origin is None or not self.grid.destinations:
            QMessageBox.warning(self, "Faltan puntos", "Pinta al menos un Origen y un Destino en el mapa.")
            return
        self.employees.clear()
        self._next_id = 1
        n_dest = len(self.grid.destinations)
        wps = list(self.grid.waypoints)

        for i in range(3):
            dest = self.grid.destinations[i % n_dest]
            assigned_wps = [wps[j] for j in range(i, len(wps), 3)] if wps else []
            emp = Employee(
                emp_id=self._next_id,
                name=f"Flota #{i + 1}",
                base_speed=round(1.4 + 0.15 * i, 2),
                origin=origin,
                destination=dest,
                waypoints=assigned_wps,
                priority=min(3, i + 1),
                start_delay_steps=i,
            )
            self.employees.append(emp)
            self._next_id += 1
        self._refresh_table()
        self._reset_form_for_new()

    def _generate_scenario_crossing(self):
        if len(self.grid.origins) < 2 or len(self.grid.destinations) < 2:
            QMessageBox.information(
                self,
                "Se requieren múltiples puntos",
                "Pinta al menos 2 Orígenes (Verdes) y 2 Destinos (Azules) en el mapa para generar un cruce opuesto.",
            )
            return
        self.employees.clear()
        self._next_id = 1
        n = min(len(self.grid.origins), len(self.grid.destinations))
        for i in range(n):
            orig = self.grid.origins[i]
            dest = self.grid.destinations[n - 1 - i]
            emp = Employee(
                emp_id=self._next_id,
                name=f"Cruce #{i + 1}",
                base_speed=1.5,
                origin=orig,
                destination=dest,
                waypoints=[],
                priority=1 if i == 0 else 2,
            )
            self.employees.append(emp)
            self._next_id += 1
        self._refresh_table()
        self._reset_form_for_new()

    def _refresh_table(self):
        self.table.setRowCount(0)
        origin_counts: Dict[Tuple[int, int], int] = {}

        for emp in self.employees:
            origin_counts[emp.origin] = origin_counts.get(emp.origin, 0) + 1
            row = self.table.rowCount()
            self.table.insertRow(row)

            o_lbl = self._origin_labels.get(emp.origin, str(emp.origin))
            d_lbl = self._dest_labels.get(emp.destination, str(emp.destination))
            wp_lbl = " -> ".join(self._wp_labels.get(w, str(w)) for w in emp.waypoints) if emp.waypoints else "—"
            mode_short = {
                ROUTE_MODE_GLOBAL: "Global",
                "stops_first": "Paradas→D",
                "dest_priority": "Directo",
                "round_trip": "Con retorno",
            }.get(emp.route_mode, emp.route_mode)
            prio_lbl = PRIORITY_LABELS.get(emp.priority, str(emp.priority))
            vel_lbl = f"{emp.effective_speed}m/s | t+{emp.start_delay_steps}"
            pkg_lbl = f"{len(emp.packages)} ({emp.total_weight}kg)"

            values = [
                f"#{emp.emp_id}", emp.name, o_lbl, wp_lbl, d_lbl, mode_short, prio_lbl, vel_lbl, pkg_lbl
            ]
            for col, text in enumerate(values):
                item = QTableWidgetItem(text)
                if col in (0, 2, 4, 5, 6, 7, 8):
                    item.setTextAlignment(Qt.AlignCenter)
                self.table.setItem(row, col, item)

        shared_origins = sum(1 for c in origin_counts.values() if c > 1)
        stagger_note = (
            f" | {shared_origins} origen(es) compartido(s): salida escalonada automática activa"
            if shared_origins > 0
            else ""
        )
        self.lbl_summary.setText(
            f"Total empleados: {len(self.employees)} | Orígenes en uso: {len(origin_counts)}{stagger_note}"
        )

    def get_employees(self) -> List[Employee]:
        return [e.clone() for e in self.employees]

