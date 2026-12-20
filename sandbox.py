"""Ambiente local aislado: no importa el driver ni ejecuta SQL Oracle."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date, datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
from pathlib import Path
import sqlite3
from threading import Event, Lock
from typing import NotRequired, TypedDict
from uuid import uuid4

from app import ValidationError, drain_rejected_request, validate_request
from sandbox_excel import FixtureRow, build_workbook


ROOT = Path(__file__).resolve().parent
SCENARIOS = {
    "seeded": "Datos locales precargados (demostracion)",
    "success": "Recorrido completo correcto",
    "connection_failure": "Conexion local inaccesible",
    "permission_failure": "Permiso local insuficiente",
    "query_missing": "Consulta local no disponible",
    "empty_service": "Servicio local vacio confirmado",
    "missing_service": "Servicio local omitido",
    "service_failure": "Fallo en generacion de un servicio",
    "management_failure": "Fallo en carga a Gestion",
    "management_uncertain": "Desconexion local despues de enviar a Gestion",
    "reconciliation_mismatch": "Diferencia local en conciliacion",
    "unconfirmed": "JOB ausente sin evidencia de exito",
    "timeout": "Tiempo de espera local agotado",
    "report_failure": "Carga local confirmada, Excel pendiente",
}
SERVICES = ("TEST-SS-01", "TEST-SS-02", "TEST-SS-03")
NOTICE = "PRUEBA LOCAL: datos y JOBs locales. Sin Oracle. NO ENVIAR AL CLIENTE."


class Job(TypedDict):
    id: str
    stage: str
    service: str
    status: str
    evidence: str


class AuditEvent(TypedDict):
    at: str
    detail: str


class SourceCoverage(TypedDict):
    service: str
    status: str
    evidence: str


class LocalDatabaseCounts(TypedDict):
    source: int
    destination: int
    missing: int
    extra: int


class Run(TypedDict):
    id: str
    created_at: str
    mode: str
    status: str
    scenario: str
    parameters: dict[str, str | int]
    stage: str
    jobs: list[Job]
    coverage: NotRequired[list[SourceCoverage]]
    simulated_destination: NotRequired[list[str]]
    source_rows: NotRequired[list[FixtureRow]]
    destination_rows: NotRequired[list[FixtureRow]]
    local_database_counts: NotRequired[LocalDatabaseCounts]
    events: list[AuditEvent]
    results: list[FixtureRow]
    error: str | None
    notice: str


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def matching_fixture_rows(source: list[FixtureRow], destination: list[FixtureRow]) -> bool:
    return fixture_difference_counts(source, destination) == (0, 0)


def fixture_difference_counts(
    source: list[FixtureRow], destination: list[FixtureRow],
) -> tuple[int, int]:
    def fingerprint(rows: list[FixtureRow]) -> Counter[tuple[str | int, ...]]:
        return Counter(
            (row["codigo_servicio"], row["estado"], row["resolucion"],
             row["fecha_carga"], row["cantidad"])
            for row in rows
        )
    expected, actual = fingerprint(source), fingerprint(destination)
    return sum((expected - actual).values()), sum((actual - expected).values())


def validate_fixture_rows(rows: list[FixtureRow]) -> None:
    expected = {"cantidad", "estado", "resolucion", "fecha_carga", "codigo_servicio"}
    for index, row in enumerate(rows, start=1):
        prefix = f"Fila LOCAL {index}"
        if not isinstance(row, dict) or set(row) != expected:
            raise ValidationError(f"{prefix}: esquema incompatible.")
        if (type(row["cantidad"]) is not int or row["cantidad"] <= 0
                or type(row["resolucion"]) is not int
                or not isinstance(row["estado"], str) or not row["estado"].strip()
                or row["codigo_servicio"] not in SERVICES
                or not isinstance(row["fecha_carga"], str)):
            raise ValidationError(f"{prefix}: campo incompatible con el contrato de prueba.")
        try:
            date.fromisoformat(row["fecha_carga"])
        except ValueError as exc:
            raise ValidationError(f"{prefix}: fecha de prueba invalida.") from exc


class ConflictError(ValueError):
    pass


class Sandbox:
    def __init__(self, path: Path, delay: float = 0.35):
        self.path = path
        self.delay = delay
        self.stop = Event()
        self.lock = Lock()
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ir-local")
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path)) as connection, connection:
            connection.execute(
                "CREATE TABLE IF NOT EXISTS sandbox_runs "
                "(id TEXT PRIMARY KEY, created_at TEXT NOT NULL, status TEXT NOT NULL, "
                "report TEXT NOT NULL, excel BLOB)"
            )
            connection.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS single_active_sandbox "
                "ON sandbox_runs ((1)) WHERE status = 'running'"
            )
            connection.execute(
                "CREATE TABLE IF NOT EXISTS sandbox_destination "
                "(run_id TEXT NOT NULL, row_number INTEGER NOT NULL, row_json TEXT NOT NULL, "
                "PRIMARY KEY (run_id, row_number))"
            )
            local_row_columns = (
                "run_id TEXT NOT NULL, row_number INTEGER NOT NULL, law TEXT NOT NULL, "
                "phase INTEGER NOT NULL, application_year INTEGER NOT NULL, "
                "load_year INTEGER NOT NULL, load_month INTEGER NOT NULL, "
                "load_date TEXT NOT NULL, process INTEGER NOT NULL, service_code TEXT NOT NULL, "
                "state TEXT NOT NULL, resolution INTEGER NOT NULL, quantity INTEGER NOT NULL, "
                "PRIMARY KEY (run_id, row_number)"
            )
            connection.execute(
                "CREATE TABLE IF NOT EXISTS local_service_rows (" + local_row_columns + ")"
            )
            connection.execute(
                "CREATE TABLE IF NOT EXISTS local_management_rows (" + local_row_columns + ")"
            )
            for (raw,) in connection.execute(
                "SELECT report FROM sandbox_runs WHERE status = 'running'"
            ).fetchall():
                run: Run = json.loads(raw)
                run["status"] = "interrupted"
                run["error"] = "Prueba interrumpida al cerrar el proceso; no se reanuda automaticamente."
                self._event(run, run["error"])
                connection.execute(
                    "UPDATE sandbox_runs SET status = ?, report = ? WHERE id = ?",
                    (run["status"], json.dumps(run), run["id"]),
                )
                logging.warning("Prueba interrumpida recuperada: %s", run["id"])

    @staticmethod
    def _event(run: Run, detail: str) -> None:
        run["events"].append({"at": now(), "detail": detail})

    def _save(self, run: Run, excel: bytes | None = None) -> None:
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute(
                "UPDATE sandbox_runs SET status = ?, report = ?, "
                "excel = COALESCE(?, excel) WHERE id = ?",
                (run["status"], json.dumps(run), excel, run["id"]),
            )

    def get(self, run_id: str) -> Run:
        with closing(sqlite3.connect(self.path)) as connection:
            row = connection.execute(
                "SELECT report FROM sandbox_runs WHERE id = ?", (run_id,)
            ).fetchone()
        if row is None:
            raise KeyError("Prueba no encontrada.")
        return json.loads(row[0])

    def history(self) -> list[Run]:
        with closing(sqlite3.connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT report FROM sandbox_runs ORDER BY created_at DESC LIMIT 50"
            ).fetchall()
        return [json.loads(row[0]) for row in rows]

    def start(self, parameters: object, scenario: object) -> Run:
        validated = validate_request(parameters)
        if not isinstance(scenario, str) or scenario not in SCENARIOS:
            raise ValidationError("Seleccione un escenario de pruebas admitido.")
        law, phase = validated["law"], validated["phase"]
        if not isinstance(law, str) or type(phase) is not int:
            raise ValidationError("Ley o fase no validas.")
        run: Run = {
            "id": str(uuid4()), "created_at": now(), "mode": "local_test",
            "status": "running", "scenario": scenario, "parameters": validated,
            "stage": "validation", "jobs": [], "events": [], "results": [],
            "error": None, "notice": NOTICE,
        }
        self._event(run, "Parametros validados. Inicio del recorrido local.")
        with self.lock:
            if self.stop.is_set():
                raise ConflictError("El ambiente se esta cerrando.")
            try:
                with closing(sqlite3.connect(self.path)) as connection, connection:
                    connection.execute(
                        "INSERT INTO sandbox_runs VALUES (?, ?, ?, ?, NULL)",
                        (run["id"], run["created_at"], run["status"], json.dumps(run)),
                    )
            except sqlite3.IntegrityError as exc:
                raise ConflictError("Ya hay una prueba en curso. Espere su termino.") from exc
            self.executor.submit(self._execute, run["id"])
        return self.get(run["id"])

    def _stage(self, run: Run, stage: str) -> bool:
        run["stage"] = stage
        jobs: list[Job] = [{
            "id": f"TEST-{run['id']}-{stage}-{index}",
            "stage": stage, "service": service,
            "status": "pending", "evidence": "Creacion local registrada.",
        } for index, service in enumerate(SERVICES, start=1)]
        run["jobs"].extend(jobs)
        self._event(run, f"Etapa {stage}: tres JOBs locales registrados.")
        self._save(run)
        for job in jobs:
            job["status"] = "running"
            self._save(run)
            if self.stop.wait(self.delay):
                run["status"] = "interrupted"
                run["error"] = "Prueba detenida al cerrar el ambiente."
                self._event(run, run["error"])
                self._save(run)
                return False
            if (run["scenario"] == "management_uncertain"
                    and stage == "management" and job["service"] == SERVICES[1]):
                job["status"] = "uncertain"
                job["evidence"] = "Desconexion LOCAL despues del envio; efectos no confirmados."
                run["simulated_destination"] = [job["id"]]
                run["status"] = "uncertain"
                run["error"] = (
                    job["service"] + ": " + job["evidence"]
                    + " Consultar el destino LOCAL antes de considerar un reintento."
                )
                self._event(run, run["error"])
                self._save(run)
                return False
            failing = (
                run["scenario"] == "service_failure" and stage == "generation"
                or run["scenario"] == "management_failure" and stage == "management"
            ) and job["service"] == SERVICES[1]
            unknown = (
                run["scenario"] == "unconfirmed" and stage == "generation"
                and job["service"] == SERVICES[1]
            )
            timed_out = (
                run["scenario"] == "timeout" and stage == "generation"
                and job["service"] == SERVICES[1]
            )
            if failing or unknown or timed_out:
                if timed_out:
                    job["status"] = "timed_out"
                    job["evidence"] = "Tiempo de espera LOCAL agotado; no se confirma finalizacion."
                elif unknown:
                    job["status"] = "unconfirmed"
                    job["evidence"] = "Ausencia simulada sin registro de finalizacion."
                else:
                    job["status"] = "failed"
                    job["evidence"] = "Error local registrado por el ejecutor local."
                run["status"] = "failed" if failing else "blocked"
                run["error"] = job["service"] + ": " + job["evidence"] + " No se inicia la siguiente etapa."
                self._event(run, run["error"])
                self._save(run)
                return False
            job["status"] = "succeeded"
            job["evidence"] = "Finalizacion correcta LOCAL registrada explicitamente."
            self._event(run, f"{job['id']}: exito local confirmado.")
            self._save(run)
        return all(job["status"] == "succeeded" for job in jobs)

    def _coverage(self, run: Run) -> list[FixtureRow] | None:
        run["stage"] = "coverage"
        sources: dict[str, list[FixtureRow]]
        if run["scenario"] == "seeded":
            params = run["parameters"]
            with closing(sqlite3.connect(self.path)) as connection:
                exists = connection.execute(
                    "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'demo_source_rows'"
                ).fetchone()
                if exists is None:
                    raise ValidationError(
                        "Faltan datos precargados. Ejecute seed_local_demo.py antes de esta prueba."
                    )
                stored = connection.execute(
                    "SELECT service_code, state, resolution, load_date, quantity "
                    "FROM demo_source_rows WHERE law = ? AND phase = ? AND process = ? "
                    "AND application_year = ? AND load_year = ? AND load_month = ? AND load_date = ?",
                    (params["law"], params["phase"], params["process"], params["application_year"],
                     params["load_year"], params["load_month"], params["process_date"]),
                ).fetchall()
            sources = {}
            for service, state, resolution, loaded, quantity in stored:
                if service not in SERVICES:
                    raise ValidationError(f"Servicio precargado desconocido: {service}.")
                sources.setdefault(service, []).append({
                    "cantidad": quantity, "estado": state, "resolucion": resolution,
                    "fecha_carga": loaded, "codigo_servicio": service,
                })
            self._event(run, f"Origen precargado SQLite: {len(stored)} filas seleccionadas por parametros.")
        else:
            sources = {
                service: [{
                    "cantidad": quantity, "estado": state, "resolucion": resolution,
                    "fecha_carga": str(run["parameters"]["process_date"]),
                    "codigo_servicio": service,
                }]
                for service, quantity, state, resolution in zip(
                    SERVICES, (7, 3, 1),
                    ("ACEPTA CUPO", "DESISTIMIENTO", "FALLECIDO"), (90001, 90001, 90002),
                )
            }
        if run["scenario"] == "empty_service":
            sources[SERVICES[1]] = []
        elif run["scenario"] == "missing_service":
            del sources[SERVICES[1]]
        coverage: list[SourceCoverage] = []
        missing: list[str] = []
        for service in SERVICES:
            if service not in sources:
                status = "missing"
                evidence = "Sin observacion LOCAL de este servicio."
                missing.append(service)
            elif not sources[service]:
                status = "confirmed_empty"
                evidence = "Servicio LOCAL consultado; sin filas."
            else:
                status = "confirmed_data"
                evidence = "Servicio LOCAL consultado; contiene filas."
            coverage.append({"service": service, "status": status, "evidence": evidence})
        run["coverage"] = coverage
        if missing:
            run["status"] = "blocked"
            run["error"] = "Cobertura LOCAL incompleta: " + ", ".join(missing) + ". No se inicia Gestion."
            self._event(run, run["error"])
            self._save(run)
            return None
        self._event(run, "Cobertura LOCAL confirmada para los tres servicios de prueba.")
        self._save(run)
        return [row for service in SERVICES for row in sources[service]]

    def _store_service_rows(self, run: Run, rows: list[FixtureRow]) -> None:
        params = run["parameters"]
        law, phase = params["law"], params["phase"]
        application_year, load_year = params["application_year"], params["load_year"]
        load_month, process, load_date = params["load_month"], params["process"], params["process_date"]
        if (not isinstance(law, str) or type(phase) is not int
                or type(application_year) is not int or type(load_year) is not int
                or type(load_month) is not int or type(process) is not int
                or not isinstance(load_date, str)):
            raise ValidationError("Parametros locales invalidos.")
        values = [
            (run["id"], index, law, phase, application_year, load_year, load_month,
             load_date, process, row["codigo_servicio"], row["estado"],
             row["resolucion"], row["cantidad"])
            for index, row in enumerate(rows, start=1)
        ]
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.executemany(
                "INSERT INTO local_service_rows VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                values,
            )
        run["local_database_counts"] = {
            "source": len(rows), "destination": 0, "missing": 0, "extra": 0,
        }
        self._event(
            run, f"{len(rows)} filas agregadas LOCALES guardadas en el origen SQLite de prueba."
        )

    def _transfer(self, run: Run, rows: list[FixtureRow]) -> list[FixtureRow]:
        params = run["parameters"]
        law, phase = params["law"], params["phase"]
        application_year, load_year = params["application_year"], params["load_year"]
        load_month, process, load_date = params["load_month"], params["process"], params["process_date"]
        if (not isinstance(law, str) or type(phase) is not int
                or type(application_year) is not int or type(load_year) is not int
                or type(load_month) is not int or type(process) is not int
                or not isinstance(load_date, str)):
            raise ValidationError("Parametros locales invalidos.")
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute(
                "INSERT INTO local_management_rows "
                "(run_id, row_number, law, phase, application_year, load_year, load_month, "
                "load_date, process, service_code, state, resolution, quantity) "
                "SELECT run_id, row_number, law, phase, application_year, load_year, load_month, "
                "load_date, process, service_code, state, resolution, quantity "
                "FROM local_service_rows WHERE run_id = ? AND law = ? AND phase = ? "
                "AND application_year = ? AND load_year = ? AND load_month = ? "
                "AND load_date = ? AND process = ? ORDER BY row_number",
                (run["id"], law, phase, application_year, load_year, load_month, load_date, process),
            )
            if run["scenario"] == "reconciliation_mismatch":
                connection.execute(
                    "UPDATE local_management_rows SET state = 'DATO LOCAL ALTERADO' "
                    "WHERE run_id = ? AND row_number = 2",
                    (run["id"],),
                )
            stored = connection.execute(
                "SELECT quantity, state, resolution, load_date, service_code "
                "FROM local_management_rows WHERE run_id = ? ORDER BY row_number",
                (run["id"],),
            ).fetchall()
            destination = [{
                "cantidad": quantity, "estado": state, "resolucion": resolution,
                "fecha_carga": loaded, "codigo_servicio": service,
            } for quantity, state, resolution, loaded, service in stored]
            connection.executemany(
                "INSERT INTO sandbox_destination (run_id, row_number, row_json) VALUES (?, ?, ?)",
                [(run["id"], index, json.dumps(row)) for index, row in enumerate(destination)],
            )
        missing, extra = fixture_difference_counts(rows, destination)
        run["local_database_counts"] = {
            "source": len(rows), "destination": len(destination), "missing": missing, "extra": extra,
        }
        self._event(
            run, f"Transferencia SQL local SQLite: {len(destination)} filas agregadas LOCALES leidas del destino."
        )
        return destination

    def _export(self, run: Run, inject_failure: bool) -> None:
        run["stage"] = "excel"
        self._save(run)
        try:
            if inject_failure:
                raise OSError("Fallo de generacion Excel inyectado para esta prueba.")
            excel = build_workbook(run["parameters"], run["results"], run["id"])
        except (OSError, ValueError, RuntimeError) as exc:
            logging.exception("Excel local pendiente: %s", run["id"])
            run["status"] = "report_pending"
            run["error"] = f"Carga LOCAL confirmada; reporte pendiente: {exc}"
            self._event(run, run["error"])
            self._save(run)
            return
        run["status"] = "completed"
        run["error"] = None
        self._event(run, "Excel de prueba generado. Recorrido LOCAL terminado.")
        self._save(run, excel)

    def _execute(self, run_id: str, report_only: bool = False) -> None:
        run = self.get(run_id)
        try:
            if not report_only:
                run["stage"] = "precheck"
                precheck_failure = {
                    "connection_failure": "Conexion LOCAL inaccesible.",
                    "permission_failure": "Permiso LOCAL insuficiente.",
                    "query_missing": "Consulta LOCAL no disponible.",
                }.get(run["scenario"])
                if precheck_failure is not None:
                    run["status"] = "failed"
                    run["error"] = precheck_failure + " No se inicia ninguna etapa."
                    self._event(run, run["error"])
                    self._save(run)
                    return
                self._event(run, "Preverificacion LOCAL aprobada; no se verifico Oracle.")
                self._save(run)
                law, phase = run["parameters"]["law"], run["parameters"]["phase"]
                if not isinstance(law, str) or type(phase) is not int:
                    raise ValidationError("Ley o fase no validas.")
                for stage in (["state_update"] if law == "20986" and phase >= 3 else []) + ["generation"]:
                    if not self._stage(run, stage):
                        return
                rows = self._coverage(run)
                if rows is None:
                    return
                run["source_rows"] = rows
                run["stage"] = "dataset_validation"
                validate_fixture_rows(rows)
                self._event(run, "Contrato LOCAL de filas agregadas validado; sin descartes.")
                self._store_service_rows(run, rows)
                self._save(run)
                if not self._stage(run, "management"):
                    return
                destination_rows = self._transfer(run, rows)
                run["stage"] = "reconciliation"
                run["destination_rows"] = destination_rows
                if not matching_fixture_rows(rows, destination_rows):
                    run["status"] = "blocked"
                    run["error"] = "Conciliacion LOCAL con diferencias; no se genera el Excel."
                    self._event(run, run["error"])
                    self._save(run)
                    return
                self._event(run, "Conciliacion LOCAL aprobada por filas y campos, incluidos duplicados.")
                self._save(run)
                run["stage"] = "results"
                run["results"] = destination_rows
                total = sum(row["cantidad"] for row in destination_rows)
                self._event(run, f"Consulta LOCAL: {len(destination_rows)} filas sinteticas, total de conteos {total}.")
                self._save(run)
            self._export(run, not report_only and run["scenario"] == "report_failure")
        except (OSError, sqlite3.Error, ValueError, RuntimeError) as exc:
            logging.exception("Error del ambiente local: %s", run_id)
            run["status"] = "failed"
            run["error"] = f"Error del ambiente local: {exc}"
            self._event(run, run["error"])
            self._save(run)

    def retry_report(self, run_id: str) -> Run:
        with self.lock:
            if self.stop.is_set():
                raise ConflictError("El ambiente se esta cerrando.")
            run = self.get(run_id)
            if run["status"] != "report_pending":
                raise ConflictError("Solo se puede reintentar un Excel pendiente.")
            run["status"] = "running"
            self._event(run, "Reintento exclusivo del Excel; no se repiten JOBs locales.")
            try:
                self._save(run)
            except sqlite3.IntegrityError as exc:
                raise ConflictError("Hay otra prueba en curso.") from exc
            self.executor.submit(self._execute, run_id, True)
        return self.get(run_id)

    def verify_destination(self, run_id: str) -> Run:
        with self.lock:
            if self.stop.is_set():
                raise ConflictError("El ambiente se esta cerrando.")
            run = self.get(run_id)
            if run["status"] != "uncertain":
                raise ConflictError("Solo se consulta el destino de una prueba incierta.")
            job = next((item for item in run["jobs"]
                        if item["stage"] == "management" and item["status"] == "uncertain"), None)
            destination = run.get("simulated_destination")
            if job is None or destination is None or job["id"] not in destination:
                raise ConflictError("Sin evidencia local suficiente; la prueba sigue incierta.")
            job["status"] = "effect_observed"
            job["evidence"] = "Efecto LOCAL observado en el destino de prueba."
            run["status"] = "blocked"
            run["error"] = (
                job["service"] + ": efecto LOCAL observado; carga parcial sin confirmar. "
                "No se autoriza reejecucion automatica."
            )
            self._event(run, run["error"])
            self._save(run)
        return self.get(run_id)

    def excel(self, run_id: str) -> bytes:
        with closing(sqlite3.connect(self.path)) as connection:
            row = connection.execute(
                "SELECT status, excel FROM sandbox_runs WHERE id = ?", (run_id,)
            ).fetchone()
        if row is None:
            raise KeyError("Prueba no encontrada.")
        if row[0] != "completed" or row[1] is None:
            raise ConflictError("Esta prueba no tiene un Excel disponible.")
        return row[1]

    def close(self) -> None:
        with self.lock:
            self.stop.set()
        self.executor.shutdown(wait=True)


def make_handler(sandbox: Sandbox) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def send_data(self, status: int, body: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'")
            if content_type.startswith("application/vnd.openxmlformats"):
                self.send_header("Content-Disposition", 'attachment; filename="PRUEBA_IR_LOCAL.xlsx"')
            self.end_headers()
            self.wfile.write(body)

        def send_json(self, status: int, data: object) -> None:
            self.send_data(status, json.dumps(data).encode(), "application/json; charset=utf-8")

        def do_GET(self) -> None:
            try:
                if self.path == "/api/test/config":
                    self.send_json(200, {
                        "mode": "local_test", "oracle_enabled": False,
                        "notice": NOTICE, "scenarios": SCENARIOS,
                    })
                elif self.path == "/api/test/runs":
                    self.send_json(200, sandbox.history())
                elif self.path.startswith("/api/test/runs/"):
                    parts = self.path.removeprefix("/api/test/runs/").split("/")
                    if len(parts) == 1:
                        self.send_json(200, sandbox.get(parts[0]))
                    elif len(parts) == 2 and parts[1] == "excel":
                        self.send_data(200, sandbox.excel(parts[0]),
                                       "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
                    else:
                        raise KeyError("Recurso no encontrado.")
                else:
                    files = {
                        "/": ("sandbox.html", "text/html; charset=utf-8"),
                        "/sandbox.js": ("sandbox.js", "text/javascript; charset=utf-8"),
                        "/style.css": ("style.css", "text/css; charset=utf-8"),
                    }
                    if self.path not in files:
                        raise KeyError("Recurso no encontrado.")
                    name, mime = files[self.path]
                    self.send_data(200, (ROOT / "static" / name).read_bytes(), mime)
            except KeyError as exc:
                self.send_json(404, {"error": str(exc)})
            except ConflictError as exc:
                self.send_json(409, {"error": str(exc)})
            except (sqlite3.Error, OSError):
                logging.exception("Error leyendo el ambiente de pruebas")
                self.send_json(500, {"error": "No se pudo leer el ambiente de pruebas."})

        def do_POST(self) -> None:
            parts = self.path.removeprefix("/api/test/runs/").split("/")
            is_start = self.path == "/api/test/runs"
            is_retry = self.path.startswith("/api/test/runs/") and len(parts) == 2 and parts[1] == "retry-report"
            is_verify = self.path.startswith("/api/test/runs/") and len(parts) == 2 and parts[1] == "verify-destination"
            if not is_start and not is_retry and not is_verify:
                self.send_json(404, {"error": "Solo se admiten pruebas locales. No hay ejecutor Oracle."})
                drain_rejected_request(self)
                return
            if self.headers.get("Origin") != f"http://{self.headers.get('Host', '')}":
                self.send_json(403, {"error": "Origen no permitido."})
                drain_rejected_request(self)
                return
            if self.headers.get("Content-Type") != "application/json":
                self.send_json(415, {"error": "Se requiere application/json."})
                drain_rejected_request(self)
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 8192:
                    raise ValidationError("Tamano de solicitud no permitido.")
                payload = json.loads(self.rfile.read(length))
                if is_start:
                    if not isinstance(payload, dict) or set(payload) != {"parameters", "scenario"}:
                        raise ValidationError("Indique parametros y escenario, sin campos adicionales.")
                    run = sandbox.start(payload["parameters"], payload["scenario"])
                else:
                    if payload != {}:
                        raise ValidationError("Esta accion no admite nuevos parametros.")
                    run = sandbox.retry_report(parts[0]) if is_retry else sandbox.verify_destination(parts[0])
                self.send_json(202, run)
            except ConflictError as exc:
                self.send_json(409, {"error": str(exc)})
            except KeyError as exc:
                self.send_json(404, {"error": str(exc)})
            except (ValueError, UnicodeDecodeError) as exc:
                self.send_json(400, {"error": str(exc) if isinstance(exc, ValidationError)
                                    else "Solicitud JSON no valida."})
            except sqlite3.Error:
                logging.exception("No se pudo guardar la prueba")
                self.send_json(500, {"error": "No se pudo guardar la prueba."})

    return Handler


def main() -> None:
    parser = argparse.ArgumentParser(description=NOTICE)
    parser.add_argument("--port", type=int, default=8001)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    with ThreadingHTTPServer(("127.0.0.1", args.port), BaseHTTPRequestHandler) as server:
        sandbox = Sandbox(ROOT / "data" / "sandbox" / "runs.sqlite3")
        server.RequestHandlerClass = make_handler(sandbox)
        try:
            print(f"{NOTICE}\nAmbiente local: http://127.0.0.1:{args.port}", flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
        finally:
            sandbox.close()


if __name__ == "__main__":
    main()
