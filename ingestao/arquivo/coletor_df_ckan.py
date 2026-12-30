"""DF via CKAN da CLDF: aposentado em 30/12/2026, arquivo aberto
incompleto (2024 so 4 distritais). Substituido por coletor_df.py
(demonstrativos mensais oficiais em PDF)."""

def coletar_df():
    # CKAN da CLDF: CSV na maioria dos anos, XLSX em 2025.
    pacote = json.loads(baixar(
        "https://dados.cl.df.gov.br/api/3/action/package_show?id=verbas-indenizatorias"))
    recursos = {}
    for r in pacote["result"]["resources"]:
        nome = (r.get("name") or "") + (r.get("url") or "")
        for ano in ANOS:
            if str(ano) in nome and r["url"].lower().endswith((".csv", ".xlsx")):
                recursos.setdefault(ano, r["url"])
    somas = {}
    for ano, url in sorted(recursos.items()):
        if url.lower().endswith(".csv"):
            texto = baixar(url).decode("utf-8-sig", "replace")
            _somar_csv(somas, texto, "NOME_PARLAMENTAR", "VALOR_DESPESA", ano)
        else:
            linhas = _linhas_xlsx(baixar(url))
            cab = {v.strip().upper(): k for k, v in linhas[0].items()}
            col_nome = cab.get("NOME_PARLAMENTAR") or cab.get("NOME DO(A) DEPUTADO(A)", "A")
            col_valor = cab.get("VALOR_DESPESA") or cab.get("VALOR", "H")
            for linha in linhas[1:]:
                nome = (linha.get(col_nome) or "").strip()
                if nome:
                    somas.setdefault(nome, {})
                    somas[nome][str(ano)] = somas[nome].get(str(ano), 0) + \
                        _valor_br(linha.get(col_valor))
    somas = {re.sub(r"^Deputad[oa]\s+", "", n): v for n, v in somas.items()}
    return _montar("DF", "Câmara Legislativa do Distrito Federal",
                   "Verba indenizatória (reembolsos)",
                   "Dados Abertos da CLDF (dados.cl.df.gov.br)",
                   somas, 20, 35, "https://www.cl.df.gov.br/deputados")

# ---------------- RJ (API Alerj) ----------------
CATEGORIAS_RJ = {"sum_i", "sum_ii", "sum_iii", "sum_iv", "sum_v",
                 "sum_vi_a", "sum_vi_b", "sum_vii", "sum_viii", "sum_ix",
                 "sum_x", "sum_xi"}
