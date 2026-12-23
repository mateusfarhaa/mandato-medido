# Mandato Medido

Site público e gratuito de observabilidade de políticos brasileiros:
presença, faltas, produção legislativa e custo total efetivo do mandato
(subsídio, auxílio-moradia ou imóvel funcional, CEAP e verba de gabinete),
sempre em valor absoluto, com média, mediana e percentil da Casa.

**Regra de ouro:** só entra dado de fonte oficial do governo brasileiro —
API de Dados Abertos da Câmara, arquivos oficiais em lote (CSV/ZIP) e
páginas oficiais da Câmara. Cada coleta guarda o snapshot bruto com URL
de origem, data/hora e SHA-256 para auditoria.

## Estrutura

- `ingestao/` — script de coleta oficial (Python puro, sem dependências)
  e seus testes. Veja `ingestao/README.md`.
- `.github/workflows/coleta.yml` — coleta completa diária no GitHub
  Actions: baixa os dados oficiais de todos os deputados da legislatura,
  guarda o snapshot bruto como artefato e commita os JSONs em
  `ingestao/dados/`.

## Rodar localmente

```bash
cd ingestao
python3 -m unittest discover -s tests
python3 ingest.py --legislatura 57 --anos 2026 --amostra 5
```

## Estado

MVP em construção: deputados federais da legislatura 57. Depois:
senadores, assembleias estaduais e câmaras municipais, nessa ordem,
com cobertura honesta onde a fonte oficial não publica.
