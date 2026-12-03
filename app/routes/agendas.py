"""Rutas del módulo de agendas de consulta y productividad (datos simulados)."""

from datetime import date, timedelta

from flask import abort, flash, redirect, render_template, request, url_for

from app.demo.agendas import (
    PRIORITY_LABEL,
    Cancellation,
    apply_cancellation,
    build_book,
    history_months,
    hospital_shift,
    impact,
    scores,
    slots_of,
    trend,
)
from app.demo.state import get_state
from app.routes.demo import ROLE_SHORT, WEEKDAY_NAMES, bp

MONTHS = [
    "enero",
    "febrero",
    "marzo",
    "abril",
    "mayo",
    "junio",
    "julio",
    "agosto",
    "septiembre",
    "octubre",
    "noviembre",
    "diciembre",
]
DEMO_CANCEL = ("EMP-021", date(2026, 12, 11))  # caso guiado: un viernes con citas prioritarias


@bp.app_template_filter("dia")
def long_day(value: date) -> str:
    return f"{WEEKDAY_NAMES[value.weekday()].lower()} {value.day} de {MONTHS[value.month - 1]}"


@bp.app_template_filter("pct")
def pct(value: float) -> str:
    return f"{round(value * 100)}%"


def _parse_day(text: str | None) -> date | None:
    try:
        return date.fromisoformat(text or "")
    except ValueError:
        return None


def _shift_text(state, shift) -> str | None:
    if shift is None:
        return None
    raw = next(t for t in state.clinic.raw["shift_types"] if t["code"] == shift.shift_code)
    return f"{raw['label']} {raw['start']}–{raw['end']} · {state.clinic.service_label(shift.service)}"


@bp.get("/agendas")
def agendas():
    state = get_state()
    book = build_book(state)
    today = state.today()
    start = _parse_day(request.args.get("semana"))
    if start is None:
        upcoming = [d for d in book.days if d >= today] or book.days
        start = upcoming[0]
    monday = start - timedelta(days=start.weekday())
    week = [d for d in book.days if monday <= d < monday + timedelta(days=7)]
    if not week:
        abort(404)
    rows = []
    for p in book.people:
        cells = []
        for d in week:
            items = book.of(p.id, d)
            cancelled = book.cancelled(p.id, d)
            shift = hospital_shift(state, p.id, d)
            cells.append(
                {
                    "day": d,
                    "count": len(items),
                    "slots": len(slots_of(p)),
                    "occupancy": book.occupancy(p.id, d),
                    "high": sum(1 for a in items if a.priority == "alta"),
                    "cancelled": cancelled,
                    "shift": shift,
                    "shift_text": _shift_text(state, shift),
                }
            )
        rows.append({"person": p, "role": ROLE_SHORT.get(p.role, p.role), "cells": cells})
    weeks = sorted({d - timedelta(days=d.weekday()) for d in book.days})
    i = weeks.index(monday)
    future = [a for a in book.appointments if a.day >= today]
    return render_template(
        "demo/agendas.html",
        rows=rows,
        week=week,
        today=today,
        prev_week=weeks[i - 1] if i > 0 else None,
        next_week=weeks[i + 1] if i + 1 < len(weeks) else None,
        totals={
            "appointments": len(future),
            "high": sum(1 for a in future if a.priority == "alta"),
            "people": len(book.people),
            "cancellations": len(book.cancellations),
        },
        demo_cancel=DEMO_CANCEL,
        demo_done=book.cancelled(*DEMO_CANCEL) is not None,
        has_roster=bool(state.proposals),
        cancellations=book.cancellations,
        book=book,
    )


@bp.get("/agendas/dia")
def agenda_day():
    state = get_state()
    book = build_book(state)
    day = _parse_day(request.args.get("d"))
    pid = request.args.get("p", "")
    if day is None or day not in book.days or pid not in {p.id for p in book.people}:
        abort(404)
    person = book.person(pid)
    taken = {a.start: a for a in book.of(pid, day)}
    slots = [{"start": s, "appointment": taken.get(s)} for s in slots_of(person)]
    shift = hospital_shift(state, pid, day)
    return render_template(
        "demo/agenda_day.html",
        person=person,
        day=day,
        slots=slots,
        count=len(taken),
        cancelled=book.cancelled(pid, day),
        shift_text=_shift_text(state, shift),
        priority_label=PRIORITY_LABEL,
        past=day < state.today(),
        book=book,
    )


@bp.route("/agendas/cancelar", methods=["GET", "POST"])
def agenda_cancel():
    state = get_state()
    book = build_book(state)
    day = _parse_day(request.values.get("d"))
    pid = request.values.get("p", "")
    if day is None or day not in book.days or pid not in {p.id for p in book.people}:
        abort(404)
    person = book.person(pid)
    if book.cancelled(pid, day):
        return redirect(url_for("demo.agenda_day", p=pid, d=day.isoformat()))
    if day < state.today():
        flash("Ese día ya pasó: solo se pueden cancelar días futuros.")
        return redirect(url_for("demo.agenda_day", p=pid, d=day.isoformat()))
    if request.method == "POST":
        cancellation = Cancellation(pid, day, reason="Motivo personal", reported=state.today())
        state.agenda_cancellations.append(cancellation)
        apply_cancellation(book, cancellation)
        moved = sum(1 for m in cancellation.moves if m.kind != "llamar")
        flash(
            f"Listo. {person.name} no atiende el {long_day(day)}. "
            f"{moved} citas quedaron reubicadas y los pacientes reciben el aviso."
        )
        return redirect(url_for("demo.agenda_day", p=pid, d=day.isoformat()))
    data = impact(state, book, pid, day)
    names = {p.id: p.name for p in book.people}
    return render_template(
        "demo/agenda_cancel.html",
        person=person,
        day=day,
        data=data,
        names=names,
        shift_text=_shift_text(state, data["shift"]),
        replacement_names=[state.clinic.employee_name(r) for r in data["replacements"]][:3],
        priority_label=PRIORITY_LABEL,
    )


@bp.get("/productividad")
def productivity():
    state = get_state()
    months = history_months()
    key = request.args.get("m", months[-1]["key"])
    if key not in {m["key"] for m in months}:
        key = months[-1]["key"]
    month = next(m for m in months if m["key"] == key)
    rows = scores(state, key)
    i = [m["key"] for m in months].index(key)
    previous = {s.professional.id: s for s in scores(state, months[i - 1]["key"])} if i > 0 else {}
    selected = request.args.get("p") or min(rows, key=lambda s: s.index).professional.id
    detail = next((s for s in rows if s.professional.id == selected), rows[0])
    team = {
        "attended": sum(s.attended for s in rows),
        "depended": sum(s.depended for s in rows),
        "own_late": sum(s.own_late for s in rows),
        "own": sum(s.own_cancelled for s in rows),
        "priority_due": sum(s.priority_due for s in rows),
        "priority_on_time": sum(s.priority_on_time for s in rows),
        "booked": sum(s.scheduled * s.professional.slot_minutes / 60 for s in rows),
        "available": sum(s.available_hours for s in rows),
        "effective": sum(s.effective_hours for s in rows),
    }
    return render_template(
        "demo/productivity.html",
        rows=sorted(rows, key=lambda s: s.index),
        month=month,
        months=months,
        previous=previous,
        detail=detail,
        detail_trend=list(zip(months, trend(state, detail.professional.id), strict=True)),
        team=team,
        role_short=ROLE_SHORT,
    )
