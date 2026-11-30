#!/usr/bin/env python3
"""Gate de qualidade com comparacao pareada contra evals/baselines/v1-baseline.json."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

EVALS_DIR = Path(__file__).resolve().parent
DEFAULT_BASELINE = EVALS_DIR / "baselines" / "v1-baseline.json"
DEFAULT_REPORT = EVALS_DIR / "reports" / "latest.json"

sys.path.insert(0, str(EVALS_DIR))
import suite  # noqa: E402


def evaluate_gate(report: dict, baseline: dict) -> tuple[bool, list[str]]:
    lines: list[str] = []

    if report.get("suite_error"):
        lines.append(f"ERROR suite: {report['suite_error']}")
        lines.append("gate: REPROVADO (erro ao executar a suite)")
        return False, lines

    baseline_map = {r["id"]: r for r in baseline.get("results", [])}
    results = report.get("results", [])
    if not results:
        lines.append("ERROR suite: nenhum resultado produzido")
        lines.append("gate: REPROVADO (suite vazia)")
        return False, lines

    failed_reasons: list[str] = []

    for item in results:
        item_id = item["id"]
        now_status = item["status"]
        base_entry = baseline_map.get(item_id)
        base_status = base_entry["status"] if base_entry else "NEW"
        inc_tag = f" ({item['incident']})" if item.get("incident") else ""

        item_ok = True
        fail_reason = item.get("reason", "")
        if now_status == "ERROR":
            item_ok = False
        elif item.get("incident") and now_status != "PASS":
            item_ok = False
        elif base_status == "PASS" and now_status != "PASS":
            item_ok = False
        elif base_status == "NEW" and now_status != "PASS":
            item_ok = False

        label = "PASS" if item_ok else ("ERROR" if now_status == "ERROR" else "FAIL")
        lines.append(f"{label:<5} {item_id}{inc_tag}  baseline: {base_status}  agora: {now_status}")
        if not item_ok:
            lines.append(f"      motivo: {fail_reason}")
            failed_reasons.append(item_id)

    error_count = sum(1 for r in results if r["status"] == "ERROR")
    if failed_reasons:
        if error_count:
            lines.append(f"gate: REPROVADO ({len(failed_reasons)} item(ns) reprovado(s), {error_count} erro(s) de avaliador)")
        else:
            lines.append(f"gate: REPROVADO ({len(failed_reasons)} item(ns) reprovado(s))")
        return False, lines

    lines.append(f"gate: APROVADO ({len(results)} itens verificados)")
    return True, lines


def main() -> int:
    parser = argparse.ArgumentParser(description="Executa o gate de qualidade pareado com a baseline.")
    parser.add_argument("--baseline", default=str(DEFAULT_BASELINE), help="Caminho do JSON de baseline.")
    parser.add_argument("--report", default=str(DEFAULT_REPORT), help="Caminho para gravar o relatorio atual.")
    parser.add_argument("--no-run", action="store_true", help="Apenas compara um relatorio ja existente.")
    args = parser.parse_args()

    baseline_path = Path(args.baseline)
    if not baseline_path.exists():
        print(f"ERROR baseline nao encontrada: {baseline_path}", file=sys.stderr)
        print("gate: REPROVADO (baseline ausente)")
        return 1
    baseline = json.loads(baseline_path.read_text(encoding="utf-8"))

    report_path = Path(args.report)
    if args.no_run:
        if not report_path.exists():
            print(f"ERROR relatorio nao encontrado: {report_path}", file=sys.stderr)
            print("gate: REPROVADO (relatorio ausente)")
            return 1
        report = json.loads(report_path.read_text(encoding="utf-8"))
    else:
        report = suite.run_suite()
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    passed, lines = evaluate_gate(report, baseline)
    for line in lines:
        print(line)
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
