"""Agendas de consulta, impacto de una cancelación y productividad por profesional (datos simulados).

Las citas de diciembre se generan de forma determinista a partir de la plantilla semanal de cada
profesional, así la demo muestra siempre lo mismo. En producción vendrían del sistema de agendamiento
del hospital (ver docs/modulo_productividad.md).
"""

import json
import random
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

from app.demo.state import DemoState
from engine.checks import suggest_replacements

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"
PRIORITY_ORDER = {"alta": 0, "media": 1, "normal": 2}
PRIORITY_LABEL = {"alta": "Prioridad alta", "media": "Prioridad media", "normal": "Normal"}


def _load() -> dict:
    with (FIXTURES / "demo_agendas.json").open(encoding="utf-8") as f:
        return json.load(f)


CONFIG = _load()


@dataclass(frozen=True)
class Professional:
    id: str
    name: str
    role: str
    site: str
    blocks: tuple[tuple[str, str], ...]
    contract: str = "planta"  # planta o ops (prestación de servicios)

    @property
    def contract_label(self) -> str:
        return CONFIG["contracts"][self.contract]["label"]

    @property
    def slot_minutes(self) -> int:
        return CONFIG["slot_minutes"][self.role]

    @property
    def in_roster(self) -> bool:
        return self.id.startswith("EMP-")


@dataclass
class Appointment:
    id: str
    professional_id: str
    day: date
    start: str
    patient: str  # seudónimo: nunca nombre ni documento
    visit_type: str
    priority: str  # alta, media o normal
    reason: str = ""  # solo la ve el profesional tratante
    minutes: int = 30
    status: str = "agendada"  # agendada, reubicada, por llamar

    @property
    def end(self) -> str:
        return _add_minutes(self.start, self.minutes)


@dataclass
class Move:
    appointment: Appointment
    kind: str  # cubre otro profesional, mismo profesional otro día, por llamar
    professional_id: str | None = None
    day: date | None = None
    start: str | None = None
    note: str = ""
    from_start: str = ""  # hora original, antes de reubicar


@dataclass
class Cancellation:
    professional_id: str
    day: date
    reason: str = "Motivo personal"
    reported: date | None = None
    moves: list[Move] = field(default_factory=list)


def _add_minutes(hhmm: str, minutes: int) -> str:
    t = datetime.strptime(hhmm, "%H:%M") + timedelta(minutes=minutes)
    return t.strftime("%H:%M")


def professionals(state: DemoState) -> list[Professional]:
    result = []
    for p in CONFIG["professionals"]:
        name = p.get("name") or state.clinic.employee_name(p["id"])
        result.append(
            Professional(
                p["id"], name, p["role"], p["site"], tuple(tuple(b) for b in p["blocks"]), p["contract"]
            )
        )
    return result


def slots_of(professional: Professional) -> list[str]:
    result = []
    for start, end in professional.blocks:
        t = start
        while t < end:
            result.append(t)
            t = _add_minutes(t, professional.slot_minutes)
    return result


def consultation_days(state: DemoState) -> list[date]:
    clinic = state.clinic
    return [clinic.date_of(d) for d in range(clinic.days) if clinic.is_business_day(d)]


def _pick(rng: random.Random, options: list) -> str:
    roll, acc = rng.random(), 0.0
    for value, weight in options:
        acc += weight
        if roll < acc:
            return value
    return options[-1][0]


@dataclass
class AgendaBook:
    """Agenda del mes con las cancelaciones aplicadas en esta sesión de la demo."""

    people: list[Professional]
    days: list[date]
    appointments: list[Appointment]
    cancellations: list[Cancellation]

    def person(self, professional_id: str) -> Professional:
        return next(p for p in self.people if p.id == professional_id)

    def of(self, professional_id: str, day: date) -> list[Appointment]:
        return sorted(
            (a for a in self.appointments if a.professional_id == professional_id and a.day == day),
            key=lambda a: a.start,
        )

    def cancelled(self, professional_id: str, day: date) -> Cancellation | None:
        return next(
            (c for c in self.cancellations if c.professional_id == professional_id and c.day == day), None
        )

    def free_slots(self, professional_id: str, day: date) -> list[str]:
        if day not in self.days or self.cancelled(professional_id, day):
            return []
        taken = {a.start for a in self.appointments if a.professional_id == professional_id and a.day == day}
        return [s for s in slots_of(self.person(professional_id)) if s not in taken]

    def occupancy(self, professional_id: str, day: date) -> float:
        total = len(slots_of(self.person(professional_id)))
        return len(self.of(professional_id, day)) / total if total else 0.0


