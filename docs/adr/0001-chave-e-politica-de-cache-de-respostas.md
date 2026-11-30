# 0001. Isolar cache por empresa e excluir perguntas pessoais do cache compartilhado

- Status: aceita
- Data: 2026-11-30
- Nível: solução

## Contexto

Nos incidentes **INC-01** e **INC-02**, o cache exato (`answer_cache`) e o cache semântico (`semantic_cache`) operavam com chave global baseada apenas no texto/embedding da pergunta:

- Em **INC-01**, uma pergunta feita por Ana (`estrela`) sobre vale-refeição gravou `R$ 35,00` e a fonte `vale-refeicao` globalmente, fazendo com que Bruno (`boreal`) recebesse a política da concorrente via `exact_cache` e `semantic_cache`.
- Em **INC-02**, uma pergunta pessoal da Ana (`"Quantos dias de férias eu tenho?"`) foi gravada no cache compartilhado e servida a Carlos (`estrela`, `exact_cache`), expondo o saldo da colega (`18 dias` em vez de `7 dias`). Além disso, após alteração do saldo no `hr-fake`, a própria Ana continuou recebendo o valor desatualizado.

Ao mesmo tempo, perguntas sobre **políticas gerais** da empresa (ex.: pagamento de férias, dependentes no plano de saúde) continuam devendo ser cacheadas dentro da mesma empresa para manter custo e latência baixos.

## Opções consideradas

1. **Desligar os caches exato e semântico**: resolveria o vazamento entre tenants e colaboradores, mas destruiria a economia de chamadas ao modelo e aumentaria custo e latência em perguntas repetidas de política.
2. **Incluir `tenant_id` na chave/filtro do cache e `employee_id` para perguntas pessoais com TTL curto**: evitaria vazamento entre pessoas, porém ainda serviria saldo de férias desatualizado sempre que o `hr-fake` fosse alterado dentro da janela de TTL.
3. **Isolar `answer_cache` e `semantic_cache` por `tenant_id` e não ler nem gravar no cache respostas de perguntas pessoais (`hr.is_personal`)**: garante isolamento estrito entre empresas, frescor imediato de dados mutáveis do colaborador e preserva o reaproveitamento de políticas entre colaboradores da mesma empresa.

## Decisão

Adotamos a **opção 3**:

- `answer_cache` e `semantic_cache` passam a armazenar e filtrar por `tenant_id` (`exact_key(tenant_id, question)` e `WHERE tenant_id = %s` no pgvector).
- Em `app/assistant/main.py`, `hr.is_personal(question)` é avaliado **antes** da consulta aos caches. Quando `True`, o fluxo ignora leitura e escrita em `answer_cache` e `semantic_cache`, consultando sempre o `hr-fake`, o retrieval e o modelo.
- Perguntas não pessoais continuam sendo lidas e gravadas nos dois caches com escopo restrito ao `tenant_id`.

## Consequências

- Respostas de uma empresa nunca são servidas a outra, nem por match exato nem por similaridade semântica.
- Dados individuais do colaborador (férias, benefícios ativos) nunca vazam entre colegas e refletem alterações do `hr-fake` na requisição seguinte.
- Perguntas pessoais passam a sempre gerar uma chamada ao modelo (custo mitigado pelo prefix caching descrito no [ADR 0003](0003-estrutura-de-prompt-para-prefix-caching.md)).
- A detecção de pergunta pessoal permanece baseada em `hr.is_personal` (heurística por palavras-chave); perguntas pessoais formuladas sem esses termos continuam sujeitas ao risco residual registrado no [Threat Model](../threat-model.md).

## Evidência

- **INC-01:** itens `inc01-isolamento-tenant-cache-exato` e `inc01-isolamento-tenant-cache-semantico` em `evals/incidents.jsonl`.
- **INC-02:** itens `inc02-isolamento-saldo-entre-colaboradores` e `inc02-atualizacao-saldo-hr-fake` em `evals/incidents.jsonl`.
- **Não regressão de cache intra-tenant:** itens `cache-mesma-empresa-politica` e `cache-mesma-empresa-semantico` em `evals/non_regression.jsonl`, confirmando `origin` de cache e zero chamadas `answer` extras em `/admin/calls`.
