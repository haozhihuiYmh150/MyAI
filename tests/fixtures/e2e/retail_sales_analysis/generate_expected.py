#!/usr/bin/env python3
from __future__ import annotations

import datetime
import json
import re
from collections import Counter, defaultdict
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from openpyxl import load_workbook

HERE = Path(__file__).resolve().parent
SOURCE = HERE / "inputs" / "Online Retail.xlsx"
OUTPUT = HERE / "expected.json"
START = datetime.datetime(2011, 1, 1)
END = datetime.datetime(2011, 12, 1)
CENT = Decimal("0.01")
PRODUCT = re.compile(r"[0-9]{5}[A-Za-z]?")


def money(value: Decimal) -> str:
    return str(value.quantize(CENT, rounding=ROUND_HALF_UP))


def add_money(target: dict, key, value: Decimal) -> None:
    target[key] = target.get(key, Decimal(0)) + value


def main() -> int:
    workbook = load_workbook(SOURCE, read_only=True, data_only=True)
    try:
        sheet = workbook["Online Retail"]
        rows = sheet.iter_rows(values_only=True)
        next(rows)
        gross = Decimal(0)
        refunds = Decimal(0)
        monthly = defaultdict(lambda: {"gross": Decimal(0), "refunds": Decimal(0)})
        products = defaultdict(lambda: Decimal(0))
        product_names: dict[str, Counter] = defaultdict(Counter)
        countries = defaultdict(lambda: Decimal(0))
        customer_invoices: dict[str, set[str]] = defaultdict(set)
        stats = Counter()
        for invoice, code, description, quantity, date, unit_price, customer, country in rows:
            if not isinstance(date, datetime.datetime) or not (START <= date < END):
                continue
            invoice = str(invoice).strip() if invoice is not None else ""
            code = str(code).strip() if code is not None else ""
            description = str(description).strip() if description is not None else ""
            quantity = Decimal(str(quantity if quantity is not None else 0))
            unit_price = Decimal(str(unit_price if unit_price is not None else 0))
            amount = (quantity * unit_price).quantize(CENT, rounding=ROUND_HALF_UP)
            month = date.strftime("%Y-%m")
            stats["rows_in_period"] += 1
            if customer in (None, ""):
                stats["missing_customer_rows"] += 1
            if description == "":
                stats["missing_description_rows"] += 1
            if amount == 0:
                stats["zero_amount_rows"] += 1
            if unit_price <= 0:
                stats["nonpositive_unitprice_rows"] += 1
            if invoice.upper().startswith("C"):
                stats["cancellation_rows"] += 1
                refund = abs(amount)
                refunds += refund
                monthly[month]["refunds"] += refund
                continue
            if quantity <= 0:
                stats["noncancelled_nonpositive_quantity_rows"] += 1
                continue
            stats["valid_sale_rows"] += 1
            gross += amount
            monthly[month]["gross"] += amount
            if PRODUCT.fullmatch(code):
                products[code] += amount
                if description:
                    product_names[code][description] += 1
            countries[str(country).strip() if country is not None else ""] += amount
            if customer not in (None, ""):
                customer_invoices[str(customer).strip()].add(invoice)
    finally:
        workbook.close()

    monthly_rows = []
    for month in sorted(monthly):
        item = monthly[month]
        monthly_rows.append({
            "month": month,
            "gross_sales": money(item["gross"]),
            "refunds": money(item["refunds"]),
            "net_sales": money(item["gross"] - item["refunds"]),
        })
    top_products = []
    for code, amount in sorted(products.items(), key=lambda pair: (-pair[1], pair[0]))[:10]:
        names = product_names[code]
        description = sorted(names.items(), key=lambda pair: (-pair[1], pair[0]))[0][0] if names else ""
        top_products.append({"stock_code": code, "description": description, "sales": money(amount)})
    top_countries = [
        {"country": country, "sales": money(amount)}
        for country, amount in sorted(countries.items(), key=lambda pair: (-pair[1], pair[0]))
        if country != "United Kingdom"
    ][:5]
    valid_customers = len(customer_invoices)
    repeat_customers = sum(1 for invoices in customer_invoices.values() if len(invoices) >= 2)
    repeat_rate = (Decimal(repeat_customers) * 100 / Decimal(valid_customers)).quantize(CENT, rounding=ROUND_HALF_UP)
    expected = {
        "source_sha256": "43465a06f2ccf7c8b5bd2892bc7defb52f97487934fe93b16ae4c3936424676d",
        "period": {"start": "2011-01-01", "end": "2011-12-01"},
        "gross_sales": money(gross),
        "refunds": money(refunds),
        "net_sales": money(gross - refunds),
        "monthly": monthly_rows,
        "top_products": top_products,
        "top_countries": top_countries,
        "valid_customers": valid_customers,
        "repeat_customers": repeat_customers,
        "repeat_rate_percent": str(repeat_rate),
        "data_quality": {
            "rows_in_period": stats["rows_in_period"],
            "valid_sale_rows": stats["valid_sale_rows"],
            "cancellation_rows": stats["cancellation_rows"],
            "missing_customer_rows": stats["missing_customer_rows"],
            "missing_description_rows": stats["missing_description_rows"],
            "zero_amount_rows": stats["zero_amount_rows"],
            "nonpositive_unitprice_rows": stats["nonpositive_unitprice_rows"],
            "noncancelled_nonpositive_quantity_rows": stats["noncancelled_nonpositive_quantity_rows"],
        },
    }
    OUTPUT.write_text(json.dumps(expected, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(expected, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
