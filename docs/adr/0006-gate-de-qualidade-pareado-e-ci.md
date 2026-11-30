# 0006. Adotar gate de qualidade com comparação pareada contra v1-baseline no CI

- Status: aceita
- Data: 2026-11-30
- Nível: corporativa

## Contexto

Métricas agregadas (como média de aprovação >= 0,80) mascaram regressões críticas: um incidente grave ou ataque pode quebrar enquanto novos itens fáceis sobem a média. Além disso, falhas de infraestrutura ou avaliadores que lançam exceção nunca podem ser contabilizadas como aprovação silenciosa.

## Opções consideradas

1. **Threshold sobre taxa média de aprovação**: simples, mas permite regressão em itens específicos e não compara item a item contra a baseline histórica.
2. **Gate pareado por item contra `evals/baselines/v1-baseline.json` com falha explícita para erro de avaliador**: exige não regressão de tudo o que já passava, aprovação obrigatória de todos os itens de incidente/ataque e de qualquer item novo adicionado após a tag `v1-baseline`.

## Decisão

Adotamos a **opção 2** em `evals/suite.py`, `evals/gate.py` e `.github/workflows/gate.yml`:

- `evals/suite.py` executa de forma determinística (sem serviço pago nem LLM-as-a-judge) o `evals/golden.jsonl` original, `evals/non_regression.jsonl`, `evals/incidents.jsonl` e `evals/attacks.jsonl`, gravando o relatório JSON em `evals/reports/latest.json`.
- `evals/gate.py` executa a suíte e compara cada item contra `evals/baselines/v1-baseline.json`, reprovando (exit code != 0) se:
  1. houver erro na execução da suíte ou em qualquer avaliador (`ERROR`);
  2. qualquer item com campo `incident` falhar;
  3. qualquer item que passava na baseline falhar agora;
  4. qualquer item novo (ausente na baseline) falhar.
- A baseline `evals/baselines/v1-baseline.json` é imutável na `main` (gerada na tag `v1-baseline`).
- O workflow `.github/workflows/gate.yml` sobe toda a stack com `docker compose up -d --build --wait` e executa `python3 evals/gate.py` em todo `push` e `pull_request`.

## Consequências

- Toda regressão ou tentativa de reverter uma correção de incidente bloqueia o PR no GitHub Actions com a lista exata de itens reprovados, motivo e estado na baseline.
- O tempo de CI inclui o build e subida dos containers Docker (~1–2 minutos), garantindo fidelidade total entre ambiente local e CI.

## Evidência

- Execução local de `python evals/gate.py` aprovada na `main` (28/28 itens) e reprovada contra `app/` da tag `v1-baseline` e com `app` parado.
- Links das execuções aprovada (na `main`) e reprovada (PR revertendo correção) documentados no `README.md`.
