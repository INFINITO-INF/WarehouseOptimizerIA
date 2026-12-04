# ui/main_window.py
from PySide6.QtWidgets import QMainWindow, QTabWidget

from models.warehouse_grid import WarehouseGrid
from services.simulation_engine import SimulationResult
from ui.comparison_tab import ComparisonTabWidget
from ui.scanner_tab import ScannerTabWidget
from ui.simulator_tab import SimulatorTabWidget

MODERN_STUDIO_STYLESHEET = """
QMainWindow, QWidget {
    background-color: #0F172A;
    color: #E2E8F0;
    font-family: "Segoe UI", "Inter", Arial, sans-serif;
    font-size: 12px;
}
QTabWidget::pane {
    border: 1px solid #1E293B;
    border-top: 2px solid #1E293B;
    background-color: #0F172A;
}
QTabBar::tab {
    background-color: #111827;
    color: #94A3B8;
    padding: 10px 22px;
    border: 1px solid #1E293B;
    border-bottom: none;
    border-top-left-radius: 8px;
    border-top-right-radius: 8px;
    margin-right: 4px;
    font-weight: 600;
}
QTabBar::tab:hover {
    color: #E2E8F0;
    background-color: #1A2334;
}
QTabBar::tab:selected {
    background-color: #1E293B;
    color: #F8FAFC;
    border-top: 2px solid #38BDF8;
}
QGroupBox {
    background-color: #151E2E;
    border: 1px solid #263248;
    border-radius: 8px;
    margin-top: 12px;
    padding: 12px 10px 10px 10px;
    font-weight: 700;
    color: #94A3B8;
    font-size: 11px;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 6px;
    letter-spacing: 0.4px;
}
QLineEdit, QDoubleSpinBox, QSpinBox, QComboBox, QListWidget, QPlainTextEdit {
    background-color: #0B1120;
    border: 1px solid #2A364D;
    border-radius: 6px;
    padding: 5px 8px;
    color: #F1F5F9;
    selection-background-color: #2563EB;
}
QLineEdit:focus, QDoubleSpinBox:focus, QSpinBox:focus, QComboBox:focus {
    border: 1px solid #38BDF8;
}
QComboBox::drop-down {
    border: none;
    width: 22px;
}
QComboBox QAbstractItemView {
    background-color: #151E2E;
    border: 1px solid #334155;
    selection-background-color: #2563EB;
    color: #F8FAFC;
    outline: 0;
}
QListWidget::item {
    padding: 5px 6px;
    border-radius: 4px;
}
QListWidget::item:selected {
    background-color: #1E3A5F;
    color: #F8FAFC;
}
QPushButton {
    background-color: #1E293B;
    border: 1px solid #334155;
    border-radius: 6px;
    padding: 6px 12px;
    color: #E2E8F0;
    font-weight: 600;
}
QPushButton:hover {
    background-color: #28354B;
    border-color: #475569;
}
QPushButton:pressed {
    background-color: #172033;
}
QPushButton:disabled {
    background-color: #141B29;
    color: #475569;
    border-color: #1E293B;
}
QPushButton#PrimaryButton {
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #2563EB, stop:1 #0284C7);
    border: 1px solid #38BDF8;
    color: #FFFFFF;
    font-weight: 700;
}
QPushButton#PrimaryButton:hover {
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #1D4ED8, stop:1 #0369A1);
}
QPushButton#AccentButton {
    background-color: #1E293B;
    border: 1px solid #0EA5E9;
    color: #38BDF8;
    font-weight: 700;
}
QPushButton#AccentButton:hover {
    background-color: #0C4A6E;
    color: #F8FAFC;
}
QCheckBox, QRadioButton {
    spacing: 6px;
    color: #CBD5E1;
}
QCheckBox::indicator {
    width: 15px;
    height: 15px;
    border-radius: 4px;
    border: 1px solid #475569;
    background-color: #0B1120;
}
QCheckBox::indicator:checked {
    background-color: #2563EB;
    border-color: #38BDF8;
}
QSlider::groove:horizontal {
    height: 5px;
    background: #1E293B;
    border-radius: 3px;
}
QSlider::sub-page:horizontal {
    background: #3B82F6;
    border-radius: 3px;
}
QSlider::handle:horizontal {
    background: #38BDF8;
    border: 2px solid #0F172A;
    width: 14px;
    height: 14px;
    margin: -5px 0;
    border-radius: 7px;
}
QScrollBar:vertical, QScrollBar:horizontal {
    background: #0B1120;
    width: 10px;
    height: 10px;
    border-radius: 5px;
}
QScrollBar::handle:vertical, QScrollBar::handle:horizontal {
    background: #334155;
    border-radius: 5px;
    min-height: 24px;
    min-width: 24px;
}
QScrollBar::handle:hover {
    background: #475569;
}
QScrollBar::add-line, QScrollBar::sub-line {
    height: 0px;
    width: 0px;
}
QSplitter::handle {
    background-color: #1E293B;
    height: 5px;
    width: 5px;
}
QSplitter::handle:hover {
    background-color: #38BDF8;
}
QScrollArea {
    background: transparent;
}
"""


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("WarehouseOptimizer IA — Simulador Modular de Rutas y Comparativa de Algoritmos")
        self.resize(1440, 900)
        self.setStyleSheet(MODERN_STUDIO_STYLESHEET)

        self.tabs = QTabWidget()
        self.setCentralWidget(self.tabs)

        self.scanner_tab = ScannerTabWidget(on_grid_ready=self._on_grid_transferred)
        self.simulator_tab = SimulatorTabWidget()
        self.comparison_tab = ComparisonTabWidget(
            get_engine_callback=self.simulator_tab.build_configured_engine,
            on_inspect_result=self._on_inspect_comparison_result,
        )

        self.simulator_tab.requestComparison.connect(self._open_and_run_comparison)

        self.tabs.addTab(self.scanner_tab, "1. Escáner Modular de Imágenes")
        self.tabs.addTab(self.simulator_tab, "2. Simulador de Rutas y Agentes")
        self.tabs.addTab(self.comparison_tab, "3. Comparativa de Algoritmos (A*, BFS, DFS...)")

        # Iniciar en blanco tanto en el Escáner como en el Simulador
        self.scanner_tab.clear_scanner()
        self.simulator_tab.clear_simulator()

    def _on_grid_transferred(self, grid: WarehouseGrid):
        self.simulator_tab.load_warehouse_grid(grid)
        self.tabs.setCurrentWidget(self.simulator_tab)

    def _open_and_run_comparison(self):
        self.tabs.setCurrentWidget(self.comparison_tab)
        self.comparison_tab.run_benchmark()

    def _on_inspect_comparison_result(self, result: SimulationResult):
        self.simulator_tab.apply_simulation_result(result, sync_sidebar_employees=True)
        self.tabs.setCurrentWidget(self.simulator_tab)
