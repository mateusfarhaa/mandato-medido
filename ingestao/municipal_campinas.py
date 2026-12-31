#!/usr/bin/env python3
"""Gasto por vereador de Campinas/SP — Câmara Municipal (fonte oficial).

Desenho de Campinas (≠ SP capital): sem verba indenizatória ampla.
Custo honesto por vereador = subsídio (remuneração nominal oficial)
+ folha do gabinete (valor real por gabinete/mês)
+ cotas em espécie COM valor (combustível, material de escritório)
+ viagens/hospedagens de parlamentares quando houver.
Reprografia e correspondência só publicam quantidade — entram
declaradas como sem valor, nunca estimadas.

API: https://transparencia.campinas.sp.leg.br/api/v1/...
Gera ingestao/dados/municipal_gasto_campinas.json
"""
import json
import os
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from comum import agora, baixar, gravar_atomico, valor_br  # noqa: E402

BASE = "https://transparencia.campinas.sp.leg.br/api/v1"
DESP = f"{BASE}/despesas-parlamentares-e-administrativas"
RH = f"{BASE}/recursos-humanos"
ANOS = [2023, 2024, 2025, 2026]
CACHE = Path(os.environ.get("CAMPINAS_CACHE", "/tmp/campinas-cache"))
SAIDA = Path(__file__).parent / "dados" / "municipal_gasto_campinas.json"
# Teto mensal da folha do gabinete: 2025 topo = R$ 46.687,50 x 12
# (prova 31/12/2026). Em 2026 o topo mensal observado subiu para
# R$ 79.267,75 (4 cargos/gabinete desde fev/2026) — valor observado
# na fonte, não conferido em lei; declarar assim na tela.
TETO_GABINETE_MES = {2023: 46687.50, 2024: 46687.50, 2025: 46687.50,
                     2026: 79267.75}


def buscar(url, nome_cache):
    """GET JSON com cache em disco (retomável) e retry do comum.baixar."""
    CACHE.mkdir(parents=True, exist_ok=True)
    arq = CACHE / nome_cache
    if arq.exists() and arq.stat().st_size > 2:
        return json.loads(arq.read_text(encoding="utf-8"))
    dados = json.loads(baixar(url, headers={"User-Agent": "Mozilla/5.0"}))
    arq.write_text(json.dumps(dados, ensure_ascii=False), encoding="utf-8")
    return dados


def linhas(dados):
    return dados.get("results", dados) if isinstance(dados, dict) else dados


