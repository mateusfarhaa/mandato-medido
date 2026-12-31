#!/usr/bin/env python3
"""Gasto por vereador de São Paulo (capital) — Auxílio-Encargos Gerais.

Fonte oficial: Câmara Municipal de São Paulo, API nota a nota
POST sisgvconsulta.saopaulo.sp.leg.br/ws/Servicos.asmx/ObterDebitoVereadorJSON
(corpo form-encoded ano/mes). Cada item é um débito contra a verba do
vereador, incluindo itens intermediados pela Casa (veículo, correios,
reprografia). Folha do gabinete em SP só publica lotação, sem valor:
o custo por vereador sai parcial declarado (subsídio da lei + verba).

Cache mensal em /tmp (SP_CACHE): mês fechado não rebusca; mês corrente
e anterior sempre rebuscam. A API/proxy truncam a resposta com frequência
(IncompleteRead) — retry insistente com validação do JSON resolve.
"""
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from comum import agora, gravar_atomico  # noqa: E402

URL = ("https://sisgvconsulta.saopaulo.sp.leg.br/ws/"
       "Servicos.asmx/ObterDebitoVereadorJSON")
FONTE = ("Câmara Municipal de São Paulo — Auxílio-Encargos Gerais de "
         "Gabinete, débitos nota a nota (sisgvconsulta)")
PAGINA_TETO = "https://www.saopaulo.sp.leg.br/transparencia/custos-de-mandato/"
ANOS = [2023, 2024, 2025, 2026]
# Teto anual oficial conhecido (página de custos de mandato da CMSP).
# Ano sem teto confirmado fica null — nunca estimar.
TETO_ANO = {2025: 416475.00, 2026: 432225.00}
SUBSIDIO = {
    "valor_mensal": 26080.98,
    "desde": "2025-02",
    "referencia": "Resolução CMSP 10/2024",
    "nota": "valor da lei; remuneração individual fica atrás de tela de CPF",
}
CACHE = Path(os.environ.get("SP_CACHE", "/tmp/sp-cache"))


def baixar_mes(ano, mes, tentativas=40):
    """POST do mês com retry: a resposta trunca no meio com frequência."""
    corpo = urllib.parse.urlencode({"ano": ano, "mes": mes}).encode()
    erro = None
    for i in range(tentativas):
        try:
            req = urllib.request.Request(
                URL, data=corpo,
                headers={"User-Agent": "MandatoMedido/1.0 (observabilidade publica)",
                         "Content-Type": "application/x-www-form-urlencoded"})
            with urllib.request.urlopen(req, timeout=90) as r:
                itens = json.loads(r.read())
            if not isinstance(itens, list):
                raise ValueError(f"resposta não é lista: {type(itens)}")
            return itens
        except Exception as e:  # truncagem, rede, 5xx: janela ruim passa
            erro = e
            if i < tentativas - 1:
                time.sleep(min(5, 1 + i))
    raise RuntimeError(f"{ano}-{mes:02d}: {erro}")


