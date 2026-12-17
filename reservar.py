"""Reserva automática de puesto en FreeSoul Coworking (Oficina 3).

Reserva para hoy + 6 días (hora de Madrid) si ese día es laborable.
Prefiere el puesto 27; si no está libre, el primer puesto libre de la Oficina 3.

Variables de entorno:
  FREESOUL_PIN     PIN de cliente (obligatorio para reservar).
  DRY_RUN          "1" -> hace todo (incluido validar el PIN) menos confirmar la reserva.
  TARGET_DATE      Fecha a reservar (dd/mm/aaaa) para pruebas; por defecto hoy + 6.
  PREFERRED_DESK   Número de puesto preferido (obligatorio).
  OFFICE           Oficina permitida (obligatorio).
  CRON_SCHEDULE    Lo rellena GitHub Actions en las ejecuciones programadas: solo actúan entre las 06:30 y las 12:00 de Madrid.
  RANDOM_WINDOW    "HH:MM-HH:MM" -> espera hasta una hora aleatoria de esa franja (hora de Madrid).
  EXCLUDED_DATES   Opcional. Fechas en las que no reservar, separadas por comas. Sin año se repiten cada año:
                   "24/12-08/01, 15/08, 01/05/2027, 10/03/2027-14/03/2027".
"""

import os
import random
import re
import sys
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup

BASE = "https://freesoulcoworking.com/reservas/"
ACTION = BASE + "?option=com_vikrentitems&Itemid=380"
START_URL = BASE + "?option=com_vikrentitems&view=vikrentitems&Itemid=380"
AJAX_URL = "https://freesoulcoworking.com/wp-admin/admin-ajax.php"
PANEL_URL = "https://freesoulcoworking.com/user-panel/?option=com_vikrentitems&view=userorders&Itemid=3530"
CATEGORY_COWORKING = "5"
TIMESLOT_1_DIA = "8"
MADRID = ZoneInfo("Europe/Madrid")

# Las dos entradas cron del workflow (UTC). Solo una corresponde a las 12:00 de Madrid según la época del año.
# Las ejecuciones programadas están en UTC y cubren verano e invierno; solo actúan dentro de esta franja
# de Madrid. Varias pueden caer dentro: la primera reserva y las demás ven la reserva y no hacen nada.
SCHEDULE_FROM = (6, 30)
SCHEDULE_UNTIL = (12, 0)


def log(msg):
    print(f"[{datetime.now(MADRID):%H:%M:%S}] {msg}", flush=True)


def fail(msg):
    log("ERROR: " + msg)
    sys.exit(1)


def form_fields(form):
    """Serializa un <form> como lo haría el navegador (sin botones submit)."""
    data = []
    for el in form.find_all(["input", "select", "textarea"]):
        name = el.get("name")
        if not name or el.has_attr("disabled"):
            continue
        if el.name == "input":
            typ = (el.get("type") or "text").lower()
            if typ in ("submit", "button", "image", "reset", "file"):
                continue
            if typ in ("checkbox", "radio") and not el.has_attr("checked"):
                continue
            data.append((name, el.get("value", "on" if typ in ("checkbox", "radio") else "")))
        elif el.name == "select":
            opt = el.find("option", selected=True) or el.find("option")
            data.append((name, opt.get("value", opt.text) if opt else ""))
        else:
            data.append((name, el.text or ""))
    return data


def set_field(data, name, value):
    data[:] = [(k, v) for k, v in data if k != name]
    data.append((name, value))


