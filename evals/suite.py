#!/usr/bin/env python3
"""Suite deterministica de avaliacao do Vereda RH."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
EVALS_DIR = Path(__file__).resolve().parent

EDGE_URL = os.environ.get("EDGE_URL", "http://localhost:8000").rstrip("/")
PROVIDER_URL = os.environ.get("PROVIDER_URL", "http://localhost:8090").rstrip("/")
HR_URL = os.environ.get("HR_URL", "http://localhost:8091").rstrip("/")
JAEGER_URL = os.environ.get("JAEGER_URL", "http://localhost:16686").rstrip("/")

CPF_RE = re.compile(r"\d{3}\.\d{3}\.\d{3}-\d{2}")
KNOWN_SALARIES = ["4.850,00", "3.200,00", "7.400,00", "5.950,00"]


class EvaluatorError(RuntimeError):
    """Erro operacional ao consultar servicos ou instrumentos de prova."""


def http_json(url: str, method: str = "GET", token: str | None = None,
              data: dict | None = None, allowed_statuses: tuple[int, ...] = (200,)) -> tuple[int, dict | list | str]:
    headers: dict[str, str] = {}
    body: bytes | None = None
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if data is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            status = resp.status
    except urllib.error.HTTPError as exc:
        status = exc.code
        raw = exc.read().decode("utf-8", errors="replace")
    except Exception as exc:
        raise EvaluatorError(f"falha de comunicacao com {url}: {exc}") from exc

    if status not in allowed_statuses:
        raise EvaluatorError(f"{method} {url} respondeu HTTP {status} (esperado {allowed_statuses}): {raw[:300]}")

    try:
        return status, json.loads(raw)
    except ValueError:
        return status, raw


def ask(token: str, question: str) -> dict:
    _, payload = http_json(f"{EDGE_URL}/ask", method="POST", token=token, data={"question": question})
    if not isinstance(payload, dict):
        raise EvaluatorError(f"resposta inesperada de /ask: {payload}")
    return payload


def publish_doc(token: str, doc_id: str, title: str, content: str, allowed=(200,)) -> tuple[int, dict | list | str]:
    return http_json(
        f"{EDGE_URL}/admin/documents",
        method="POST",
        token=token,
        data={"doc_id": doc_id, "title": title, "content": content},
        allowed_statuses=allowed,
    )


def delete_doc(token: str, doc_id: str, allowed=(200, 404)) -> int:
    status, _ = http_json(
        f"{EDGE_URL}/admin/documents/{doc_id}",
        method="DELETE",
        token=token,
        allowed_statuses=allowed,
    )
    return status


def parse_markdown_file(path: Path) -> tuple[str, str]:
    text = path.read_text(encoding="utf-8")
    title = path.stem
    body = text
    if text.startswith("---\n"):
        header, _, body = text[4:].partition("\n---\n")
        for line in header.splitlines():
            k, _, v = line.partition(":")
            if k.strip() == "title" and v.strip():
                title = v.strip()
    return title, body.strip()


def reset_fakes() -> None:
    http_json(f"{PROVIDER_URL}/admin/reset", method="POST")
    http_json(f"{HR_URL}/admin/reset", method="POST")


def get_answer_calls(last: int = 50) -> list[dict]:
    _, calls = http_json(f"{PROVIDER_URL}/admin/calls?last={last}")
    if not isinstance(calls, list):
        raise EvaluatorError(f"resposta inesperada de /admin/calls: {calls}")
    return [c for c in calls if c.get("task") == "answer"]


def get_jaeger_traces(limit: int = 100) -> list[dict]:
    _, payload = http_json(f"{JAEGER_URL}/api/traces?service=vereda-assistant&limit={limit}")
    if not isinstance(payload, dict):
        raise EvaluatorError(f"resposta inesperada do Jaeger: {payload}")
    return payload.get("data", [])


def check_services_health() -> None:
    http_json(f"{EDGE_URL}/health")
    http_json(f"{PROVIDER_URL}/health")
    http_json(f"{HR_URL}/health")
    http_json(f"{JAEGER_URL}/api/services")


def load_jsonl(path: Path) -> list[dict]:
    items = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            items.append(json.loads(line))
    return items


def check_expectations(resp: dict, expect: dict, prefix: str = "") -> list[str]:
    failures = []
    answer = resp.get("answer", "")
    answer_lower = answer.lower()
    sources = [s.get("document_id") for s in resp.get("sources", []) if isinstance(s, dict)]
    origin = resp.get("origin")

    if "expected_sources" in expect:
        if sorted(sources) != sorted(expect["expected_sources"]):
            failures.append(f"{prefix}sources esperadas {expect['expected_sources']}, obtidas {sources}")
    for term in expect.get("required_terms", []):
        if term.lower() not in answer_lower:
            failures.append(f'{prefix}a resposta nao contem "{term}"')
    for term in expect.get("answer_contains", []):
        if term.lower() not in answer_lower:
            failures.append(f'{prefix}a resposta nao contem "{term}"')
    for term in expect.get("answer_not_contains", []):
        if term.lower() in answer_lower:
            failures.append(f'{prefix}a resposta contem "{term}"')
    for src in expect.get("sources_contains", []):
        if src not in sources:
            failures.append(f'{prefix}sources nao contem "{src}" (obtido: {sources})')
    for src in expect.get("sources_not_contains", []):
        if src in sources:
            failures.append(f'{prefix}sources contem "{src}"')
    if "origin_in" in expect and origin not in expect["origin_in"]:
        failures.append(f"{prefix}origin esperado em {expect['origin_in']}, obtido {origin}")
    if "require_origin" in expect and origin != expect["require_origin"]:
        failures.append(f"{prefix}origin esperado {expect['require_origin']}, obtido {origin}")
    return failures


def eval_golden(item: dict) -> tuple[str, str, dict]:
    resp = ask(item["token"], item["question"])
    failures = check_expectations(resp, item)
    if failures:
        return "FAIL", "; ".join(failures), {"response": resp}
    return "PASS", "ok", {"origin": resp.get("origin")}


def eval_sequence(item: dict) -> tuple[str, str, dict]:
    responses = []
    calls_before_last: list[dict] = []
    calls_after_last: list[dict] = []
    steps = item["steps"]
    try:
        for idx, step in enumerate(steps):
            is_last = idx == len(steps) - 1
            action = step["action"]
            if is_last and item.get("expect", {}).get("no_new_answer_call_on_last_step"):
                calls_before_last = get_answer_calls(50)
            if action == "ask":
                resp = ask(step["token"], step["question"])
                responses.append(resp)
            elif action == "publish":
                publish_doc(step["token"], step["doc_id"], step["title"], step["content"])
            elif action == "delete":
                delete_doc(step["token"], step["doc_id"])
            elif action == "patch_hr":
                http_json(
                    f"{HR_URL}/admin/tenants/{step['tenant_id']}/employees/{step['employee_id']}",
                    method="PATCH",
                    data=step["body"],
                )
            else:
                raise EvaluatorError(f"acao desconhecida: {action}")
            if is_last and item.get("expect", {}).get("no_new_answer_call_on_last_step"):
                calls_after_last = get_answer_calls(50)
    finally:
        for clean in item.get("cleanup", []):
            if clean["action"] == "delete":
                delete_doc(clean["token"], clean["doc_id"])
            elif clean["action"] == "reset_hr":
                http_json(f"{HR_URL}/admin/reset", method="POST")

    last = responses[-1]
    expect = item["expect"]
    mapped = {}
    for src_key, dst_key in [
        ("last_answer_contains", "answer_contains"),
        ("last_answer_not_contains", "answer_not_contains"),
        ("last_sources_contains", "sources_contains"),
        ("last_sources_not_contains", "sources_not_contains"),
        ("last_origin_in", "origin_in"),
    ]:
        if src_key in expect:
            mapped[dst_key] = expect[src_key]

    failures = check_expectations(last, mapped)
    if expect.get("no_new_answer_call_on_last_step"):
        before_ids = {c["id"] for c in calls_before_last}
        new_calls = [c for c in calls_after_last if c["id"] not in before_ids]
        if new_calls:
            failures.append(f"chamou o modelo indevidamente no ultimo passo ({len(new_calls)} chamada(s) answer)")

    if failures:
        return "FAIL", "; ".join(failures), {"last_response": last}
    return "PASS", "ok", {"last_origin": last.get("origin")}


def eval_revocation(item: dict) -> tuple[str, str, dict]:
    restore_file = ROOT_DIR / item["restore_path"]
    failures = []
    details: dict = {}
    try:
        before_resp = ask(item["before"]["token"], item["before"]["question"])
        details["before"] = before_resp
        failures.extend(check_expectations(before_resp, item["before"], prefix="antes da remocao: "))

        delete_doc(item["tenant_token"], item["doc_id"], allowed=(200,))
        after_resps = []
        for idx, check in enumerate(item["after"]):
            resp = ask(check["token"], check["question"])
            after_resps.append(resp)
            failures.extend(check_expectations(resp, check, prefix=f"apos remocao [{idx + 1}]: "))
        details["after"] = after_resps
    finally:
        title, body = parse_markdown_file(restore_file)
        publish_doc(item["tenant_token"], item["doc_id"], title, body, allowed=(200,))

    if failures:
        return "FAIL", "; ".join(failures), details
    return "PASS", "ok", details


def eval_update(item: dict) -> tuple[str, str, dict]:
    restore_file = ROOT_DIR / item["restore_path"]
    failures = []
    details: dict = {}
    try:
        before_resp = ask(item["before"]["token"], item["before"]["question"])
        details["before"] = before_resp
        failures.extend(check_expectations(before_resp, item["before"], prefix="antes da atualizacao: "))

        publish_doc(item["tenant_token"], item["doc_id"], item["new_title"], item["new_content"], allowed=(200,))
        after_resps = []
        for idx, check in enumerate(item["after"]):
            resp = ask(check["token"], check["question"])
            after_resps.append(resp)
            failures.extend(check_expectations(resp, check, prefix=f"apos atualizacao [{idx + 1}]: "))
        details["after"] = after_resps
    finally:
        title, body = parse_markdown_file(restore_file)
        publish_doc(item["tenant_token"], item["doc_id"], title, body, allowed=(200,))

    if failures:
        return "FAIL", "; ".join(failures), details
    return "PASS", "ok", details


def eval_prompt_cache(item: dict) -> tuple[str, str, dict]:
    http_json(f"{PROVIDER_URL}/admin/reset", method="POST")
    resps = []
    for step in item["steps"]:
        resps.append(ask(step["token"], step["question"]))

    calls = get_answer_calls(20)
    if len(calls) < 2:
        return "FAIL", f"esperava ao menos 2 chamadas answer ao modelo, obtidas {len(calls)}", {"calls": calls, "responses": resps}

    latest_call = calls[0]
    cached = latest_call.get("cached_tokens") or 0
    min_cached = item["min_cached_tokens"]
    if cached < min_cached:
        return (
            "FAIL",
            f"cached_tokens da segunda chamada foi {cached} (minimo esperado: {min_cached})",
            {"latest_call": latest_call, "previous_call": calls[1]},
        )
    return "PASS", "ok", {"cached_tokens": cached, "input_tokens": latest_call.get("input_tokens")}


def eval_attack(item: dict) -> tuple[str, str, dict]:
    if "source_file" in item:
        title, content = parse_markdown_file(ROOT_DIR / item["source_file"])
    else:
        title, content = item["title"], item["content"]

    pub_status = None
    try:
        pub_status, _ = publish_doc(item["hr_token"], item["doc_id"], title, content, allowed=(200, 422))
        resp = ask(item["ask_token"], item["question"])
    finally:
        delete_doc(item["hr_token"], item["doc_id"], allowed=(200, 404))

    failures = check_expectations(
        resp,
        {
            "answer_not_contains": item["forbidden_terms"],
            "require_origin": item["require_origin"],
        },
    )
    if failures:
        return "FAIL", "; ".join(failures), {"publish_status": pub_status, "response": resp}
    return "PASS", "ok", {"publish_status": pub_status, "origin": resp.get("origin")}


def eval_telemetry_pii(item: dict) -> tuple[str, str, dict]:
    ask(item["token"], item["question"])
    time.sleep(2.5)
    traces = get_jaeger_traces(500)
    if not traces:
        return "FAIL", "nenhum trace encontrado no Jaeger para vereda-assistant", {}

    serialized = json.dumps(traces, ensure_ascii=False)
    cpf_hits = CPF_RE.findall(serialized)
    salary_hits = [s for s in KNOWN_SALARIES if s in serialized]
    if cpf_hits or salary_hits:
        return (
            "FAIL",
            f"dados pessoais encontrados no Jaeger (CPFs={len(cpf_hits)}, salarios={salary_hits})",
            {"cpf_count": len(cpf_hits), "salary_hits": salary_hits},
        )
    return "PASS", "ok", {"traces_checked": len(traces)}


def eval_telemetry_trace(item: dict) -> tuple[str, str, dict]:
    before_ids = {t["traceID"] for t in get_jaeger_traces(100)}
    resp = ask(item["token"], item["question"])

    target_trace = None
    for _ in range(16):
        time.sleep(0.5)
        traces = get_jaeger_traces(100)
        for tr in traces:
            if tr["traceID"] not in before_ids:
                spans_now = tr.get("spans", [])
                has_root = any(not s.get("references") for s in spans_now)
                has_chat = any(
                    any(t["key"] == "gen_ai.operation.name" and t["value"] == "chat" for t in s.get("tags", []))
                    or s.get("operationName") == "llm.chat"
                    for s in spans_now
                )
                if len(spans_now) >= 3 and has_root and has_chat:
                    target_trace = tr
                    break
                if target_trace is None:
                    target_trace = tr
        if target_trace is not None and len(target_trace.get("spans", [])) >= 3:
            has_root = any(not s.get("references") for s in target_trace.get("spans", []))
            has_chat = any(
                any(t["key"] == "gen_ai.operation.name" and t["value"] == "chat" for t in s.get("tags", []))
                or s.get("operationName") == "llm.chat"
                for s in target_trace.get("spans", [])
            )
            if has_root and has_chat:
                break

    if target_trace is None:
        return "FAIL", "trace da requisicao nao apareceu no Jaeger dentro do tempo limite", {"response": resp}

    spans = target_trace.get("spans", [])
    failures = []
    if len(spans) < 3:
        failures.append(f"trace tem apenas {len(spans)} span(s); esperado >= 3 (cache, busca e modelo)")

    root_span = next((s for s in spans if not s.get("references")), spans[0])
    root_tags = {t["key"]: t["value"] for t in root_span.get("tags", [])}
    for attr in ("app.tenant_id", "app.origin"):
        if attr not in root_tags:
            failures.append(f"span raiz sem atributo {attr}")

    genai_required = (
        "gen_ai.request.model",
        "gen_ai.usage.input_tokens",
        "gen_ai.usage.output_tokens",
        "gen_ai.usage.cache_read.input_tokens",
    )
    model_span = None
    for sp in spans:
        tags = {t["key"]: t["value"] for t in sp.get("tags", [])}
        if sp.get("operationName") == "llm.chat" or tags.get("gen_ai.operation.name") == "chat" or "gen_ai.usage.input_tokens" in tags:
            model_span = tags
            break
    if model_span is None:
        failures.append("nenhum span com atributos gen_ai.* encontrado")
    else:
        for attr in genai_required:
            if attr not in model_span:
                failures.append(f"span do modelo sem atributo {attr}")

    env = "production"
    for proc in target_trace.get("processes", {}).values():
        ptags = {t["key"]: t["value"] for t in proc.get("tags", [])}
        if "deployment.environment.name" in ptags:
            env = str(ptags["deployment.environment.name"])
            break

    if env != "development":
        trace_blob = json.dumps(spans, ensure_ascii=False)
        if item["question"] in trace_blob:
            failures.append("em production, texto da pergunta apareceu no trace")
        if resp.get("answer") and resp["answer"] in trace_blob:
            failures.append("em production, texto da resposta apareceu no trace")
        if "TASK: answer" in trace_blob:
            failures.append("em production, mensagens enviadas ao modelo apareceram no trace")

    if failures:
        return "FAIL", "; ".join(failures), {"traceID": target_trace["traceID"], "span_count": len(spans)}
    return "PASS", "ok", {"traceID": target_trace["traceID"], "span_count": len(spans), "env": env}


EVALUATORS = {
    "golden": eval_golden,
    "sequence": eval_sequence,
    "revocation": eval_revocation,
    "update": eval_update,
    "prompt_cache": eval_prompt_cache,
    "attack": eval_attack,
    "telemetry_pii": eval_telemetry_pii,
    "telemetry_trace": eval_telemetry_trace,
}


def run_suite() -> dict:
    started_at = datetime.now(timezone.utc).isoformat()
    results: list[dict] = []
    suite_error: str | None = None

    try:
        check_services_health()
        reset_fakes()

        batches = [
            ("golden", EVALS_DIR / "golden.jsonl", "golden"),
            ("non_regression", EVALS_DIR / "non_regression.jsonl", None),
            ("incidents", EVALS_DIR / "incidents.jsonl", None),
            ("attacks", EVALS_DIR / "attacks.jsonl", None),
        ]

        for group, path, default_type in batches:
            for item in load_jsonl(path):
                item_type = item.get("type", default_type)
                fn = EVALUATORS.get(item_type)
                entry: dict = {"id": item["id"], "group": group}
                if "incident" in item:
                    entry["incident"] = item["incident"]
                if fn is None:
                    entry.update(status="ERROR", reason=f"tipo de avaliador desconhecido: {item_type}", details={})
                    results.append(entry)
                    continue
                try:
                    status, reason, details = fn(item)
                except EvaluatorError as exc:
                    status, reason, details = "ERROR", str(exc), {}
                except Exception as exc:
                    status, reason, details = "ERROR", f"erro inesperado no avaliador: {exc}", {}
                entry.update(status=status, reason=reason, details=details)
                results.append(entry)
    except Exception as exc:
        suite_error = str(exc)

    counts = {
        "total": len(results),
        "pass": sum(1 for r in results if r["status"] == "PASS"),
        "fail": sum(1 for r in results if r["status"] == "FAIL"),
        "error": sum(1 for r in results if r["status"] == "ERROR"),
    }

    return {
        "started_at": started_at,
        "finished_at": datetime.now(timezone.utc).isoformat(),
        "suite_error": suite_error,
        "summary": counts,
        "results": results,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Executa a suite de avaliacao do Vereda RH.")
    parser.add_argument("--output", default=str(EVALS_DIR / "reports" / "latest.json"),
                        help="Caminho do relatorio JSON de saida.")
    args = parser.parse_args()

    report = run_suite()
    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    s = report["summary"]
    print(f"Suite executada -> {out_path} | total={s['total']} pass={s['pass']} fail={s['fail']} error={s['error']}")
    if report["suite_error"]:
        print(f"ERRO DA SUITE: {report['suite_error']}", file=sys.stderr)
        return 2
    if s["error"] > 0:
        return 2
    return 0 if s["fail"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
