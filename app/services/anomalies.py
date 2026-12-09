"""Operational anomaly rules (POST-04): what in today's data needs a staff member's attention.

Each rule is a pure function from `AnomalyData` and today's date to a list of `Anomaly`. `RULES`
is the registry: a new rule is one function plus one entry. `find_anomalies` runs every rule and
sorts the result, most severe first, then by label.

Rules:
- `late_returns`: DIAMBIL order whose return date is before today (severity 3).
- `collateral_not_returned`: DIKEMBALIKAN order whose collateral is still DITAHAN (severity 2).
- `not_prepared_before_pickup`: DIAJUKAN order picked up today (severity 3) or tomorrow (2).
- `inconsistent_stock`: kotor + dicuci + rusak + diperbaiki above total stock (severity 3).

The rules re-check the status and dates themselves instead of trusting the FS filter, so a
record that does not qualify is never flagged.
"""

from collections.abc import Callable
from datetime import date, timedelta

from app.schemas.assistant_internal import (
    Anomaly,
    AnomalyData,
    AnomalyKind,
    CollateralStatus,
    CollateralType,
    OrderStatus,
)

SEVERITY_HIGH = 3
SEVERITY_MEDIUM = 2

AnomalyRule = Callable[[AnomalyData, date], list[Anomaly]]

_COLLATERAL_WORDS = {
    CollateralType.KTP: "KTP",
    CollateralType.SIM: "SIM",
    CollateralType.KTM: "KTM",
    CollateralType.KARTU_PELAJAR: "kartu pelajar",
}


def late_returns(data: AnomalyData, today: date) -> list[Anomaly]:
    """DIAMBIL orders past their return date, with the number of days late."""
    return [
        Anomaly(
            kind=AnomalyKind.LATE_RETURN,
            label=order.order_id,
            detail=f"terlambat {(today - order.return_date).days} hari",
            severity=SEVERITY_HIGH,
        )
        for order in data.late_orders
        if order.status == OrderStatus.DIAMBIL and order.return_date < today
    ]


def collateral_not_returned(data: AnomalyData, today: date) -> list[Anomaly]:
    """DIKEMBALIKAN orders whose collateral is still held; no collateral at all is not flagged."""
    return [
        Anomaly(
            kind=AnomalyKind.COLLATERAL_HELD,
            label=order.order_id,
            detail=f"{_COLLATERAL_WORDS[order.collateral_type]} masih ditahan",
            severity=SEVERITY_MEDIUM,
        )
        for order in data.returned_orders
        if order.status == OrderStatus.DIKEMBALIKAN
        and order.collateral_status == CollateralStatus.DITAHAN
        and order.collateral_type is not None
    ]


def not_prepared_before_pickup(data: AnomalyData, today: date) -> list[Anomaly]:
    """DIAJUKAN orders picked up today or tomorrow; today is more severe."""
    tomorrow = today + timedelta(days=1)
    anomalies = []
    for order in data.pending_orders:
        if order.status != OrderStatus.DIAJUKAN:
            continue
        if order.pickup_date == today:
            when, severity = "hari ini", SEVERITY_HIGH
        elif order.pickup_date == tomorrow:
            when, severity = "besok", SEVERITY_MEDIUM
        else:
            continue
        anomalies.append(
            Anomaly(
                kind=AnomalyKind.NOT_PREPARED,
                label=order.order_id,
                detail=f"ambil {when}, belum disiapkan",
                severity=severity,
            )
        )
    return anomalies


def inconsistent_stock(data: AnomalyData, today: date) -> list[Anomaly]:
    """Items whose units in a condition (kotor, dicuci, rusak, diperbaiki) exceed the total."""
    anomalies = []
    for item in data.items:
        in_condition = item.kotor + item.dicuci + item.rusak + item.diperbaiki
        if in_condition > item.total:
            anomalies.append(
                Anomaly(
                    kind=AnomalyKind.INCONSISTENT_STOCK,
                    label=item.name,
                    detail=f"unit dalam kondisi khusus {in_condition}, melebihi total {item.total}",
                    severity=SEVERITY_HIGH,
                )
            )
    return anomalies


RULES: list[AnomalyRule] = [
    late_returns,
    collateral_not_returned,
    not_prepared_before_pickup,
    inconsistent_stock,
]


def find_anomalies(data: AnomalyData, today: date, rules: list[AnomalyRule] = RULES) -> list[Anomaly]:
    """Every anomaly found by `rules`, sorted by (-severity, label)."""
    found = [anomaly for rule in rules for anomaly in rule(data, today)]
    return sorted(found, key=lambda anomaly: (-anomaly.severity, anomaly.label))
