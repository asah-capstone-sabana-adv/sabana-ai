import pytest

from research.arguments.evaluate import normalize_name, normalize_order_code


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("ord 202612 0042", "ORD-202612-0042"),
        ("ORD202612-0042", "ORD-202612-0042"),
        ("ORD-202612-042", "ORD-202612-042"),
        ("ORD-202612-42", "ORD-202612-42"),
        ("pesanan ord-202612-7", "ORD-202612-7"),
        ("ORD-12-3", "ORD-12-3"),
        ("", ""),
        (None, None),
    ],
)
def test_normalize_order_code(raw, expected):
    assert normalize_order_code(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("dimas prakoso", "dimas prakoso"),
        ("Dimas Prakoso", "dimas prakoso"),
        ("  DIMAS   Prakoso ", "dimas prakoso"),
        (None, None),
    ],
)
def test_normalize_name(raw, expected):
    assert normalize_name(raw) == expected
