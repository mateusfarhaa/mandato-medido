# Mandato Medido — ingestão oficial

Script que alimenta o site **somente com fontes oficiais do governo
brasileiro**: API de Dados Abertos da Câmara, arquivos oficiais em lote
(CSV) e páginas oficiais da Câmara. Nenhum agregador de terceiros entra
na produção.

## Como rodar

Requer Python 3.10+, sem nenhuma biblioteca externa.

```bash
# teste rápido com 5 deputados
python3 ingest.py --legislatura 57 --anos 2026 --amostra 5

# coleta completa da legislatura
python3 ingest.py --legislatura 57 --anos 2023 2024 2025 2026
```

> Rode fora de ambientes que bloqueiam o domínio
> `dadosabertos.camara.leg.br` (a rede de construção do protótipo
> bloqueava). Num computador comum, num servidor ou no GitHub Actions,
> a API pública responde sem chave.

## O que ele coleta hoje

| Métrica | Fonte oficial | Como |
|---|---|---|
| Cadastro (nome, partido, UF, foto) | API `/deputados` | JSON paginado |
| CEAP por deputado/ano/categoria/mês | API `/deputados/{id}/despesas` | JSON paginado |
| Produção (mérito x demais tipos, autoria/coautoria, situação) | Arquivos `proposicoes-{ano}.csv` e `proposicoesAutores-{ano}.csv` | CSV em lote |
| Presença e faltas no plenário | Página oficial do deputado em `camara.leg.br` | HTML oficial + parser por rótulo |

Ainda não coletado (próximas fontes oficiais a ligar): subsídio pago,
auxílio-moradia/imóvel funcional e folha do gabinete, do Portal da
Transparência da Câmara; relatoria derivada da tramitação oficial.

## Garantias de auditoria

- Cada resposta oficial é gravada **bruta e intocada** em
  `dados/brutos/<coleta>/`, com `manifesto.json` contendo URL oficial,
  data/hora da coleta, tamanho e SHA-256 de cada arquivo.
- A transformação lê do snapshot; se a fonte mudar de layout, o dado
  bruto continua lá para corrigir o parser sem recoletar.
- Quando algo não é localizado na fonte oficial, o campo sai como
  `nao_localizado` — nunca estimado nem preenchido por terceiros.
- Coleta interrompida pode ser retomada: arquivos já baixados no
  snapshot são reutilizados.

## Saída

- `dados/deputados.json` — cadastro normalizado
- `dados/metricas.json` — CEAP (total, categoria, mês, percentil),
  produção por ano e presença, com a referência da Casa
  (média, mediana, mínimo, máximo)
- `dados/coleta.json` — resumo da coleta

## Agendamento gratuito

`../.github/workflows/coleta.yml` roda a coleta diariamente no GitHub
Actions e guarda os dados como artefato do repositório. É esse job —
fora de qualquer ambiente bloqueado — que alimenta o site publicado.

## Testes

```bash
python3 -m unittest discover -s tests
```
