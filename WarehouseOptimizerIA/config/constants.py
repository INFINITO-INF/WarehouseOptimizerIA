# config/constants.py

# Estados de las celdas en la cuadrícula
CELL_FREE = 0
CELL_OBSTACLE_IMAGE = 1   # Detectado por el escáner OpenCV
CELL_OBSTACLE_EXTRA = 2   # Agregado manualmente en el Simulador
CELL_ORIGIN = 3           # Punto de inicio
CELL_DESTINATION = 4      # Punto de destino final
CELL_WAYPOINT = 5         # Parada intermedia (Picking / Recogida)

# Parámetros físicos y de penalización
WEIGHT_PENALTY_FACTOR = 0.015    # Reducción de velocidad de 1.5% por cada kg de carga
VOLUME_PENALTY_FACTOR = 0.25     # Reducción de velocidad de 25% por cada m³ de volumen
MIN_SPEED_RATIO = 0.20           # El empleado nunca irá a menos del 20% de su velocidad base

# Umbral de volumen (m³) a partir del cual el empleado necesita mayor margen de espacio
LARGE_LOAD_VOLUME_THRESHOLD = 0.35

# Parámetros de IA y Simulación
DEFAULT_CELL_SIZE_M = 1.0        # Cada celda equivale a 1m x 1m por defecto
SHARED_ROUTE_PENALTY = 50.0      # Costo extra para evitar que tomen la misma ruta
MAX_TIME_STEPS = 800             # Mínimo de pasos temporales (escala dinámicamente con el mapa)
MAX_NODE_EXPANSIONS = 180_000    # Límite de seguridad por tramo para evitar bloqueos en mapas muy grandes

# Algoritmos de búsqueda disponibles
ALGO_ASTAR = "astar"
ALGO_WEIGHTED_ASTAR = "weighted_astar"
ALGO_DIJKSTRA = "dijkstra"
ALGO_BFS = "bfs"
ALGO_DFS = "dfs"
ALGO_GREEDY = "greedy"

ALGORITHM_METADATA = {
    ALGO_ASTAR: {
        "name": "A* (IA Heurística Óptima)",
        "short_name": "A*",
        "description": "Combina costo real g(n) y heurística h(n). Garantiza ruta óptima explorando pocos nodos.",
        "optimal": True,
        "uses_heuristic": True,
    },
    ALGO_WEIGHTED_ASTAR: {
        "name": "Weighted A* (IA Rápida w=1.5)",
        "short_name": "W-A*",
        "description": "Prioriza la heurística (1.5x) para encontrar rutas casi óptimas mucho más rápido en mapas grandes.",
        "optimal": False,
        "uses_heuristic": True,
    },
    ALGO_DIJKSTRA: {
        "name": "Dijkstra (Costo Uniforme)",
        "short_name": "Dijkstra",
        "description": "Expande por menor distancia acumulada sin heurística. Garantiza ruta mínima en metros.",
        "optimal": True,
        "uses_heuristic": False,
    },
    ALGO_BFS: {
        "name": "BFS (Búsqueda en Anchura)",
        "short_name": "BFS",
        "description": "Explora nivel por nivel (FIFO). Garantiza el mínimo número de pasos, útil como línea base.",
        "optimal": False,
        "uses_heuristic": False,
    },
    ALGO_DFS: {
        "name": "DFS (Búsqueda en Profundidad)",
        "short_name": "DFS",
        "description": "Explora en profundidad (LIFO). Muy baja garantía de optimalidad; ideal para comparar eficiencia.",
        "optimal": False,
        "uses_heuristic": False,
    },
    ALGO_GREEDY: {
        "name": "Greedy Best-First (Voraz)",
        "short_name": "Greedy",
        "description": "Usa solo la heurística h(n). Muy veloz en espacios abiertos pero vulnerable a obstáculos cóncavos.",
        "optimal": False,
        "uses_heuristic": True,
    },
}

DEFAULT_ALGORITHM = ALGO_ASTAR

# Heurísticas disponibles
HEURISTIC_OCTILE = "octile"
HEURISTIC_EUCLIDEAN = "euclidean"
HEURISTIC_MANHATTAN = "manhattan"

HEURISTIC_LABELS = {
    HEURISTIC_OCTILE: "Octil (Ideal 8-dir)",
    HEURISTIC_EUCLIDEAN: "Euclidiana (Línea recta)",
    HEURISTIC_MANHATTAN: "Manhattan (Ideal 4-dir)",
}

# Modos de ruta (estrategia de paradas y retorno)
ROUTE_MODE_GLOBAL = "global"
ROUTE_MODE_STOPS_FIRST = "stops_first"
ROUTE_MODE_DEST_PRIORITY = "dest_priority"
ROUTE_MODE_ROUND_TRIP = "round_trip"

ROUTE_MODE_LABELS = {
    ROUTE_MODE_STOPS_FIRST: "Destino al final (Todas las paradas)",
    ROUTE_MODE_DEST_PRIORITY: "Destino prioritario (Ignorar paradas)",
    ROUTE_MODE_ROUND_TRIP: "Ruta con retorno (Volver al origen)",
}

EMPLOYEE_ROUTE_MODE_LABELS = {
    ROUTE_MODE_GLOBAL: "Usar modo global del simulador",
    **ROUTE_MODE_LABELS,
}

DEFAULT_ROUTE_MODE = ROUTE_MODE_STOPS_FIRST

# Prioridades de agentes (menor número = mayor prioridad de paso)
PRIORITY_LABELS = {
    1: "Alta (1)",
    2: "Normal (2)",
    3: "Baja (3)",
}

# Modos de detección del escáner de imágenes
SCAN_MODE_AUTO = "auto"
SCAN_MODE_UNIFORM_BG = "uniform_bg"
SCAN_MODE_ALPHA = "alpha"
SCAN_MODE_GRAYSCALE = "grayscale"
SCAN_MODE_OTSU = "otsu"
SCAN_MODE_ADAPTIVE = "adaptive"
SCAN_MODE_EDGES = "edges"

SCAN_MODE_LABELS = {
    SCAN_MODE_AUTO: "Automático (Inteligente)",
    SCAN_MODE_UNIFORM_BG: "Fondo Uniforme / Color (Siluetas, Personajes, Planos)",
    SCAN_MODE_ALPHA: "Transparencia PNG (Canal Alfa)",
    SCAN_MODE_GRAYSCALE: "Umbral Escala de Grises (Manual)",
    SCAN_MODE_OTSU: "Umbral Automático Otsu (B/N)",
    SCAN_MODE_ADAPTIVE: "Umbral Adaptativo (Fotos / Sombras)",
    SCAN_MODE_EDGES: "Contornos y Paredes (Canny)",
}

# Límites de resolución de cuadrícula
MIN_GRID_CELLS = 5
MAX_GRID_CELLS = 240
DEFAULT_TARGET_RESOLUTION = 48