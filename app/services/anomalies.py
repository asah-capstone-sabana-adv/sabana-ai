"""Operational anomaly rules (POST-04): what in today's data needs a staff member's attention.

Each rule is a pure function from `AnomalyData` and today's date to a list of `Anomaly`. `RULES`
is the registry: a new rule is one function plus one entry. `find_anomalies` runs every rule and
sorts the result, most severe first, then by label.

Rules:
- `late_returns`: DIAMBIL order whose return date is before today; severity by days late.
- `not_picked_up`: DISIAPKAN or DIAJUKAN order whose pickup date is before today; severity by
  days overdue, one level lower for DIAJUKAN because no units were set aside for it.
- `unprepared_pickup_today`: DIAJUKAN order picked up today, still to be prepared.
- `inconsistent_stock`: kotor + dicuci + rusak + diperbaiki above total stock.

The rules re-check the status and dates themselves instead of trusting the FS filter, so a
record that does not qualify is never flagged.
"""

from collections.abc import Callable
from datetime import date

from app.schemas.assistant_internal import (
    Anomaly,
    AnomalyData,
    AnomalyKind,
    OrderStatus,
)

SEVERITY_HIGH = 3
SEVERITY_MEDIUM = 2
SEVERITY_LOW = 1
HIGH_FROM_DAYS = 3  # overdue this many days or more is high; fewer is medium

AnomalyRule = Callable[[AnomalyData, date], list[Anomaly]]


def severity_by_days(days: int) -> int:
    """Severity of something overdue by `days` (at least 1): medium below HIGH_FROM_DAYS, else high."""
    return SEVERITY_HIGH if days >= HIGH_FROM_DAYS else SEVERITY_MEDIUM


def late_returns(data: AnomalyData, today: date) -> list[Anomaly]:
    """DIAMBIL orders in `data.late_orders` whose return date is before today.

    One `LATE_RETURN` per order, label the order code, detail "terlambat {n} hari" where n is the
    number of days since the return date, severity `severity_by_days(n)`. Orders with another
    status or a return date of today or later are skipped.
    """
    anomalies = []
    for order in data.late_orders:
        if order.status != OrderStatus.DIAMBIL or order.return_date >= today:
            continue
        days_late = (today - order.return_date).days
        anomalies.append(
            Anomaly(
                kind=AnomalyKind.LATE_RETURN,
                label=order.order_id,
                detail=f"terlambat {days_late} hari",
                severity=severity_by_days(days_late)
            )
        )
    return anomalies

def not_picked_up(data: AnomalyData, today: date) -> list[Anomaly]:
    """Orders in `data.pending_orders` whose pickup date is before today and were not picked up.

    One `NOT_PICKED_UP` per order, label the order code, n the number of days since the pickup
    date:
    - DISIAPKAN: detail "sudah disiapkan, belum diambil {n} hari", severity `severity_by_days(n)`.
    - DIAJUKAN: detail "belum disiapkan, lewat {n} hari", severity one level below
      `severity_by_days(n)`.
    Other statuses and pickup dates of today or later are skipped.
    """
    anomalies = []
    for order in data.pending_orders:
        if order.status not in [OrderStatus.DIAJUKAN, OrderStatus.DISIAPKAN] or order.pickup_date >= today:
            continue
        days_overdue = (today - order.pickup_date).days
        if order.status == OrderStatus.DISIAPKAN:
            anomalies.append(
                Anomaly(
                    kind=AnomalyKind.NOT_PICKED_UP,
                    label=order.order_id,
                    detail=f"sudah disiapkan, belum diambil {days_overdue} hari",
                    severity=severity_by_days(days_overdue)
                )
            )
        else:  # DIAJUKAN
            anomalies.append(
                Anomaly(
                    kind=AnomalyKind.NOT_PICKED_UP,
                    label=order.order_id,
                    detail=f"belum disiapkan, lewat {days_overdue} hari",
                    severity=max(1, severity_by_days(days_overdue) - 1)
                )
            )
    return anomalies
        

def unprepared_pickup_today(data: AnomalyData, today: date) -> list[Anomaly]:
    """DIAJUKAN orders in `data.pending_orders` picked up today.

    One `NOT_PREPARED` per order, label the order code, detail "ambil hari ini, belum disiapkan",
    severity medium. DISIAPKAN orders picked up today are the normal flow and are skipped.
    """
    anomalies = []
    for order in data.pending_orders:
        if order.status == OrderStatus.DIAJUKAN and order.pickup_date == today:
            anomalies.append(
                Anomaly(
                    kind=AnomalyKind.NOT_PREPARED,
                    label=order.order_id,
                    detail="ambil hari ini, belum disiapkan",
                    severity=SEVERITY_MEDIUM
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
    not_picked_up,
    unprepared_pickup_today,
    inconsistent_stock,
]


def find_anomalies(data: AnomalyData, today: date, rules: list[AnomalyRule] = RULES) -> list[Anomaly]:
    """Every anomaly found by `rules`, sorted by (-severity, label)."""
    found = [anomaly for rule in rules for anomaly in rule(data, today)]
    return sorted(found, key=lambda anomaly: (-anomaly.severity, anomaly.label))
