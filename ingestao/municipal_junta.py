#!/usr/bin/env python3
"""Junta municipal TSE x SICONFI e fatia pra tela (municipal v0).

Entrada:  dados/municipal_tse.json     (cadastro eleitos 2024 + fundo + bens)
          dados/municipal_siconfi.json (custo da camara por cod_ibge, 2023-2025)
Saida:    dados/municipal/indice.json  (leve, todos os municipios)
          dados/municipal/<uf>.json    (detalhe por UF)

Casamento por nome normalizado (sem acento/caixa/pontuacao) + UF.
Divergencias de grafia TSE x IBGE provadas na rodada de 2026-12-30
ficam em EXCECOES, uma a uma; nada de casamento por semelhanca.
Sem par dos dois lados vai declarado em meta.excecoes, nunca some.
Brasilia/DF fora (sem camara municipal; esta no estadual via CLDF).
Fernando de Noronha nao e municipio: nao esta em nenhuma das fontes.
So stdlib.
"""
import gzip
import json
import re
import unicodedata
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

DADOS = Path(__file__).parent / "dados"
SAIDA = DADOS / "municipal"

# (nome TSE normalizado, UF) -> (nome SICONFI/IBGE normalizado, UF)
# Grafias conferidas par a par nos dois arquivos em 2026-12-30.
EXCECOES = {
    ("CAMACA", "BA"): ("CAMACAN", "BA"),
    ("MUQUEM DO SAO FRANCISCO", "BA"): ("MUQUEM DE SAO FRANCISCO", "BA"),
    ("SANTA TEREZINHA", "BA"): ("SANTA TERESINHA", "BA"),
    ("DONA EUSEBIA", "MG"): ("DONA EUZEBIA", "MG"),
    ("SAO THOME DAS LETRAS", "MG"): ("SAO TOME DAS LETRAS", "MG"),
    ("ELDORADO DOS CARAJAS", "PA"): ("ELDORADO DO CARAJAS", "PA"),
    ("SANTA ISABEL DO PARA", "PA"): ("SANTA IZABEL DO PARA", "PA"),
    ("AREZ", "RN"): ("ARES", "RN"),
    ("ASSU", "RN"): ("ACU", "RN"),
    ("ALVORADA DO OESTE", "RO"): ("ALVORADA D OESTE", "RO"),
    ("ESPIGAO DO OESTE", "RO"): ("ESPIGAO D OESTE", "RO"),
    ("GRACCHO CARDOSO", "SE"): ("GRACHO CARDOSO", "SE"),
    ("FLORINEA", "SP"): ("FLORINIA", "SP"),
}

FORA = {("BRASILIA", "DF"): "sem camara municipal (CLDF e estadual)"}


def norm(nome):
    s = unicodedata.normalize("NFKD", nome).encode("ascii", "ignore").decode()
    return " ".join(re.sub(r"[^A-Z0-9 ]", " ", s.upper()).split())


def ano_mais_recente(anos):
    """Ano mais novo com valor de camara; None se nenhum."""
    for ano in sorted(anos, reverse=True):
        v = anos[ano]
        if isinstance(v, dict) and v.get("camara") is not None:
            return ano, v["camara"]
    return None, None


