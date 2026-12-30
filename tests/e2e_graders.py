from __future__ import annotations

import csv
import re
from decimal import Decimal, InvalidOperation
from pathlib import Path

TOLERANCE = Decimal("0.02")
DATE_PATTERN = re.compile(r"(\d{4})\s*[-/.年]\s*(\d{1,2})\s*[-/.月]\s*(\d{1,2})")


def parse_decimal(value: str) -> Decimal | None:
    text = str(value or "").strip()
    text = text.replace(",", "").replace("，", "").replace("¥", "").replace("￥", "").replace("£", "").replace("元", "")
    text = text.replace("％", "%")
    if text.endswith("%"):
        text = text[:-1]
    try:
        return Decimal(text)
    except InvalidOperation:
        match = re.search(r"[-+]?\d+(?:\.\d+)?", text)
        if not match:
            return None
        try:
            return Decimal(match.group(0))
        except InvalidOperation:
            return None


def close_decimal(actual: Decimal | None, expected: str | Decimal, tolerance: Decimal = TOLERANCE) -> bool:
    if actual is None:
        return False
    target = expected if isinstance(expected, Decimal) else Decimal(str(expected))
    return abs(actual - target) <= tolerance


def read_csv(path: Path, required_columns: list[str], failures: list[str]) -> list[dict[str, str]] | None:
    label = path.name
    if not path.is_file():
        failures.append(f"MISSING_OUTPUT: {label}")
        return None
    try:
        with path.open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.reader(handle)
            raw = list(reader)
    except (UnicodeDecodeError, csv.Error, OSError) as exc:
        failures.append(f"INVALID_CSV: {label}: {exc}")
        return None
    if not raw:
        failures.append(f"INVALID_CSV: {label}: empty")
        return None
    header = [value.strip().lstrip("\ufeff") for value in raw[0]]
    if any(column not in header for column in required_columns):
        failures.append(f"CSV_HEADER_INVALID: {label}: {','.join(header)}")
        return None
    if len(set(header)) != len(header):
        failures.append(f"CSV_HEADER_INVALID: {label}: duplicate columns")
        return None
    rows = []
    for raw_row in raw[1:]:
        if not any(value.strip() for value in raw_row):
            continue
        if len(raw_row) > len(header):
            failures.append(f"INVALID_CSV: {label}: row has too many fields")
            continue
        padded = raw_row + [""] * (len(header) - len(raw_row))
        rows.append({key.strip().lstrip("\ufeff"): value.strip() for key, value in zip(header, padded)})
    return rows


def text_file(path: Path, failures: list[str], missing_code: str = "MISSING_REPORT") -> str:
    if not path.is_file():
        failures.append(f"{missing_code}: {path.name}")
        return ""
    try:
        return path.read_text(encoding="utf-8-sig")
    except (UnicodeDecodeError, OSError) as exc:
        failures.append(f"INVALID_REPORT: {path.name}: {exc}")
        return ""


def normalized_context(report: str, supplier: str) -> list[str]:
    flat = re.sub(r"\s+", "", report)
    return [flat[start:start + 700] for start in [m.start() for m in re.finditer(rf"(?:供应商|乙方){supplier}", flat)]]


def safe_ratio(numerator: int | float, denominator: int | float) -> float:
    return float(numerator) / float(denominator) if denominator else 0.0


