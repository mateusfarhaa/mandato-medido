#!/usr/bin/env python3
"""
Fundo eleitoral (FEFC) por deputado — eleição de 2022 (a que elegeu a
legislatura 57), a partir da prestação de contas oficial do TSE.

Roda de vez em quando (o arquivo de receitas tem ~466 MB), não na coleta
diária: gera dados/fundo_eleitoral.json, que a coleta diária apenas lê.

Fontes oficiais:
- TSE, consulta de candidatos 2022 (quem concorreu a deputado federal)
- TSE, prestação de contas eleitorais 2022, receitas de candidatos
  (DS_FONTE_RECEITA = 'FUNDO ESPECIAL' é o fundo eleitoral/FEFC)

Casamento deputado (Câmara) x candidato (TSE): nome parlamentar contra
nome de urna/nome completo/social, dentro da mesma UF. Só aceita
casamento único (desempatando por eleito/suplente e partido); o resto
fica de fora e aparece como "não localizado" — nunca chutamos.
"""
import csv
import io
import json
import re
import sys
import unicodedata
import urllib.request
import zipfile
from pathlib import Path

def urls(ano):
    base = "https://cdn.tse.jus.br/estatistica/sead/odsele/"
    return (f"{base}consulta_cand/consulta_cand_{ano}.zip",
            f"{base}prestacao_contas/"
            f"prestacao_de_contas_eleitorais_candidatos_{ano}.zip")
PARAR = {"DE", "DA", "DO", "DAS", "DOS", "E"}


def tokens(nome: str) -> frozenset:
    texto = unicodedata.normalize("NFKD", nome or "")
    texto = texto.encode("ascii", "ignore").decode().upper()
    return frozenset(re.sub(r"[^A-Z0-9 ]", " ", texto).split()) - PARAR


def baixar(url: str, destino: Path) -> Path:
    if not destino.exists():
        print(f"baixando {url}")
        urllib.request.urlretrieve(url, destino)
    return destino


def candidatos_federais(zip_path: Path) -> dict:
    """UF -> lista de candidatos a deputado federal em 2022."""
    por_uf: dict[str, list] = {}
    with zipfile.ZipFile(zip_path) as z:
        for nome in z.namelist():
            if not nome.endswith(".csv") or nome.endswith("_BR.csv"):
                continue
            with z.open(nome) as f:
                leitor = csv.DictReader(
                    io.TextIOWrapper(f, encoding="latin-1"), delimiter=";")
                for linha in leitor:
                    if linha["DS_CARGO"] != "DEPUTADO FEDERAL":
                        continue
                    por_uf.setdefault(linha["SG_UF"], []).append({
                        "sq": linha["SQ_CANDIDATO"],
                        "nomes": [tokens(linha[c]) for c in (
                            "NM_URNA_CANDIDATO", "NM_CANDIDATO",
                            "NM_SOCIAL_CANDIDATO")],
                        "partido": linha["SG_PARTIDO"],
                        "situacao": linha["DS_SIT_TOT_TURNO"].upper(),
                    })
    return por_uf


def casar(deputado: dict, candidatos: list):
    alvo = tokens(deputado["nome"])
    if not alvo:
        return None
    # o arquivo do TSE repete linhas; um candidato por SQ
    candidatos = list({c["sq"]: c for c in candidatos}.values())
    exatos = [c for c in candidatos if alvo in c["nomes"]]
    achados = exatos or [c for c in candidatos
                         if any(alvo <= n for n in c["nomes"])]
    if len(achados) > 1:
        eleitos = [c for c in achados
                   if "ELEITO" in c["situacao"] or "SUPLENTE" in c["situacao"]]
        if eleitos:
            achados = eleitos
    if len(achados) > 1:
        mesmo_partido = [c for c in achados
                         if c["partido"] == deputado.get("partido")]
        if mesmo_partido:
            achados = mesmo_partido
    return achados[0]["sq"] if len(achados) == 1 else None


def receitas_por_candidato(zip_path: Path, sqs: set) -> dict:
    """Soma FEFC, fundo partidário e total de campanha por SQ_CANDIDATO."""
    somas = {sq: {"fundo_eleitoral": 0.0, "fundo_partidario": 0.0,
                  "total_campanha": 0.0} for sq in sqs}
    with zipfile.ZipFile(zip_path) as z:
        for nome in z.namelist():
            if not (nome.startswith("receitas_candidatos_")
                    and nome.endswith(".csv")
                    and "doador" not in nome
                    and not nome.endswith(("_BRASIL.csv", "_BR.csv"))):
                continue
            with z.open(nome) as f:
                leitor = csv.DictReader(
                    io.TextIOWrapper(f, encoding="latin-1"), delimiter=";")
                for linha in leitor:
                    soma = somas.get(linha["SQ_CANDIDATO"])
                    if soma is None:
                        continue
                    valor = float(linha["VR_RECEITA"].replace(".", "")
                                  .replace(",", ".") or 0)
                    soma["total_campanha"] += valor
                    if linha["DS_FONTE_RECEITA"] == "FUNDO ESPECIAL":
                        soma["fundo_eleitoral"] += valor
                    elif linha["DS_FONTE_RECEITA"] == "FUNDO PARTIDARIO":
                        soma["fundo_partidario"] += valor
    return somas


def main() -> int:
    ano = int(sys.argv[sys.argv.index("--ano") + 1]) if "--ano" in sys.argv else 2022
    url_cand, url_rec = urls(ano)
    base = Path(__file__).parent
    dados = base / "dados"
    deputados = json.loads((dados / "deputados.json").read_text("utf-8")) \
        if (dados / "deputados.json").exists() else None
    if deputados is None:
        print("rode a coleta antes (falta dados/deputados.json)")
        return 1
    cache = Path("/tmp")
    cand_zip = baixar(url_cand, cache / f"consulta_cand_{ano}.zip")
    rec_zip = baixar(url_rec, cache / f"prestacao_de_contas_eleitorais_candidatos_{ano}.zip")

    por_uf = candidatos_federais(cand_zip)
    casamento = {}
    for dep in deputados:
        sq = casar(dep, por_uf.get(dep["uf"], []))
        if sq:
            casamento[str(dep["id"])] = sq
    print(f"casados: {len(casamento)} de {len(deputados)} deputados")

    somas = receitas_por_candidato(rec_zip, set(casamento.values()))
    saida = {}
    for dep_id, sq in casamento.items():
        s = somas[sq]
        saida[dep_id] = {
            "eleicao": ano,
            "fundo_eleitoral": round(s["fundo_eleitoral"], 2),
            "fundo_partidario": round(s["fundo_partidario"], 2),
            "total_campanha": round(s["total_campanha"], 2),
            "fonte_oficial": url_rec,
        }
    (dados / ("fundo_eleitoral.json" if ano == 2022 else f"fundo_eleitoral_{ano}.json")).write_text(
        json.dumps(saida, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"gravado dados/fundo_eleitoral.json com {len(saida)} deputados")
    return 0


if __name__ == "__main__":
    sys.exit(main())
