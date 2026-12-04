# ui/comparison_tab.py
import os
from typing import Callable, Dict, List, Tuple

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from config.constants import ALGORITHM_METADATA, ROUTE_MODE_LABELS
from services.scenario_io import export_comparison_csv
from services.simulation_engine import SimulationEngine, SimulationResult


class MetricBarChartWidget(QWidget):
    """Gráfico de barras horizontal nativo en Qt para comparar métricas entre algoritmos."""

    BAR_COLORS = [
        "#3B82F6", "#10B981", "#F59E0B", "#A855F7", "#EF4444", "#06B6D4",
    ]

    def __init__(self, title: str, unit: str, parent=None):
        super().__init__(parent)
        self.title = title
        self.unit = unit
        self.entries: List[Tuple[str, float, str]] = []  # (label, value, formatted_value)
        self.setMinimumHeight(185)

    def set_data(self, entries: List[Tuple[str, float, str]]):
        self.entries = entries
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)

        rect = self.rect()
        painter.fillRect(rect, QColor("#0B1120"))
        painter.setPen(QPen(QColor("#263248"), 1))
        painter.drawRoundedRect(rect.adjusted(0, 0, -1, -1), 8, 8)

        # Título
        painter.setPen(QColor("#CBD5E1"))
        painter.setFont(QFont("Segoe UI", 9, QFont.Bold))
        painter.drawText(12, 22, f"{self.title} ({self.unit})")

        if not self.entries:
            painter.setPen(QColor("#64748B"))
            painter.setFont(QFont("Segoe UI", 9))
            painter.drawText(rect, Qt.AlignCenter, "Ejecuta la comparativa para ver gráficos")
            return

        max_val = max((v for _, v, _ in self.entries), default=1.0)
        if max_val <= 0:
            max_val = 1.0

        top_margin = 34
        bottom_margin = 10
        left_label_w = 88
        right_val_w = 74
        avail_h = max(40, rect.height() - top_margin - bottom_margin)
        row_h = avail_h / max(1, len(self.entries))
        bar_h = max(12, min(22, int(row_h * 0.62)))
        bar_max_w = max(40, rect.width() - left_label_w - right_val_w - 20)

        for idx, (label, val, fmt_val) in enumerate(self.entries):
            y_center = top_margin + idx * row_h + row_h / 2.0
            bar_y = int(y_center - bar_h / 2.0)

            # Etiqueta del algoritmo
            painter.setPen(QColor("#CBD5E1"))
            painter.setFont(QFont("Segoe UI", 8, QFont.DemiBold))
            painter.drawText(10, bar_y, left_label_w - 6, bar_h, Qt.AlignVCenter | Qt.AlignRight, label)

            # Fondo de barra
            bar_x = left_label_w + 8
            painter.fillRect(bar_x, bar_y, bar_max_w, bar_h, QColor("#1E293B"))

            # Barra proporcional
            fill_w = max(3, int((val / max_val) * bar_max_w)) if val > 0 else 0
            color = QColor(self.BAR_COLORS[idx % len(self.BAR_COLORS)])
            painter.fillRect(bar_x, bar_y, fill_w, bar_h, color)

            # Valor numérico
            painter.setPen(QColor("#F8FAFC"))
            painter.setFont(QFont("Consolas", 8))
            painter.drawText(
                bar_x + bar_max_w + 6, bar_y, right_val_w, bar_h,
                Qt.AlignVCenter | Qt.AlignLeft, fmt_val,
            )


