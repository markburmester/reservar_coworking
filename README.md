# Reserva de puesto de coworking

Reserva automáticamente un puesto para hoy + 6 días (solo días laborables), con GitHub Actions.

- Prefiere un puesto concreto (`PREFERRED_DESK`, por defecto 27) y, si no está libre, el primero libre de la oficina indicada (`OFFICE`, por defecto 3).
- Antes de reservar comprueba en el panel de usuario si ya hay reserva ese día, para no duplicar.
- Se ejecuta de martes a sábado a una hora aleatoria entre las 7:00 y las 8:00 (hora de Madrid).

## Configuración

1. Secreto del repositorio `FREESOUL_PIN` (Settings → Secrets and variables → Actions).
2. Prueba: Actions → «Reserva coworking» → Run workflow con el modo prueba marcado (no confirma la reserva).

## Ejecutar en local

```bash
pip install -r requirements.txt
DRY_RUN=1 FREESOUL_PIN=... python reservar.py
```
