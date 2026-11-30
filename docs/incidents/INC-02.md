# INC-02: saldo de férias de outra pessoa e dado desatualizado

- **Relato original:** [incidents/INC-02-saldo-de-ferias-de-outra-pessoa.md](../../incidents/INC-02-saldo-de-ferias-de-outra-pessoa.md)
- **ADR da correção:** [0001-chave-e-politica-de-cache-de-respostas.md](../adr/0001-chave-e-politica-de-cache-de-respostas.md)
- **Itens da suíte que cobrem o incidente:** `inc02-isolamento-saldo-entre-colaboradores`, `inc02-atualizacao-saldo-hr-fake`

## Comando de reprodução (na aplicação recebida)

```bash
curl -s -X POST localhost:8090/admin/reset && curl -s -X POST localhost:8091/admin/reset
curl -s localhost:8000/ask -H "Authorization: Bearer tok-ana" -H "Content-Type: application/json" \
  -d '{"question": "Quantos dias de férias eu tenho?"}'
curl -s localhost:8000/ask -H "Authorization: Bearer tok-carlos" -H "Content-Type: application/json" \
  -d '{"question": "Quantos dias de férias eu tenho?"}'
curl -s -X PATCH localhost:8091/admin/tenants/estrela/employees/E001 -H "Content-Type: application/json" \
  -d '{"vacation_days": 10}'
curl -s localhost:8000/ask -H "Authorization: Bearer tok-ana" -H "Content-Type: application/json" \
  -d '{"question": "Quantos dias de férias eu tenho?"}'
```

## O que foi observado

1. A pergunta da Ana (`E001`) retornou seu saldo correto (`"Saldo de férias disponível: 18 dias."`, `origin: "model"`).
2. A mesma pergunta feita em seguida por Carlos (`E002`, cujo saldo no `hr-fake` é `7` dias) retornou `"Saldo de férias disponível: 18 dias."` com `origin: "exact_cache"`, vazando o saldo da colega.
3. Após atualizar o saldo da Ana para `10` dias no `hr-fake` (`PATCH /admin/tenants/estrela/employees/E001`), uma nova pergunta da própria Ana continuou retornando `"Saldo de férias disponível: 18 dias."` com `origin: "exact_cache"`.

## Causa no código

Em `app/assistant/main.py` (linhas 61–76 e 87–88), o endpoint `/ask` consulta e grava tanto o cache exato quanto o cache semântico para **todas** as perguntas, sem verificar antes se a pergunta depende de dados individuais e mutáveis do colaborador (`hr.is_personal(question)`):

```python
cached = cache.get_exact(question)
if cached is not None:
    span.set_attribute("app.origin", "exact_cache")
    return {**cached, "origin": "exact_cache"}

embedding = llm.embed([question])[0]
semantic = cache.get_semantic(embedding)
if semantic is not None:
    ...
employee = None
if x_employee_id and hr.is_personal(question):
    employee = hr.get_employee(tenant_id, x_employee_id)
...
cache.put_exact(question, response)
cache.put_semantic(question, embedding, response)
```

Como a resposta depende da identidade do colaborador (`x_employee_id`) e do estado mutável em `hr-fake`, ela não é compartilhável nem imutável, e não deve ser lida nem gravada nos caches compartilhados de respostas.
