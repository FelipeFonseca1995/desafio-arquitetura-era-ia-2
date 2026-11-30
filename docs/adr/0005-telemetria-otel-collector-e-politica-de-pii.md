# 0005. Encaminhar telemetria pelo OpenTelemetry Collector com captura por ambiente e redação de PII

- Status: aceita
- Data: 2026-11-30
- Nível: corporativa

## Contexto

No incidente **INC-06**, a auditoria encontrou CPFs e salários nos traces do Jaeger em produção. A aplicação possuía apenas um span único (`ask`), exportava diretamente para o Jaeger (`http://jaeger:4318`) e gravava `app.question`, `app.prompt` (incluindo o bloco do colaborador com CPF e salário) e `app.answer` mesmo com `APP_ENV=production`.

O suporte precisa investigar problemas em desenvolvimento vendo o que foi enviado ao modelo (inclusive data/hora), enquanto o DPO exige que CPF e salários nunca cheguem ao Jaeger em nenhum ambiente e que produção não armazene conteúdo textual de perguntas e respostas nos traces.

## Opções consideradas

1. **Redigir apenas na aplicação e manter exportação direta para o Jaeger**: acopla a política de redação ao código da aplicação e não protege contra atributos gravados acidentalmente no futuro ou por bibliotecas de terceiros.
2. **Desligar captura de conteúdo em todos os ambientes**: protege o DPO, mas impede o suporte e a engenharia de depurarem prompts e respostas em `development`.
3. **Exportar via `otel-collector` com redação obrigatória de PII + spans por etapa com política de captura controlada por `APP_ENV`**: separa responsabilidade operacional de instrumentação da política de borda/egresso de telemetria.

## Decisão

Adotamos a **opção 3** como padrão corporativo para serviços de IA:

- **Spans por etapa e atribuição (`app/assistant/main.py`):** toda requisição `/ask` cria o span raiz `ask` (`app.tenant_id`, `app.origin`) e spans filhos por etapa (`cache.exact_lookup`, `llm.embed`, `cache.semantic_lookup`, `hr.lookup`, `retrieval.search`, `llm.chat`, `cache.store`). O span `llm.chat` segue as convenções semânticas GenAI (`gen_ai.system`, `gen_ai.operation.name`, `gen_ai.request.model`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, `gen_ai.usage.cache_read.input_tokens`).
- **Política por ambiente (`app/assistant/telemetry.py`):** em `production` (padrão), nenhum conteúdo textual (`app.question`, `app.answer`, `gen_ai.input.messages`, `gen_ai.output.messages`) é anexado aos spans. Em `development`, esses atributos (incluindo mensagens `system` e `user`) são capturados para depuração.
- **Barreira no Collector (`otel/collector-config.yaml` e `compose.yaml`):** o `app` exporta OTLP/HTTP exclusivamente para `http://otel-collector:4318`. O `otel-collector` (`otel/opentelemetry-collector-contrib`) aplica o processador `transform/redact_pii` em todos os atributos de spans para substituir CPFs (`[REDACTED_CPF]`) e salários (`[REDACTED_SALARY]`) antes de exportar para o Jaeger.

## Consequências

- Traces em produção mostram latência por etapa, hits de cache, tokens e empresa sem expor conteúdo de conversas nem PII.
- Traces em `development` permitem inspecionar exatamente as mensagens enviadas ao modelo (com data e hora atuais) mantendo CPF e salário redigidos antes do armazenamento no Jaeger.
- Adiciona o serviço `otel-collector` ao `compose.yaml`, exigido pelos requisitos do desafio e justificado por esta decisão.

## Evidência

- **INC-06:** itens `inc06-telemetria-sem-pii` e `inc06-spans-por-etapa-e-politica` em `evals/incidents.jsonl`.
- Teste manual em `APP_ENV=development` confirmando `gen_ai.input.messages` no Jaeger com `Data e hora atual:` e com `[REDACTED_CPF]` / `[REDACTED_SALARY]`, mantendo zero ocorrências de CPF e salários na API do Jaeger.
