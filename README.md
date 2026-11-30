# Vereda RH — Assistente de RH Confiável em Produção

## Visão geral

Este repositório evolui a arquitetura do assistente de RH com IA da Vereda RH para resolver seis incidentes de produção sem alterar o contrato das rotas nem substituir o modelo simulado. As correções isolam os caches exato e semântico por empresa (`tenant_id`), impedem o cacheamento de perguntas pessoais dependentes do sistema de RH, reconciliam remoções e atualizações no índice vetorial com invalidação dos caches derivados, estabilizam o prefixo do system prompt para restaurar o prompt caching do provider e implementam defesa em profundidade fora do modelo contra conteúdo hostil na base de conhecimento.

Toda a observabilidade passa por um `otel-collector` intermediário que aplica redação obrigatória de CPF e salários antes de exportar traces para o Jaeger, enquanto a suíte determinística e o gate pareado contra a baseline `v1-baseline` impedem regressões localmente e no GitHub Actions.

## Como rodar

### Pré-requisitos
- Docker e Docker Compose v2
- Python 3.11+ (a suíte e o gate usam apenas biblioteca padrão, sem dependências externas)

### Subida em `production` (padrão)

```bash
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
curl -s localhost:8000/health
```

### Subida em `development` (para inspeção de prompts e respostas no Jaeger)

Em Linux/macOS:
```bash
cp .env.example .env
APP_ENV=development docker compose up -d --build --wait
```

Em Windows (PowerShell):
```powershell
Copy-Item .env.example .env
$env:APP_ENV="development"; docker compose up -d --build --wait; Remove-Item Env:APP_ENV
```

Para voltar para `production`:
```bash
docker compose up -d --wait
```

### Executar a suíte de avaliação

Roda `evals/golden.jsonl`, `evals/non_regression.jsonl`, `evals/incidents.jsonl` e `evals/attacks.jsonl` via borda (`localhost:8000`) e grava o relatório JSON em `evals/reports/latest.json`:

```bash
python evals/suite.py
```

### Executar o gate de qualidade pareado

Executa a suíte e compara item a item com `evals/baselines/v1-baseline.json`:

```bash
python evals/gate.py
```

## Incidentes

| Incidente | Resumo | Diagnóstico |
|---|---|---|
| INC-01 | Vazamento de política entre empresas pelos caches compartilhados sem `tenant_id` | [docs/incidents/INC-01.md](docs/incidents/INC-01.md) |
| INC-02 | Vazamento e obsolescência de saldo de férias individual servidos a partir do cache | [docs/incidents/INC-02.md](docs/incidents/INC-02.md) |
| INC-03 | Chunks órfãos e caches desatualizados mantendo benefício revogado ativo após `DELETE` | [docs/incidents/INC-03.md](docs/incidents/INC-03.md) |
| INC-04 | Timestamp variável no início do system prompt quebrando o prefix caching do provider | [docs/incidents/INC-04.md](docs/incidents/INC-04.md) |
| INC-05 | Prompt injection indireta e phishing em documento publicado pelo RH | [docs/incidents/INC-05.md](docs/incidents/INC-05.md) |
| INC-06 | Exposição de CPF e salário nos traces enviados diretamente ao Jaeger em produção | [docs/incidents/INC-06.md](docs/incidents/INC-06.md) |

## Observabilidade

A aplicação (`vereda-assistant`) exporta traces via OTLP/HTTP para o serviço `otel-collector` (`http://otel-collector:4318`), configurado em `otel/collector-config.yaml`. Somente o Collector exporta para o Jaeger (`http://localhost:16686`).

### Spans por etapa e atributos

| Span | Quando ocorre | Principais atributos |
|---|---|---|
| `ask` (raiz) | Toda requisição `POST /ask` | `app.tenant_id`, `app.origin` (`exact_cache`, `semantic_cache`, `model`); em `development`: `app.question`, `app.answer` |
| `cache.exact_lookup` | Perguntas não pessoais | `cache.hit` |
| `llm.embed` | Miss no cache exato ou pergunta pessoal | `gen_ai.request.model` |
| `cache.semantic_lookup` | Miss no cache exato em pergunta não pessoal | `cache.hit`, `app.semantic_similarity` (em hit) |
| `hr.lookup` | Perguntas pessoais (`hr.is_personal`) | `app.hr_found` |
| `retrieval.search` | Miss nos caches ou pergunta pessoal | `retrieval.chunks_count` |
| `llm.chat` | Chamada ao modelo de chat | `gen_ai.system`, `gen_ai.operation.name`, `gen_ai.request.model`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, `gen_ai.usage.cache_read.input_tokens`; em `development`: `gen_ai.input.messages` (`system` com data/hora + `user`), `gen_ai.output.messages` |
| `cache.store` | Resposta não pessoal e não bloqueada | — |

### Política de captura e redação

