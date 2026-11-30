"""Cifras para gerencia y nómina: costo por empleado y comparación con meses anteriores."""

import json
from dataclasses import dataclass
from pathlib import Path

from app.demo.requests import SWAP_SEEDS, pending_keys
from app.demo.state import DemoState
from engine.checks import legal_alerts
from engine.cost import hourly_rate, roster_cost
from engine.metrics import coverage_gaps, fairness, preference_rate, preference_results

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"


@dataclass
class PayrollRow:
    employee_id: str
    name: str
    role: str
    salary: float
    hours: int
    night_hours: int
    holiday_hours: int
    night_surcharge: float
    holiday_surcharge: float
    overtime_hours: int
    overtime_cost: float
    burden: float

    @property
    def surcharges(self) -> float:
        return self.night_surcharge + self.holiday_surcharge

    @property
    def earned(self) -> float:
        """Total devengado: salario, recargos y horas extra."""
        return self.salary + self.surcharges + self.overtime_cost

    @property
    def contributions(self) -> float:
        """Aportes y prestaciones a cargo de la clínica (estimado)."""
        return self.earned * self.burden

    @property
    def total(self) -> float:
        return self.earned + self.contributions

    @property
    def per_hour(self) -> float:
        return self.total / self.hours if self.hours else 0.0


def employer_burden(state: DemoState) -> float:
    return float(state.clinic.rule("employer_burden").value)


def monthly_hour_cap(state: DemoState) -> int:
    """Horas del mes antes de contar horas extra: jornada semanal máxima por las semanas del mes."""
    weekly = int(state.clinic.policy.get("max_weekly_hours") or state.clinic.legal_max_weekly_hours())
    return round(weekly * state.problem.days / 7)


def payroll(state: DemoState, index: int) -> list[PayrollRow]:
    problem = state.problem
    cost = roster_cost(problem, state.proposals[index])
    burden = employer_burden(state)
    cap = monthly_hour_cap(state)
    overtime_rate = 1 + float(state.clinic.rule("overtime_surcharge").value)
    rows = []
    for e in problem.employees:
        item = cost.by_employee.get(e.id)
        hours = item.hours if item else None
        total = hours.total if hours else 0
        overtime = max(0, total - cap)
        rows.append(
            PayrollRow(
                employee_id=e.id,
                name=e.display_name,
                role=e.role,
                salary=e.monthly_salary,
                hours=total,
                night_hours=(hours.ordinary_night + hours.holiday_night) if hours else 0,
                holiday_hours=(hours.holiday_day + hours.holiday_night) if hours else 0,
                night_surcharge=item.night_surcharge if item else 0.0,
                holiday_surcharge=item.holiday_surcharge if item else 0.0,
                overtime_hours=overtime,
                overtime_cost=overtime * hourly_rate(problem, e.id) * overtime_rate,
                burden=burden,
            )
        )
    return rows


def history() -> list[dict]:
    raw = json.loads((FIXTURES / "demo_history.json").read_text(encoding="utf-8"))
    return raw["months"]


def current_month(state: DemoState, index: int) -> dict:
    """Las mismas cifras de los meses anteriores, calculadas con el cuadro de LUNA."""
    problem, proposal = state.problem, state.proposals[index]
    rows = payroll(state, index)
    slots = sum(c.minimum for c in problem.coverage)
    short = sum(c.minimum for c in coverage_gaps(problem, proposal))
    nurses = [f for f in fairness(problem, proposal) if f.role == "auxiliar_enfermeria"]
    period = state.clinic.raw["period"]
    return {
        "key": f"{period['year']}-{period['month']:02d}",
        "label": period["label"].split()[0],
        "short": period["label"][:3],
        "salaries": sum(r.salary for r in rows),
        "surcharges": sum(r.surcharges for r in rows),
        "overtime_hours": sum(r.overtime_hours for r in rows),
        "overtime_cost": sum(r.overtime_cost for r in rows),
        "hours": sum(r.hours for r in rows),
        "slots": slots,
        "covered": slots - short,
        "absences": len(state.clinic.absences),
        "swaps": len(SWAP_SEEDS),
        "preferences": preference_rate(preference_results(problem, proposal)),
        "alerts": len(legal_alerts(problem, proposal, skip=pending_keys(state, index))),
        "build_hours": state.generated_in / 3600,
        "nights_spread": (nurses[0].nights_max - nurses[0].nights_min) if nurses else 0,
        "luna": True,
    }


def with_totals(month: dict, burden: float, people: int) -> dict:
    earned = month["salaries"] + month["surcharges"] + month["overtime_cost"]
    total = earned * (1 + burden)
    return month | {
        "variable": month["surcharges"] + month["overtime_cost"],
        "earned": earned,
        "total": total,
        "per_hour": total / month["hours"] if month["hours"] else 0,
        "coverage": month["covered"] / month["slots"] if month["slots"] else 1,
        "hours_per_person": month["hours"] / people if people else 0,
    }


def months(state: DemoState, index: int) -> list[dict]:
    burden, people = employer_burden(state), len(state.problem.employees)
    return [with_totals(m, burden, people) for m in [*history(), current_month(state, index)]]


def change(current: float, previous: float, lower_is_better: bool = True) -> dict:
    """Variación frente al mes anterior, con flecha y si es buena o mala noticia."""
    if not previous:
        return {"pct": None, "arrow": "", "good": None}
    pct = (current - previous) / previous
    if abs(pct) < 0.005:
        return {"pct": 0.0, "arrow": "=", "good": None}
    went_down = pct < 0
    return {"pct": pct, "arrow": "↓" if went_down else "↑", "good": went_down == lower_is_better}
