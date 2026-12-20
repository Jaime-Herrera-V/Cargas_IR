# API local

El servidor escucha en `127.0.0.1`; no ofrece una API de ejecución real.

| Método y ruta | Función |
|---|---|
| `GET /api/test/config` | Opciones de prueba y aviso de aislamiento. |
| `GET /api/test/runs` | Últimas 50 ejecuciones. |
| `GET /api/test/runs/{id}` | Estado y evidencia de una ejecución. |
| `GET /api/test/runs/{id}/excel` | Excel si la ejecución terminó correctamente. |
| `POST /api/test/runs` | Iniciar una prueba local. |
| `POST /api/test/runs/{id}/retry-report` | Reintentar solo un Excel pendiente. |
| `POST /api/test/runs/{id}/verify-destination` | Consultar el efecto preparado para un escenario incierto. |

Ejemplo de cuerpo para iniciar una prueba:

```json
{
  "parameters": {
    "law": "20986",
    "phase": 3,
    "process": 10,
    "application_year": 2025,
    "load_year": 2026,
    "load_month": 12,
    "process_date": "2026-12-16"
  },
  "scenario": "seeded"
}
```

Los `POST` requieren `Content-Type: application/json` y la cabecera `Origin`
igual al origen HTTP del servidor. Se admite una sola prueba activa. Los
mensajes y estados se refieren exclusivamente al entorno local.