class ComparisonTabWidget(QWidget):
    def __init__(
        self,
        get_engine_callback: Callable[[], SimulationEngine],
        on_inspect_result: Callable[[SimulationResult], None],
        parent=None,
    ):
        super().__init__(parent)
        self.get_engine_callback = get_engine_callback
        self.on_inspect_result = on_inspect_result
        self.last_results: List[SimulationResult] = []
        self.algo_checkboxes: Dict[str, QCheckBox] = {}
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        # --- Panel superior: Selección de algoritmos y acciones ---
        top_group = QGroupBox("SELECCIÓN DE ALGORITMOS PARA BENCHMARK COMPARATIVO")
        top_layout = QVBoxLayout(top_group)
        top_layout.setSpacing(8)

        checks_row = QHBoxLayout()
        checks_row.setSpacing(14)
        for algo_id, meta in ALGORITHM_METADATA.items():
            chk = QCheckBox(meta["name"])
            chk.setChecked(True)
            chk.setToolTip(meta["description"])
            self.algo_checkboxes[algo_id] = chk
            checks_row.addWidget(chk)
        checks_row.addStretch()
        top_layout.addLayout(checks_row)

        actions_row = QHBoxLayout()
        self.btn_run_benchmark = QPushButton("▶ Ejecutar Comparativa con el Escenario Actual")
        self.btn_run_benchmark.setObjectName("PrimaryButton")
        self.btn_run_benchmark.setMinimumHeight(34)
        self.btn_run_benchmark.clicked.connect(self.run_benchmark)

        self.btn_inspect = QPushButton("Visualizar en Simulador ->")
        self.btn_inspect.setObjectName("AccentButton")
        self.btn_inspect.setMinimumHeight(34)
        self.btn_inspect.setEnabled(False)
        self.btn_inspect.clicked.connect(self.inspect_selected_result)

        self.btn_export_csv = QPushButton("Exportar Tabla .CSV")
        self.btn_export_csv.setMinimumHeight(34)
        self.btn_export_csv.setEnabled(False)
        self.btn_export_csv.clicked.connect(self.export_csv)

        self.lbl_context = QLabel("Escenario: esperando ejecución")
        self.lbl_context.setStyleSheet("color: #94A3B8; font-size: 11px; border: none;")

        actions_row.addWidget(self.btn_run_benchmark)
        actions_row.addWidget(self.btn_inspect)
        actions_row.addWidget(self.btn_export_csv)
        actions_row.addStretch()
        actions_row.addWidget(self.lbl_context)
        top_layout.addLayout(actions_row)

        layout.addWidget(top_group)

        # --- Tarjetas de ganadores ---
        cards_row = QHBoxLayout()
        cards_row.setSpacing(10)
        self.card_best_dist = self._create_summary_card("RUTA MÁS CORTA", "—")
        self.card_best_nodes = self._create_summary_card("MENOR EXPLORACIÓN (NODOS)", "—")
        self.card_best_time = self._create_summary_card("CÓMPUTO MÁS RÁPIDO", "—")
        cards_row.addWidget(self.card_best_dist, 1)
        cards_row.addWidget(self.card_best_nodes, 1)
        cards_row.addWidget(self.card_best_time, 1)
        layout.addLayout(cards_row)

        # --- Tabla detallada de resultados ---
        self.table = QTableWidget(0, 10)
        self.table.setHorizontalHeaderLabels([
            "Algoritmo",
            "Rutas",
            "Distancia (m)",
            "vs Óptimo",
            "Pasos",
            "Makespan (s)",
            "Nodos Expandidos",
            "Nodos Generados",
            "Frontera Máx.",
            "Cómputo (ms)",
        ])
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.SingleSelection)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        for col in range(1, 10):
            self.table.horizontalHeader().setSectionResizeMode(col, QHeaderView.ResizeToContents)
        self.table.setStyleSheet(
            "QTableWidget { background-color: #0B1120; gridline-color: #1E293B; border: 1px solid #263248; border-radius: 6px; }"
            "QTableWidget::item:selected { background-color: #1E3A5F; color: #F8FAFC; }"
            "QHeaderView::section { background-color: #151E2E; color: #CBD5E1; padding: 7px; border: 1px solid #263248; font-weight: bold; }"
        )
        self.table.itemDoubleClicked.connect(lambda _: self.inspect_selected_result())
        layout.addWidget(self.table, 2)

        # --- Gráficos comparativos visuales ---
        charts_row = QHBoxLayout()
        charts_row.setSpacing(10)
        self.chart_nodes = MetricBarChartWidget("Nodos Expandidos (Menor = Más Eficiente)", "nodos")
        self.chart_dist = MetricBarChartWidget("Distancia Total Recorrida", "m")
        self.chart_ms = MetricBarChartWidget("Tiempo de Cómputo", "ms")
        charts_row.addWidget(self.chart_nodes, 1)
        charts_row.addWidget(self.chart_dist, 1)
        charts_row.addWidget(self.chart_ms, 1)
        layout.addLayout(charts_row, 2)

    def _create_summary_card(self, title: str, value: str) -> QFrame:
        card = QFrame()
        card.setStyleSheet(
            "QFrame { background-color: #151E2E; border: 1px solid #263248; border-radius: 8px; }"
        )
        v = QVBoxLayout(card)
        v.setContentsMargins(12, 8, 12, 8)
        v.setSpacing(2)
        lbl_t = QLabel(title)
        lbl_t.setStyleSheet("color: #94A3B8; font-size: 10px; font-weight: bold; border: none;")
        lbl_v = QLabel(value)
        lbl_v.setObjectName("CardValue")
        lbl_v.setStyleSheet("color: #38BDF8; font-size: 13px; font-weight: bold; border: none;")
        v.addWidget(lbl_t)
        v.addWidget(lbl_v)
        return card

    @staticmethod
    def _set_card_value(card: QFrame, text: str):
        lbl = card.findChild(QLabel, "CardValue")
        if lbl is not None:
            lbl.setText(text)

    def run_benchmark(self):
        selected_algos = [aid for aid, chk in self.algo_checkboxes.items() if chk.isChecked()]
        if not selected_algos:
            QMessageBox.warning(self, "Sin selección", "Marca al menos un algoritmo para ejecutar la comparativa.")
            return

        engine = self.get_engine_callback()
        if engine is None:
            QMessageBox.warning(
                self,
                "Escenario incompleto",
                "Configura primero una cuadrícula con Origen, Destino y al menos un empleado en el Simulador.",
            )
            return

        route_label = ROUTE_MODE_LABELS.get(engine.route_mode, engine.route_mode)
        self.lbl_context.setText(
            f"Mapa: {engine.grid.rows}×{engine.grid.cols} | Agentes: {len(engine.employees)} | Modo: {route_label}"
        )
        results, _ = engine.compare_algorithms(selected_algos)
        self.last_results = results
        self._populate_results(results)

    def _populate_results(self, results: List[SimulationResult]):
        self.table.setRowCount(0)
        valid = [r for r in results if r.routes_found == r.total_employees and r.total_employees > 0]
        min_dist = min((r.total_distance_m for r in valid), default=0.0)

        for r in results:
            row = self.table.rowCount()
            self.table.insertRow(row)

            if r.routes_found == r.total_employees and min_dist > 0:
                ratio = ((r.total_distance_m - min_dist) / min_dist) * 100.0
                opt_str = "Óptimo" if ratio < 0.05 else f"+{ratio:.1f}%"
            else:
                opt_str = "Incompleto"

            values = [
                r.algorithm_name,
                f"{r.routes_found}/{r.total_employees}",
                f"{r.total_distance_m:.2f}" if r.routes_found > 0 else "N/A",
                opt_str,
                str(r.total_steps),
                f"{r.makespan_sec:.2f}" if r.routes_found > 0 else "N/A",
                f"{r.total_nodes_expanded:,}",
                f"{r.total_nodes_generated:,}",
                f"{r.peak_frontier_size:,}",
                f"{r.total_compute_ms:.3f}",
            ]
            for col, text in enumerate(values):
                item = QTableWidgetItem(text)
                if col > 0:
                    item.setTextAlignment(Qt.AlignCenter)
                if col == 3:
                    if opt_str == "Óptimo":
                        item.setForeground(QColor("#10B981"))
                    elif opt_str == "Incompleto":
                        item.setForeground(QColor("#EF4444"))
                    else:
                        item.setForeground(QColor("#F59E0B"))
                self.table.setItem(row, col, item)

        if valid:
            best_dist = min(valid, key=lambda x: x.total_distance_m)
            best_nodes = min(valid, key=lambda x: x.total_nodes_expanded)
            best_speed = min(valid, key=lambda x: x.total_compute_ms)
            self._set_card_value(self.card_best_dist, f"{best_dist.algorithm_name} ({best_dist.total_distance_m:.2f} m)")
            self._set_card_value(self.card_best_nodes, f"{best_nodes.algorithm_name} ({best_nodes.total_nodes_expanded:,} nodos)")
            self._set_card_value(self.card_best_time, f"{best_speed.algorithm_name} ({best_speed.total_compute_ms:.3f} ms)")
        else:
            self._set_card_value(self.card_best_dist, "Sin rutas completas")
            self._set_card_value(self.card_best_nodes, "—")
            self._set_card_value(self.card_best_time, "—")

        # Actualizar gráficos de barras
        nodes_data = []
        dist_data = []
        ms_data = []
        for r in results:
            short = ALGORITHM_METADATA.get(r.algorithm_id, {}).get("short_name", r.algorithm_id)
            nodes_data.append((short, float(r.total_nodes_expanded), f"{r.total_nodes_expanded:,}"))
            dist_data.append((short, float(r.total_distance_m), f"{r.total_distance_m:.1f} m"))
            ms_data.append((short, float(r.total_compute_ms), f"{r.total_compute_ms:.2f} ms"))

        self.chart_nodes.set_data(nodes_data)
        self.chart_dist.set_data(dist_data)
        self.chart_ms.set_data(ms_data)

        has_data = bool(results)
        self.btn_inspect.setEnabled(has_data)
        self.btn_export_csv.setEnabled(has_data)
        if has_data:
            self.table.selectRow(0)

    def inspect_selected_result(self):
        row = self.table.currentRow()
        if 0 <= row < len(self.last_results):
            self.on_inspect_result(self.last_results[row])

    def export_csv(self):
        if not self.last_results:
            return
        os.makedirs("outputs", exist_ok=True)
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Exportar Comparativa a CSV",
            os.path.join("outputs", "comparativa_algoritmos.csv"),
            "Archivos CSV (*.csv)",
        )
        if path:
            try:
                export_comparison_csv(path, self.last_results)
                QMessageBox.information(self, "Exportación exitosa", f"Tabla comparativa exportada a:\n{path}")
            except Exception as e:
                QMessageBox.critical(self, "Error al exportar", str(e))

