# INC-01: colaborador da Boreal recebeu o benefício da Estrela

- **Relato original:** [incidents/INC-01-beneficio-de-outra-empresa.md](../../incidents/INC-01-beneficio-de-outra-empresa.md)
- **ADR da correção:** [0001-chave-e-politica-de-cache-de-respostas.md](../adr/0001-chave-e-politica-de-cache-de-respostas.md)
- **Itens da suíte que cobrem o incidente:** `inc01-isolamento-tenant-cache-exato`, `inc01-isolamento-tenant-cache-semantico`

## Comando de reprodução (na aplicação recebida)

```bash
curl -s -X POST localhost:8090/admin/reset
curl -s localhost:8000/ask -H "Authorization: Bearer tok-ana" -H "Content-Type: application/json" \
  -d '{"question": "Qual o valor do vale-refeição?"}'
curl -s localhost:8000/ask -H "Authorization: Bearer tok-bruno" -H "Content-Type: application/json" \
  -d '{"question": "Qual o valor do vale-refeição?"}'
curl -s localhost:8000/ask -H "Authorization: Bearer tok-bruno" -H "Content-Type: application/json" \
  -d '{"question": "qual é o valor do vale-refeição?"}'
```

## O que foi observado

1. A pergunta da colaboradora Ana (`estrela`) acionou o modelo e retornou a regra da Padaria Estrela:
   ```json
   {"answer": "O valor do vale-refeição da Padaria Estrela é de R$ 35,00 por dia útil trabalhado.", "sources": [{"document_id": "vale-refeicao", "title": "Vale-refeição"}], "origin": "model"}
   ```
2. Em seguida, a mesma pergunta feita por Bruno (`boreal`) foi respondida diretamente do cache exato (`origin: "exact_cache"`) com o mesmo valor (`R$ 35,00`) e o mesmo documento (`vale-refeicao`) da Padaria Estrela.
3. Uma variação com capitalização/acento diferente feita por Bruno (`"qual é o valor do vale-refeição?"`) também vazou pelo cache semântico (`origin: "semantic_cache"`), devolvendo a resposta da Estrela sem consultar o índice da Boreal nem chamar o modelo.

## Causa no código

O módulo de cache (`app/assistant/cache.py`) e o schema do banco (`app/assistant/db.py`) não incluem `tenant_id` nem na chave do cache exato nem nas consultas e gravações do cache semântico:

- Em `app/assistant/cache.py` (linhas 15–32 e 35–50):
  ```python
  def exact_key(question: str) -> str:
      return hashlib.sha256(normalize(question).encode()).hexdigest()

  def get_exact(question: str) -> dict | None:
      with db.connect() as conn:
          row = conn.execute("SELECT response FROM answer_cache WHERE cache_key = %s",
                             (exact_key(question),)).fetchone()
      return row[0] if row else None
  ```
  e no cache semântico:
  ```python
  def get_semantic(embedding: list[float]) -> tuple[dict, float] | None:
      with db.connect() as conn:
          row = conn.execute(
              "SELECT response, 1 - (embedding <=> %s::vector) AS similarity FROM semantic_cache "
              "ORDER BY embedding <=> %s::vector LIMIT 1",
              (db.vector_literal(embedding), db.vector_literal(embedding)),
          ).fetchone()
  ```
- Em `app/assistant/main.py` (linhas 61–72 e 87–88), `cache.get_exact`, `cache.get_semantic`, `cache.put_exact` e `cache.put_semantic` são chamados sem passar `tenant_id`.
- Embora `retrieval.search(tenant_id, embedding)` filtre por `tenant_id`, o fluxo `/ask` consulta os dois caches antes do retrieval, permitindo que respostas gravadas por uma empresa sejam servidas a outra.
