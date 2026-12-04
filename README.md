# Reserva de puesto de coworking

Reserva automáticamente tu puesto para hoy + 6 días (solo días laborables), con GitHub Actions.

- Reserva tu puesto preferido y, si no está libre, el primero libre de tu oficina. Nunca reserva en otra oficina.
- Antes de reservar mira en tu panel de usuario si ya tienes reserva ese día, para no duplicarla.
- Se ejecuta de martes a sábado a una hora aleatoria entre las 7:00 y las 8:00 (hora de Madrid).
- Solo confirma si tu PIN tiene un plan activo (si no, la reserva se cobraría y no la hace).

## Cómo usarlo (cada persona en su propio repositorio)

### 1. Haz tu copia

Pulsa **Use this template → Create a new repository** (arriba a la derecha en esta página).
Ponle el nombre que quieras y elige **Public** (en público, GitHub Actions es gratis e ilimitado).

> Si en vez de eso haces un **fork**, entra en la pestaña **Actions** de tu fork y pulsa
> **I understand my workflows, go ahead and enable them**. En los forks, las ejecuciones
> programadas vienen desactivadas hasta que lo haces.

### 2. Guarda tu PIN como secreto

En tu repositorio: **Settings → Secrets and variables → Actions → pestaña Secrets → New repository secret**

| Nombre | Valor |
|---|---|
| `FREESOUL_PIN` | Tu PIN de FreeSoul |

Los secretos van cifrados: nadie los ve, ni en el código ni en los logs, aunque el repositorio sea público.

### 3. Crea tus variables

Mismo sitio, pero en la **pestaña Variables → New repository variable**:

| Nombre | Valor | Ejemplo |
|---|---|---|
| `PREFERRED_DESK` | Número de tu puesto preferido | `27` |
| `OFFICE` | Número de tu oficina | `3` |

Son obligatorias: si falta alguna, el workflow falla y no reserva nada.

### 4. Haz una prueba

**Actions → Reserva coworking → Run workflow**, con **Modo prueba** marcado (viene marcado por defecto).
Hace todo menos confirmar la reserva. En el log del paso **Reservar** debería terminar con:

```
Cliente encontrado: <tu nombre>. Plan: <tu plan>
MODO PRUEBA: todo correcto, no confirmo la reserva.
```

o, si ya tienes reserva ese día, `Ya tienes reserva el ...`.

A partir de ahí se ejecuta solo cada día. Si alguna vez falla (no hay puesto libre, PIN incorrecto…),
GitHub te avisa por email.

## Lanzarlo a mano

En **Run workflow** puedes rellenar:

- **Modo prueba**: márcalo para no confirmar la reserva.
- **Fecha a reservar** (`dd/mm/aaaa`): vacío = hoy + 6 días.
- **Puesto**: solo para esta ejecución; vacío = tu variable `PREFERRED_DESK`.

## Disparador externo (opcional, más puntual que el horario de GitHub)

GitHub no garantiza las ejecuciones programadas. Para más fiabilidad, un servicio como
[cron-job.org](https://cron-job.org) puede lanzar el workflow cada mañana (martes a sábado, 06:45 Madrid):

- **URL** (método POST): `https://api.github.com/repos/<usuario>/<repo>/actions/workflows/reserva.yml/dispatches`
- **Cabeceras**: `Authorization: Bearer <token>`, `Accept: application/vnd.github+json`,
  `X-GitHub-Api-Version: 2022-11-28`, `Content-Type: application/json`
- **Cuerpo**: `{"ref":"main","inputs":{"dry_run":"false","aleatorio":"true"}}`
- **Token**: fine-grained token de GitHub con acceso solo a este repositorio y permiso *Actions: Read and write*.

Con `aleatorio` espera a una hora aleatoria entre 7:00 y 8:00 y va en la misma cola que las programadas,
así que nunca reservan dos veces.

## Ejecutar en local

```bash
pip install -r requirements.txt
DRY_RUN=1 FREESOUL_PIN=... PREFERRED_DESK=27 OFFICE=3 python reservar.py
```

## A tener en cuenta

- En repositorios públicos, GitHub **desactiva las ejecuciones programadas tras 60 días sin cambios** en el
  repositorio. Te avisa por email y se reactivan desde la pestaña Actions con un clic.
