#!/usr/bin/env python3
"""Coleta deputados estaduais, estado a estado, só de fonte oficial.

MG: API de Dados Abertos da ALMG (JSON).
SP: arquivos XML de Dados Abertos da Alesp.
Estado que falhar ou vier fora do esperado fica de fora do arquivo
(o site mostra "ainda não ligado"), nunca entra dado duvidoso.
Uso: python3 estadual.py [--estados MG SP]
"""
import argparse, json, sys, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
import xml.etree.ElementTree as ET
from pathlib import Path

UA = {"User-Agent": "MandatoMedido/1.0 (observabilidade publica)"}
ANOS = [2023, 2024, 2025, 2026]

def baixar(url, tentativas=4):
    erro = None
    for i in range(tentativas):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read()
        except Exception as e:
            erro = e; time.sleep(2 * (i + 1))
    raise erro

# ---------------- MG ----------------
def coletar_mg():
    base = "https://dadosabertos.almg.gov.br/api/v2"
    dados = json.loads(baixar(f"{base}/legislaturas/20/deputados/em_exercicio?formato=json"))
    lista = dados["listaDeputado"]
    if not (60 <= len(lista) <= 90):
        raise ValueError(f"MG: {len(lista)} deputados, fora do esperado")
    deputados = []
    def coletar_um(d):
        verba_ano = {}
        datas = json.loads(baixar(
            f"{base}/prestacao_contas/verbas_indenizatorias/deputados/{d['id']}/datas?formato=json"))
        meses = sorted({x["dataReferencia"][:7] for x in datas.get("listaFechamentoVerba", [])
                        if int(x["dataReferencia"][:4]) in ANOS})
        for ym in meses:
            ano, mes = ym.split("-")
            itens = json.loads(baixar(
                f"{base}/prestacao_contas/verbas_indenizatorias/deputados/{d['id']}/{ano}/{int(mes)}?formato=json"))
            total = sum(float(i.get("valor") or 0) for i in itens.get("list", []))
            verba_ano[ano] = round(verba_ano.get(ano, 0) + total, 2)
        dep = {"id": d["id"], "nome": d["nome"], "partido": d.get("partido"),
               "verba_ano": verba_ano,
               "verba_total": round(sum(verba_ano.values()), 2),
               "fonte": f"https://www.almg.gov.br/deputados/{d['id']}"}
        print(f"MG {d['nome']}: R$ {dep['verba_total']:,.2f}", flush=True)
        return dep
    with ThreadPoolExecutor(max_workers=8) as ex:
        deputados = list(ex.map(coletar_um, lista))
    return {"uf": "MG", "casa": "Assembleia Legislativa de Minas Gerais",
            "rotulo_verba": "Verba indenizatória (reembolsos)",
            "fonte": "API de Dados Abertos da ALMG (dadosabertos.almg.gov.br)",
            "deputados": deputados}

# ---------------- SP ----------------
def _texto(el, *nomes):
    for nome in nomes:
        filho = el.find(nome)
        if filho is not None and filho.text and filho.text.strip():
            return filho.text.strip()
    return None

def coletar_sp():
    raiz = ET.fromstring(baixar(
        "https://www.al.sp.gov.br/repositorioDados/deputados/deputados.xml"))
    deputados = {}
    for el in raiz.iter():
        nome = _texto(el, "NomeParlamentar", "nomeParlamentar", "Nome", "nome")
        if not nome:
            continue
        id_dep = _texto(el, "IdDeputado", "idDeputado", "Codigo", "codigo", "Id", "id")
        partido = _texto(el, "Partido", "partido", "SiglaPartido", "siglaPartido")
        if id_dep and partido:
            deputados[id_dep] = {"id": id_dep, "nome": nome, "partido": partido,
                                 "verba_ano": {}, "verba_total": 0.0,
                                 "fonte": "https://www.al.sp.gov.br/deputado/lista/"}
    if not (80 <= len(deputados) <= 110):
        raise ValueError(f"SP: {len(deputados)} deputados, fora do esperado")
    raiz = ET.fromstring(baixar(
        "https://www.al.sp.gov.br/repositorioDados/deputados/despesas_gabinetes.xml"))
    for el in raiz.iter():
        id_dep = _texto(el, "IdDeputado", "idDeputado", "Deputado", "deputado")
        ano = _texto(el, "Ano", "ano")
        valor = _texto(el, "Valor", "valor", "ValorDespesa", "valorDespesa")
        if id_dep in deputados and ano and ano.isdigit() and int(ano) in ANOS and valor:
            try:
                v = float(valor.replace(".", "").replace(",", ".")
                          if "," in valor else valor)
            except ValueError:
                continue
            dep = deputados[id_dep]
            dep["verba_ano"][ano] = round(dep["verba_ano"].get(ano, 0) + v, 2)
            dep["verba_total"] = round(dep["verba_total"] + v, 2)
    if sum(d["verba_total"] for d in deputados.values()) <= 0:
        raise ValueError("SP: despesas vieram zeradas")
    return {"uf": "SP", "casa": "Assembleia Legislativa de São Paulo",
            "rotulo_verba": "Despesas de gabinete reembolsadas",
            "fonte": "Dados Abertos da Alesp (al.sp.gov.br)",
            "deputados": sorted(deputados.values(), key=lambda d: d["nome"])}

COLETORES = {"MG": coletar_mg, "SP": coletar_sp}

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--estados", nargs="*", default=list(COLETORES))
    args = ap.parse_args()
    saida = Path(__file__).parent / "dados" / "estadual.json"
    atual = json.loads(saida.read_text()) if saida.exists() else {}
    for uf in args.estados:
        try:
            atual[uf] = COLETORES[uf]()
            print(f"{uf}: {len(atual[uf]['deputados'])} deputados OK")
        except Exception as e:
            print(f"{uf}: FALHOU ({e}) — mantém o que já tinha", file=sys.stderr)
    saida.parent.mkdir(parents=True, exist_ok=True)
    saida.write_text(json.dumps(atual, ensure_ascii=False, separators=(",", ":")))
    print("gravado", saida)

if __name__ == "__main__":
    main()