def build_book(state: DemoState) -> AgendaBook:
    people = professionals(state)
    days = consultation_days(state)
    appointments: list[Appointment] = []
    counter = 1000
    for p in people:
        rng = random.Random(f"agenda-{p.id}")  # noqa: S311  (determinista a propósito: datos de demo)
        types = CONFIG["visit_types"][p.role]
        for d in days:
            for start in slots_of(p):
                if rng.random() > 0.86:
                    continue
                counter += 1
                roll = rng.random()
                priority = "alta" if roll < 0.12 else "media" if roll < 0.3 else "normal"
                reason = rng.choice(CONFIG["priority_reasons"][priority]) if priority != "normal" else ""
                appointments.append(
                    Appointment(
                        id=f"C-{counter}",
                        professional_id=p.id,
                        day=d,
                        start=start,
                        patient=f"P-{rng.randint(1000, 9999)}",
                        visit_type=_pick(rng, types),
                        priority=priority,
                        reason=reason,
                        minutes=p.slot_minutes,
                    )
                )
    book = AgendaBook(people, days, appointments, [])
    for c in state.agenda_cancellations:
        apply_cancellation(book, c)
    return book


def hospital_shift(state: DemoState, professional_id: str, day: date):
    """Turno del cuadro ese día (si el profesional está en el cuadro y ya hay cuadro generado)."""
    if not state.proposals or not professional_id.startswith("EMP-"):
        return None
    index = state.selected if state.selected is not None else 0
    d = state.clinic.day_index(day)
    if not 0 <= d < state.clinic.days:
        return None
    return state.proposals[index].at(professional_id, d)


def plan_cancellation(book: AgendaBook, professional_id: str, day: date) -> list[Move]:
    """Propone qué hacer con cada cita que se cae.

    Prioridad alta: verla lo antes posible, aunque sea con otro profesional (máximo 3 días).
    Prioridad media y normal: primero el mismo profesional en otro día, por continuidad del tratamiento;
    si no hay espacio dentro del plazo, otro profesional del mismo cargo.
    """
    person = book.person(professional_id)
    peers = [p for p in book.people if p.role == person.role and p.id != professional_id]
    taken: set[tuple[str, date, str]] = set()
    windows = CONFIG["priority_window_days"]

    def free(pid: str, d: date) -> list[str]:
        return [s for s in book.free_slots(pid, d) if (pid, d, s) not in taken]

    def later_days(limit: int) -> list[date]:
        return [d for d in book.days if day < d <= day + timedelta(days=limit)]

    moves: list[Move] = []
    for a in sorted(book.of(professional_id, day), key=lambda a: (PRIORITY_ORDER[a.priority], a.start)):
        window = windows[a.priority]
        move = None
        if a.priority == "alta":
            # Mismo día y misma hora con un colega; si no, el primer espacio disponible en el plazo.
            for peer in peers:
                if a.start in free(peer.id, day):
                    move = Move(a, "cubre", peer.id, day, a.start, "Misma hora, otro profesional")
                    break
            if move is None:
                for d in later_days(window):
                    for pid in [professional_id, *[p.id for p in peers]]:
                        slots = free(pid, d)
                        if slots:
                            kind = "reagenda" if pid == professional_id else "cubre"
                            move = Move(a, kind, pid, d, slots[0], "Primer espacio disponible")
                            break
                    if move:
                        break
        else:
            for d in later_days(window):
                slots = free(professional_id, d)
                if slots:
                    move = Move(
                        a, "reagenda", professional_id, d, slots[0], "Mismo profesional, por continuidad"
                    )
                    break
            if move is None:
                for d in later_days(window):
                    for peer in peers:
                        slots = free(peer.id, d)
                        if slots:
                            move = Move(
                                a, "cubre", peer.id, d, slots[0], "Sin espacio propio dentro del plazo"
                            )
                            break
                    if move:
                        break
        if move is None:
            move = Move(a, "llamar", note=f"Sin espacio en {window} días: el equipo de citas lo llama")
        else:
            taken.add((move.professional_id, move.day, move.start))
        move.from_start = a.start
        moves.append(move)
    return moves


def apply_cancellation(book: AgendaBook, cancellation: Cancellation) -> None:
    moves = plan_cancellation(book, cancellation.professional_id, cancellation.day)
    for m in moves:
        a = m.appointment
        if m.kind == "llamar":
            a.status = "por llamar"
            continue
        a.professional_id, a.day, a.start = m.professional_id, m.day, m.start
        a.status = "reubicada"
    cancellation.moves = moves
    book.cancellations.append(cancellation)


