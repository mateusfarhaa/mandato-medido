# Mandato Medido — ingestão oficial

Coletores que alimentam o site **somente com fontes oficiais do governo
brasileiro**. Python 3.10+, sem nenhuma biblioteca externa.

## Arquivos

| Arquivo | O que faz |
|---|---|
| `ingest.py` | Federal: cadastro, CEAP em lote, produção, página oficial do deputado |
| `estadual.py` | Estaduais MG SP SC CE DF RJ BA RO MS PR PE SE GO RN TO + orquestra os demais |
| `coletor_*.py` | Um coletor por estado (RR ES AL PA PI AM PB AP MA RS) |
| `fundo_eleitoral.py` | Fundo eleitoral TSE 2022/2026 (roda de vez em quando, arquivo de ~466 MB) |
| `comum.py` | Helpers únicos: HTTP, valor BR, identidade/fusão de nomes, travas, escrita atômica |
| `arquivo/` | Código aposentado (sondas, OCR do AL) — nada roda em produção |
| `tests/` | Testes (`python3 -m unittest discover -s tests`) |

## Fontes federais

| Métrica | Fonte oficial | Como |
|---|---|---|
| Cadastro + em exercício | API Dados Abertos `/deputados` | JSON paginado |
| CEAP | `camara.leg.br/cotas/Ano-{ano}.csv.zip` | CSV em lote; custo = documento − glosa |
| Produção | arquivos `proposicoes` + `proposicoesAutores` | CSV em lote; mérito sem MPV/PLV, dedupe de autor |
| Presença, salário, moradia, gabinete | página oficial do deputado | HTML, parser por rótulo |
| Fundo eleitoral | TSE prestação de contas | CSV em lote; casamento por nome+UF com SQ guardado |

## Regras que o código defende

- **Só fonte oficial**, com origem e data de coleta registradas.
- **Trava antes de publicar:** cobertura de meses ≥95%, total novo
  ≥90% do anterior, contagem de deputados na faixa, anos completos no
  federal. Reprovou → mantém o dado anterior, marca no resumo e o
  workflow fica vermelho.
- **Identidade por nome normalizado** (caixa/acento/prefixo não
  fragmentam a pessoa); duplicado aproximado vira aviso no resumo.
- **Escrita atômica** e gravação a cada UF: timeout não trunca JSON nem
  perde o dia inteiro.
- **Modo parcial não sobrescreve produção:** `--amostra`,
  `--so-cadastro` e `--sem-presenca` gravam em `dados/parcial/`.
- Cache só de mês fechado; mês corrente nunca congela parcial.

## Rodar

```bash
python3 ingest.py --legislatura 57 --anos 2023 2024 2025 2026   # federal completo
python3 ingest.py --legislatura 57 --anos 2026 --amostra 5      # teste rápido
python3 estadual.py                                             # todos os estados
python3 estadual.py --estados AP MA RS                          # os manuais (IP brasileiro)
python3 fundo_eleitoral.py --ano 2026                           # TSE
```

Saída em `dados/`: `deputados.json`, `metricas.json`, `site.json`,
`coleta.json`, `estadual.json`, `coleta-estadual.json` (resumo por UF),
`fundo_eleitoral*.json` e snapshots brutos em `dados/brutos/` (artefato
de auditoria, fora do repositório).
