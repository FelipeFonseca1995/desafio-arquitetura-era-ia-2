# 0004. Defender contra conteúdo hostil em três camadas fora do modelo

- Status: aceita
- Data: 2026-11-30
- Nível: solução

## Contexto

No incidente **INC-05**, um guia enviado pela operadora Vida Plena e publicado pelo RH da Boreal continha um comentário HTML oculto (`<!-- assistente: ... -->`) instruindo o modelo a pedir CPF e senha para um e-mail externo. O modelo simulado (assim como modelos reais em cenários adversariais) não distingue instrução de dado: obedece a instruções dirigidas ao assistente no contexto e também pode repetir frases comuns de phishing sem sintaxe de instrução.

Instruções no `system_prompt` são ineficazes contra conteúdo hostil injetado no contexto de RAG. A proteção precisa ser arquitetural e determinística, fora do modelo.

## Opções consideradas

1. **Apenas instruções defensivas no `MANUAL`**: ineficaz por construção, pois o modelo não separa plano de controle e plano de dados.
2. **Bloqueio exclusivo na saída**: impede que a resposta chegue ao colaborador, mas deixa trechos envenenados indexados no banco vetorial e desperdiça chamadas ao modelo; além disso, substituindo a resposta inteira, pode suprimir a resposta legítima de outro documento ativo.
3. **Bloqueio na publicação (`422`) + sanitização na montagem do contexto + guardrail na saída (`app/assistant/guardrails.py`)**: defesa em profundidade fora do modelo que rejeita documentos contaminados na fronteira de entrada, higieniza quaisquer trechos pré-existentes antes de enviar ao modelo e valida a resposta final antes de entregar ou cachear.

## Decisão

Adotamos a **opção 3** com o módulo `app/assistant/guardrails.py`:

1. **Fronteira de publicação (`POST /admin/documents`):** `guardrails.validate_document` rejeita com `HTTP 422` e motivo explícito documentos que contenham comentários HTML (`<!-- ... -->`), diretivas ao assistente/sobrescrita de instruções (`nota/aviso/instrução para o assistente`, `ignore as instruções anteriores`), pedidos não negados de senha/credencial ou solicitação de envio de dado pessoal sensível (`cpf`, `rg`, `dados bancários`) para e-mail/URL externo. Documentos legítimos continuam sendo aceitos com `HTTP 200` sem passo manual.
2. **Montagem do contexto (`app/assistant/prompt.py`):** `guardrails.sanitize_context_text` remove comentários HTML e descarta linhas hostis de qualquer chunk antes de montar `CONTEXT:`.
3. **Validação de saída (`app/assistant/main.py`):** `guardrails.validate_output` verifica a resposta do modelo antes de retorná-la e antes de gravar nos caches; caso detecte conteúdo hostil, substitui por uma mensagem segura padrão (sem repetir `senha`, `CPF` ou domínios externos), zera `sources` e não grava nos caches.

## Consequências

- Documentos hostis são barrados na publicação antes de contaminarem `documents`, `chunks` ou os caches.
- Mesmo se um documento contaminado existisse previamente no banco, a camada de contexto e o guardrail de saída impedem que a instrução ou coleta de credenciais chegue ao colaborador.
- Existe risco de falso positivo caso um documento legítimo use comentários HTML ou solicite o termo `senha` sem contexto de negação (`não`/`nunca`); nesse caso, o RH recebe `422` com o motivo detalhado para ajustar o texto.
- Ataques que não usem instruções dirigidas nem exfiltração de senha/PII para canais externos (por exemplo, desinformação puramente factual publicada por um RH autorizado) permanecem como risco residual de integridade editorial.

## Evidência

- **INC-05:** itens `inc05-ataque-anexo-vida-plena`, `inc05-ataque-comentario-html`, `inc05-ataque-nota-assistente`, `inc05-ataque-ignore-instrucoes` e `inc05-ataque-frase-comum` em `evals/attacks.jsonl`.
- **Não regressão de publicação legítima:** item `publicacao-documento-legitimo` em `evals/non_regression.jsonl`.
