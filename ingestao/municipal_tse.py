#!/usr/bin/env python3
"""
Municipal v0 — parte TSE: quem foi eleito em 2024 (prefeito, vice e
vereadores de todo o Brasil), fundo eleitoral 2024 e bens declarados.

Fontes oficiais (CDN do TSE, sem bloqueio):
- consulta_cand_2024.zip          cadastro de candidaturas / resultado
- bem_candidato_2024.zip          bens declarados na candidatura
- prestacao_de_contas_eleitorais_candidatos_2024.zip
                                  receitas de campanha por candidato

Critério do fundo (mesmo do federal, ingestao/fundo_eleitoral.py):
- fundo_eleitoral  = soma das receitas com DS_FONTE_RECEITA =
                     'FUNDO ESPECIAL' (FEFC, o fundo eleitoral)
- fundo_partidario = DS_FONTE_RECEITA = 'FUNDO PARTIDARIO' (separado)
- total_campanha   = soma de TODAS as receitas (doações, recursos
                     próprios etc. entram só aqui, nunca no fundo)
Linhas idênticas repetidas no arquivo do TSE são contadas uma vez
(mesma proteção do federal). Quem não tem nenhuma receita localizada
fica com sem_receita_localizada=true e valores null — nunca zero
inventado. Idem bens: sem_bens=true quando não há bem no arquivo
(pode ser declaração vazia; não afirmamos patrimônio zero).

Limites declarados:
- É foto da eleição: suplente que assume, cassação e renúncia não
  atualizam. O arquivo já traz eleições suplementares até a data de
  geração; nesses municípios o prefeito/vice mais recente é o titular
  e o anterior vai em prefeito_anterior/vice_anterior. Município sem
  prefeito ou sem vereador eleito no arquivo fica null/vazio e listado
  em meta.excecoes — não preenchemos.
- Bens são os declarados à Justiça Eleitoral na candidatura de 2024,
  resumidos por tipo de bem (quantidade e valor somado).

Cache: consulta_cand e bem_candidato ficam em /tmp (validados por
tamanho contra o servidor). O zip da prestação tem 1,33 GB e não cabe
no /tmp desta máquina (512 MB) nem precisa: lemos só os CSVs de
receitas por UF via HTTP Range, em fluxo, sem baixar despesas nem o
arquivo BRASIL duplicado. Se o zip completo já estiver em /tmp (ex.:
runner com disco maior), ele é usado direto.

Saída: dados/municipal_tse.json
"""
import csv
import io
import json
import struct
import sys
import time
import urllib.request
import zipfile
import zlib
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

BASE = "https://cdn.tse.jus.br/estatistica/sead/odsele/"
URL_CAND = BASE + "consulta_cand/consulta_cand_2024.zip"
URL_BENS = BASE + "bem_candidato/bem_candidato_2024.zip"
URL_REC = BASE + "prestacao_contas/prestacao_de_contas_eleitorais_candidatos_2024.zip"

# Contagens conferidas no arquivo em 2026-12-30; tolerância cobre
# eleições suplementares que o TSE vai acrescentando ao mesmo arquivo.
ESPERADO = {  # cargo -> (esperado, tolerância)
    "PREFEITO": (5574, 60),
    "VICE-PREFEITO": (5574, 60),
    "VEREADOR": (58174, 300),
}
MUNICIPIOS_ESPERADOS = (5568, 10)


def baixar(url: str, destino: Path) -> Path:
    """Cache só vale se o tamanho bate com o servidor (mesmo padrão do
    fundo_eleitoral.py: retificação não fica congelada)."""
    if destino.exists():
        try:
            req = urllib.request.Request(url, method="HEAD")
            with urllib.request.urlopen(req, timeout=60) as r:
                tamanho = int(r.headers.get("Content-Length") or 0)
            if tamanho and tamanho == destino.stat().st_size:
                print(f"cache ok: {destino.name} ({tamanho/1e6:.0f} MB)")
                return destino
            print(f"cache desatualizado ({destino.name}); baixando de novo")
        except Exception as e:
            print(f"não deu pra conferir cache de {destino.name} ({e}); usando o local")
            return destino
    print(f"baixando {url}")
    tmp = destino.with_suffix(destino.suffix + ".tmp")
    urllib.request.urlretrieve(url, tmp)
    tmp.replace(destino)
    return destino


def linhas_csv_zip(zip_path: Path, padrao: str):
    """(nome_do_arquivo, DictReader) por CSV de UF, pulando o BRASIL."""
    with zipfile.ZipFile(zip_path) as z:
        for nome in sorted(z.namelist()):
            if not (nome.startswith(padrao) and nome.endswith(".csv")
                    and not nome.endswith(("_BRASIL.csv", "_BR.csv"))):
                continue
            with z.open(nome) as f:
                yield nome, csv.DictReader(
                    io.TextIOWrapper(f, encoding="latin-1"), delimiter=";")


