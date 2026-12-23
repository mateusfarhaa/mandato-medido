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
