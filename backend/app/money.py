from decimal import Decimal

MAX_CENTS = 2**63 - 1


def dollars_to_cents(amount: Decimal) -> int:
    """Convert exact nonnegative dollars to signed-64-bit cents without floats."""
    if not isinstance(amount, Decimal) or not amount.is_finite():
        raise ValueError("Amount must be a finite Decimal")
    if amount < 0 or amount.as_tuple().exponent < -2:
        raise ValueError(
            "Amount must be nonnegative with at most two fractional digits"
        )
    if amount > Decimal("92233720368547758.07"):
        raise ValueError("Amount exceeds the 64-bit cents limit")
    _sign, digits, exponent = amount.as_tuple()
    coefficient = int("".join(str(digit) for digit in digits))
    return coefficient * 10 ** (exponent + 2)


def cents_to_dollars(cents: int) -> Decimal:
    """Return an exact two-decimal-place dollar value."""
    if type(cents) is not int or not 0 <= cents <= MAX_CENTS:
        raise ValueError("Cents must be a nonnegative 64-bit integer")
    return Decimal((0, tuple(int(digit) for digit in str(cents)), -2))