def main():
    tse = json.loads((DADOS / "municipal_tse.json").read_text())
    sic = json.loads((DADOS / "municipal_siconfi.json").read_text())

    # indice SICONFI por (nome normalizado, UF); duplicado = erro fatal
    sic_por_chave = {}
    for cod, m in sic["municipios"].items():
        chave = (norm(m["nome"]), m["uf"])
        assert chave not in sic_por_chave, f"SICONFI duplicado: {chave}"
        sic_por_chave[chave] = cod

    casados, sem_par_tse, usados = [], [], set()
    vistos_tse = set()
    for m in tse["municipios"]:
        chave = (norm(m["municipio"]), m["uf"])
        assert chave not in vistos_tse, f"TSE duplicado: {chave}"
        vistos_tse.add(chave)
        alvo = EXCECOES.get(chave, chave)
        cod = sic_por_chave.get(alvo)
        if cod is None:
            sem_par_tse.append({"municipio": m["municipio"], "uf": m["uf"],
                                "sg_ue": m["sg_ue"],
                                "motivo": "sem correspondente no SICONFI"})
            continue
        assert cod not in usados, f"cod_ibge casado duas vezes: {cod}"
        usados.add(cod)
        casados.append((cod, m, sic["municipios"][cod]))

    sem_par_sic = []
    for cod, m in sic["municipios"].items():
        if cod in usados:
            continue
        chave = (norm(m["nome"]), m["uf"])
        motivo = FORA.get(chave, "sem correspondente no TSE 2024")
        sem_par_sic.append({"cod_ibge": cod, "municipio": m["nome"],
                            "uf": m["uf"], "motivo": motivo})

    meta = {
        "fontes_oficiais": tse["meta"]["fonte_oficial"] + [sic["fonte"]],
        "coletado_em": {"tse": tse["meta"]["coletado_em"],
                        "siconfi": sic["coletado_em"],
                        "junta": datetime.now(timezone.utc).isoformat()},
        "metrica_camara": sic["metrica"],
        "limite_tse": tse["meta"]["limite"],
        "cobertura": {
            "tse_municipios": len(tse["municipios"]),
            "siconfi_entes": len(sic["municipios"]),
            "casados": len(casados),
            "siconfi_por_ano": sic["cobertura"],
        },
        "excecoes": {
            "grafia_tse_x_ibge": [f"{a}/{b} -> {c}/{d}"
                                  for (a, b), (c, d) in sorted(EXCECOES.items())],
            "tse_sem_par": sem_par_tse,
            "siconfi_sem_par": sem_par_sic,
            "tse": tse["meta"]["excecoes"],
            "fernando_de_noronha": "distrito estadual, nao e municipio; "
                                   "ausente das duas fontes",
        },
    }

    indice, por_uf = [], defaultdict(list)
    for cod, t, s in sorted(casados, key=lambda x: (x[2]["uf"], norm(x[2]["nome"]))):
        ano, camara = ano_mais_recente(s["anos"])
        n_ver = len(t["vereadores"])
        pop = s["populacao"]
        prefeito = t["prefeito"]
        indice.append({
            "cod_ibge": cod, "nome": s["nome"], "uf": s["uf"],
            "populacao": pop, "n_vereadores": n_ver,
            "camara": {a: (v.get("camara") if isinstance(v, dict) else None)
                       for a, v in sorted(s["anos"].items())},
            "ano_recente": int(ano) if ano else None,
            "custo_por_habitante": round(camara / pop, 2) if camara and pop else None,
            "custo_por_vereador": round(camara / n_ver, 2) if camara and n_ver else None,
            "prefeito": ({"nome_urna": prefeito["nome_urna"],
                          "partido": prefeito["partido"]} if prefeito else None),
        })
        por_uf[s["uf"]].append({
            "cod_ibge": cod, "nome": s["nome"], "uf": s["uf"], "sg_ue": t["sg_ue"],
            "populacao": pop, "populacao_ano": s["populacao_ano"],
            "prefeito": t["prefeito"], "vice": t["vice"],
            "vereadores": t["vereadores"],
            **{k: t[k] for k in ("prefeito_anterior", "vice_anterior") if k in t},
            "siconfi_anos": s["anos"],
        })

    SAIDA.mkdir(exist_ok=True)
    arquivos = {"indice.json": {"meta": meta, "municipios": indice}}
    for uf, lista in sorted(por_uf.items()):
        arquivos[f"{uf.lower()}.json"] = {
            "meta": {"uf": uf, "municipios": len(lista),
                     "fontes_oficiais": meta["fontes_oficiais"],
                     "coletado_em": meta["coletado_em"],
                     "metrica_camara": meta["metrica_camara"],
                     "limite_tse": meta["limite_tse"]},
            "municipios": lista,
        }

    print(f"casados {len(casados)}/{len(tse['municipios'])} TSE; "
          f"sem par TSE {len(sem_par_tse)}, SICONFI {len(sem_par_sic)}")
    for nome, conteudo in arquivos.items():
        bruto = json.dumps(conteudo, ensure_ascii=False,
                           separators=(",", ":")).encode()
        (SAIDA / nome).write_bytes(bruto)
        print(f"{nome:14s} {len(bruto)/1e6:6.2f} MB  "
              f"gzip {len(gzip.compress(bruto))/1e6:6.2f} MB")
    for x in sem_par_tse:
        print("TSE sem par:", x)
    for x in sem_par_sic:
        print("SICONFI sem par:", x)


if __name__ == "__main__":
    main()
