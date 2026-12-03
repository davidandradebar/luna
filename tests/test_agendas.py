"""Módulo de agendas de consulta y productividad (datos simulados)."""

from datetime import date

import pytest

from app import create_app
from app.config import TestConfig
from app.demo.agendas import CONFIG, Cancellation, apply_cancellation, build_book, impact, scores
from app.demo.state import get_state, reset_state

DAY = date(2026, 12, 11)


@pytest.fixture
def state():
    reset_state()
    s = get_state()
    s.today_override = date(2026, 12, 3)
    yield s
    reset_state()


def test_history_is_consistent():
    for rows in CONFIG["history"]["data"].values():
        for r in rows:
            attended = r["scheduled"] - r["patient_absent"] - r["excused"] - r["own_late"] - r["own_early"]
            assert attended >= r["records_on_time"]
            assert r["priority_on_time"] <= r["priority_due"]


def test_agenda_is_deterministic(state):
    a = [(x.professional_id, x.day, x.start, x.patient) for x in build_book(state).appointments]
    b = [(x.professional_id, x.day, x.start, x.patient) for x in build_book(state).appointments]
    assert a == b


def test_cancellation_plan_respects_priority_windows(state):
    book = build_book(state)
    data = impact(state, book, "EMP-021", DAY)
    assert data["total"] == len(book.of("EMP-021", DAY)) > 0
    used = set()
    for m in data["moves"]:
        if m.kind == "llamar":
            continue
        window = CONFIG["priority_window_days"][m.appointment.priority]
        assert 0 <= (m.day - DAY).days <= window
        assert (m.professional_id, m.day, m.start) not in used
        assert m.start in book.free_slots(m.professional_id, m.day)
        used.add((m.professional_id, m.day, m.start))


def test_applied_cancellation_empties_the_day(state):
    book = build_book(state)
    c = Cancellation("EMP-021", DAY, reported=state.today())
    apply_cancellation(book, c)
    assert all(a.status == "por llamar" for a in book.of("EMP-021", DAY))
    assert book.cancelled("EMP-021", DAY) is c
    assert book.free_slots("EMP-021", DAY) == []


def test_index_ignores_volume_and_occupancy(state):
    rows = {s.professional.id: s for s in scores(state, "2026-11")}
    assert rows["EXT-031"].index == 74 and rows["EXT-031"].band == "Para conversar"
    # Menos ocupación no baja el indicador: no depende del profesional.
    assert rows["EXT-032"].occupancy < rows["EXT-033"].occupancy
    assert rows["EXT-032"].index > rows["EXT-033"].index


def test_ops_payment_only_for_contractors(state):
    rows = {s.professional.id: s for s in scores(state, "2026-11")}
    assert rows["EMP-021"].ops_payment is None
    pay = rows["EXT-031"].ops_payment
    assert pay["amount"] == rows["EXT-031"].attended * pay["fee"]


def test_pages_and_confirm_flow(state):
    c = create_app(TestConfig).test_client()
    c.post("/generar")
    for url in ["/agendas", "/agendas/dia?p=EMP-021&d=2026-12-11", "/productividad?p=EXT-031"]:
        assert c.get(url).status_code == 200
    page = c.get("/agendas/cancelar?p=EMP-021&d=2026-12-11").get_data(as_text=True)
    assert "Citas que se caen" in page
    r = c.post("/agendas/cancelar", data={"p": "EMP-021", "d": "2026-12-11"})
    assert r.status_code == 302
    assert "No atiende" in c.get(r.location).get_data(as_text=True)
    assert c.get("/agendas/cancelar?p=EMP-021&d=2026-12-01").status_code == 302  # día pasado
    assert c.get("/agendas/dia?p=NADIE&d=2026-12-11").status_code == 404
