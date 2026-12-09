import pytest 
from app.engines import fx

# R-01 (з G-02)
@pytest.mark.parametrize("src, dst, expected", [
    ("USD", "EUR", 0.92),          # 0.92 / 1.0
    ("EUR", "GBP", 0.854700855),   # 1.0 / 1.17
    ("GBP", "USD", 1.271739130),   # 1.17 / 0.92
    ("PLN", "UAH", 10.952380952),  # 0.23 / 0.021
    ("CHF", "PLN", 4.565217391),   # 1.05 / 0.23
])
def test_mid_rate_matches_tariff_table_cross_rates(src, dst, expected):
    assert fx.mid_rate(src, dst) == pytest.approx(expected, rel=1e-9)


# R-02 (з G-10)
@pytest.mark.parametrize(
    "amount, src, dst, tier, pct, gross, spread, final", [
        # tier1: ліміт 500 EUR, спред 1.5 %; 1000 EUR > 500
        (1000, "EUR", "EUR", "tier1", 1.5, 1000.0, 15.0, 985.0),
        # tier2: ліміт 1000 EUR, спред 0.9 %; 2000 USD = 1840 EUR > 1000
        (2000, "USD", "EUR", "tier2", 0.9, 1840.0, 16.56, 1823.44),
        # tier3: ліміт 5000 EUR, спред 0.5 %; 10000 EUR > 5000
        (10000, "EUR", "EUR", "tier3", 0.5, 10000.0, 50.0, 9950.0),
    ])
def test_quote_above_free_allowance_charges_tier_spread_from_tariff(
        amount, src, dst, tier, pct, gross, spread, final):
    q = fx.quote(amount, src, dst, tier)
    assert q.allowance_applied is False
    assert q.spread_pct == pct
    assert q.gross_amount == pytest.approx(gross)
    assert q.spread_amount == pytest.approx(spread)
    assert q.final_amount == pytest.approx(final)


# R-03 (з G-13)
def test_quote_fills_metadata_with_tariff_values():
    # 123.45 USD -> GBP, tier1: 123.45 USD = 113.574 EUR < ліміту 500
    q = fx.quote(123.45, "USD", "GBP", "tier1")
    assert (q.from_currency, q.to_currency, q.tier) == ("USD", "GBP", "tier1")
    assert q.amount == 123.45
    assert q.mid_rate == pytest.approx(0.786324786, rel=1e-9)  # 0.92 / 1.17
    assert q.allowance_total_eur == 500
    assert q.allowance_used_before_eur == 0.0
    assert q.allowance_applied is True
    assert q.spread_pct == 0.0
    assert q.gross_amount == pytest.approx(97.071794872, rel=1e-9)
    assert q.final_amount == pytest.approx(97.071794872, rel=1e-9)


# R-04 (з G-21)
def test_partial_allowance_charges_spread_only_on_amount_above_allowance():
    # tier1: ліміт 500 EUR, спред 1.5 %; 2500 EUR -> платна частина 2000 EUR
    partial = fx.quote(2500, "EUR", "EUR", "tier1", partial_allowance=True)
    full = fx.quote(2500, "EUR", "EUR", "tier1")
    assert partial.allowance_applied is False
    assert partial.spread_amount == pytest.approx(30.0)    # 2000 * 1.5 %
    assert partial.final_amount == pytest.approx(2470.0)
    assert full.spread_amount == pytest.approx(37.5)       # 2500 * 1.5 %
    assert full.final_amount == pytest.approx(2462.5)


# R-05 (з G-24)
@pytest.mark.parametrize("ttype, flat, pct, total", [
    ("internal", 0.0, 0.0, 0.0),
    ("sepa", 0.35, 0.0, 0.35),
    ("swift", 15.0, 0.3, 15.75),   # 15.0 + 250 * 0.3 %
    ("card", 0.0, 1.2, 3.0),       # 250 * 1.2 %
])
def test_transfer_fee_for_250_eur_matches_tariff(ttype, flat, pct, total):
    res = fx.transfer_fee(250.0, ttype)
    assert res == {"transfer_type": ttype, "amount_eur": 250.0,
                   "flat_fee_eur": flat, "percent_fee": pct,
                   "total_fee_eur": total}


# R-06 (з G-25)
@pytest.mark.parametrize("ttype, total", [
    ("internal", 0.0),
    ("sepa", 0.35),
    ("swift", 15.0),
    ("card", 0.0),
])
def test_transfer_fee_for_zero_amount_is_flat_fee_from_tariff(ttype, total):
    assert fx.transfer_fee(0, ttype)["total_fee_eur"] == total


# R-07 (з G-26)
@pytest.mark.parametrize("amount, ttype, total", [
    (33.333333, "swift", 15.1),   # 15.0 + 0.0999999  -> 15.10
    (33.333333, "card", 0.4),     # 0.39999999...     -> 0.40
    (1234.56, "card", 14.81),     # 14.81472          -> 14.81
    (1234.56, "swift", 18.7),     # 15.0 + 3.70368    -> 18.70
])
def test_transfer_fee_total_is_rounded_to_cents(amount, ttype, total):
    assert fx.transfer_fee(amount, ttype)["total_fee_eur"] == total