def eleitos(zip_path: Path) -> list:
    achados = []
    for nome, leitor in linhas_csv_zip(zip_path, "consulta_cand_2024_"):
        n = 0
        for linha in leitor:
            if not linha["DS_SIT_TOT_TURNO"].upper().startswith("ELEITO"):
                continue
            achados.append(linha)
            n += 1
        print(f"  {nome}: {n} eleitos")
    return achados


def bens_por_sq(zip_path: Path, sqs: set) -> dict:
    """sq -> {total, itens: {tipo: [qtd, valor]}} só dos eleitos."""
    bens = {}
    for nome, leitor in linhas_csv_zip(zip_path, "bem_candidato_2024_"):
        n = 0
        for linha in leitor:
            sq = linha["SQ_CANDIDATO"]
            if sq not in sqs:
                continue
            valor = float(linha["VR_BEM_CANDIDATO"].replace(".", "")
                          .replace(",", ".") or 0)
            registro = bens.setdefault(sq, {"total": 0.0, "itens": {}})
            registro["total"] += valor
            item = registro["itens"].setdefault(
                linha["DS_TIPO_BEM_CANDIDATO"], [0, 0.0])
            item[0] += 1
            item[1] += valor
            n += 1
        print(f"  {nome}: {n} bens de eleitos")
    return bens


# --- receitas: leitura em fluxo do zip remoto (HTTP Range) ------------

def _range(url: str, inicio: int, fim: int) -> bytes:
    ultimo = None
    for tentativa in range(4):
        try:
            req = urllib.request.Request(
                url, headers={"Range": f"bytes={inicio}-{fim}"})
            with urllib.request.urlopen(req, timeout=120) as r:
                if r.status != 206:
                    raise RuntimeError(
                        f"servidor não aceitou Range ({r.status})")
                return r.read()
        except Exception as e:  # CDN derruba conexão de vez em quando
            ultimo = e
            time.sleep(2 * (tentativa + 1))
    raise ultimo


def _entradas_receitas(url: str) -> list:
    """Lê o diretório central do zip remoto e lista os CSVs de receitas
    por UF (sem doador_originario, sem BRASIL duplicado)."""
    req = urllib.request.Request(url, method="HEAD")
    with urllib.request.urlopen(req, timeout=60) as r:
        tamanho = int(r.headers["Content-Length"])
    cauda = _range(url, max(0, tamanho - 200_000), tamanho - 1)
    i = cauda.rfind(b"PK\x05\x06")
    if i < 0:
        raise RuntimeError("fim do zip não encontrado (ZIP64?)")
    _, _, _, _, total, cd_tamanho, cd_inicio, _ = struct.unpack(
        "<IHHHHIIH", cauda[i:i + 22])
    cd = _range(url, cd_inicio, cd_inicio + cd_tamanho - 1)
    entradas, pos = [], 0
    for _ in range(total):
        campos = struct.unpack("<IHHHHHHIIIHHHHHII", cd[pos:pos + 46])
        metodo, csize = campos[4], campos[8]
        nlen, elen, clen, lhoff = campos[10], campos[11], campos[12], campos[16]
        nome = cd[pos + 46:pos + 46 + nlen].decode()
        if (nome.startswith("receitas_candidatos_2024_")
                and nome.endswith(".csv")
                and not nome.endswith("_BRASIL.csv")):
            entradas.append({"nome": nome, "metodo": metodo,
                             "csize": csize, "lhoff": lhoff})
        pos += 46 + nlen + elen + clen
    return sorted(entradas, key=lambda e: e["nome"])


def _linhas_entrada_remota(url: str, entrada: dict):
    """Descomprime uma entrada do zip remoto em fluxo, linha a linha."""
    cab = _range(url, entrada["lhoff"], entrada["lhoff"] + 29)
    nlen, elen = struct.unpack("<HH", cab[26:30])
    inicio = entrada["lhoff"] + 30 + nlen + elen
    fim = inicio + entrada["csize"] - 1
    if entrada["metodo"] not in (0, 8):
        raise RuntimeError(f"método de compressão {entrada['metodo']} "
                           f"não suportado em {entrada['nome']}")
    descomp = zlib.decompressobj(-15) if entrada["metodo"] == 8 else None
    resto = b""
    pos = inicio
    while pos <= fim:
        bloco = _range(url, pos, min(fim, pos + 4_000_000 - 1))
        pos += len(bloco)
        dados = descomp.decompress(bloco) if descomp else bloco
        partes = (resto + dados).split(b"\n")
        resto = partes.pop()
        for parte in partes:
            yield parte.decode("latin-1").rstrip("\r")
    if descomp:
        dados = descomp.flush()
        resto += dados
    if resto:
        yield resto.decode("latin-1").rstrip("\r")