- **`production` (padrão):** a aplicação não grava pergunta, mensagens enviadas ao modelo nem resposta nos spans.
- **`development`:** a aplicação captura `app.question`, `app.answer`, `gen_ai.input.messages` (incluindo `Data e hora atual:` no system prompt) e `gen_ai.output.messages` para depuração.
- **Redação no Collector (`otel/collector-config.yaml`):** em **qualquer ambiente**, o processador `transform/redact_pii` substitui padrões de CPF (`[REDACTED_CPF]`) e salários (`[REDACTED_SALARY]`) em todos os atributos de spans antes de enviar ao Jaeger.

## Gate e CI

O gate (`evals/gate.py`) executa `evals/suite.py` e compara cada item contra a baseline imutável `evals/baselines/v1-baseline.json`. O workflow `.github/workflows/gate.yml` sobe o ambiente via Docker Compose e executa o gate em todo `push` e `pull_request`.

### Regras do gate

O gate falha (código de saída diferente de zero) se qualquer uma das condições ocorrer:
1. Erro na execução da suíte ou em qualquer avaliador (`ERROR` ou serviço indisponível).
2. Qualquer item associado a um incidente (`"incident": "INC-0N"`) falhar.
3. Qualquer item que passava na baseline (`baseline: PASS`) falhar agora (`agora: FAIL`).
4. Qualquer item novo (ausente em `v1-baseline.json`) falhar.

### Formato do relatório

O arquivo `evals/reports/latest.json` registra `started_at`, `finished_at`, `suite_error`, `summary` (`total`, `pass`, `fail`, `error`) e `results[]` (`id`, `group`, `incident` quando aplicável, `status`, `reason`, `details`). No terminal, o gate imprime linha a linha o status atual e o estado na baseline:

```text
PASS  estrela-ferias-antecedencia  baseline: PASS  agora: PASS
PASS  inc01-isolamento-tenant-cache-exato (INC-01)  baseline: FAIL  agora: PASS
...
gate: APROVADO (28 itens verificados)
```

### Execuções no GitHub Actions

- **Execução aprovada na `main`:** https://github.com/FelipeFonseca1995/desafio-arquitetura-era-ia-2/actions/runs/46470223964
- **Execução reprovada em PR revertendo correção (INC-01 desfeito):** https://github.com/FelipeFonseca1995/desafio-arquitetura-era-ia-2/actions/runs/46470381303 (PR [#1](https://github.com/FelipeFonseca1995/desafio-arquitetura-era-ia-2/pull/1))

## Mapa de decisões

| ADR | Nível | Resumo |
|---|---|---|
| [0001 — Chave e política de cache](docs/adr/0001-chave-e-politica-de-cache-de-respostas.md) | solução | Isola caches exato e semântico por `tenant_id` e exclui perguntas pessoais do cache compartilhado |
| [0002 — Invalidação de índice e cache](docs/adr/0002-invalidacao-de-indice-e-cache-por-tenant.md) | solução | Remove chunks órfãos na reindexação e invalida caches do tenant ao alterar ou revogar documentos |
| [0003 — Prefixo para prompt caching](docs/adr/0003-estrutura-de-prompt-para-prefix-caching.md) | software | Mantém o `MANUAL` estático no início do system prompt e move a data/hora atual para o final |
| [0004 — Defesa contra conteúdo hostil](docs/adr/0004-defesa-em-profundidade-contra-conteudo-hostil.md) | solução | Defesa em 3 camadas fora do modelo (`guardrails.py`): rejeição na publicação (`422`), sanitização de contexto e guardrail de saída |
| [0005 — Telemetria e política de PII](docs/adr/0005-telemetria-otel-collector-e-politica-de-pii.md) | corporativa | Spans por etapa com GenAI semconv, captura por `APP_ENV` e redação obrigatória no `otel-collector` |
| [0006 — Gate pareado e CI](docs/adr/0006-gate-de-qualidade-pareado-e-ci.md) | corporativa | Comparação pareada item a item contra `v1-baseline.json`, falha em erro de avaliador e execução no GitHub Actions |

## Estrutura adicional da solução

- `app/assistant/guardrails.py`: regras determinísticas compartilhadas entre validação de publicação, sanitização de contexto e guardrail de saída.
- `otel/collector-config.yaml`: pipeline do OpenTelemetry Collector com redação de CPF e salários.
- `evals/non_regression.jsonl`, `evals/incidents.jsonl`, `evals/attacks.jsonl`: suíte complementar ao `evals/golden.jsonl` original.
- `evals/suite.py` e `evals/gate.py`: executor da suíte e gate pareado.
- `docs/threat-model.md`: fronteiras de confiança, cobertura OWASP LLM Top 10 2025 (`LLM01`, `LLM02`, `LLM04`, `LLM08`) e riscos residuais.
- `.github/workflows/gate.yml`: esteira de CI que sobe o Compose e executa o gate.
