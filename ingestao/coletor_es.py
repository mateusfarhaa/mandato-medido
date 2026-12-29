#!/usr/bin/env python3
"""Coletor ES do Mandato Medido (ainda não ligado em estadual.py).

Fonte oficial: dados abertos do Estado do Espírito Santo (SIGEFES),
dataset CKAN "portal-da-transparencia-despesas-execucao-orcamentaria-e-
financeira" em dados.es.gov.br. O portal da Ales (al.es.gov.br) não
responde de fora do Brasil; a execução orçamentária do Estado responde.

Filtro: CodigoUnidadeGestora=10101 (Assembleia Legislativa) +
CodigoSubelementoDespesa=5802 (reembolso de cotas parlamentares),
somando ValorPago por Favorecido e ano do arquivo. Linhas de
empenho/liquidação têm ValorPago=0 e não entram; estorno negativo
subtrai, se houver.

O CSV anual tem ~1,5 GB: lê em fluxo (chunks de 1 MiB, linha a linha,
nunca o arquivo inteiro na memória), com pré-filtro rápido por bytes
(b"10101" e b"5802") antes de parsear a linha como CSV. Os anos são
baixados em paralelo (uma thread por ano).

Ressalvas medidas em 2026-12-28/29:
- A cota só existe a partir de ago/2024 (Ato nº 3879/2024): 2023 tem
  zero registros no subelemento 5802 e 2024 é parcial (primeiro
  pagamento em 28/08/2024). Antes disso não há reembolso por deputado
  separável nesta fonte. Série comparável só de 2025 em diante.
- Streaming dos 4 anos (5,81 GB) levou 49 min daqui (~0,5 MB/s por
  ano em paralelo; servidor sem gzip): inviável para a coleta diária
  assim. O mesmo dataset tem DataStore ativo: datastore_search com
  filtros UG+subelemento devolve ~2,4 mil registros/ano em ~40 s e a
  soma de 2025 bateu com o CSV ao centavo (R$ 2.880.363,02). Para a
  diária, trocar o download pelo DataStore (ou cachear anos fechados
  e baixar só o ano corrente, ainda assim ~1,5 GB/dia).
Uso: python3 coletor_es.py [saida.json]   (padrão: /tmp/es.json)
"""
import csv, json, statistics, sys, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from estadual import _montar, _valor_br, ANOS  # noqa: E402

UA = {"User-Agent": "MandatoMedido/1.0 (observabilidade publica)"}
CKAN = ("https://dados.es.gov.br/api/3/action/package_show?id="
        "portal-da-transparencia-despesas-execucao-orcamentaria-e-financeira")
UG_ALES = "10101"
SUBELEMENTO_COTA = "5802"


def _urls_por_ano():
    """package_show do CKAN -> {ano: url do Despesas-AAAA.csv}."""
    req = urllib.request.Request(CKAN, headers=UA)
    with urllib.request.urlopen(req, timeout=60) as r:
        pacote = json.load(r)
    urls = {}
    for recurso in pacote["result"]["resources"]:
        nome = recurso.get("name") or ""
        for ano in ANOS:
            if nome == f"Despesas-{ano}.csv":
                urls[ano] = recurso["id"]
    faltando = [ano for ano in ANOS if ano not in urls]
    if faltando:
        raise ValueError(f"ES: CKAN sem Despesas-AAAA.csv para {faltando}")
    return urls


def _coletar_ano(ano, resource_id):
    """DataStore do CKAN com filtros UG+subelemento (CSV de 1,5GB inviável)."""
    import urllib.parse
    somas, offset = {}, 0
    while True:
        filtros = json.dumps({"CodigoUnidadeGestora": UG_ALES,
                              "CodigoSubelementoDespesa": SUBELEMENTO_COTA})
        q = urllib.parse.urlencode({"resource_id": resource_id, "filters": filtros,
                                    "limit": 5000, "offset": offset})
        req = urllib.request.Request(
            "https://dados.es.gov.br/api/3/action/datastore_search?" + q, headers=UA)
        with urllib.request.urlopen(req, timeout=120) as r:
            d = json.load(r)["result"]
        for rec in d["records"]:
            nome = (rec.get("Favorecido") or "").strip().title()
            valor = _valor_br(rec.get("ValorPago"))
            if nome and valor:
                somas[nome] = somas.get(nome, 0) + valor
        offset += len(d["records"])
        if offset >= d["total"] or not d["records"]:
            break
    print(f"ES {ano}: {offset} registros, {len(somas)} favorecidos", flush=True)
    return somas


def coletar_es():
    urls = _urls_por_ano()
    with ThreadPoolExecutor(max_workers=len(ANOS)) as ex:
        por_ano = dict(zip(ANOS, ex.map(
            lambda ano: _coletar_ano(ano, urls[ano]), ANOS)))
    somas = {}
    for ano, totais in por_ano.items():
        for nome, total in totais.items():
            somas.setdefault(nome, {})[str(ano)] = total
    return _montar(
        "ES", "Assembleia Legislativa do Espírito Santo",
        "Cota parlamentar (reembolsos, só a partir de ago/2024)",
        "Dados Abertos do Espírito Santo, execução orçamentária SIGEFES "
        "(dados.es.gov.br)",
        somas, 25, 60,
        "https://dados.es.gov.br/dataset/"
        "portal-da-transparencia-despesas-execucao-orcamentaria-e-financeira")


if __name__ == "__main__":
    inicio = time.time()
    resultado = coletar_es()
    saida = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/tmp/es.json")
    saida.write_text(json.dumps(resultado, ensure_ascii=False, indent=1))
    totais = sorted(d["verba_total"] for d in resultado["deputados"])
    print(f"ES: {len(totais)} deputados, típico (mediana) "
          f"R$ {statistics.median(totais):,.2f}, "
          f"min R$ {totais[0]:,.2f}, max R$ {totais[-1]:,.2f}, "
          f"total {time.time() - inicio:.0f}s -> {saida}")