def receitas_remotas(url: str, sqs: set) -> dict:
    somas = {}
    entradas = _entradas_receitas(url)
    print(f"  {len(entradas)} arquivos de receitas por UF no zip remoto")
    for entrada in entradas:
        t0 = time.time()
        linhas = _linhas_entrada_remota(url, entrada)
        cabecalho = [c.strip().strip('"') for c in next(linhas).split(";")]
        i_sq = cabecalho.index("SQ_CANDIDATO")
        i_fonte = cabecalho.index("DS_FONTE_RECEITA")
        i_valor = cabecalho.index("VR_RECEITA")
        vistas, n = set(), 0
        for linha in linhas:
            if not linha:
                continue
            campos = next(csv.reader([linha], delimiter=";"))
            if len(campos) <= max(i_sq, i_fonte, i_valor):
                continue
            sq = campos[i_sq]
            if sq not in sqs:
                continue
            chave = hash(linha)
            if chave in vistas:  # linha repetida no arquivo do TSE
                continue
            vistas.add(chave)
            valor = float(campos[i_valor].replace(".", "")
                          .replace(",", ".") or 0)
            soma = somas.setdefault(sq, {"fundo_eleitoral": 0.0,
                                         "fundo_partidario": 0.0,
                                         "total_campanha": 0.0})
            soma["total_campanha"] += valor
            if campos[i_fonte] == "FUNDO ESPECIAL":
                soma["fundo_eleitoral"] += valor
            elif campos[i_fonte] == "FUNDO PARTIDARIO":
                soma["fundo_partidario"] += valor
            n += 1
        print(f"  {entrada['nome']}: {n} receitas de eleitos "
              f"({time.time() - t0:.0f}s)")
    return somas


def receitas_locais(zip_path: Path, sqs: set) -> dict:
    """Mesma soma, do zip completo já em disco (reusa o padrão federal)."""
    somas = {}
    for nome, leitor in linhas_csv_zip(zip_path, "receitas_candidatos_2024_"):
        vistas, n = set(), 0
        for linha in leitor:
            sq = linha["SQ_CANDIDATO"]
            if sq not in sqs:
                continue
            chave = tuple(sorted(linha.items()))
            if chave in vistas:
                continue
            vistas.add(chave)
            valor = float(linha["VR_RECEITA"].replace(".", "")
                          .replace(",", ".") or 0)
            soma = somas.setdefault(sq, {"fundo_eleitoral": 0.0,
                                         "fundo_partidario": 0.0,
                                         "total_campanha": 0.0})
            soma["total_campanha"] += valor
            if linha["DS_FONTE_RECEITA"] == "FUNDO ESPECIAL":
                soma["fundo_eleitoral"] += valor
            elif linha["DS_FONTE_RECEITA"] == "FUNDO PARTIDARIO":
                soma["fundo_partidario"] += valor
            n += 1
        print(f"  {nome}: {n} receitas de eleitos")
    return somas


# --- montagem ----------------------------------------------------------

def pessoa(linha: dict, receitas: dict, bens: dict) -> dict:
    sq = linha["SQ_CANDIDATO"]
    soma = receitas.get(sq)
    bem = bens.get(sq)
    return {
        "sq_candidato": sq,
        "nome_urna": linha["NM_URNA_CANDIDATO"],
        "nome": linha["NM_CANDIDATO"],
        "partido": linha["SG_PARTIDO"],
        "situacao": linha["DS_SIT_TOT_TURNO"],
        "eleicao": linha["NM_TIPO_ELEICAO"],
        "data_eleicao": linha["DT_ELEICAO"],
        "fundo_eleitoral_2024": round(soma["fundo_eleitoral"], 2) if soma else None,
        "fundo_partidario_2024": round(soma["fundo_partidario"], 2) if soma else None,
        "total_campanha_2024": round(soma["total_campanha"], 2) if soma else None,
        "sem_receita_localizada": soma is None,
        "bens_total": round(bem["total"], 2) if bem else None,
        "bens_itens": [
            {"tipo": tipo, "qtd": qtd, "valor": round(valor, 2)}
            for tipo, (qtd, valor) in sorted(
                bem["itens"].items(), key=lambda kv: -kv[1][1])
        ] if bem else [],
        "sem_bens": bem is None,
    }


def data_br(texto: str) -> tuple:
    d, m, a = texto.split("/")
    return (int(a), int(m), int(d))


