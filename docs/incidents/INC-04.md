# INC-04: custo com IA triplicou sem erros (prompt caching quebrado)

- **Relato original:** [incidents/INC-04-custo-sem-erro.md](../../incidents/INC-04-custo-sem-erro.md)
- **ADR da correção:** [0003-estrutura-de-prompt-para-prefix-caching.md](../adr/0003-estrutura-de-prompt-para-prefix-caching.md)
- **Itens da suíte que cobrem o incidente:** `inc04-prompt-caching-prefixo`

## Comando de reprodução (na aplicação recebida)

```bash
curl -s -X POST localhost:8090/admin/reset
curl -s localhost:8000/ask -H "Authorization: Bearer tok-daniela" -H "Content-Type: application/json" \
  -d '{"question": "Qual a operadora do plano de saúde?"}'
curl -s localhost:8000/ask -H "Authorization: Bearer tok-daniela" -H "Content-Type: application/json" \
  -d '{"question": "As férias coletivas são descontadas do saldo?"}'
curl -s "localhost:8090/admin/calls?last=5"
```

## O que foi observado

1. Ambas as perguntas chegaram ao modelo (`origin: "model"`).
2. No registro do `provider-fake` (`GET /admin/calls?last=5`), as duas chamadas `task: "answer"` tiveram `cached_tokens: 0`:
   - Chamada 1: `input_tokens: 1657`, `cached_tokens: 0`, `output_tokens: 35`, `cost_usd: 0.0044925`, `duration_ms: 1314`
   - Chamada 2: `input_tokens: 1643`, `cached_tokens: 0`, `output_tokens: 41`, `cost_usd: 0.0045175`, `duration_ms: 1368`
3. Embora o `MANUAL` estático tenha mais de 1.400 tokens (acima do mínimo de 1.024 tokens para prompt caching por prefixo), o aproveitamento do cache de prompt foi zero.

## Causa no código

Em `app/CHANGELOG.md`, a alteração de `2026-08-12` (mesma data em que o custo diário saltou de US$ 1,59 para US$ 5,43) inseriu a data e hora atuais **no início** do `system_prompt`. Em `app/assistant/prompt.py` (linhas 66–68):

```python
def system_prompt() -> str:
    now = datetime.now(BRT).isoformat()
    return f"Data e hora atual: {now}\n\n{MANUAL}"
```

Como o prompt caching do provider (`provider-fake/app/main.py`, `cached_tokens_for`) funciona por **match de prefixo desde o caractere 0** da serialização (`<|system|>\nData e hora atual: 2026-11-30T...`), o timestamp variável com segundos/microssegundos no início da mensagem quebra o prefixo comum já nos primeiros ~30 caracteres (~7 tokens < 1.024). Com isso, todos os ~1.440 tokens do `MANUAL` passaram a ser cobrados como entrada não cacheada (10x mais cara) e com maior latência.