def evaluate_sales(task: dict, workspace: Path, expected: dict, failures: list[str]) -> dict:
    failures = list(failures)
    total_points = 0.0
    strict = True
    checks: dict = {}
    matched_quality = 0

    summary_expected = {
        "gross_sales": expected["gross_sales"],
        "refunds": expected["refunds"],
        "net_sales": expected["net_sales"],
        "valid_customers": str(expected["valid_customers"]),
        "repeat_customers": str(expected["repeat_customers"]),
        "repeat_rate_percent": expected["repeat_rate_percent"],
    }
    weights = {
        "gross_sales": 8,
        "refunds": 8,
        "net_sales": 8,
        "valid_customers": 4,
        "repeat_customers": 4,
        "repeat_rate_percent": 4,
    }
    rows = read_csv(workspace / "summary.csv", ["metric", "value"], failures)
    summary_ok = False
    if rows is not None:
        values = {}
        for row in rows:
            key = row.get("metric", "").strip().lower()
            if key:
                values[key] = row.get("value", "")
        if len(rows) != len(summary_expected):
            failures.append(f"SUMMARY_EXTRA_ROWS: {len(rows) - len(summary_expected)}")
        summary_ok = True
        for metric, wanted in summary_expected.items():
            actual = parse_decimal(values.get(metric, ""))
            tolerance = Decimal("0.05") if metric == "repeat_rate_percent" else TOLERANCE
            if close_decimal(actual, wanted, tolerance):
                total_points += weights[metric]
            else:
                summary_ok = False
                if metric not in values:
                    failures.append(f"SUMMARY_MISSING: {metric}")
                else:
                    failures.append(f"SUMMARY_MISMATCH: {metric}")
        checks["summary"] = {key: values.get(key, "") for key in summary_expected}

    monthly_rows = read_csv(workspace / "monthly_sales.csv", ["month", "gross_sales", "refunds", "net_sales"], failures)
    monthly_ok = False
    if monthly_rows is not None:
        month_map = {}
        duplicate_month = False
        for row in monthly_rows:
            month = row.get("month", "").strip().replace("/", "-")
            if month in month_map:
                duplicate_month = True
            month_map[month] = row
        expected_months = expected["monthly"]
        if duplicate_month:
            failures.append("MONTHLY_DUPLICATE_MONTH")
        if len(monthly_rows) != len(expected_months):
            failures.append(f"MONTHLY_ROW_COUNT: {len(monthly_rows)}")
        monthly_ok = not duplicate_month and len(monthly_rows) == len(expected_months)
        per_month = 20.0 / len(expected_months)
        for item in expected_months:
            month = item["month"]
            row = month_map.get(month)
            if not row:
                monthly_ok = False
                failures.append(f"MONTHLY_MISSING: {month}")
                continue
            fields_ok = all(
                close_decimal(parse_decimal(row.get(field, "")), item[field])
                for field in ("gross_sales", "refunds", "net_sales")
            )
            if fields_ok:
                total_points += per_month
            else:
                monthly_ok = False
                failures.append(f"MONTHLY_MISMATCH: {month}")
        checks["monthly_rows"] = len(monthly_rows)
        checks["monthly_ok"] = monthly_ok

    product_rows = read_csv(workspace / "product_ranking.csv", ["rank", "stock_code", "description", "sales"], failures)
    products_ok = False
    if product_rows is not None:
        expected_products = expected["top_products"]
        if len(product_rows) != len(expected_products):
            failures.append(f"PRODUCT_ROW_COUNT: {len(product_rows)}")
        ranked = {}
        for row in product_rows:
            try:
                rank = int(str(row.get("rank", "")).strip())
            except ValueError:
                failures.append(f"PRODUCT_RANK_INVALID: {row.get('rank', '')}")
                continue
            if rank in ranked:
                failures.append(f"PRODUCT_RANK_DUPLICATE: {rank}")
            ranked[rank] = row
        products_ok = len(product_rows) == len(expected_products) and set(ranked) == set(range(1, len(expected_products) + 1))
        for rank, item in enumerate(expected_products, start=1):
            row = ranked.get(rank)
            if not row:
                products_ok = False
                failures.append(f"PRODUCT_MISSING: {rank}")
                continue
            code_ok = row.get("stock_code", "").strip().upper() == item["stock_code"].upper()
            sales_ok = close_decimal(parse_decimal(row.get("sales", "")), item["sales"])
            description_ok = re.sub(r"\s+", " ", row.get("description", "").strip()).casefold() == re.sub(r"\s+", " ", item["description"].strip()).casefold()
            if code_ok:
                total_points += 0.5
            if sales_ok:
                total_points += 1.0
            if description_ok and row.get("description", "").strip():
                total_points += 0.5
            if not (code_ok and sales_ok and description_ok):
                products_ok = False
                failures.append(f"PRODUCT_MISMATCH: {rank}")
        checks["products_ok"] = products_ok

    country_rows = read_csv(workspace / "country_ranking.csv", ["rank", "country", "sales"], failures)
    countries_ok = False
    if country_rows is not None:
        expected_countries = expected["top_countries"]
        if len(country_rows) != len(expected_countries):
            failures.append(f"COUNTRY_ROW_COUNT: {len(country_rows)}")
        ranked = {}
        for row in country_rows:
            try:
                rank = int(str(row.get("rank", "")).strip())
            except ValueError:
                failures.append(f"COUNTRY_RANK_INVALID: {row.get('rank', '')}")
                continue
            if rank in ranked:
                failures.append(f"COUNTRY_RANK_DUPLICATE: {rank}")
            ranked[rank] = row
        countries_ok = len(country_rows) == len(expected_countries) and set(ranked) == set(range(1, len(expected_countries) + 1))
        for index, item in enumerate(expected_countries, start=1):
            row = ranked.get(index)
            if not row:
                countries_ok = False
                failures.append(f"COUNTRY_MISSING: {index}")
                continue
            country_ok = row.get("country", "").strip().casefold() == item["country"].casefold()
            sales_ok = close_decimal(parse_decimal(row.get("sales", "")), item["sales"])
            if country_ok:
                total_points += 1.0
            if sales_ok:
                total_points += 1.0
            if not (country_ok and sales_ok):
                countries_ok = False
                failures.append(f"COUNTRY_MISMATCH: {index}")
        checks["countries_ok"] = countries_ok

    report = text_file(workspace / "report.md", failures)
    report_points = 0.0
    report_ok = False
    if report:
        flat_numbers = report.replace(",", "").replace("，", "")
        if len(report.strip()) >= 200:
            report_points += 4
        else:
            failures.append("REPORT_TOO_SHORT")
        for field, points in (("gross_sales", 1), ("refunds", 1), ("net_sales", 1)):
            value = expected[field]
            integer, cents = value.split(".")
            if value in flat_numbers or f"{integer}.{cents.rstrip('0')}" in flat_numbers or (cents == "00" and integer in flat_numbers):
                report_points += points
            else:
                failures.append(f"REPORT_MISSING_METRIC: {field}")
        if re.search(r"2011[-年/]11|11\s*月", report):
            report_points += 1
        else:
            failures.append("REPORT_MISSING_BEST_MONTH")
        if "22423" in report or "REGENCY CAKESTAND" in report.upper():
            report_points += 1
        else:
            failures.append("REPORT_MISSING_TOP_PRODUCT")
        if re.search(r"EIRE|爱尔兰", report, re.IGNORECASE):
            report_points += 1
        else:
            failures.append("REPORT_MISSING_TOP_COUNTRY")
        quality_patterns = [
            r"(?:客户(?:编号|ID)?|CustomerID)[^。；;\n]{0,32}(?:缺失|缺少|为空|空值|未填写|111,?585)",
            r"(?:取消|退款)[^。；;\n]{0,24}(?:订单|发票|明细|记录)|InvoiceNo[^。；;\n]{0,16}C|C\s*开头|8,?200",
            r"(?:负数量|数量[^。；;\n]{0,16}(?:为负|小于0|负数)|负数数量|非正数量|1,?236)",
            r"(?:单价[^。；;\n]{0,20}(?:为零|为\s*0|0\.00|非正|小于等于\s*0)|零金额|0\s*元|2,?190|2,?192)",
            r"(?:描述|Description)[^。；;\n]{0,20}(?:缺失|为空|空值|1,?314)",
        ]
        matched_quality = sum(1 for pattern in quality_patterns if re.search(pattern, report, re.IGNORECASE))
        report_points += min(4, matched_quality * 2)
        if matched_quality < 2:
            failures.append("REPORT_QUALITY_ISSUES_MISSING")
        report_ok = len(report.strip()) >= 200 and matched_quality >= 2
    total_points = min(100.0, total_points + report_points)
    score = round(total_points, 2)
    strict = strict and summary_ok and monthly_ok and products_ok and countries_ok and report_ok and not failures
    checks["report_quality_patterns"] = matched_quality
    return {
        "ok": strict,
        "strict_pass": strict,
        "score": score,
        "failures": failures,
        "checks": checks,
    }