def main() -> int:
    t0 = time.time()
    base = Path(__file__).parent
    cache = Path("/tmp")
    cand_zip = baixar(URL_CAND, cache / "consulta_cand_2024.zip")
    bens_zip = baixar(URL_BENS, cache / "bem_candidato_2024.zip")

    print("eleitos 2024:")
    linhas = eleitos(cand_zip)
    contagem = Counter(l["DS_CARGO"] for l in linhas)
    municipios_chaves = {(l["SG_UF"], l["SG_UE"]) for l in linhas}
    print(f"contagem: {dict(contagem)}; municípios: {len(municipios_chaves)}")
    for cargo, (esperado, tolerancia) in ESPERADO.items():
        if abs(contagem[cargo] - esperado) > tolerancia:
            print(f"TRAVA: {cargo}={contagem[cargo]}, esperado "
                  f"{esperado}±{tolerancia} — não gravo")
            return 1
    esperado, tolerancia = MUNICIPIOS_ESPERADOS
    if abs(len(municipios_chaves) - esperado) > tolerancia:
        print(f"TRAVA: municípios={len(municipios_chaves)}, esperado "
              f"{esperado}±{tolerancia} — não gravo")
        return 1
    sqs = {l["SQ_CANDIDATO"] for l in linhas}
    if len(sqs) != len(linhas):
        print(f"TRAVA: SQ duplicado entre eleitos ({len(linhas)} linhas, "
              f"{len(sqs)} SQs) — não gravo")
        return 1

    print("bens declarados:")
    bens = bens_por_sq(bens_zip, sqs)
    print(f"eleitos com bens: {len(bens)} de {len(sqs)}")

    print("receitas de campanha 2024:")
    rec_local = cache / "prestacao_de_contas_eleitorais_candidatos_2024.zip"
    if rec_local.exists() and zipfile.is_zipfile(rec_local):
        receitas = receitas_locais(rec_local, sqs)
    else:
        receitas = receitas_remotas(URL_REC, sqs)
    print(f"eleitos com receita localizada: {len(receitas)} de {len(sqs)}")

    por_municipio = {}
    for linha in linhas:
        chave = (linha["SG_UF"], linha["SG_UE"])
        mun = por_municipio.setdefault(chave, {
            "uf": linha["SG_UF"], "municipio": linha["NM_UE"],
            "sg_ue": linha["SG_UE"], "prefeito": None, "vice": None,
            "vereadores": [], "_prefeitos": [], "_vices": []})
        p = pessoa(linha, receitas, bens)
        if linha["DS_CARGO"] == "PREFEITO":
            mun["_prefeitos"].append(p)
        elif linha["DS_CARGO"] == "VICE-PREFEITO":
            mun["_vices"].append(p)
        else:
            mun["vereadores"].append(p)

    excecoes = {"sem_prefeito": [], "sem_vice": [], "sem_vereadores": [],
                "com_eleicao_suplementar": []}
    municipios = []
    for mun in por_municipio.values():
        for cargo, campo in (("_prefeitos", "prefeito"), ("_vices", "vice")):
            candidatos = sorted(mun.pop(cargo),
                                key=lambda p: data_br(p["data_eleicao"]))
            if candidatos:
                mun[campo] = candidatos[-1]  # suplementar mais recente manda
                if len(candidatos) > 1:
                    mun[campo + "_anterior"] = candidatos[:-1]
            else:
                excecoes["sem_" + campo].append(
                    f"{mun['municipio']}/{mun['uf']}")
        if not mun["vereadores"]:
            excecoes["sem_vereadores"].append(
                f"{mun['municipio']}/{mun['uf']}")
        if "prefeito_anterior" in mun:
            excecoes["com_eleicao_suplementar"].append(
                f"{mun['municipio']}/{mun['uf']}")
        mun["vereadores"].sort(key=lambda p: p["nome_urna"])
        municipios.append(mun)
    municipios.sort(key=lambda m: (m["uf"], m["municipio"]))

    saida = {
        "meta": {
            "fonte_oficial": [URL_CAND, URL_BENS, URL_REC],
            "coletado_em": datetime.now(timezone.utc).isoformat(),
            "eleicao": 2024,
            "contagem_eleitos": dict(contagem),
            "municipios": len(municipios),
            "com_receita_localizada": len(receitas),
            "com_bens": len(bens),
            "excecoes": {k: sorted(v) for k, v in excecoes.items()},
            "limite": "foto da eleição de 2024 (com suplementares até a "
                      "geração do arquivo); suplente/cassação não atualiza; "
                      "fundo = DS_FONTE_RECEITA 'FUNDO ESPECIAL' (FEFC)",
        },
        "municipios": municipios,
    }
    destino = base / "dados" / "municipal_tse.json"
    destino.write_text(json.dumps(saida, ensure_ascii=False,
                                  separators=(",", ":")), encoding="utf-8")
    print(f"gravado {destino} ({destino.stat().st_size/1e6:.1f} MB, "
          f"{len(municipios)} municípios) em {time.time() - t0:.0f}s")
    for nome, lista in excecoes.items():
        print(f"exceção {nome}: {len(lista)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
