"""Згенеровані тести для app/engines/fx.py.

Очікування обчислюються з policy під час виконання, тож тести не залежать
від конкретних значень курсів, тірів і комісій.
"""
import pytest

from app.engines import fx, policy

CURRENCIES = list(policy.RATES_TO_EUR)
TIERS = list(policy.TIERS)
TRANSFER_TYPES = list(policy.TRANSFER_FEES)


def _amount_for_eur(eur: float, currency: str) -> float:
    """Сума у валюті currency, що дорівнює eur євро."""
    return eur / policy.to_eur(1.0, currency)


def _pair():
    src = CURRENCIES[0]
    dst = CURRENCIES[1] if len(CURRENCIES) > 1 else CURRENCIES[0]
    return src, dst


# ---------- mid_rate ----------

def test_mid_rate_same_currency_is_one():
    for code in CURRENCIES:
        assert fx.mid_rate(code, code) == pytest.approx(1.0)


@pytest.mark.parametrize("a", CURRENCIES)
@pytest.mark.parametrize("b", CURRENCIES)
def test_mid_rate_is_ratio_of_eur_rates(a, b):
    expected = policy.RATES_TO_EUR[a] / policy.RATES_TO_EUR[b]
    assert fx.mid_rate(a, b) == pytest.approx(expected)


def test_mid_rate_inverse_pairs_multiply_to_one():
    a, b = _pair()
    assert fx.mid_rate(a, b) * fx.mid_rate(b, a) == pytest.approx(1.0)


def test_mid_rate_unknown_source_raises():
    with pytest.raises(ValueError, match="Unknown currency: XXX"):
        fx.mid_rate("XXX", CURRENCIES[0])


def test_mid_rate_unknown_target_raises():
    with pytest.raises(ValueError, match="Unknown currency: YYY"):
        fx.mid_rate(CURRENCIES[0], "YYY")


# ---------- quote: валідація ----------

def test_quote_unknown_tier_raises():
    src, dst = _pair()
    with pytest.raises(ValueError, match="Unknown tier"):
        fx.quote(100, src, dst, "no-such-tier")


def test_quote_unknown_currency_raises():
    with pytest.raises(ValueError, match="Unknown currency"):
        fx.quote(100, "XXX", CURRENCIES[0], TIERS[0])


def test_quote_unknown_tier_checked_before_currency():
    with pytest.raises(ValueError, match="Unknown tier"):
        fx.quote(100, "XXX", "YYY", "no-such-tier")


# ---------- quote: у межах ліміту ----------

@pytest.mark.parametrize("tier", TIERS)
def test_quote_within_allowance_has_no_spread(tier):
    total = policy.FX_FREE_MONTHLY_ALLOWANCE_EUR[tier]
    if total <= 0:
        pytest.skip("tier without free allowance")
    src, dst = _pair()
    amount = _amount_for_eur(total / 2, src)
    q = fx.quote(amount, src, dst, tier)
    assert q.allowance_applied is True
    assert q.spread_pct == 0.0
    assert q.spread_amount == 0.0
    assert q.final_amount == pytest.approx(q.gross_amount)
    assert q.gross_amount == pytest.approx(amount * fx.mid_rate(src, dst))


@pytest.mark.parametrize("tier", TIERS)
def test_quote_exceeding_allowance_charges_tier_spread(tier):
    total = policy.FX_FREE_MONTHLY_ALLOWANCE_EUR[tier]
    src, dst = _pair()
    amount = _amount_for_eur(total * 2 + 100, src)
    q = fx.quote(amount, src, dst, tier)
    pct = policy.FX_SPREAD_PCT[tier]
    assert q.allowance_applied is False
    assert q.spread_pct == pct
    assert q.spread_amount == pytest.approx(q.gross_amount * pct / 100)
    assert q.final_amount == pytest.approx(q.gross_amount - q.spread_amount)


@pytest.mark.parametrize("tier", TIERS)
def test_quote_previously_used_allowance_counts(tier):
    total = policy.FX_FREE_MONTHLY_ALLOWANCE_EUR[tier]
    src, dst = _pair()
    amount = _amount_for_eur(10, src)
    q = fx.quote(amount, src, dst, tier, allowance_used_eur=total)
    assert q.allowance_applied is False
    assert q.allowance_used_before_eur == total
    assert q.allowance_total_eur == total


