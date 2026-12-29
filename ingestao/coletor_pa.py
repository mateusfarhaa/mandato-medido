#!/usr/bin/env python3
"""PA: verba indenizatória por deputado via dashboard oficial da Alepa.

A página oficial alepa.pa.gov.br/Transparencia/Page/VerbaIndenizatoria
embute (iframe) um dashboard DevExpress hospedado no fornecedor
(alepa.quartertec.com.br, dashboard57 "Verba Indenizatória"). O controle
busca os dados em GET /api/dashboard/data?dashboardId=..&itemId=.. — sem
login, sem estado: devolve a grade "Liquidações" inteira (todas as NLs,
desde 2014), agregada por data da NL × deputado × conta × descrição,
com soma de ValorNL. Filtramos 2023-2026 pela data da liquidação.

A consulta do dashboard soma as contas 3.3.3.90.92.93, 3.3.3.90.93.01 e
3.3.3.90.93.05 (indenizações + indenização de transporte): o total inclui
o auxílio-transporte e as retenções (valor bruto liquidado; cota típica
R$ 35.000 + R$ 5.846,75/mês). Exceção: 3 NLs lançadas nessas contas não
são verba — subsídio retroativo (R$ 602.366,61, 2024) e ressarcimento de
despesas médicas (R$ 4.860, 2024), ambas de um deputado — e são
excluídas pela descrição, para não distorcer o ranking.
"""
import json
import re
import urllib.request

from estadual import ANOS, _montar

BASE = "https://alepa.quartertec.com.br"
URL_GRADE = (f"{BASE}/api/dashboard/data"
             "?dashboardId=dashboard57&itemId=gridDashboardItem2")
# NLs que caem nas contas de indenização mas não são verba (ver docstring)
EXCLUIR = re.compile(r"SUBSIDIO|MEDIC", re.I)


def _get(url, tentativas=3):
    erro = None
    for _ in range(tentativas):
        try:
            req = urllib.request.Request(
                url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
            with urllib.request.urlopen(req, timeout=90) as r:
                return r.read()
        except Exception as e:
            erro = e
    raise erro


def coletar_pa():
    dados = json.loads(_get(URL_GRADE))
    item = dados["ItemData"]
    if item.get("Reduced"):
        raise ValueError("PA: grade veio reduzida (Reduced=true), dado incompleto")
    # DataItemId de cada campo, pelo metadado (não hardcodar DataItemN)
    campos = {}
    for descritores in item["MetaData"]["DimensionDescriptors"].values():
        for d in descritores:
            campos[d["DataMember"]] = d["ID"]
    for d in item["MetaData"]["MeasureDescriptors"]:
        campos[d["DataMember"]] = d["ID"]
    for campo in ("DatatNL", "NomePolitico", "DescricaoNL", "ValorNL"):
        if campo not in campos:
            raise ValueError(f"PA: campo {campo} sumiu da grade do dashboard")

    armazenamento = item["DataStorageDTO"]
    mapas = armazenamento["EncodeMaps"]
    somas, linhas, excluidas = {}, 0, 0
    for fatia in armazenamento["Slices"]:
        pos = {id_: i for i, id_ in enumerate(fatia["KeyIds"])}
        i_data = pos[campos["DatatNL"]]
        i_nome = pos[campos["NomePolitico"]]
        i_desc = pos[campos["DescricaoNL"]]
        chave_valor = str(fatia["ValueIds"][campos["ValorNL"]])
        for chave, valores in fatia["Data"].items():
            idx = [int(x) for x in chave.strip("[]").split(",")]
            ano = int(mapas[campos["DatatNL"]][idx[i_data]][:4])
            if ano not in ANOS:
                continue
            descricao = mapas[campos["DescricaoNL"]][idx[i_desc]] or ""
            if EXCLUIR.search(descricao):
                excluidas += 1
                continue
            nome = (mapas[campos["NomePolitico"]][idx[i_nome]] or "").strip()
            if not nome:
                continue
            linhas += 1
            somas.setdefault(nome, {})
            somas[nome][str(ano)] = (somas[nome].get(str(ano), 0)
                                     + float(valores.get(chave_valor) or 0))
    if linhas < 1000:
        raise ValueError(f"PA: só {linhas} liquidações em {ANOS}, fora do esperado")
    if excluidas > 20:
        raise ValueError(f"PA: {excluidas} NLs excluídas por descrição, revisar critério")
    for ano in ANOS:
        if sum(v.get(str(ano), 0) for v in somas.values()) <= 0:
            raise ValueError(f"PA: ano {ano} sem liquidações")
    return _montar(
        "PA", "Assembleia Legislativa do Pará",
        "Verba indenizatória + auxílio-transporte (valor bruto liquidado, com retenções)",
        "Transparência da Alepa (alepa.pa.gov.br) — dashboard de "
        "liquidações (NL) por deputado",
        somas, 35, 60,
        "https://www.alepa.pa.gov.br/Transparencia/Page/VerbaIndenizatoria")


if __name__ == "__main__":
    import statistics
    import time
    inicio = time.time()
    resultado = coletar_pa()
    with open("/tmp/pa.json", "w") as f:
        json.dump(resultado, f, ensure_ascii=False, indent=1)
    totais = [d["verba_total"] for d in resultado["deputados"]]
    print(f"PA: {len(totais)} deputados, típico (mediana do mandato) "
          f"R$ {statistics.median(totais):,.2f}, "
          f"{time.time() - inicio:.0f}s -> /tmp/pa.json")
    for d in resultado["deputados"]:
        print(d["nome"], d["verba_ano"], d["verba_total"])
