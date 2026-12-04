# models/package.py
from dataclasses import dataclass
from typing import Dict, Any


@dataclass
class Package:
    name: str
    width: float   # Metros (X)
    length: float  # Metros (Y)
    height: float  # Metros (Z)
    weight: float  # Kilogramos (kg)

    @property
    def volume(self) -> float:
        """Retorna el volumen del paquete en metros cúbicos (m³)."""
        return round(self.width * self.length * self.height, 4)

    @property
    def footprint_area(self) -> float:
        """Retorna el área de base que ocupa el paquete en m²."""
        return round(self.width * self.length, 4)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "width": self.width,
            "length": self.length,
            "height": self.height,
            "weight": self.weight,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Package":
        return cls(
            name=str(data.get("name", "Paquete")),
            width=float(data.get("width", 0.5)),
            length=float(data.get("length", 0.4)),
            height=float(data.get("height", 0.4)),
            weight=float(data.get("weight", 5.0)),
        )