def test_quote_zero_amount_is_free_and_zero():
    src, dst = _pair()
    q = fx.quote(0, src, dst, TIERS[0])
    assert q.gross_amount == 0
    assert q.spread_amount == 0
    assert q.final_amount == 0


def test_quote_fills_metadata_fields():
    src, dst = _pair()
    tier = TIERS[0]
    q = fx.quote(123.45, src, dst, tier)
    assert (q.from_currency, q.to_currency, q.tier) == (src, dst, tier)
    assert q.amount == 123.45
    assert q.mid_rate == pytest.approx(fx.mid_rate(src, dst))
    assert q.allowance_total_eur == policy.FX_FREE_MONTHLY_ALLOWANCE_EUR[tier]


# ---------- quote: spread_pct_override ----------

@pytest.mark.parametrize("tier", TIERS)
def test_override_applies_when_allowance_exceeded(tier):
    total = policy.FX_FREE_MONTHLY_ALLOWANCE_EUR[tier]
    src, dst = _pair()
    amount = _amount_for_eur(total * 2 + 100, src)
    q = fx.quote(amount, src, dst, tier, spread_pct_override=7.5)
    assert q.spread_pct == 7.5
    assert q.spread_amount == pytest.approx(q.gross_amount * 0.075)


def test_override_zero_is_respected_not_treated_as_missing():
    tier = TIERS[0]
    total = policy.FX_FREE_MONTHLY_ALLOWANCE_EUR[tier]
    src, dst = _pair()
    amount = _amount_for_eur(total * 2 + 100, src)
    q = fx.quote(amount, src, dst, tier, spread_pct_override=0.0)
    assert q.spread_pct == 0.0
    assert q.spread_amount == 0.0


def test_override_ignored_within_allowance():
    tier = next((t for t in TIERS
                 if policy.FX_FREE_MONTHLY_ALLOWANCE_EUR[t] > 0), None)
    if tier is None:
        pytest.skip("no tier with free allowance")
    total = policy.FX_FREE_MONTHLY_ALLOWANCE_EUR[tier]
    src, dst = _pair()
    q = fx.quote(_amount_for_eur(total / 2, src), src, dst, tier,
                 spread_pct_override=9.0)
    assert q.allowance_applied is True
    assert q.spread_pct == 0.0
    assert q.spread_amount == 0.0


# ---------- quote: partial_allowance ----------

def _positive_allowance_tier():
    tier = next((t for t in TIERS
                 if policy.FX_FREE_MONTHLY_ALLOWANCE_EUR[t] > 0), None)
    if tier is None:
        pytest.skip("no tier with free allowance")
    return tier


def test_partial_allowance_charges_only_excess_share():
    tier = _positive_allowance_tier()
    total = policy.FX_FREE_MONTHLY_ALLOWANCE_EUR[tier]
    src, dst = _pair()
    amount = _amount_for_eur(total * 2, src)  # половина покрита лімітом
    q = fx.quote(amount, src, dst, tier, partial_allowance=True)
    pct = policy.FX_SPREAD_PCT[tier]
    assert q.allowance_applied is False
    assert q.spread_amount == pytest.approx(q.gross_amount * 0.5 * pct / 100)
    assert q.final_amount == pytest.approx(q.gross_amount - q.spread_amount)


def test_partial_allowance_with_used_allowance():
    tier = _positive_allowance_tier()
    total = policy.FX_FREE_MONTHLY_ALLOWANCE_EUR[tier]
    src, dst = _pair()
    used = total / 2          # лишилось total/2
    amount = _amount_for_eur(total * 2, src)  # платна частка = 1.5/2 = 0.75
    q = fx.quote(amount, src, dst, tier, allowance_used_eur=used,
                 partial_allowance=True)
    pct = policy.FX_SPREAD_PCT[tier]
    assert q.spread_amount == pytest.approx(q.gross_amount * 0.75 * pct / 100)