def main():
    vereadores = {}  # id -> registro

    def reg(v):
        r = vereadores.setdefault(v["id"], {
            "id": v["id"], "nome": v["nome"], "ativo": v.get("ativo"),
            "slug": v.get("slug"), "id_sapl": v.get("idSAPL"),
            "folha_gabinete": {}, "cotas_com_valor": {},
            "cotas_sem_valor": {}, "viagens": {},
        })
        return r

    # 1) Folha do gabinete por ano (vereador x cargo x mês)
    for ano in ANOS:
        rows = linhas(buscar(
            f"{RH}/despesas-com-funcionarios-por-gabinete/?ano={ano}",
            f"folha-{ano}.json"))
        por_vereador = defaultdict(lambda: {"total": 0.0, "meses": set(),
                                            "cargos": defaultdict(float)})
        for x in rows:
            v = x["vereador"]
            reg(v)
            mes = int(x["data_referencia"][5:7])
            valor = valor_br(x["total_mes"])
            if valor < 0:
                raise ValueError(f"folha negativa {v['nome']} {ano}-{mes}")
            p = por_vereador[v["id"]]
            p["total"] += valor
            p["meses"].add(mes)
            p["cargos"][x["cargo"]["nome"]] += valor
        for vid, p in por_vereador.items():
            vereadores[vid]["folha_gabinete"][str(ano)] = {
                "total": round(p["total"], 2),
                "meses": sorted(p["meses"]),
                "por_cargo": {k: round(v, 2)
                              for k, v in sorted(p["cargos"].items())},
            }
        print(f"folha {ano}: {len(rows)} registros, "
              f"{len(por_vereador)} gabinetes", flush=True)

    # 2) Cotas em espécie
    cotas = [
        ("combustivel", "despesas-com-combustivel-por-vereador", True),
        ("material_escritorio",
         "despesas-com-material-de-escritorio-por-vereador", True),
        ("reprografia", "despesas-com-reprografia-por-vereador", False),
        ("correspondencia", "despesas-com-correspondencia-por-vereador",
         False),
    ]
    for nome, slug, tem_valor in cotas:
        for ano in ANOS:
            rows = linhas(buscar(
                f"{DESP}/{slug}/filtro-por-vereador-ano/?ano={ano}",
                f"{nome}-{ano}.json"))
            por_vereador = defaultdict(lambda: {"total": 0.0, "qtd": 0,
                                                "itens": 0})
            for x in rows:
                reg(x["vereador"])
                p = por_vereador[x["vereador"]["id"]]
                p["itens"] += 1
                if tem_valor:
                    p["total"] += valor_br(x.get("custo_total"))
                else:
                    p["qtd"] += x.get("quantidade") or 0
            destino = "cotas_com_valor" if tem_valor else "cotas_sem_valor"
            for vid, p in por_vereador.items():
                vereadores[vid][destino].setdefault(nome, {})[str(ano)] = (
                    {"total": round(p["total"], 2), "itens": p["itens"]}
                    if tem_valor else
                    {"quantidade": p["qtd"], "itens": p["itens"],
                     "sem_valor_publicado": True})
            print(f"cota {nome} {ano}: {len(rows)} registros", flush=True)

    # 3) Viagens/hospedagens de parlamentares
    for ano in ANOS:
        try:
            rows = linhas(buscar(
                f"{DESP}/hospedagens-e-viagens-parlamentares/por-ano/"
                f"?ano={ano}", f"viagens-{ano}.json"))
        except Exception as e:  # ano sem dado não derruba a coleta
            print(f"viagens {ano}: indisponível ({e})", flush=True)
            continue
        por_vereador = defaultdict(lambda: {"passagens": 0.0,
                                            "hospedagem": 0.0, "itens": 0})
        for x in rows:
            reg(x["vereador"])
            p = por_vereador[x["vereador"]["id"]]
            p["passagens"] += valor_br(x.get("valor_passagens"))
            p["hospedagem"] += valor_br(x.get("valor_hospedagem"))
            p["itens"] += 1
        for vid, p in por_vereador.items():
            vereadores[vid]["viagens"][str(ano)] = {
                "passagens": round(p["passagens"], 2),
                "hospedagem": round(p["hospedagem"], 2),
                "total": round(p["passagens"] + p["hospedagem"], 2),
                "itens": p["itens"]}
        print(f"viagens {ano}: {len(rows)} registros", flush=True)

    # 4) Subsídio nominal: mês mais recente com vereadores na folha.
    #    Sem cache: é o dado "vigente", sempre buscar fresco.
    hoje = date.today()
    subsidio = None
    for recuo in range(0, 18):
        ano = hoje.year + (hoje.month - 1 - recuo) // 12
        mes = (hoje.month - 1 - recuo) % 12 + 1
        rows = linhas(json.loads(baixar(
            f"{RH}/remuneracao-de-servidores/?ano={ano}&mes={mes}"
            f"&matricula=", headers={"User-Agent": "Mozilla/5.0"})))
        vers = [x for x in rows
                if x.get("des_grupo", "").startswith("VEREADORES")]
        if vers:
            subsidio = {"ano": ano, "mes": mes, "vereadores": [
                {"nome": x["nome_servidor"].title(),
                 "cargo": x["nome_cargo"].split(" /")[0].title(),
                 "grupo": x["des_grupo"],
                 "bruto": valor_br(x["bruto"]),
                 "liquido": valor_br(x["remuneracao_liquida"])}
                for x in sorted(vers, key=lambda x: x["nome_servidor"])]}
            print(f"subsídio: {len(vers)} vereadores em {mes}/{ano}",
                  flush=True)
            break
    if not subsidio:
        raise ValueError("remuneração nominal sem vereadores em 18 meses")

    # Travas de sanidade
    ativos = [v for v in vereadores.values() if v["ativo"]]
    if len(ativos) < 33:
        raise ValueError(f"só {len(ativos)} vereadores ativos (esperado ≥33)")
    for v in vereadores.values():
        for ano, f in v["folha_gabinete"].items():
            teto_ano = TETO_GABINETE_MES[int(ano)] * len(f["meses"]) * 1.02
            if f["total"] > teto_ano:
                print(f"ALERTA folha acima do teto: {v['nome']} {ano} "
                      f"R$ {f['total']:,.2f} > R$ {teto_ano:,.2f}",
                      flush=True)
    brutos = {x["bruto"] for x in subsidio["vereadores"]
              if x["grupo"] == "VEREADORES"}
    print(f"subsídio bruto vigente (valores distintos): {sorted(brutos)}",
          flush=True)

    saida = {
        "cidade": "Campinas", "uf": "SP", "cod_ibge": "3509502",
        "coletado_em": agora(),
        "fonte": "Câmara Municipal de Campinas — Portal da Transparência "
                 "(transparencia.campinas.sp.leg.br), API oficial",
        "desenho": "Sem verba indenizatória ampla: custo por vereador = "
                   "subsídio (remuneração nominal) + folha do gabinete "
                   "(valor real) + cotas em espécie com valor "
                   "(combustível/material) + viagens. Reprografia e "
                   "correspondência só têm quantidade publicada, sem "
                   "valor — declaradas, nunca estimadas. Não comparável "
                   "a SP capital sem declarar o desenho.",
        "tetos": {"folha_gabinete_mes": {str(k): v for k, v in
                            TETO_GABINETE_MES.items()}},
        "subsidio_nominal": subsidio,
        "vereadores": sorted(vereadores.values(),
                             key=lambda v: v["nome"]),
    }
    gravar_atomico(SAIDA, saida)
    print(f"gravado {SAIDA}: {len(vereadores)} vereadores "
          f"({len(ativos)} ativos), "
          f"{SAIDA.stat().st_size / 1024:.0f} KB", flush=True)


if __name__ == "__main__":
    main()