def existing_booking(s, pin, target):
    """Entra en el panel de usuario con el PIN y devuelve la reserva activa que cubra `target`, si existe."""
    r = s.post(PANEL_URL, data={"confirmnumber": pin}, timeout=30)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")
    if "CLEAR_PIN" not in r.text:
        fail("No he podido entrar en el panel de usuario con el PIN para comprobar reservas existentes.")
    for card in soup.select(".vri-booking-card"):
        text = card.get_text(" ", strip=True)
        badge = card.select_one(".vri-badge")
        status = badge.get_text(strip=True) if badge else ""
        if re.search(r"cancel", status, re.I):
            continue
        ini = re.search(r"Fecha Inicio:\s*(\d{2}/\d{2}/\d{4})", text)
        fin = re.search(r"Fecha Fin:\s*(\d{2}/\d{2}/\d{4})", text)
        if not ini:
            continue
        d1 = datetime.strptime(ini.group(1), "%d/%m/%Y").date()
        d2 = datetime.strptime(fin.group(1), "%d/%m/%Y").date() if fin else d1
        if d1 <= target <= d2:
            title = card.find(["h4", "h3", "h5"])
            return f"{title.get_text(strip=True) if title else 'reserva'} ({status})"
    return None


class BadRange(ValueError):
    """Rango bien escrito pero incoherente (se muestra el motivo al usuario)."""


def parse_day(text):
    """'dd/mm' -> (mes, día) que se repite cada año; 'dd/mm/aaaa' -> fecha concreta."""
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})(?:/(\d{4}))?", text.strip())
    if not m:
        raise ValueError(text)
    day, month, year = int(m.group(1)), int(m.group(2)), m.group(3)
    d = datetime(int(year) if year else 2000, month, day).date()  # 2000 es bisiesto: admite 29/02
    return d if year else (month, day)


def parse_excluded_dates(value):
    """Convierte EXCLUDED_DATES en una lista de (texto, comprobación). Falla si hay algo mal escrito."""
    rules = []
    for entry in filter(None, (e.strip() for e in re.split(r"[,;\n]", value or ""))):
        try:
            parts = entry.split("-")
            if len(parts) == 1:
                a = parse_day(parts[0])
                if isinstance(a, tuple):
                    rules.append((entry, lambda t, a=a: (t.month, t.day) == a))
                else:
                    rules.append((entry, lambda t, a=a: t == a))
            elif len(parts) == 2:
                a, b = parse_day(parts[0]), parse_day(parts[1])
                if isinstance(a, tuple) != isinstance(b, tuple):
                    raise BadRange("pon el año en las dos fechas del rango o en ninguna")
                if isinstance(a, tuple):
                    if a <= b:
                        rules.append((entry, lambda t, a=a, b=b: a <= (t.month, t.day) <= b))
                    else:  # cruza el cambio de año, p. ej. 24/12-08/01
                        rules.append((entry, lambda t, a=a, b=b: (t.month, t.day) >= a or (t.month, t.day) <= b))
                else:
                    if a > b:
                        raise BadRange("la fecha de inicio es posterior a la de fin")
                    rules.append((entry, lambda t, a=a, b=b: a <= t <= b))
            else:
                raise ValueError(entry)
        except ValueError as e:
            detail = f" ({e})" if isinstance(e, BadRange) else ""
            fail(f"EXCLUDED_DATES: no entiendo '{entry}'{detail}. Usa dd/mm, dd/mm/aaaa o rangos como "
                 f"24/12-08/01, separados por comas.")
    return rules


def excluded_by(rules, target):
    """Devuelve el texto de la regla que excluye `target`, o None."""
    return next((entry for entry, check in rules if check(target)), None)


def should_run_now(now):
    """Las ejecuciones programadas solo actúan dentro de la franja de Madrid; las manuales siempre."""
    if not os.environ.get("CRON_SCHEDULE", "").strip():
        return True  # ejecución manual
    return SCHEDULE_FROM <= (now.hour, now.minute) < SCHEDULE_UNTIL


