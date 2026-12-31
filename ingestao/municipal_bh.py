#!/usr/bin/env python3
"""Gasto por vereador de Belo Horizonte/MG — CMBH (fonte oficial).

Desenho de BH: sem verba indenizatória (extinta em 2015, Resolução
2076/2015). As necessidades do mandato são atendidas direto pela
Câmara; o que se publica por vereador é o CUSTEIO PARLAMENTAR
(escritório, informática, gráfica, divulgação, carimbos, copa,
postais, telefonia), mês a mês, só de quem teve despesa lançada.

Limite honesto (validado em 31/12/2026): a página do custeio não
declara o que a ausência significa. Quem não aparece no mês pode
não ter gasto OU a despesa não ter sido lançada/publicada — a
fonte não distingue. Por isso o JSON guarda meses_listados e o
total é "soma do publicado", nunca total fechado do ano, e
ausência nunca vira zero.

Folha do gabinete com valor: NÃO há rota baixável. A relação
nominal em CSV traz só nomes; a consulta à remuneração é
individual e atrás de captcha (/extras/remuneracao). Sem folha
por gabinete, custo por vereador = subsídio + custeio publicado,
parcial declarado.

Prefeito: subsídio na folha nominal do CKAN da PBH, que bloqueia
IP estrangeiro (coleta só de IP brasileiro) — campo declarado
como não coletado daqui, com o valor da prova de 31/12/2026.

Fonte custeio: POST cmbh.mg.gov.br/sites/all/modules/
execucao_orcamentaria_custeio/pesquisar.php (data=MM/AAAA)
Gera ingestao/dados/municipal_gasto_bh.json
"""
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from comum import agora, gravar_atomico, valor_br  # noqa: E402

BASE = "https://www.cmbh.mg.gov.br"
CUSTEIO = (f"{BASE}/sites/all/modules/execucao_orcamentaria_custeio"
           "/pesquisar.php")
ANOS = [2023, 2024, 2025, 2026]
CACHE = Path(os.environ.get("BH_CACHE", "/tmp/bh-cache"))
SAIDA = Path(__file__).parent / "dados" / "municipal_gasto_bh.json"

LINHA = re.compile(
    r'<td data-title="Despesa"[^>]*>([^<]+)</td>.*?'
    r'data-codvereador="([0-9a-f]+)".*?'
    r'<td data-title="Valor"[^>]*>R\$([\d.,]+)</td>', re.S)


def buscar_mes(ano, mes):
    """POST do custeio com cache; servidor derruba conexão, retry."""
    CACHE.mkdir(parents=True, exist_ok=True)
    arq = CACHE / f"custeio-{ano}-{mes:02d}.html"
    if arq.exists() and arq.stat().st_size > 200:
        return arq.read_text(encoding="utf-8")
    dados = urllib.parse.urlencode({"data": f"{mes:02d}/{ano}"}).encode()
    ultimo = None
    for tentativa in range(8):
        try:
            req = urllib.request.Request(
                CUSTEIO, data=dados,
                headers={"User-Agent": "Mozilla/5.0"})
            html = urllib.request.urlopen(req, timeout=30).read() \
                .decode("utf-8", "replace")
            if ("Resultados da pesquisa" in html
                    or "Não retornou resultados" in html):
                arq.write_text(html, encoding="utf-8")
                return html
            ultimo = ValueError("resposta sem tabela de custeio")
        except Exception as e:  # conexão derrubada é rotina na CMBH
            ultimo = e
        time.sleep(2 * (tentativa + 1))
    raise ValueError(f"custeio {mes:02d}/{ano} falhou: {ultimo}")


def main():
    # Servidor lento/instável: meses em paralelo, cache retomável.
    with ThreadPoolExecutor(max_workers=6) as ex:
        list(ex.map(lambda am: buscar_mes(*am),
                    [(a, m) for a in ANOS for m in range(1, 13)]))
    vereadores = {}
    cobertura = {}
    for ano in ANOS:
        meses_ok = 0
        listados_mes = []
        for mes in range(1, 13):
            html = buscar_mes(ano, mes)
            linhas = LINHA.findall(html)
            if not linhas:
                print(f"custeio {mes:02d}/{ano}: sem linhas "
                      f"(mês não publicado?)", flush=True)
                continue
            meses_ok += 1
            listados_mes.append(len(linhas))
            for nome, cod, valor in linhas:
                v = vereadores.setdefault(cod, {
                    "id": cod, "nome": nome.strip(),
                    "custeio_publicado": {}})
                v["nome"] = nome.strip()
                a = v["custeio_publicado"].setdefault(
                    str(ano), {"total_publicado": 0.0, "meses": {}})
                val = valor_br(valor)
                if val < 0:
                    raise ValueError(f"custeio negativo {nome} {ano}-{mes}")
                a["meses"][str(mes)] = round(
                    a["meses"].get(str(mes), 0.0) + val, 2)
                a["total_publicado"] = round(
                    a["total_publicado"] + val, 2)
            print(f"custeio {mes:02d}/{ano}: {len(linhas)} listados",
                  flush=True)
        cobertura[str(ano)] = {
            "meses_com_dado": meses_ok,
            "listados_por_mes": listados_mes,
        }
        if meses_ok < 10:
            raise ValueError(f"{ano}: só {meses_ok} meses com dado")

    for v in vereadores.values():
        for a in v["custeio_publicado"].values():
            a["meses_listados"] = sorted(int(m) for m in a["meses"])

    if len(vereadores) < 41:
        raise ValueError(f"só {len(vereadores)} vereadores no custeio")

    saida = {
        "cidade": "Belo Horizonte", "uf": "MG", "cod_ibge": "3106200",
        "coletado_em": agora(),
        "fonte": "Câmara Municipal de Belo Horizonte — Portal da "
                 "Transparência, Custeio Parlamentar (cmbh.mg.gov.br)",
        "desenho": "Sem verba indenizatória (extinta em 2015). "
                   "Custo por vereador = subsídio + custeio "
                   "parlamentar publicado. Folha do gabinete sem "
                   "valor baixável (relação nominal só tem nomes; "
                   "consulta à remuneração é individual com "
                   "captcha) — custo parcial declarado.",
        "limite_ausencia": "Quem não aparece no mês pode não ter "
                           "gasto ou a despesa não ter sido "
                           "lançada/publicada; a fonte não "
                           "distingue. Total é soma do publicado, "
                           "ausência nunca é zero.",
        "subsidio_vereador": {
            "mensal_bruto": 18402.02,
            "referencia": "Lei Municipal 11.016/2016; página "
                          "oficial Estrutura Remuneratória — "
                          "Vereador da CMBH (conferido 31/12/2026). "
                          "Auxílio-alimentação de R$ 2.374,00 "
                          "citado na prova anterior, não "
                          "reconfirmado nesta coleta.",
        },
        "prefeito": {
            "subsidio": None,
            "nota": "Subsídio do prefeito está na folha nominal do "
                    "CKAN da PBH (prova 31/12/2026: Álvaro Damião "
                    "R$ 34.604,05 em out/2026), mas o CKAN bloqueia "
                    "IP estrangeiro — coleta só de IP brasileiro. "
                    "Não coletado aqui, sem número inventado.",
        },
        "cobertura": cobertura,
        "vereadores": sorted(vereadores.values(),
                             key=lambda v: v["nome"]),
    }
    gravar_atomico(SAIDA, saida)
    print(f"gravado {SAIDA}: {len(vereadores)} vereadores, "
          f"{SAIDA.stat().st_size / 1024:.0f} KB", flush=True)


if __name__ == "__main__":
    main()
