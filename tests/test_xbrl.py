import httpx
import pytest
import respx

from edgar_mcp import server
from edgar_mcp.edgar_client import COMPANYFACTS_URL
from edgar_mcp.xbrl import extract_company_facts

_FACTS = {
    "entityName": "Apple Inc.",
    "facts": {
        "us-gaap": {
            "RevenueFromContractWithCustomerExcludingAssessedTax": {
                "units": {
                    "USD": [
                        {
                            "val": 100,
                            "end": "2024-09-28",
                            "fy": 2024,
                            "fp": "FY",
                            "form": "10-K",
                        },
                        {
                            "val": 416,
                            "end": "2025-09-27",
                            "fy": 2025,
                            "fp": "FY",
                            "form": "10-K",
                        },
                        {
                            "val": 90,
                            "end": "2025-06-30",
                            "fy": 2025,
                            "fp": "Q3",
                            "form": "10-Q",
                        },
                    ]
                }
            },
            "NetIncomeLoss": {
                "units": {
                    "USD": [
                        {
                            "val": 112,
                            "end": "2025-09-27",
                            "fy": 2025,
                            "fp": "FY",
                            "form": "10-K",
                        },
                    ]
                }
            },
        }
    },
}


def test_extract_company_facts_latest_annual() -> None:
    cf = extract_company_facts(_FACTS, cik="0000320193")
    assert cf.entity_name == "Apple Inc."
    by_label = {f.label: f for f in cf.facts}
    # picks the latest FY 10-K value, not the quarterly one
    assert by_label["Revenue"].value == 416.0
    assert by_label["Revenue"].fiscal_year == 2025
    assert by_label["Net income"].value == 112.0


@respx.mock
@pytest.mark.asyncio
async def test_get_company_facts_tool(ctx) -> None:
    respx.get(COMPANYFACTS_URL.format(cik="0000320193")).mock(
        return_value=httpx.Response(200, json=_FACTS)
    )
    cf = await server.get_company_facts("320193", ctx)  # numeric CIK -> no lookup
    assert cf.cik == "0000320193"
    assert any(f.label == "Revenue" and f.value == 416.0 for f in cf.facts)


@respx.mock
@pytest.mark.asyncio
async def test_get_company_facts_missing_xbrl_raises(ctx) -> None:
    respx.get(COMPANYFACTS_URL.format(cik="0009999999")).mock(
        return_value=httpx.Response(404)
    )
    with pytest.raises(ValueError):
        await server.get_company_facts("9999999", ctx)


def test_latest_annual_prefers_full_year_over_q4_tie():
    from edgar_mcp.xbrl import _latest_annual

    entries = [
        {"start": "2024-10-01", "end": "2024-12-31", "val": 1, "form": "10-K", "fp": "FY", "filed": "2025-02-01"},
        {"start": "2024-01-01", "end": "2024-12-31", "val": 4, "form": "10-K", "fp": "FY", "filed": "2025-02-01"},
    ]
    assert _latest_annual(entries)["val"] == 4


def test_stale_concept_dropped():
    from edgar_mcp.xbrl import extract_company_facts

    def fact(v, start, end):
        return {"units": {"USD": [{"start": start, "end": end, "val": v, "form": "10-K", "fp": "FY", "fy": int(end[:4]), "filed": end}]}}

    data = {"facts": {"us-gaap": {
        "NetIncomeLoss": fact(10, "2025-01-01", "2025-12-31"),
        "OperatingIncomeLoss": fact(5, "2014-01-01", "2014-12-31"),
    }}}
    labels = [f.label for f in extract_company_facts(data, cik="1").facts]
    assert labels == ["Net income"]
