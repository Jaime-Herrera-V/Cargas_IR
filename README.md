# Cargas IR — demostración local

Aplicación académica local para mostrar selección de parámetros, seguimiento,
transferencia SQLite, conciliación y exportación Excel. Usa datos sintéticos.
No conecta a sistemas externos ni ejecuta cargas reales. El alcance publicado
se limita a la demostración con filas agregadas.

## Inicio en Windows

Requiere Python 3.13. En PowerShell:

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe seed_local_demo.py
.\.venv\Scripts\python.exe sandbox.py
```

Abrir http://127.0.0.1:8001. Seleccionar «Datos locales precargados»:
postulación 2025, carga diciembre 2026 y fecha 16/12/2026. Hay datos para
dos leyes, cuatro fases y once procesos (88 combinaciones; tres servicios).
Los demás escenarios generan o alteran datos de prueba. Detener con Ctrl+C.
No ejecutar dos instancias sobre la misma base local.

## Arquitectura

Navegador → servidor Python → SQLite (origen, destino, historial) → XLSX.
Una ejecución correcta compara filas y multiplicidades antes de permitir el
reporte. Los JOBs y la preverificación son simulaciones locales. El Excel
está marcado como prueba y no debe enviarse al cliente.

Las pruebas usan SQLite temporal:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests
```

Esta versión pública excluye integración y estructuras internas de sistemas
externos; no constituye una implementación productiva.

## Documentación

- [Diagrama de arquitectura](diagramas/arquitectura.svg)
- [Modelo de datos local](diagramas/modelo-datos.svg)
- [Manual de usuario](documentacion/manual-usuario.docx)
- [Informe ejecutivo](documentacion/informe-ejecutivo.docx)
- [Plan y resultados de pruebas](documentacion/plan-pruebas.md)
- [Plantilla de sesión con usuario](documentacion/registro-prueba-usuario.docx)
- [API local](documentacion/api.md)