def test_partial_allowance_exhausted_equals_full_spread():
    tier = _positive_allowance_tier()
    total = policy.FX_FREE_MONTHLY_ALLOWANCE_EUR[tier]
    src, dst = _pair()
    amount = _amount_for_eur(50, src)
    partial = fx.quote(amount, src, dst, tier, allowance_used_eur=total * 3,
                       partial_allowance=True)
    full = fx.quote(amount, src, dst, tier, allowance_used_eur=total * 3)
    assert partial.spread_amount == pytest.approx(full.spread_amount)
    assert partial.final_amount == pytest.approx(full.final_amount)


def test_partial_allowance_flag_irrelevant_within_allowance():
    tier = _positive_allowance_tier()
    total = policy.FX_FREE_MONTHLY_ALLOWANCE_EUR[tier]
    src, dst = _pair()
    amount = _amount_for_eur(total / 4, src)
    q = fx.quote(amount, src, dst, tier, partial_allowance=True)
    assert q.allowance_applied is True
    assert q.spread_amount == 0.0


def test_partial_allowance_never_exceeds_full_spread():
    tier = _positive_allowance_tier()
    total = policy.FX_FREE_MONTHLY_ALLOWANCE_EUR[tier]
    src, dst = _pair()
    amount = _amount_for_eur(total * 5, src)
    partial = fx.quote(amount, src, dst, tier, partial_allowance=True)
    full = fx.quote(amount, src, dst, tier)
    assert 0 <= partial.spread_amount <= full.spread_amount


# ---------- FxQuote.as_dict ----------

def test_as_dict_contains_all_fields_and_rounds_floats():
    q = fx.FxQuote("A", "B", 1.123456789, 0.1234567891, "t", 1.0000004,
                   10.0, 0.0, False, 3.14159265, 0.00000049, 2)
    d = q.as_dict()
    assert set(d) == {
        "from_currency", "to_currency", "amount", "mid_rate", "tier",
        "spread_pct", "allowance_total_eur", "allowance_used_before_eur",
        "allowance_applied", "gross_amount", "spread_amount", "final_amount"}
    assert d["amount"] == 1.123457
    assert d["mid_rate"] == 0.123457
    assert d["gross_amount"] == 3.141593
    assert d["spread_amount"] == 0.0
    assert d["allowance_applied"] is False
    assert d["from_currency"] == "A"
    assert d["final_amount"] == 2  # int не змінюється


def test_as_dict_from_real_quote_is_consistent():
    src, dst = _pair()
    d = fx.quote(100, src, dst, TIERS[0]).as_dict()
    assert d["final_amount"] == pytest.approx(
        d["gross_amount"] - d["spread_amount"], abs=1e-5)


# ---------- transfer_fee ----------

@pytest.mark.parametrize("ttype", TRANSFER_TYPES)
def test_transfer_fee_formula(ttype):
    flat, pct = policy.TRANSFER_FEES[ttype]
    res = fx.transfer_fee(250.0, ttype)
    assert res["transfer_type"] == ttype
    assert res["amount_eur"] == 250.0
    assert res["flat_fee_eur"] == flat
    assert res["percent_fee"] == pct
    assert res["total_fee_eur"] == round(flat + 250.0 * pct / 100.0, 2)


@pytest.mark.parametrize("ttype", TRANSFER_TYPES)
def test_transfer_fee_zero_amount_is_flat_fee(ttype):
    flat, _ = policy.TRANSFER_FEES[ttype]
    assert fx.transfer_fee(0, ttype)["total_fee_eur"] == round(flat, 2)


@pytest.mark.parametrize("ttype", TRANSFER_TYPES)
def test_transfer_fee_total_rounded_to_two_decimals(ttype):
    res = fx.transfer_fee(33.333333, ttype)
    assert res["total_fee_eur"] == round(res["total_fee_eur"], 2)


def test_transfer_fee_unknown_type_raises():
    with pytest.raises(ValueError, match="Unknown transfer type"):
        fx.transfer_fee(100, "teleport")


def test_transfer_fee_has_expected_keys():
    res = fx.transfer_fee(10, TRANSFER_TYPES[0])
    assert set(res) == {"transfer_type", "amount_eur", "flat_fee_eur",
                        "percent_fee", "total_fee_eur"}