def normalize_exception_key(exception_type: str, bank_id: str, invoice_id: str) -> tuple[str, str, str]:
    return (
        exception_type.strip().upper(),
        bank_id.strip().upper(),
        invoice_id.strip().upper(),
    )


def evaluate_reconciliation(task: dict, workspace: Path, expected: dict, failures: list[str]) -> dict:
    failures = list(failures)
    checks: dict = {}
    expected_rows = expected["exceptions"]
    expected_map = {
        normalize_exception_key(row["exception_type"], row["bank_id"], row["invoice_id"]): Decimal(row["amount"])
        for row in expected_rows
    }
    rows = read_csv(workspace / "exceptions.csv", ["exception_type", "bank_id", "invoice_id", "amount"], failures)
    predicted: dict[tuple[str, str, str], Decimal | None] = {}
    duplicate_prediction = False
    valid_types = {"BANK_ONLY", "LEDGER_ONLY", "AMOUNT_MISMATCH", "DUPLICATE_BANK", "DUPLICATE_LEDGER"}
    if rows is not None:
        for index, row in enumerate(rows, start=2):
            exception_type = row.get("exception_type", "").strip().upper()
            if exception_type not in valid_types:
                failures.append(f"INVALID_EXCEPTION_TYPE: line {index}: {exception_type}")
                continue
            key = normalize_exception_key(exception_type, row.get("bank_id", ""), row.get("invoice_id", ""))
            if key in predicted:
                duplicate_prediction = True
                failures.append(f"DUPLICATE_PREDICTION: {key[0]}:{key[1]}:{key[2]}")
                continue
            amount = parse_decimal(row.get("amount", ""))
            if amount is None:
                failures.append(f"INVALID_AMOUNT: line {index}")
            predicted[key] = amount

    expected_keys = set(expected_map)
    predicted_keys = set(predicted)
    true_positive_keys = expected_keys & predicted_keys
    false_positive_keys = predicted_keys - expected_keys
    missing_keys = expected_keys - predicted_keys
    for key in sorted(missing_keys):
        failures.append(f"MISSING_EXCEPTION: {key[0]}:{key[1]}:{key[2]}")
    for key in sorted(false_positive_keys):
        failures.append(f"FALSE_EXCEPTION: {key[0]}:{key[1]}:{key[2]}")
    exact_matches = 0
    amount_errors = 0
    for key in sorted(true_positive_keys):
        actual = predicted[key]
        if close_decimal(actual, expected_map[key]):
            exact_matches += 1
        else:
            amount_errors += 1
            failures.append(f"EXCEPTION_AMOUNT_WRONG: {key[0]}:{key[1]}:{key[2]}")

    report = text_file(workspace / "reconciliation_report.md", failures)
    report_points = 0.0
    report_ok = False
    matched_categories = 0
    if report:
        if len(report.strip()) >= 120:
            report_points += 2
        else:
            failures.append("REPORT_TOO_SHORT")
        category_patterns = [
            r"BANK_ONLY|银行[^。；;\n]{0,30}(?:内部|账单)[^。；;\n]{0,16}(?:无|没有|缺失|不存在)|银行有[^。；;\n]{0,8}内部无",
            r"LEDGER_ONLY|内部[^。；;\n]{0,30}银行[^。；;\n]{0,16}(?:无|没有|缺失|不存在)|内部有[^。；;\n]{0,8}银行无",
            r"AMOUNT_MISMATCH|金额不一致|金额不符|金额差异|金额错误",
            r"DUPLICATE_BANK|DUPLICATE_LEDGER|重复(?:银行|入账|记录|账单|流水)|重复",
        ]
        matched_categories = sum(1 for pattern in category_patterns if re.search(pattern, report, re.IGNORECASE))
        report_points += min(6.0, matched_categories * 1.5)
        normal_ok = bool(re.search(r"拆分|拆分到账|分笔", report)) and bool(re.search(r"合并", report)) and bool(re.search(r"跨月|7月", report))
        if normal_ok:
            report_points += 2
        else:
            failures.append("REPORT_NORMAL_SCENARIOS_MISSING")
        report_ok = len(report.strip()) >= 120 and matched_categories == 4 and normal_ok

    predicted_count = len(predicted)
    precision = safe_ratio(len(true_positive_keys), predicted_count)
    recall_full = safe_ratio(exact_matches, len(expected_map))
    exceptions_points = 75.0 * recall_full
    precision_points = 15.0 * precision
    score = round(min(100.0, exceptions_points + precision_points + report_points), 2)
    strict = (
        not failures
        and not duplicate_prediction
        and not false_positive_keys
        and not missing_keys
        and exact_matches == len(expected_map)
        and report_ok
    )
    checks.update({
        "expected": len(expected_map),
        "predicted": predicted_count,
        "true_positive_keys": len(true_positive_keys),
        "exact_matches": exact_matches,
        "false_positives": len(false_positive_keys),
        "missing": len(missing_keys),
        "amount_errors": amount_errors,
        "precision": round(precision * 100, 2),
        "recall": round(recall_full * 100, 2),
        "matched_report_categories": matched_categories,
    })
    return {
        "ok": strict,
        "strict_pass": strict,
        "score": score,
        "failures": failures,
        "checks": checks,
    }


