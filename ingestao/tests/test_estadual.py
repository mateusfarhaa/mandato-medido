import io
import unittest
import xml.etree.ElementTree as ET

import estadual

DEPUTADOS = """<deputados>
<deputado><idDeputado>1139</idDeputado>
<nomeDeputado>Agente Federal Danilo Balas</nomeDeputado>
<idPartido>22</idPartido><siglaPartido>PL</siglaPartido>
<matricula>300607</matricula>
<situacaoMandatoAtual>EXE</situacaoMandatoAtual></deputado>
<deputado><idDeputado>999</idDeputado><nomeDeputado>Licenciado</nomeDeputado>
<siglaPartido>PT</siglaPartido><matricula>300999</matricula>
<situacaoMandatoAtual>LIC</situacaoMandatoAtual></deputado>
</deputados>"""

DESPESA = """<despesa><id>2677215</id><ano>2026</ano>
<matricula>300607</matricula><mes>11</mes><valor>425.89</valor>
<deputado>Agente Federal Danilo Balas</deputado></despesa>"""


class TestSP(unittest.TestCase):
    def test_deputados_formato_ckan(self):
        deps = estadual._deputados_sp(ET.fromstring(DEPUTADOS))
        self.assertEqual(list(deps), ["300607"])  # licenciado fora, chave=matrícula
        self.assertEqual(deps["300607"]["partido"], "PL")

    def test_despesa_casa_pela_matricula(self):
        deps = estadual._deputados_sp(ET.fromstring(DEPUTADOS))
        estadual._somar_despesa_sp(ET.fromstring(DESPESA), deps)
        self.assertEqual(deps["300607"]["verba_ano"], {"2026": 425.89})
        self.assertEqual(deps["300607"]["verba_total"], 425.89)

    def test_despesas_em_fluxo_nao_zeram(self):
        # Regressão da execução #9: limpar todo elemento no "end"
        # apagava os filhos antes de a <despesa> fechar -> soma zero.
        deps = estadual._deputados_sp(ET.fromstring(DEPUTADOS))
        xml = f"<despesas>{DESPESA}{DESPESA}</despesas>".encode()
        estadual._somar_despesas_sp(io.BytesIO(xml), deps)
        self.assertEqual(deps["300607"]["verba_ano"], {"2026": 851.78})
        self.assertEqual(deps["300607"]["verba_total"], 851.78)


if __name__ == "__main__":
    unittest.main()


class TestTravasOnda1(unittest.TestCase):
    def _uf(self, total):
        return {"uf": "XX", "deputados": [
            {"nome": "A", "verba_ano": {"2023": total}, "verba_total": total}]}

    def test_cobertura_abaixo_de_95_rejeita(self):
        with self.assertRaises(ValueError):
            estadual._conferir_cobertura("PE", 40, 48)
        estadual._conferir_cobertura("PE", 46, 48)  # 95,8% passa

    def test_regressao_rejeita_total_muito_menor(self):
        with self.assertRaises(ValueError):
            estadual._trava_regressao("GO", self._uf(50), self._uf(100))
        self.assertEqual(
            estadual._trava_regressao("GO", self._uf(95), self._uf(100)), 95)
        # sem dado anterior, qualquer total positivo entra
        self.assertEqual(estadual._trava_regressao("GO", self._uf(1), None), 1)

    def test_token_rn_existe(self):
        # Regressão: coletar_rn chamava _token_rn inexistente (NameError)
        self.assertTrue(callable(estadual._token_rn))

    def test_montar_rejeita_abaixo_do_minimo_apos_filtrar_zeros(self):
        somas = {f"Dep {i}": {"2023": 0} for i in range(30)}
        somas["Dep Bom"] = {"2023": 100}
        with self.assertRaises(ValueError):
            estadual._montar("XX", "Casa", "Verba", "Fonte", somas,
                             20, 40, "https://exemplo")

    def test_main_grava_por_uf_resumo_e_sai_1_em_falha(self):
        import json, tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            saida = Path(tmp) / "estadual.json"
            saida.write_text(json.dumps({"BB": self._uf(100)}))
            original = dict(estadual.COLETORES)
            try:
                estadual.COLETORES["AA"] = lambda: self._uf(120)
                def quebra():
                    raise ValueError("portal fora")
                estadual.COLETORES["BB"] = quebra
                codigo = estadual.main(
                    ["--estados", "AA", "BB", "--saida", str(saida)])
            finally:
                estadual.COLETORES.clear(); estadual.COLETORES.update(original)
            self.assertEqual(codigo, 1)
            dados = json.loads(saida.read_text())
            self.assertIn("coletado_em", dados["AA"])
            self.assertEqual(dados["BB"]["deputados"][0]["verba_total"], 100)
            resumo = json.loads((Path(tmp) / "coleta-estadual.json").read_text())
            self.assertEqual(resumo["resultados"]["AA"]["status"], "ok")
            self.assertEqual(resumo["resultados"]["BB"]["status"], "mantido")


class TestRJ(unittest.TestCase):
    def test_gasto_mes_soma_categorias_nao_credito(self):
        item = {"sum_credit": 80000, "value": 31165.33,
                "sum_i": 10000, "sum_ii": 9728.95, "sum_vi_a": 0}
        self.assertAlmostEqual(estadual._gasto_mes_rj(item), 19728.95)

    def test_campo_desconhecido_rejeita(self):
        with self.assertRaises(ValueError):
            estadual._gasto_mes_rj({"sum_credit": 1, "sum_xii": 5})

    def test_gasto_acima_do_credito_rejeita(self):
        with self.assertRaises(ValueError):
            estadual._gasto_mes_rj({"sum_credit": 100, "sum_i": 200})


class TestRJDebit(unittest.TestCase):
    def test_sum_debit_espelho_ignorado(self):
        item = {"sum_credit": 35249.51, "sum_debit": -35249.51,
                "sum_credit_formatted": "R$ 35.249,51",
                "sum_debit_formatted": "R$ -35.249,51", "sum_i": 100.0}
        self.assertAlmostEqual(estadual._gasto_mes_rj(item), 100.0)

    def test_espelho_quebrado_rejeita(self):
        with self.assertRaises(ValueError):
            estadual._gasto_mes_rj({"sum_credit": 100, "sum_debit": -50,
                                    "sum_i": 10})


class TestTOFormatoNovo(unittest.TestCase):
    def test_pdf_literal_tj(self):
        pdf = b"stream\n(Valor ressarcido 56.901,22) Tj\nendstream"
        self.assertAlmostEqual(estadual._valor_ressarcido_to(pdf), 56901.22)
