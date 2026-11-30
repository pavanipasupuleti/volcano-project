"""Exact conversion of supported nonnegative resource quantities.

This is a bounded parser for the recovery prototype, not a replacement
for Kubernetes API validation. Unsupported inputs raise ValueError.
"""
from fractions import Fraction
import re

PATTERN = re.compile(
    r"([+]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+))"
    r"(Ki|Mi|Gi|Ti|Pi|Ei|[numkMGTPE]|[eE][+-]?[0-9]+)?"
)
DECIMAL = {
    "": 0, "n": -9, "u": -6, "m": -3,
    "k": 3, "M": 6, "G": 9, "T": 12, "P": 15, "E": 18,
}
BINARY = {unit: 10 * index for index, unit in enumerate(
    ("Ki", "Mi", "Gi", "Ti", "Pi", "Ei"), start=1
)}


def parse_quantity(value):
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise ValueError("Quantity must be a string or integer")
    text = str(value)
    if len(text) > 80:
        raise ValueError("Quantity is too long")
    match = PATTERN.fullmatch(text)
    if not match:
        raise ValueError(f"Unsupported quantity: {text!r}")

    number, suffix = match.groups()
    suffix = suffix or ""
    result = Fraction(number)

    if suffix in BINARY:
        result *= 2 ** BINARY[suffix]
    else:
        exponent = (
            DECIMAL[suffix] if suffix in DECIMAL else int(suffix[1:])
        )
        if not -18 <= exponent <= 18:
            raise ValueError("Exponent outside supported range")
        factor = (
            Fraction(10 ** exponent)
            if exponent >= 0 else Fraction(1, 10 ** -exponent)
        )
        result *= factor

    if result > 2 ** 63 - 1:
        raise ValueError("Quantity outside supported range")
    return result


def ceil_fraction(value):
    return (value.numerator + value.denominator - 1) // value.denominator


def cpu_millicores(value):
    """Convert CPU to integer millicores, rounding upward if needed."""
    return ceil_fraction(parse_quantity(value) * 1000)


def memory_bytes(value):
    """Convert memory to integer bytes, rounding upward if needed."""
    return ceil_fraction(parse_quantity(value))