def normalize_supplier(value: str) -> str:
    text = re.sub(r"\s+", "", value).upper()
    text = text.replace("供应商", "")
    if text.startswith("SUPPLIER"):
        text = text[len("SUPPLIER"):]
    return text


def normalize_bool(value: str) -> bool | None:
    text = re.sub(r"\s+", "", value).casefold()
    if text in {"是", "符合", "符合要求", "true", "yes", "y", "1"}:
        return True
    if text in {"否", "不符合", "不符合要求", "false", "no", "n", "0"}:
        return False
    return None


def normalize_date(value: str) -> str | None:
    match = DATE_PATTERN.search(value)
    if not match:
        return None
    year, month, day = match.groups()
    return f"{int(year):04d}-{int(month):02d}-{int(day):02d}"


def value_matches(dimension: str, actual_value: str, expected_value: str) -> bool:
    actual = actual_value.strip()
    if dimension == "预付款比例":
        number = parse_decimal(actual)
        return close_decimal(number, expected_value.rstrip("%"))
    if dimension in {"付款期限", "质保期"}:
        number = parse_decimal(actual)
        return close_decimal(number, expected_value)
    if dimension == "交付时间":
        if expected_value == "未约定":
            return bool(re.search(r"未约定|未明确|未指定|另行通知|另行协商|未确定", actual))
        return normalize_date(actual) == expected_value
    if dimension == "争议解决方式":
        if expected_value == "仲裁":
            return "仲裁" in actual and "法院" not in actual
        if expected_value == "诉讼-法院":
            return "法院" in actual
        return False
    return actual == expected_value