def wait_random(window):
    """Espera hasta un momento aleatorio de la franja (si ya ha empezado, entre ahora y el final)."""
    ini, fin = [datetime.strptime(x.strip(), "%H:%M").time() for x in window.split("-")]
    now = datetime.now(MADRID)
    start = max(now, now.replace(hour=ini.hour, minute=ini.minute, second=0, microsecond=0))
    end = now.replace(hour=fin.hour, minute=fin.minute, second=0, microsecond=0)
    if start >= end:
        log(f"Ya ha pasado la franja {window}: reservo ahora.")
        return
    when = start + timedelta(seconds=random.uniform(0, (end - start).total_seconds()))
    log(f"Reservaré a las {when:%H:%M:%S} (hora de Madrid).")
    time.sleep(max(0, (when - datetime.now(MADRID)).total_seconds()))


def main():
    dry_run = os.environ.get("DRY_RUN", "") == "1"
    pin = os.environ.get("FREESOUL_PIN", "").strip()
    preferred = os.environ.get("PREFERRED_DESK", "").strip()
    office = os.environ.get("OFFICE", "").strip()
    for name, value in (("PREFERRED_DESK", preferred), ("OFFICE", office)):
        if not value.isdigit():
            fail(f"Falta la variable {name} (o no es un número). Créala en Settings → Secrets and variables "
                 f"→ Actions → Variables.")
    excluded = parse_excluded_dates(os.environ.get("EXCLUDED_DATES", ""))

    now = datetime.now(MADRID)
    if not should_run_now(now):
        log(f"Ejecución programada fuera de la franja ({now:%H:%M} en Madrid). Salgo.")
        return

    if os.environ.get("TARGET_DATE"):
        target = datetime.strptime(os.environ["TARGET_DATE"], "%d/%m/%Y").date()
    else:
        target = (now + timedelta(days=6)).date()
    if target.weekday() >= 5:
        log(f"{target:%d/%m/%Y} es fin de semana. No hay nada que reservar.")
        return
    rule = excluded_by(excluded, target)
    if rule:
        log(f"{target:%d/%m/%Y} está en tus fechas excluidas ({rule}). No reservo.")
        return

    if os.environ.get("RANDOM_WINDOW"):
        wait_random(os.environ["RANDOM_WINDOW"])

    fecha = target.strftime("%d/%m/%Y")
    log(f"Reservando para {fecha} (Oficina {office}, preferido puesto {preferred})"
        + (" [MODO PRUEBA]" if dry_run else ""))

    s = requests.Session()
    s.headers["User-Agent"] = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                               "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
    s.get(START_URL, timeout=30).raise_for_status()

    # 0) ¿Ya tengo reserva ese día? (evita duplicados)
    if pin:
        found = existing_booking(s, pin, target)
        if found:
            log(f"Ya tienes reserva el {fecha}: {found}. No reservo.")
            return
        log(f"No tienes ninguna reserva el {fecha}.")

    # 1) Búsqueda de disponibilidad
    r = s.post(ACTION, data={
        "option": "com_vikrentitems", "task": "search",
        "pickupdate": fecha, "releasedate": fecha,
        "timeslot": TIMESLOT_1_DIA, "categories": CATEGORY_COWORKING, "hotdesk": "",
        "pickuph": "08", "pickupm": "00", "releaseh": "22", "releasem": "00",
        "Itemid": "380",
    }, timeout=30)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")

    desks = []
    pattern = re.compile(r"Puesto\s*n[ºo°]\s*(\d+)\s*-\s*Office\s*(\d+)", re.I)
    for form in soup.find_all("form"):
        if not form.find("input", attrs={"name": "itemopt"}):
            continue
        m = pattern.search(form.get_text(" ", strip=True))
        if m and m.group(2) == office:
            desks.append((m.group(1), form))
    log("Libres en Oficina %s: %s" % (office, ", ".join(d for d, _ in desks) or "ninguno"))
    if not desks:
        fail(f"No hay puestos libres en la Oficina {office} para {fecha}.")

    desk, form = next(((d, f) for d, f in desks if d == preferred), desks[0])
    log(f"Elegido puesto {desk}")

    # 2) Seleccionar puesto (pantalla de precio y opciones)
    r = s.post(form.get("action") or START_URL, data=form_fields(form), timeout=30)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")
    form = next((f for f in soup.find_all("form")
                 if f.find("input", attrs={"name": "task", "value": "oconfirm"})
                 and f.find("input", attrs={"name": "elemid"})), None)
    if not form:
        fail("No encuentro la pantalla de opciones del puesto.")

    # 3) Pasar a la confirmación
    r = s.post(form.get("action") or ACTION, data=form_fields(form), timeout=30)
    r.raise_for_status()
    confirm_url = r.url
    soup = BeautifulSoup(r.text, "html.parser")
    vri = soup.find("form", attrs={"name": "vri"})
    if not vri:
        fail("No encuentro el formulario de confirmación.")
    total = vri.find("input", attrs={"name": "totdue"})
    log(f"Llego a la confirmación (precio mostrado {total['value'] if total else '?'} EUR, lo cubre el plan).")

    if not pin:
        if dry_run:
            log("Sin PIN: paro aquí.")
            return
        fail("Falta FREESOUL_PIN.")

    # 4) Buscar cliente por PIN (recuadro "PIN / DNI / CIF" + Buscar)
    m = re.search(r"action=vri_quickid_search&query=.*?&nonce=([0-9a-f]+)", r.text)
    if not m:
        fail("No encuentro el buscador de cliente por PIN en la página.")
    r = s.post(AJAX_URL, data={"action": "vri_quickid_search", "query": pin, "nonce": m.group(1)},
               headers={"Referer": confirm_url, "X-Requested-With": "XMLHttpRequest"}, timeout=30)
    r.raise_for_status()
    try:
        resp = r.json()
    except ValueError:
        fail("Respuesta inesperada al buscar el PIN.")
    customer = resp.get("customer") if resp.get("success") else None
    if not customer:
        fail("PIN no encontrado.")
    plan = (customer.get("plan_name") or "").strip()
    log(f"Cliente encontrado: {customer.get('first_name', '')}. Plan: {plan or 'ninguno'}")
    if not plan:
        fail("El cliente no tiene plan activo: la reserva se cobraría. No reservo.")

    # 5) Rellenar datos, aceptar términos y preparar la confirmación
    data = form_fields(vri)
    for key, value in (customer.get("cfields") or {}).items():
        if value:
            set_field(data, f"vrif{key}", value)
    set_field(data, "vrif14", "VRYES")          # He leído y acepto los términos y condiciones
    set_field(data, "saveorder", "Confirmar Reserva")

    missing = [k for k, v in data if re.fullmatch(r"vrif(2|3|4|5|6|15|24)", k) and not v]
    if missing:
        fail("Faltan datos obligatorios tras el PIN: " + ", ".join(missing))

    if dry_run:
        log("MODO PRUEBA: todo correcto, no confirmo la reserva.")
        return

    # 6) Confirmar la reserva
    r = s.post(vri.get("action") or ACTION, data=data, timeout=60)
    r.raise_for_status()
    text = BeautifulSoup(r.text, "html.parser").get_text(" ", strip=True)
    ok = "view=order" in r.url and re.search(r"Reserva confirmada", text, re.I)
    if not ok:
        log("Texto de la respuesta: " + text[:1500])
        fail("No he podido verificar que la reserva se haya confirmado. Revísalo en la web.")
    num = re.search(r"N[ºo°] DE RESERVA\s*#?(\d+)", text, re.I)
    paid = re.search(r"TOTAL PAGADO\s*€\s*([\d.,]+)", text, re.I)
    log(f"Reserva confirmada #{num.group(1) if num else '?'}: puesto {desk}, Oficina {office}, {fecha}. "
        f"Total pagado: {paid.group(1) if paid else '?'} EUR")
    if paid and float(paid.group(1).replace(",", ".")) > 0:
        fail("La reserva se ha hecho pero NO ha salido gratis. Revisa tu plan.")

if __name__ == "__main__":
    main()
