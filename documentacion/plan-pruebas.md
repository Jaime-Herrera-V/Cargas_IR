# Plan de pruebas de la versión pública

## Alcance

La versión pública demuestra el flujo con SQLite y datos sintéticos; no ejecuta
procedimientos externos. Las pruebas usan bases temporales y no requieren una
conexión de red.

## Ejecución

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

El 20 de diciembre de 2026 se ejecutaron dos pruebas automatizadas:

| Caso | Entrada / acción | Resultado observado |
|---|---|---|
| Combinaciones y Excel | 2 leyes × 4 fases × 11 procesos, datos precargados | 88 ejecuciones completas; cada una con 3 filas en origen y destino, sin diferencias, y total de Excel comprobado. |
| Barreras | Fecha sin datos y diferencia de conciliación | Ambas pruebas bloqueadas y descarga de Excel rechazada. |

Además, se observó en navegador el caso de Ley 20.986, fase III, proceso 10,
postulación 2025 y carga diciembre de 2026 con fecha 16/12/2026: 3 filas en
origen y destino, cero diferencias y conteos de 2, 7 y 12, total 21.

Las 91 pruebas y la cobertura del motor informadas para el proyecto local
completo son otra medición; no se atribuyen a esta versión pública depurada.
El uso de datos sintéticos no acredita integración real ni éxito de JOBs
externos.

## Sesión con usuario

Pendiente de realizar y registrar. La prueba automatizada y la observación en
navegador no sustituyen por sí mismas una sesión de evaluación con usuario.