def mes_cache(ano, mes, rebuscar):
    CACHE.mkdir(parents=True, exist_ok=True)
    arq = CACHE / f"{ano}-{mes:02d}.json"
    if arq.exists() and not rebuscar:
        return json.loads(arq.read_text(encoding="utf-8")), True
    itens = baixar_mes(ano, mes)
    tmp = arq.with_suffix(".tmp")
    tmp.write_text(json.dumps(itens, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, arq)
    return itens, False


def main():
    hoje = datetime.now(timezone.utc)
    # mês corrente e anterior podem ganhar débito retroativo: rebuscar
    recentes = {(hoje.year, hoje.month)}
    ano_ant, mes_ant = (hoje.year, hoje.month - 1) if hoje.month > 1 \
        else (hoje.year - 1, 12)
    recentes.add((ano_ant, mes_ant))

    vereadores = {}
    meses = {}
    jobs = [(a, m) for a in ANOS for m in range(1, 13)
            if (a, m) <= (hoje.year, hoje.month)]
    for ano in ANOS:
        for mes in range(1, 13):
            if (ano, mes) > (hoje.year, hoje.month):
                meses[f"{ano}-{mes:02d}"] = {"estado": "futuro"}
    total_jobs = len(jobs)
    feitos = 0
    # meses em paralelo: a truncagem é por requisição, retry de um
    # não precisa travar os outros
    with ThreadPoolExecutor(max_workers=6) as ex:
        resultados = list(ex.map(
            lambda am: (am, *mes_cache(am[0], am[1], am in recentes)), jobs))
    for (ano, mes), itens, do_cache in resultados:
        if True:
            feitos += 1
            # mês vazio em período fechado não é zero provado: declarar
            meses[f"{ano}-{mes:02d}"] = {
                "estado": "ok" if itens else "vazio_sem_prova",
                "itens": len(itens),
            }
            print(f"SP {ano}-{mes:02d}: {len(itens)} itens"
                  f"{' (cache)' if do_cache else ''} "
                  f"[{feitos}/{total_jobs}]", flush=True)
            for it in itens:
                nome = (it.get("VEREADOR") or "").strip()
                valor = it.get("VALOR")
                if not nome or not isinstance(valor, (int, float)):
                    raise ValueError(f"item sem vereador/valor: {it!r:.200}")
                if it.get("ANO") != ano or it.get("MES") != mes:
                    raise ValueError(f"item fora do mês pedido: {it!r:.200}")
                v = vereadores.setdefault(nome, {
                    "nome_api": nome, "verba_ano": defaultdict(float),
                    "verba_mes": defaultdict(float),
                    "categorias_ano": defaultdict(lambda: defaultdict(float)),
                    "itens_ano": defaultdict(int)})
                v["verba_ano"][str(ano)] += valor
                v["verba_mes"][f"{ano}-{mes:02d}"] += valor
                v["categorias_ano"][str(ano)][it.get("DESPESA") or "?"] += valor
                v["itens_ano"][str(ano)] += 1

    avisos = []
    lista = []
    for v in vereadores.values():
        verba_ano = {a: round(x, 2) for a, x in sorted(v["verba_ano"].items())}
        for ano, total in verba_ano.items():
            teto = TETO_ANO.get(int(ano))
            if teto and total > teto + 0.01:
                avisos.append(f"{v['nome_api']} {ano}: R$ {total:,.2f} "
                              f"acima do teto R$ {teto:,.2f}")
        lista.append({
            "nome_api": v["nome_api"],
            "verba_ano": verba_ano,
            "verba_mes": {m: round(x, 2)
                          for m, x in sorted(v["verba_mes"].items())},
            "categorias_ano": {
                a: {c: round(x, 2) for c, x in
                    sorted(cats.items(), key=lambda kv: -kv[1])}
                for a, cats in sorted(v["categorias_ano"].items())},
            "itens_ano": dict(sorted(v["itens_ano"].items())),
        })
    lista.sort(key=lambda v: -v["verba_ano"].get("2025", 0))

    vazios = [m for m, e in meses.items() if e["estado"] == "vazio_sem_prova"]
    if vazios:
        avisos.append(f"meses vazios sem prova de zero: {vazios}")
    saida = {
        "cidade": "São Paulo", "uf": "SP", "cod_ibge": "3550308",
        "fonte": FONTE, "fonte_url": URL, "pagina_teto": PAGINA_TETO,
        "coletado_em": agora(),
        "metrica": "Auxílio-Encargos Gerais de Gabinete: débitos nota a "
                   "nota contra a verba, incluindo itens intermediados "
                   "pela Casa. Equipe do gabinete sem valor público "
                   "(só lotação) — custo parcial declarado.",
        "teto_ano": {str(a): TETO_ANO.get(a) for a in ANOS},
        "subsidio_vereador": SUBSIDIO,
        "meses": meses,
        "avisos": avisos,
        "vereadores": lista,
    }
    destino = Path(__file__).parent / "dados" / "municipal_gasto_sp.json"
    gravar_atomico(destino, saida)
    for ano in ANOS:
        tot = sum(v["verba_ano"].get(str(ano), 0) for v in lista)
        n = sum(1 for v in lista if str(ano) in v["verba_ano"])
        print(f"SP {ano}: {n} vereadores, total R$ {tot:,.2f}")
    print(f"gravado {destino} ({destino.stat().st_size/1024:.0f} KB), "
          f"{len(lista)} vereadores, avisos: {avisos or 'nenhum'}")


if __name__ == "__main__":
    main()
