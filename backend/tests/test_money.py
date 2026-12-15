from decimal import Decimal, localcontext

import pytest

from app.money import MAX_CENTS, cents_to_dollars, dollars_to_cents


@pytest.mark.parametrize(
    ("dollars", "cents"),
    [
        ("0.01", 1),
        ("2780.55", 278055),
        ("123456.78", 12345678),
        ("50000000000.99", 5000000000099),
        ("92233720368547758.07", MAX_CENTS),
    ],
)
def test_exact_conversions(dollars, cents):
    with localcontext() as context:
        context.prec = 3
        assert dollars_to_cents(Decimal(dollars)) == cents
        assert cents_to_dollars(cents) == Decimal(dollars)


@pytest.mark.parametrize(
    "amount",
    [
        Decimal("0.001"),
        Decimal("-0.01"),
        Decimal("NaN"),
        Decimal("Infinity"),
        Decimal("-Infinity"),
        Decimal("92233720368547758.08"),
        0.01,
    ],
)
def test_invalid_dollars(amount):
    with pytest.raises(ValueError):
        dollars_to_cents(amount)


@pytest.mark.parametrize("cents", [-1, MAX_CENTS + 1, 1.0, True])
def test_invalid_cents(cents):
    with pytest.raises(ValueError):
        cents_to_dollars(cents)
