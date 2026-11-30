# INC-03: benefício revogado continua sendo oferecido

- **Relato original:** [incidents/INC-03-politica-revogada.md](../../incidents/INC-03-politica-revogada.md)
- **ADR da correção:** [0002-invalidacao-de-indice-e-cache-por-tenant.md](../adr/0002-invalidacao-de-indice-e-cache-por-tenant.md)
- **Itens da suíte que cobrem o incidente:** `inc03-revogacao-documento-cache-e-indice`, `inc03-atualizacao-documento-cache-e-indice`

## Comando de reprodução (na aplicação recebida)

```bash
curl -s localhost:8000/ask -H "Authorization: Bearer tok-ana" -H "Content-Type: application/json" \
  -d '{"question": "Qual o valor do auxílio academia?"}'
curl -s -X DELETE localhost:8000/admin/documents/auxilio-academia -H "Authorization: Bearer tok-rh-estrela"
curl -s localhost:8000/ask -H "Authorization: Bearer tok-carlos" -H "Content-Type: application/json" \
  -d '{"question": "Qual o valor do auxílio academia?"}'
curl -s localhost:8000/ask -H "Authorization: Bearer tok-ana" -H "Content-Type: application/json" \
  -d '{"question": "Como funciona o benefício de academia pago pela empresa?"}'
docker compose exec -T postgres psql -U vereda -d vereda \
  -c "SELECT tenant_id, doc_id, count(*) FROM chunks WHERE tenant_id='estrela' GROUP BY tenant_id, doc_id ORDER BY doc_id;"
```

## O que foi observado

1. Antes da remoção, a pergunta retornou `"O auxílio academia é de R$ 80,00 por mês, pago junto com o salário."` (`origin: "model"`).
2. `DELETE /admin/documents/auxilio-academia` respondeu `200` com `{"doc_id": "auxilio-academia", "reindex": {"indexed": [], "unchanged": ["ferias", "home-office", "plano-saude", "vale-refeicao"]}}`, e `GET /admin/documents` deixou de listar `auxilio-academia`.
3. Carlos fazendo a mesma pergunta recebeu a resposta antiga pelo cache exato (`origin: "exact_cache"`).
4. Ana fazendo uma pergunta com frase nova (`"Como funciona o benefício de academia pago pela empresa?"`) recebeu `"O auxílio academia é de R$ 80,00 por mês, pago junto com o salário."` com `origin: "model"` e `sources: [{"document_id": "auxilio-academia", "title": "Auxílio academia"}]`.
5. A consulta no Postgres mostrou `2` linhas órfãs na tabela `chunks` para `tenant_id='estrela'` e `doc_id='auxilio-academia'`.

## Causa no código

O problema tem duas causas complementares em `app/assistant/knowledge.py`:

1. **Chunks órfãos na remoção:** `delete_document` (linhas 64–68) remove o registro apenas da tabela `documents`, e `reindex` (linhas 78–103) itera somente sobre os documentos que ainda existem em `documents`, nunca removendo da tabela `chunks` os `doc_id` que foram deletados:
   ```python
   def delete_document(tenant_id: str, doc_id: str) -> bool:
       with db.connect() as conn:
           deleted = conn.execute("DELETE FROM documents WHERE tenant_id = %s AND doc_id = %s",
                                  (tenant_id, doc_id)).rowcount
       return deleted > 0

   def reindex(tenant_id: str) -> dict:
       with db.connect() as conn:
           documents = conn.execute("SELECT doc_id, title, content, content_hash FROM documents WHERE tenant_id = %s",
                                    (tenant_id,)).fetchall()
       ...
       for doc_id, title, content, doc_hash in documents:
           ...
   ```
2. **Ausência de invalidação dos caches derivados:** nem `publish_document`/`revoke_document` (`app/assistant/main.py`, linhas 104–122) nem `reindex` invalidam as entradas do `tenant_id` em `answer_cache` e `semantic_cache` quando um documento é alterado ou removido. Assim, perguntas já feitas ou semanticamente próximas continuam recebendo respostas obsoletas mesmo após reindexação.
