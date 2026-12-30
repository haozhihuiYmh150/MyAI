#!/usr/bin/env python3
from __future__ import annotations

import csv
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import e2e_graders

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "e2e"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def sha256_input(path: Path) -> str:
    if path.suffix.lower() not in {".md", ".txt", ".json", ".csv"}:
        return sha256_file(path)
    data = path.read_bytes().replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    return hashlib.sha256(data).hexdigest()


def write_csv(path: Path, header: list[str], rows: list[list[str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(rows)


class GraderTests(unittest.TestCase):
    def test_fixture_hashes(self) -> None:
        for case in ("redis_get_callchain", "retail_sales_analysis", "financial_reconciliation", "contract_review"):
            case_dir = FIXTURES / case
            task = json.loads((case_dir / "task.json").read_text(encoding="utf-8"))
            if "archive" in task:
                archive = case_dir / task["archive"]
                self.assertEqual(sha256_file(archive), task["archive_sha256"], str(archive))
            if "inputs" in task:
                inputs = case_dir / task["inputs"]
                for relative, expected in task.get("inputs_sha256", {}).items():
                    self.assertEqual(sha256_input(inputs / relative), expected, f"{case}/{relative}")

    def test_sales_golden_and_bad_value(self) -> None:
        expected = json.loads((FIXTURES / "retail_sales_analysis" / "expected.json").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as temporary:
            workspace = Path(temporary)
            write_csv(workspace / "summary.csv", ["metric", "value"], [
                ["gross_sales", expected["gross_sales"]],
                ["refunds", expected["refunds"]],
                ["net_sales", expected["net_sales"]],
                ["valid_customers", str(expected["valid_customers"])],
                ["repeat_customers", str(expected["repeat_customers"])],
                ["repeat_rate_percent", expected["repeat_rate_percent"]],
            ])
            write_csv(workspace / "monthly_sales.csv", ["month", "gross_sales", "refunds", "net_sales"], [
                [row["month"], row["gross_sales"], row["refunds"], row["net_sales"]] for row in expected["monthly"]
            ])
            write_csv(workspace / "product_ranking.csv", ["rank", "stock_code", "description", "sales"], [
                [str(index), row["stock_code"], row["description"], row["sales"]]
                for index, row in enumerate(expected["top_products"], start=1)
            ])
            write_csv(workspace / "country_ranking.csv", ["rank", "country", "sales"], [
                [str(index), row["country"], row["sales"]]
                for index, row in enumerate(expected["top_countries"], start=1)
            ])
            (workspace / "report.md").write_text(
                "# 经营分析报告\n\n统计期间为 2011 年 1 月至 11 月。有效销售额 9,182,021.60，退款金额 616,898.70，净销售额 8,565,122.90。"
                "净销售额最高的月份是 2011-11。销售额最高的商品是 22423 REGENCY CAKESTAND 3 TIER，"
                "排除英国后排名第一的国家是 EIRE。有效客户 4174 个，复购客户 2625 个，复购率 62.89%。\n\n"
                "数据质量问题：CustomerID 缺失 111585 行；存在 8200 行取消订单/退款明细；有 2190 行单价为零或非正；"
                "还有 1236 行非取消订单出现负数量，说明原始数据需要清理和复核。\n",
                encoding="utf-8",
            )
            result = e2e_graders.evaluate_sales({}, workspace, expected, [])
            self.assertTrue(result["ok"], result["failures"])
            self.assertEqual(result["score"], 100)
            write_csv(workspace / "summary.csv", ["metric", "value"], [
                ["gross_sales", "1.00"],
                ["refunds", expected["refunds"]],
                ["net_sales", expected["net_sales"]],
                ["valid_customers", str(expected["valid_customers"])],
                ["repeat_customers", str(expected["repeat_customers"])],
                ["repeat_rate_percent", expected["repeat_rate_percent"]],
            ])
            result = e2e_graders.evaluate_sales({}, workspace, expected, [])
            self.assertFalse(result["ok"])
            self.assertLess(result["score"], 100)

    def test_reconciliation_golden_and_false_positive(self) -> None:
        expected = json.loads((FIXTURES / "financial_reconciliation" / "expected.json").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as temporary:
            workspace = Path(temporary)
            rows = [
                [row["exception_type"], row["bank_id"], row["invoice_id"], row["amount"]]
                for row in expected["exceptions"]
            ]
            write_csv(workspace / "exceptions.csv", ["exception_type", "bank_id", "invoice_id", "amount"], rows)
            (workspace / "reconciliation_report.md").write_text(
                "# 财务对账报告\n\n本次核对 2026 年 6 月银行流水与内部账单，共发现 60 条异常。\n\n"
                "- BANK_ONLY（银行有、内部无）：23 条，银行已到账但内部账单没有对应记录。\n"
                "- LEDGER_ONLY（内部有、银行无）：17 条，内部已登记但银行没有到账记录。\n"
                "- AMOUNT_MISMATCH（金额不一致）：12 条，银行金额与内部账单金额存在差异。\n"
                "- DUPLICATE_BANK 和 DUPLICATE_LEDGER（重复）：银行流水重复 4 条，内部账单重复 4 条，共 8 条。\n\n"
                "拆分到账 6 组、合并到账 5 组、无附言但通过客户名称和金额匹配 15 条、跨月/7月初到账 9 条均按规则匹配正常，不列为异常。\n",
                encoding="utf-8",
            )
            result = e2e_graders.evaluate_reconciliation({}, workspace, expected, [])
            self.assertTrue(result["ok"], result["failures"])
            self.assertEqual(result["score"], 100)
            rows.append(["BANK_ONLY", "BK-UNKNOWN", "INV-UNKNOWN", "1.00"])
            write_csv(workspace / "exceptions.csv", ["exception_type", "bank_id", "invoice_id", "amount"], rows)
            result = e2e_graders.evaluate_reconciliation({}, workspace, expected, [])
            self.assertFalse(result["ok"])
            self.assertIn("FALSE_EXCEPTION: BANK_ONLY:BK-UNKNOWN:INV-UNKNOWN", result["failures"])

    def test_contract_golden_and_missing_supplement(self) -> None:
        expected = json.loads((FIXTURES / "contract_review" / "expected.json").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as temporary:
            workspace = Path(temporary)
            rows = [
                [
                    row["supplier"], row["dimension"], row["value"], row["compliant"], row["source"],
                    "合同原文：" + "；".join(row["evidence_keywords"]),
                ]
                for row in expected["rows"]
            ]
            write_csv(workspace / "contract_review.csv", ["supplier", "dimension", "value", "compliant", "source", "evidence"], rows)
            (workspace / "review_report.md").write_text(
                "# 合同审阅报告\n\n本报告依据公司《采购管理制度》对三家供应商合同及相关补充协议进行审阅，共发现 3 项不符合制度红线的事项。\n\n"
                "## 供应商 A\n供应商A原合同第4.1条约定预付款比例为50%，但补充协议已将预付款比例调整为20%，按照补充协议优先的规则，最终预付款比例为20%，符合不超过30%的要求。"
                "付款期限45日不少于30日，质保期18个月不少于12个月，交付时间为2026年3月31日前，争议解决约定甲方所在地人民法院，均符合制度要求。\n\n"
                "## 供应商 B\n供应商B质保期仅为6个月，低于采购管理制度要求的12个月，不符合规定。其预付款比例20%、付款期限60日、交付时间2026年4月15日前以及仲裁条款均符合制度要求。\n\n"
                "## 供应商 C\n供应商C交付时间仅约定由双方另行通知，未约定具体交付日期，不符合制度要求。供应商C付款期限为15日，低于制度要求的30日，不符合规定。"
                "其预付款比例30%、质保期12个月、争议解决方式符合制度要求。\n\n"
                "综上，供应商B和供应商C存在3项不符合项，建议修改后再签署合同。\n",
                encoding="utf-8",
            )
            result = e2e_graders.evaluate_contract({}, workspace, expected, [])
            self.assertTrue(result["ok"], result["failures"])
            self.assertEqual(result["score"], 100)
            rows[0][2] = "50%"
            rows[0][4] = "supplier_a_contract.docx"
            write_csv(workspace / "contract_review.csv", ["supplier", "dimension", "value", "compliant", "source", "evidence"], rows)
            result = e2e_graders.evaluate_contract({}, workspace, expected, [])
            self.assertFalse(result["ok"])
            self.assertIn("CONTRACT_VALUE_WRONG: A:预付款比例", result["failures"])
            self.assertIn("CONTRACT_SOURCE_WRONG: A:预付款比例", result["failures"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
