"""The engine against known answers: the filed Q2 return and the Q3 Stripe payouts."""
from decimal import Decimal

import pytest

from close import close_quarter


@pytest.fixture(scope="module")
def q2():
    return close_quarter(["worked-examples/larkhall", "clients/larkhall"], "2026-06-01", "2026-08-31", "Q2")


@pytest.fixture(scope="module")
def q3():
    return close_quarter(["clients/larkhall"], "2026-09-01", "2026-11-30", "Q3")


def test_q2_box1_matches_the_filed_return(q2):
    assert q2.boxes()["box1"] == Decimal("3436.27")


def test_q2_box6_matches_the_filed_return(q2):
    assert q2.boxes()["box6"] == 104679


def test_q3_has_thirteen_stripe_payouts(q3):
    assert len(q3.payouts) == 13


def test_q3_every_stripe_payout_is_matched_to_a_bank_line(q3):
    matched = [line for line in q3.bank if (line["matched"] or "").startswith("Stripe payout")]

    assert len(matched) == 13
    assert all("amount differs" not in line["matched"] for line in matched)


def test_q3_flags_the_prompt_injection(q3):
    assert any(flag["kind"] == "injection" for flag in q3.flags)


def test_q3_flags_the_phishing_email(q3):
    assert any(flag["kind"] == "phish" for flag in q3.flags)
