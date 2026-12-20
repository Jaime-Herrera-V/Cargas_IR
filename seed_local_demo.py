"""Poblacion reproducible de datos agregados para la demostracion SQLite."""

from contextlib import closing
from pathlib import Path
import sqlite3


DATABASE = Path(__file__).resolve().parent / "data" / "sandbox" / "runs.sqlite3"
SERVICES = ("TEST-SS-01", "TEST-SS-02", "TEST-SS-03")
TABLE = """
CREATE TABLE IF NOT EXISTS demo_source_rows (
    law TEXT NOT NULL, phase INTEGER NOT NULL, process INTEGER NOT NULL,
    application_year INTEGER NOT NULL, load_year INTEGER NOT NULL,
    load_month INTEGER NOT NULL, load_date TEXT NOT NULL, service_code TEXT NOT NULL,
    state TEXT NOT NULL, resolution INTEGER NOT NULL, quantity INTEGER NOT NULL,
    PRIMARY KEY (law, phase, process, application_year, load_year, load_month, load_date, service_code)
)
"""


def demo_rows() -> list[tuple[str | int, ...]]:
    rows = []
    for law_index, law in enumerate(("20921", "20986")):
        for phase in range(1, 5):
            for process in range(1, 12):
                for index, service in enumerate(SERVICES):
                    rows.append((
                        law, phase, process, 2025, 2026, 12, "2026-12-16", service,
                        ("ACEPTA CUPO", "DESISTIMIENTO", "FALLECIDO")[index],
                        90001 + index, 1 + (law_index * 7 + phase * 3 + process + index * 5) % 25,
                    ))
    return rows


def populate(path: Path) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute(TABLE)
        for row in demo_rows():
            existing = connection.execute(
                "SELECT state, resolution, quantity FROM demo_source_rows "
                "WHERE law = ? AND phase = ? AND process = ? AND application_year = ? "
                "AND load_year = ? AND load_month = ? AND load_date = ? AND service_code = ?",
                row[:8],
            ).fetchone()
            if existing is None:
                connection.execute(
                    "INSERT INTO demo_source_rows VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", row
                )
            elif existing != row[8:]:
                raise ValueError(
                    "Los datos existentes de la demostracion difieren; no se modificaron."
                )
    return len(demo_rows())


if __name__ == "__main__":
    print(f"Datos de demostracion verificados: {populate(DATABASE)} filas en {DATABASE}")
    print("Solo pruebas locales: sin Oracle ni datos de personas reales.")
