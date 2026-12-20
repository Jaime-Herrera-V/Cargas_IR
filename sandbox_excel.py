"""Exportacion exclusiva de datos locales del ambiente local."""

from datetime import date
from io import BytesIO
from typing import TypedDict

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side


class FixtureRow(TypedDict):
    cantidad: int
    estado: str
    resolucion: int
    fecha_carga: str
    codigo_servicio: str


def build_workbook(parameters: dict[str, str | int], rows: list[FixtureRow],
                   run_id: str) -> bytes:
    if not rows:
        raise ValueError("No hay resultados locales para exportar.")
    phase = parameters["phase"]
    if type(phase) is not int or not 1 <= phase <= 4:
        raise ValueError("Fase no valida.")
    roman = ("I", "II", "III", "IV")[phase - 1]
    process_date = date.fromisoformat(str(parameters["process_date"]))
    workbook = Workbook()
    sheet = workbook.active
    if sheet is None:
        raise RuntimeError("No se pudo crear la hoja del Excel.")
    sheet.title = "PRUEBA - Resultados"
    sheet.merge_cells("A1:F1")
    sheet["A1"] = "PRUEBA LOCAL - DATOS LOCALES - NO ENVIAR AL CLIENTE"
    sheet["A1"].font = Font(bold=True, color="9C0006")
    sheet["A2"] = f"Detalle: {process_date:%d-%m-%Y}"
    law = str(parameters["law"])
    sheet["A3"] = f"Ley {law[:2]}.{law[2:]}"
    sheet["A5"] = (
        f"P{parameters['process']}: Fase {roman} "
        f"(Anio de postulacion {parameters['application_year']})"
    )
    sheet.merge_cells("A7:F7")
    sheet["A7"] = f"Etapa {roman} Proceso {parameters['process']} - PRUEBA"
    sheet.merge_cells("A8:F8")
    sheet["A8"] = f"Carga IR Etapa {roman} - SOLO DATOS LOCALES"
    sheet.merge_cells("A9:F9")
    sheet["A9"] = process_date
    sheet["A9"].number_format = "DD/MM/YYYY"
    by_resolution = phase >= 3
    resolutions = sorted({row["resolucion"] for row in rows})
    summary = (
        "Resoluciones LOCALES: " + ", ".join(map(str, resolutions))
        if by_resolution else "Total LOCAL por servicios de prueba"
    )
    for column, value in enumerate((
        "", "Cantidad", "Estado" if by_resolution else "Proceso",
        "Num. Resolucion" if by_resolution else "Servicio local",
        "Fecha de carga", summary,
    ), start=1):
        sheet.cell(10, column, value)
    for index, row in enumerate(rows, start=11):
        values = (
            row["cantidad"],
            row["estado"] if by_resolution else parameters["process"],
            row["resolucion"] if by_resolution else row["codigo_servicio"],
            date.fromisoformat(row["fecha_carga"]),
        )
        for column, value in enumerate(values, start=2):
            sheet.cell(index, column, value)
        sheet.cell(index, 5).number_format = "DD/MM/YYYY"
    last = 10 + len(rows)
    total = sum(row["cantidad"] for row in rows)
    sheet.merge_cells(start_row=11, start_column=6, end_row=last + 1, end_column=6)
    sheet.cell(11, 6, total)
    sheet.cell(last + 1, 1, "Total de conteos LOCALES")
    sheet.cell(last + 1, 2, total)
    border = Border(*(Side(style="thin", color="000000"),) * 4)
    for row in sheet.iter_rows(min_row=7, max_row=last + 1, max_col=6):
        for cell in row:
            cell.border = border
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            if cell.row >= 11 and cell.column >= 2:
                cell.fill = PatternFill("solid", fgColor="FFFF00")
    for column, width in zip("ABCDEF", (29, 15, 23, 22, 18, 32)):
        sheet.column_dimensions[column].width = width
    sheet.row_dimensions[10].height = 48
    sheet.freeze_panes = "B11"
    sheet.print_options.horizontalCentered = True
    sheet.print_title_rows = "1:10"
    notes = workbook.create_sheet("Trazabilidad PRUEBA")
    for row in (
        ("AMBIENTE", "PRUEBA LOCAL SIN ORACLE"),
        ("Ejecucion", run_id),
        ("Periodo de carga", f"{parameters['load_year']}-{int(parameters['load_month']):02}"),
        ("Origen", "Datos sinteticos; no proceden de MINSAL ni de personas reales."),
        ("Conteo", "Total del conjunto local; no acredita personas unicas ni cargas reales."),
        ("Uso", "NO ENVIAR AL CLIENTE. No es un formato oficial aprobado."),
    ):
        notes.append(row)
    notes.column_dimensions["A"].width = 25
    notes.column_dimensions["B"].width = 95
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()
