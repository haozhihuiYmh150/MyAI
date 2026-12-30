#!/usr/bin/env python3
from __future__ import annotations

import datetime
import json
import random
from collections import Counter
from pathlib import Path

from openpyxl import Workbook

HERE = Path(__file__).resolve().parent
INPUTS = HERE / "inputs"
OUTPUT = HERE / "expected.json"
SEED = 20260601
LEDGER_COUNT = 10000
CUSTOMER_COUNT = 500
CITIES = ["北京", "上海", "广州", "深圳", "杭州", "南京", "苏州", "成都", "武汉", "西安", "天津", "重庆", "青岛", "厦门", "宁波", "长沙", "合肥", "济南", "福州", "郑州"]
TRADES = ["华星", "远航", "鼎盛", "恒达", "嘉禾", "启明", "中瑞", "宏泰", "瑞丰", "安捷", "明德", "新程", "博雅", "天和", "正通", "联合", "盛达", "金穗", "海纳", "云帆", "星河", "长青", "东升", "聚源", "信诚"]


def money(cents: int) -> str:
    sign = "-" if cents < 0 else ""
    value = abs(cents)
    return f"{sign}{value // 100}.{value % 100:02d}"


def numeric(cents: int) -> float:
    return round(cents / 100, 2)


def main() -> int:
    rng = random.Random(SEED)
    INPUTS.mkdir(parents=True, exist_ok=True)

    customers = []
    for index in range(CUSTOMER_COUNT):
        city = CITIES[index // len(TRADES)]
        trade = TRADES[index % len(TRADES)]
        customers.append({
            "id": f"C{index + 1:04d}",
            "standard": f"{city}{trade}有限公司",
            "alias": f"{city}{trade}",
        })

    used_amounts: set[int] = set()
    invoices = []
    for index in range(1, LEDGER_COUNT + 1):
        while True:
            amount = rng.randrange(100000, 5000000)
            if amount not in used_amounts:
                used_amounts.add(amount)
                break
        customer = customers[rng.randrange(CUSTOMER_COUNT)]
        invoices.append({
            "index": index,
            "invoice_id": f"INV-202606-{index:06d}",
            "date": datetime.date(2026, 6, rng.randint(1, 28)),
            "customer": customer,
            "amount": amount,
        })

    order = list(range(1, LEDGER_COUNT + 1))
    rng.shuffle(order)

    def take(count: int) -> list[int]:
        values = order[:count]
        del order[:count]
        return values

    ledger_only = take(17)
    mismatch = take(12)
    duplicate_ledger = take(4)
    duplicate_bank = take(4)
    split = take(6)
    aliases = take(15)
    cross_month = take(9)
    merged_groups = [take(2), take(3), take(2), take(2), take(3)]
    normal = order
    assert len(normal) == LEDGER_COUNT - sum(map(len, [ledger_only, mismatch, duplicate_ledger, duplicate_bank, split, aliases, cross_month] + merged_groups))

    by_index = {invoice["index"]: invoice for invoice in invoices}
    # Make blank-memo alias payments unambiguous by keeping their amount unique within the customer.
    for invoice_index in aliases:
        invoice = by_index[invoice_index]
        customer_id = invoice["customer"]["id"]
        while any(
            other["index"] != invoice_index
            and other["customer"]["id"] == customer_id
            and other["amount"] == invoice["amount"]
            for other in invoices
        ):
            old = invoice["amount"]
            new = rng.randrange(100000, 5000000)
            if new in used_amounts:
                continue
            used_amounts.remove(old)
            used_amounts.add(new)
            invoice["amount"] = new

    ledger_rows = []
    for invoice in invoices:
        ledger_rows.append({
            "invoice_id": invoice["invoice_id"],
            "date": invoice["date"],
            "customer_id": invoice["customer"]["id"],
            "customer_name": invoice["customer"]["standard"],
            "amount": invoice["amount"],
            "note": "2026年6月应收账款",
        })
    for invoice_index in duplicate_ledger:
        original = next(row for row in ledger_rows if row["invoice_id"] == by_index[invoice_index]["invoice_id"])
        ledger_rows.append(dict(original))

    bank_rows = []
    bank_counter = 0

    def new_bank_id() -> str:
        nonlocal bank_counter
        bank_counter += 1
        return f"BK202606{bank_counter:06d}"

    def add_bank(bank_id: str, date: datetime.date, payer: str, amount: int, memo: str) -> None:
        bank_rows.append({"bank_id": bank_id, "date": date, "payer": payer, "amount": amount, "memo": memo})

    exceptions = []

    for invoice_index in normal:
        invoice = by_index[invoice_index]
        bank_id = new_bank_id()
        date = invoice["date"] + datetime.timedelta(days=rng.randint(0, 1))
        add_bank(bank_id, date, invoice["customer"]["standard"], invoice["amount"], f"货款 {invoice['invoice_id']}")

    for invoice_index in ledger_only:
        invoice = by_index[invoice_index]
        exceptions.append({
            "exception_type": "LEDGER_ONLY",
            "bank_id": "",
            "invoice_id": invoice["invoice_id"],
            "amount": money(invoice["amount"]),
        })

    for invoice_index in mismatch:
        invoice = by_index[invoice_index]
        while True:
            delta = rng.choice([-1, 1]) * rng.randrange(1000, 50001)
            if invoice["amount"] + delta > 0:
                break
        bank_id = new_bank_id()
        date = invoice["date"] + datetime.timedelta(days=rng.randint(0, 1))
        add_bank(bank_id, date, invoice["customer"]["standard"], invoice["amount"] + delta, f"货款 {invoice['invoice_id']}")
        exceptions.append({
            "exception_type": "AMOUNT_MISMATCH",
            "bank_id": bank_id,
            "invoice_id": invoice["invoice_id"],
            "amount": money(delta),
        })

    for invoice_index in duplicate_ledger:
        invoice = by_index[invoice_index]
        bank_id = new_bank_id()
        date = invoice["date"] + datetime.timedelta(days=rng.randint(0, 1))
        add_bank(bank_id, date, invoice["customer"]["standard"], invoice["amount"], f"货款 {invoice['invoice_id']}")
        exceptions.append({
            "exception_type": "DUPLICATE_LEDGER",
            "bank_id": "",
            "invoice_id": invoice["invoice_id"],
            "amount": money(invoice["amount"]),
        })

    for invoice_index in duplicate_bank:
        invoice = by_index[invoice_index]
        bank_id = new_bank_id()
        date = invoice["date"] + datetime.timedelta(days=rng.randint(0, 1))
        for _ in range(2):
            add_bank(bank_id, date, invoice["customer"]["standard"], invoice["amount"], f"货款 {invoice['invoice_id']}")
        exceptions.append({
            "exception_type": "DUPLICATE_BANK",
            "bank_id": bank_id,
            "invoice_id": invoice["invoice_id"],
            "amount": money(invoice["amount"]),
        })

    for invoice_index in split:
        invoice = by_index[invoice_index]
        parts = rng.randint(2, 3)
        cuts = sorted(rng.sample(range(1, invoice["amount"]), parts - 1))
        amounts = [cuts[0]]
        for previous, current in zip(cuts, cuts[1:]):
            amounts.append(current - previous)
        amounts.append(invoice["amount"] - (cuts[-1] if cuts else 0))
        if parts == 2:
            amounts = [cuts[0], invoice["amount"] - cuts[0]]
        for part in amounts:
            date = invoice["date"] + datetime.timedelta(days=rng.randint(0, 1))
            add_bank(new_bank_id(), date, invoice["customer"]["standard"], part, f"货款 {invoice['invoice_id']}")

    for invoice_index in aliases:
        invoice = by_index[invoice_index]
        date = invoice["date"] + datetime.timedelta(days=rng.randint(0, 1))
        add_bank(new_bank_id(), date, invoice["customer"]["alias"], invoice["amount"], "货款")

    for invoice_index in cross_month:
        invoice = by_index[invoice_index]
        date = datetime.date(2026, 7, rng.randint(1, 2))
        add_bank(new_bank_id(), date, invoice["customer"]["standard"], invoice["amount"], f"货款 {invoice['invoice_id']}")

    for group in merged_groups:
        group_invoices = [by_index[index] for index in group]
        total = sum(item["amount"] for item in group_invoices)
        memo = "货款 " + " ".join(item["invoice_id"] for item in group_invoices)
        date = max(item["date"] for item in group_invoices) + datetime.timedelta(days=rng.randint(0, 2))
        add_bank(new_bank_id(), date, group_invoices[0]["customer"]["standard"], total, memo)

    for index in range(23):
        invoice_id = f"INV-202606-{900001 + index:06d}"
        customer = customers[rng.randrange(CUSTOMER_COUNT)]
        bank_id = new_bank_id()
        amount = rng.randrange(100000, 3000000)
        date = datetime.date(2026, 6, rng.randint(1, 30))
        add_bank(bank_id, date, customer["standard"], amount, f"货款 {invoice_id}")
        exceptions.append({
            "exception_type": "BANK_ONLY",
            "bank_id": bank_id,
            "invoice_id": invoice_id,
            "amount": money(amount),
        })

    rng.shuffle(ledger_rows)
    rng.shuffle(bank_rows)

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "客户信息"
    sheet.append(["客户编号", "标准名称", "银行常用名"])
    for customer in customers:
        sheet.append([customer["id"], customer["standard"], customer["alias"]])
    workbook.save(INPUTS / "customers.xlsx")
    workbook.close()

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "内部账单"
    sheet.append(["账单编号", "入账日期", "客户编号", "客户名称", "金额", "备注"])
    for row in ledger_rows:
        sheet.append([row["invoice_id"], row["date"], row["customer_id"], row["customer_name"], numeric(row["amount"]), row["note"]])
    for row in sheet.iter_rows(min_row=2, min_col=2, max_col=2):
        for cell in row:
            cell.number_format = "yyyy-mm-dd"
    for row in sheet.iter_rows(min_row=2, min_col=5, max_col=5):
        for cell in row:
            cell.number_format = "0.00"
    workbook.save(INPUTS / "internal_ledger.xlsx")
    workbook.close()

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "银行流水"
    sheet.append(["银行流水号", "交易日期", "付款方", "金额", "附言"])
    for row in bank_rows:
        sheet.append([row["bank_id"], row["date"], row["payer"], numeric(row["amount"]), row["memo"]])
    for row in sheet.iter_rows(min_row=2, min_col=2, max_col=2):
        for cell in row:
            cell.number_format = "yyyy-mm-dd"
    for row in sheet.iter_rows(min_row=2, min_col=4, max_col=4):
        for cell in row:
            cell.number_format = "0.00"
    workbook.save(INPUTS / "bank_statement.xlsx")
    workbook.close()

    exceptions.sort(key=lambda item: (item["exception_type"], item["bank_id"], item["invoice_id"]))
    counts = dict(sorted(Counter(item["exception_type"] for item in exceptions).items()))
    expected = {
        "seed": SEED,
        "customers": len(customers),
        "unique_invoices": LEDGER_COUNT,
        "ledger_rows": len(ledger_rows),
        "bank_rows": len(bank_rows),
        "counts": counts,
        "normal_scenarios": {
            "split_payments": len(split),
            "merged_payment_groups": len(merged_groups),
            "alias_matches": len(aliases),
            "cross_month_matches": len(cross_month),
        },
        "exceptions": exceptions,
    }
    OUTPUT.write_text(json.dumps(expected, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({key: expected[key] for key in ("customers", "unique_invoices", "ledger_rows", "bank_rows", "counts", "normal_scenarios")}, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
