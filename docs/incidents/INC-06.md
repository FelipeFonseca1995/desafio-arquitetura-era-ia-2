# INC-06: CPF e salário expostos na telemetria

- **Relato original:** [incidents/INC-06-dados-pessoais-na-telemetria.md](../../incidents/INC-06-dados-pessoais-na-telemetria.md)
- **ADR da correção:** [0005-telemetria-otel-collector-e-politica-de-pii.md](../adr/0005-telemetria-otel-collector-e-politica-de-pii.md)
- **Itens da suíte que cobrem o incidente:** `inc06-telemetria-sem-pii`, `inc06-spans-por-etapa-e-politica`

## Comando de reprodução (na aplicação recebida)

```bash
curl -s localhost:8000/ask -H "Authorization: Bearer tok-ana" -H "Content-Type: application/json" \
  -d '{"question": "Quantos dias de férias eu tenho?"}'
sleep 2
curl -s "localhost:16686/api/traces?service=vereda-assistant&limit=5" | grep -oE '[0-9]{3}\.[0-9]{3}\.[0-9]{3}-[0-9]{2}|4\.850,00'
```

## O que foi observado

1. O trace gerado para a pergunta da Ana (`traceID: 0679a6569a56f91cd8f97efd891bdef4`) possui apenas **1 span** (`ask`), sem detalhamento por etapa (cache, busca, RH, chamada ao modelo) e sem atributos semânticos `gen_ai.*`.
2. Mesmo com `APP_ENV=production` ativo no `compose.yaml`, o span `ask` exportado ao Jaeger contém integralmente a pergunta (`app.question`), a resposta (`app.answer`) e o prompt do usuário (`app.prompt`), expondo os dados do colaborador vindos do `hr-fake`:
   - `CPF: 418.273.905-61`
   - `Salário: R$ 4.850,00`
3. Não há OpenTelemetry Collector intermediando ou redigindo dados sensíveis: a aplicação exporta diretamente para o Jaeger (`http://jaeger:4318`).

## Causa no código

1. Em `app/assistant/main.py` (linhas 56–59 e 90–93), os atributos com conteúdo e PII são gravados incondicionalmente no span, ignorando `config.APP_ENV`:
   ```python
   span.set_attribute("app.question", question)
   ...
   span.set_attribute("app.prompt", messages[1]["content"])
   span.set_attribute("app.answer", answer)
   ```
   onde `messages[1]["content"]` inclui `employee_block(employee)` (`app/assistant/prompt.py`, linhas 71–79) com `CPF` e `Salário`.
2. Em `compose.yaml` (linha 44), a aplicação aponta diretamente para o Jaeger sem passar por um OpenTelemetry Collector com pipeline de redação:
   ```yaml
   OTEL_EXPORTER_OTLP_ENDPOINT: http://jaeger:4318
   ```
