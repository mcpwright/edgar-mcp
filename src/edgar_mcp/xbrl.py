"""Extract a compact financial summary from an SEC XBRL ``companyfacts`` payload.

The companyfacts JSON is huge (hundreds of us-gaap concepts, each with a full
history). This pulls the handful of headline metrics a reader actually wants,
taking each one's latest annual (10-K / full-year) value. Different filers tag
the same metric under different concepts, so each metric tries a candidate list.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from .models import CompanyFacts, FinancialFact

# (human label, candidate us-gaap concept tags in priority order)
_KEY_CONCEPTS: list[tuple[str, list[str]]] = [
    (
        "Revenue",
        [
            "RevenueFromContractWithCustomerExcludingAssessedTax",
            "Revenues",
            "RevenueFromContractWithCustomerIncludingAssessedTax",
            "SalesRevenueNet",
        ],
    ),
    ("Gross profit", ["GrossProfit"]),
    ("Operating income", ["OperatingIncomeLoss"]),
    ("Net income", ["NetIncomeLoss"]),
    ("Total assets", ["Assets"]),
    ("Total liabilities", ["Liabilities"]),
    (
        "Stockholders equity",
        [
            "StockholdersEquity",
            "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
        ],
    ),
    ("Cash & equivalents", ["CashAndCashEquivalentsAtCarryingValue"]),
]


def _duration_days(e: dict[str, Any]) -> int | None:
    try:
        return (date.fromisoformat(e["end"]) - date.fromisoformat(e["start"])).days
    except (KeyError, TypeError, ValueError):
        return None


def _latest_annual(entries: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Pick the most recent full-year (10-K / FY) entry, else the most recent.

    Quarterly durations tagged ``fp == "FY"`` (e.g. a Q4 fact in the 10-K) are
    ignored when a full-year-length (>= 300 day) duration exists for the same
    period end; instants (balance-sheet items, no ``start``) are kept.
    """
    annual = [
        e
        for e in entries
        if str(e.get("form", "")).startswith("10-K") and e.get("fp") == "FY"
    ]
    pool = annual or entries
    if not pool:
        return None
    latest_end = max(e.get("end", "") for e in pool)
    latest = [e for e in pool if e.get("end", "") == latest_end]
    full = [e for e in latest if (_duration_days(e) or 365) >= 300]
    # Prefer the longest duration, then the most recently filed.
    return max(full or latest, key=lambda e: (_duration_days(e) or 0, e.get("filed", "")))


def _drop_stale(facts: list[FinancialFact]) -> list[FinancialFact]:
    """Drop facts whose period ended over a year before the newest fact's.

    A filer that stopped using a concept leaves its last value in companyfacts
    forever; showing it next to current values is misleading.
    """
    ends = [f.period_end for f in facts if f.period_end]
    if not ends:
        return facts
    cutoff = (date.fromisoformat(max(ends)) - timedelta(days=400)).isoformat()
    return [f for f in facts if not f.period_end or f.period_end >= cutoff]


def extract_company_facts(data: dict[str, Any], *, cik: str) -> CompanyFacts:
    """Build a :class:`CompanyFacts` summary from a companyfacts payload."""
    gaap = data.get("facts", {}).get("us-gaap", {})
    facts: list[FinancialFact] = []

    for label, candidates in _KEY_CONCEPTS:
        for concept in candidates:
            node = gaap.get(concept)
            if not node:
                continue
            usd = node.get("units", {}).get("USD")
            if not usd:
                continue
            entry = _latest_annual(usd)
            if entry is None or entry.get("val") is None:
                continue
            facts.append(
                FinancialFact(
                    concept=concept,
                    label=label,
                    value=float(entry["val"]),
                    unit="USD",
                    fiscal_year=entry.get("fy"),
                    period_end=entry.get("end"),
                    form=entry.get("form"),
                )
            )
            break  # first matching concept wins for this metric

    return CompanyFacts(
        cik=cik,
        entity_name=data.get("entityName", ""),
        facts=_drop_stale(facts),
    )
