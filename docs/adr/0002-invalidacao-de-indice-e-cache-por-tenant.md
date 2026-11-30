# 0002. Sincronizar chunks órfãos na reindexação e invalidar caches do tenant

- Status: aceita
- Data: 2026-11-30
- Nível: solução

## Contexto

No incidente **INC-03**, o RH da Padaria Estrela revogou o documento `auxilio-academia` via `DELETE /admin/documents/auxilio-academia`. Embora o documento tenha sumido de `GET /admin/documents`, o assistente continuou respondendo `R$ 80,00` e citando `auxilio-academia` tanto para perguntas já feitas (`exact_cache`) quanto para perguntas novas (`model`).

A causa era dupla: `knowledge.reindex(tenant_id)` iterava apenas sobre os documentos ainda presentes na tabela `documents`, deixando chunks órfãos na tabela `chunks`; e os caches derivados (`answer_cache` e `semantic_cache`) nunca eram invalidados quando a base da empresa mudava (revogação ou atualização).

## Opções consideradas

1. **Remover apenas os chunks em `delete_document`**: resolve chunks órfãos na deleção pontual, mas deixa `reindex` não idempotente e não invalida respostas antigas já gravadas nos caches (tanto na remoção quanto na atualização de documento).
2. **Reconciliar `chunks` com `documents` dentro de `reindex(tenant_id)` e invalidar os caches do `tenant_id` quando houver mudança**: torna `reindex` idempotente para adições, atualizações e remoções, e garante que nenhum estado derivado obsoleto sobreviva à mudança da base.
3. **Versionar os caches com um `kb_version` por tenant sem `DELETE`**: evita `DELETE` síncrono nas tabelas de cache, mas acumula linhas mortas no Postgres sem mecanismo de limpeza.

## Decisão

Adotamos a **opção 2**:

- Em `app/assistant/knowledge.py`, `reindex(tenant_id)` identifica `doc_id`s presentes em `chunks` que não existem mais em `documents` para aquele `tenant_id`, remove esses chunks órfãos e registra `removed` no resumo retornado.
- Sempre que `reindex(tenant_id)` indexa documentos novos/alterados (`indexed`) ou remove órfãos (`removed`), chama `cache.invalidate_tenant(tenant_id)`, apagando as entradas de `answer_cache` e `semantic_cache` apenas daquela empresa.

## Consequências

- Remoções e atualizações de documentos passam a refletir imediatamente em perguntas novas e em perguntas repetidas/similares.
- O cache das demais empresas permanece intacto quando apenas uma empresa altera sua base.
- Após cada alteração na base de uma empresa, as próximas perguntas de política daquela empresa incorrem em um *cache miss* frio até repovoar o cache.

## Evidência

- **INC-03:** itens `inc03-revogacao-documento-cache-e-indice` e `inc03-atualizacao-documento-cache-e-indice` em `evals/incidents.jsonl`.
- Inspeção direta na tabela `chunks` do Postgres após `DELETE /admin/documents/auxilio-academia` mostra zero linhas para `auxilio-academia`.
