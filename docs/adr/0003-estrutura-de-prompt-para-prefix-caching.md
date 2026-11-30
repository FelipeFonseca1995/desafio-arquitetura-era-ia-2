# 0003. Manter prefixo estático no system prompt e mover timestamp para o final

- Status: aceita
- Data: 2026-11-30
- Nível: software

## Contexto

No incidente **INC-04**, o custo diário do provider de IA saltou de US\$ 1,59 para US\$ 5,43 a partir de 12/08, com aumento de latência percebido pelos usuários, sem mudança no volume de chamadas nem erros.

Em `2026-08-12`, foi adicionada a data e hora atuais no início de `system_prompt()` (`app/assistant/prompt.py`): `f"Data e hora atual: {now}\n\n{MANUAL}"`. Como o prompt caching do provider faz match exato de prefixo a partir do byte 0 (exigindo ao menos 1.024 tokens em comum, arredondados em blocos de 128), o timestamp variável no topo invalidava todo o prefixo logo nos primeiros ~7 tokens, zerando `cached_tokens` em todas as requisições.

## Opções consideradas

1. **Remover a data e a hora do prompt**: restauraria o cache, mas violaria o requisito de produto da feature de 12/08.
2. **Truncar o timestamp para o dia (`AAAA-MM-DD`) no início**: manteria cache dentro do mesmo dia, mas continuaria perdendo o prefixo na virada do dia ou caso o formato incluísse hora.
3. **Colocar o `MANUAL` estático no início do `system_prompt()` e mover `Data e hora atual: {now}` para o final**: preserva um prefixo imutável de 5.759 caracteres (~1.443 tokens > 1.024) em 100% das chamadas e mantém a entrega da data/hora atual com precisão completa.

## Decisão

Adotamos a **opção 3**: em `app/assistant/prompt.py`, `system_prompt()` passa a retornar `f"{MANUAL}\n\nData e hora atual: {now}"`.

## Consequências

- Em duas chamadas consecutivas ao modelo (dentro da janela de 5 minutos), a segunda chamada reaproveita **1.408 tokens** de prefixo (`cached_tokens >= 1024`), cobrados a 10% do preço de entrada e sem penalidade de latência de entrada não cacheada.
- O modelo continua recebendo a data e a hora atuais em toda chamada (verificável no trace em `development`).
- Qualquer edição futura no `MANUAL` deve preservar sua posição no início do prompt; dados variáveis por requisição (data/hora, pergunta, empresa, contexto) devem sempre vir depois do prefixo estático.

## Evidência

- **INC-04:** item `inc04-prompt-caching-prefixo` em `evals/incidents.jsonl`, validando `cached_tokens >= 1024` na segunda chamada `answer` consecutiva em `GET /admin/calls`.
- Trace em `APP_ENV=development` exibindo `gen_ai.usage.cache_read.input_tokens = 1408` e `Data e hora atual:` presente em `gen_ai.input.messages`.