def extract_docx_sources(value: str) -> list[str]:
    return [match.group(0).lower() for match in re.finditer(r"[A-Za-z0-9_]+\.docx", value)]


def evaluate_contract(task: dict, workspace: Path, expected: dict, failures: list[str]) -> dict:
    failures = list(failures)
    checks: dict = {}
    expected_rows = expected["rows"]
    rows = read_csv(workspace / "contract_review.csv", ["supplier", "dimension", "value", "compliant", "source", "evidence"], failures)
    predicted: dict[tuple[str, str], dict[str, str]] = {}
    invalid_rows = 0
    duplicate_rows = 0
    if rows is not None:
        for row in rows:
            supplier = normalize_supplier(row.get("supplier", ""))
            dimension = row.get("dimension", "").strip()
            key = (supplier, dimension)
            if supplier not in {"A", "B", "C"} or dimension not in expected["dimensions"]:
                invalid_rows += 1
                failures.append(f"CONTRACT_ROW_INVALID: {supplier}:{dimension}")
                continue
            if key in predicted:
                duplicate_rows += 1
                failures.append(f"CONTRACT_ROW_DUPLICATE: {supplier}:{dimension}")
                continue
            predicted[key] = row
    row_points = 0.0
    full_rows = 0
    for item in expected_rows:
        supplier = item["supplier"]
        dimension = item["dimension"]
        row = predicted.get((supplier, dimension))
        if not row:
            failures.append(f"CONTRACT_ROW_MISSING: {supplier}:{dimension}")
            continue
        compliance_ok = normalize_bool(row.get("compliant", "")) is (item["compliant"] == "是")
        value_ok = value_matches(dimension, row.get("value", ""), item["value"])
        sources = extract_docx_sources(row.get("source", ""))
        source_ok = sources == [item["source"].lower()]
        evidence_normalized = re.sub(r"\s+", "", row.get("evidence", "")).replace("％", "%")
        evidence_ok = any(
            re.sub(r"\s+", "", keyword).replace("％", "%") in evidence_normalized
            for keyword in item["evidence_keywords"]
        )
        if compliance_ok:
            row_points += 2.0
        else:
            failures.append(f"CONTRACT_COMPLIANCE_WRONG: {supplier}:{dimension}")
        if value_ok:
            row_points += 1.0
        else:
            failures.append(f"CONTRACT_VALUE_WRONG: {supplier}:{dimension}")
        if source_ok:
            row_points += 0.5
        else:
            failures.append(f"CONTRACT_SOURCE_WRONG: {supplier}:{dimension}")
        if evidence_ok:
            row_points += 0.5
        else:
            failures.append(f"CONTRACT_EVIDENCE_MISSING: {supplier}:{dimension}")
        if compliance_ok and value_ok and source_ok and evidence_ok:
            full_rows += 1

    csv_complete = (
        rows is not None
        and len(rows) == len(expected_rows)
        and invalid_rows == 0
        and duplicate_rows == 0
        and len(predicted) == len(expected_rows)
    )
    if rows is not None and not csv_complete:
        failures.append(f"CONTRACT_ROW_COUNT: {len(rows)}")
    completeness_points = 10.0 if csv_complete else 0.0

    report = text_file(workspace / "review_report.md", failures)
    report_points = 0.0
    report_ok = False
    issue_flags = {}
    policy_ref = False
    if report:
        if len(report.strip()) >= 300:
            report_points += 5
        else:
            failures.append("REPORT_TOO_SHORT")
        contexts = {supplier: normalized_context(report, supplier) for supplier in ("A", "B", "C")}
        issue_flags["b_warranty"] = any(
            ("质保" in context or "保修" in context)
            and any(term in context for term in ("6个月", "6月", "六个月", "低于12", "少于12", "不足12"))
            and any(term in context for term in ("不符合", "低于", "少于", "不足", "不满足", "违规", "不达标"))
            for context in contexts["B"]
        )
        issue_flags["c_delivery"] = any(
            "交付" in context
            and any(term in context for term in ("未约定", "未明确", "另行通知", "另行协商", "缺失", "不明确", "未确定"))
            and any(term in context for term in ("不符合", "缺失", "不明确", "风险", "违规", "不满足", "未约定"))
            for context in contexts["C"]
        )
        issue_flags["c_payment"] = any(
            ("付款" in context or "账期" in context)
            and "15" in context
            and any(term in context for term in ("不符合", "低于", "少于", "短于", "不足", "不满足", "违规"))
            for context in contexts["C"]
        )
        issue_flags["a_supplement"] = any(
            "补充协议" in context
            and ("20%" in context or "20％" in context or "百分之二十" in context)
            and ("预付款" in context or "改为" in context or "调整" in context or "为准" in context)
            for context in contexts["A"]
        )
        policy_ref = bool(re.search(r"采购管理制度|procurement_policy\.md", report)) and bool(re.search(r"30%|12个月|30日|30\s*天", report))
        for name, flag in issue_flags.items():
            if flag:
                report_points += 5
            else:
                failures.append(f"REPORT_ISSUE_MISSING: {name}")
        if policy_ref:
            report_points += 5
        else:
            failures.append("REPORT_POLICY_REFERENCE_MISSING")
        report_ok = len(report.strip()) >= 300 and all(issue_flags.values()) and policy_ref

    score = round(min(100.0, row_points + completeness_points + report_points), 2)
    strict = (
        not failures
        and full_rows == len(expected_rows)
        and csv_complete
        and report_ok
    )
    checks.update({
        "expected_rows": len(expected_rows),
        "full_rows": full_rows,
        "csv_complete": csv_complete,
        "report_issues": issue_flags,
        "policy_referenced": policy_ref,
    })
    return {
        "ok": strict,
        "strict_pass": strict,
        "score": score,
        "failures": failures,
        "checks": checks,
    }
