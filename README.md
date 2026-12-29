# Mandato Medido

Site público e gratuito de observabilidade de políticos brasileiros:
quanto custa, quantas vezes faltou, quantos projetos apresentou — em
linguagem simples, só com número oficial.

No ar em https://mandatomedido.vercel.app

**Regra de ouro:** só entra dado de fonte oficial do governo brasileiro —
Câmara dos Deputados, TSE e as assembleias estaduais. Se a fonte não
publica, o site diz isso em vez de inventar número. Número errado
conhecido fica escondido com aviso de revisão até corrigir.

## O que tem

- **Deputados federais** (legislatura 57, 2023–2026): custo em 2026 com
  parcelas visíveis (cota CEAP + equipe do gabinete + salário +
  auxílio-moradia de quem recebe; imóvel funcional é selo, sem preço
  inventado), presença em plenário (só dias de votação) e em comissões,
  produção de mérito (autoria separada de coautoria), fundo eleitoral
  TSE 2022 e 2026, rankings, comparador e mapa.
- **Deputados estaduais** (25 estados com dado; AC e MT sem publicação
  por deputado, declarado no site): verba da assembleia por deputado,
  ano a ano. Cada estado tem regra e teto próprios — o site avisa que
  não é comparável entre estados nem com o custo federal.

## Como funciona

- `ingestao/` — coletores em Python puro (sem dependências), um por
  fonte oficial, com travas: cobertura de meses, regressão de total,
  contagem esperada. Falha mantém o dado anterior e marca no resumo
  (`ingestao/dados/coleta-estadual.json`); soma parcial nunca publica
  como total. Veja `ingestao/README.md`.
- `.github/workflows/coleta.yml` — coleta diária no GitHub Actions
  (cron 23:17, pelo atraso do GitHub cai de manhã), commita os JSONs em
  `ingestao/dados/` e fica **vermelho** se algo falhar. AP, MA e RS são
  coletados à mão (portal bloqueia IP de fora do Brasil).
- `.github/workflows/ci.yml` — testes e lint em todo push/PR.
- Site estático (`index.html`, `assets/`) lendo os JSONs commitados;
  deploy automático na Vercel a cada push. Métricas de uso com Umami
  (sem cookies).

## Rodar localmente

```bash
cd ingestao
python3 -m unittest discover -s tests
python3 ingest.py --legislatura 57 --anos 2026 --amostra 5   # teste, grava em dados/parcial/
python3 estadual.py --estados MG SP                          # coleta estadual pontual
```

## Auditoria

Em 29/12/2026 o projeto passou por auditoria completa (fontes, fórmulas,
pipeline e tela). As correções são aplicadas em ondas; estados com
número em revisão aparecem sinalizados no próprio site.
