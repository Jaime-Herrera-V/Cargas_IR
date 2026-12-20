from datetime import date
import logging
from http.server import BaseHTTPRequestHandler

LAWS = {"20921": "Estatutos", "20986": "Leyes medicas"}

class ValidationError(ValueError):
    pass

def drain_rejected_request(handler: BaseHTTPRequestHandler) -> None:
    length = handler.headers.get("Content-Length", "")
    if not length.isascii() or not length.isdecimal():
        return
    digits = length.lstrip("0") or "0"
    if len(digits) > 4 or int(digits) > 8192:
        return
    size = int(digits)
    if not size:
        return
    handler.connection.settimeout(2)
    try:
        if len(handler.rfile.read(size)) != size:
            logging.warning("Solicitud rechazada con cuerpo incompleto.")
    except TimeoutError:
        logging.warning("Tiempo agotado al recibir el cuerpo de una solicitud rechazada.")

def validate_request(payload: object) -> dict[str, str | int]:
    if not isinstance(payload, dict):
        raise ValidationError("La solicitud debe ser un objeto JSON.")
    expected = {"law", "process", "phase", "application_year", "load_year", "load_month", "process_date"}
    if set(payload) != expected:
        raise ValidationError("Faltan parametros o se incluyeron campos no admitidos.")
    law = payload["law"]
    if not isinstance(law, str) or law not in LAWS:
        raise ValidationError("Seleccione una ley admitida.")
    values: dict[str, str | int] = {"law": law}
    for field, low, high in (
        ("process", 1, 11),
        ("phase", 1, 4),
        ("application_year", 1900, 9999),
        ("load_year", 1900, 9999),
        ("load_month", 1, 12),
    ):
        value = payload[field]
        if type(value) is not int or not low <= value <= high:
            raise ValidationError(f"{field}: ingrese un entero entre {low} y {high}.")
        values[field] = value
    raw_date = payload["process_date"]
    if not isinstance(raw_date, str):
        raise ValidationError("Ingrese la fecha de proceso en formato AAAA-MM-DD.")
    try:
        parsed_date = date.fromisoformat(raw_date)
    except ValueError as exc:
        raise ValidationError("La fecha de proceso no es valida.") from exc
    if parsed_date.isoformat() != raw_date:
        raise ValidationError("Ingrese la fecha de proceso en formato AAAA-MM-DD.")
    # No se asume que el periodo de carga coincida con la fecha de proceso.
    values["process_date"] = raw_date
    return values