def impact(state: DemoState, book: AgendaBook, professional_id: str, day: date) -> dict:
    """Lo que LUNA le muestra al profesional antes de confirmar la cancelación."""
    moves = plan_cancellation(book, professional_id, day)
    shift = hospital_shift(state, professional_id, day)
    replacements = []
    if shift is not None:
        index = state.selected if state.selected is not None else 0
        replacements = suggest_replacements(state.problem, state.proposals[index], shift)
    sensitive = [m for m in moves if m.appointment.priority != "normal"]
    return {
        "moves": moves,
        "total": len(moves),
        "high": sum(1 for m in moves if m.appointment.priority == "alta"),
        "medium": sum(1 for m in moves if m.appointment.priority == "media"),
        "sensitive": sensitive,
        "covered": sum(1 for m in moves if m.kind == "cubre"),
        "rescheduled": sum(1 for m in moves if m.kind == "reagenda"),
        "to_call": sum(1 for m in moves if m.kind == "llamar"),
        "notice_days": (day - state.today()).days,
        "shift": shift,
        "replacements": replacements,
    }


# ---------------------------------------------------------------- Productividad


@dataclass
class MonthScore:
    professional: Professional
    month: dict
    scheduled: int
    patient_absent: int
    excused: int
    own_late: int
    own_early: int
    priority_due: int
    priority_on_time: int
    records_on_time: int
    available_hours: int

    @property
    def attended(self) -> int:
        return self.scheduled - self.patient_absent - self.excused - self.own_late - self.own_early

    @property
    def depended(self) -> int:
        """Citas que dependían del profesional: sin inasistencias del paciente ni novedades aprobadas."""
        return self.scheduled - self.patient_absent - self.excused

    @property
    def agenda(self) -> float:
        return self.attended / self.depended if self.depended else 1.0

    @property
    def priority(self) -> float:
        return self.priority_on_time / self.priority_due if self.priority_due else 1.0

    @property
    def own_cancelled(self) -> int:
        return self.own_late + self.own_early

    @property
    def notice(self) -> float:
        return self.own_early / self.own_cancelled if self.own_cancelled else 1.0

    @property
    def records(self) -> float:
        return self.records_on_time / self.attended if self.attended else 1.0

    @property
    def effective_hours(self) -> float:
        return self.attended * self.professional.slot_minutes / 60

    @property
    def occupancy(self) -> float:
        booked = self.scheduled * self.professional.slot_minutes / 60
        return booked / self.available_hours if self.available_hours else 0.0

    @property
    def components(self) -> list[dict]:
        w = CONFIG["index"]["weights"]
        return [
            {
                "key": "agenda",
                "label": "Cumplimiento de agenda",
                "value": self.agenda,
                "weight": w["agenda"],
                "detail": f"{self.attended} atendidas de {self.depended} que dependían de usted",
            },
            {
                "key": "priority",
                "label": "Pacientes prioritarios a tiempo",
                "value": self.priority,
                "weight": w["priority"],
                "detail": f"{self.priority_on_time} de {self.priority_due} vistos dentro del plazo",
            },
            {
                "key": "notice",
                "label": "Aviso oportuno",
                "value": self.notice,
                "weight": w["notice"],
                "detail": (
                    f"{self.own_early} de {self.own_cancelled} cancelaciones avisadas con 48 h o más"
                    if self.own_cancelled
                    else "Sin cancelaciones propias"
                ),
            },
            {
                "key": "records",
                "label": "Historia clínica a tiempo",
                "value": self.records,
                "weight": w["records"],
                "detail": f"{self.records_on_time} de {self.attended} cerradas en 24 h",
            },
        ]

    @property
    def index(self) -> int:
        return round(100 * sum(c["value"] * c["weight"] for c in self.components))

    @property
    def ops_payment(self) -> dict | None:
        """Liquidación de prestación de servicios: actividades cumplidas por el valor pactado."""
        terms = CONFIG["ops_terms"].get(self.professional.id)
        if self.professional.contract != "ops" or not terms:
            return None
        done = self.attended
        return {
            "fee": terms["fee_per_visit"],
            "target": terms["monthly_activities"],
            "done": done,
            "progress": done / terms["monthly_activities"],
            "amount": done * terms["fee_per_visit"],
            "full": terms["monthly_activities"] * terms["fee_per_visit"],
        }

    @property
    def band(self) -> str:
        for floor, label in CONFIG["index"]["bands"]:
            if self.index >= floor:
                return label
        return CONFIG["index"]["bands"][-1][1]


def history_months() -> list[dict]:
    return CONFIG["history"]["months"]


def scores(state: DemoState, month_key: str) -> list[MonthScore]:
    months = history_months()
    i = next(n for n, m in enumerate(months) if m["key"] == month_key)
    result = []
    for p in professionals(state):
        row = CONFIG["history"]["data"][p.id][i]
        result.append(MonthScore(professional=p, month=months[i], **row))
    return result


def trend(state: DemoState, professional_id: str) -> list[int]:
    return [
        next(s.index for s in scores(state, m["key"]) if s.professional.id == professional_id)
        for m in history_months()
    ]
