from pathlib import Path
import unittest

from equipamentos_dados import comparar, exportar, ler, localizavel

A = dict(id="a", codigo="A", detalhe="=Teste", municipio="Teresina",
         latitude="-5,1", longitude="-42,8", id_origem="")
B = dict(A, id="b", codigo="B")


class CadastroTest(unittest.TestCase):
    def test_planilhas_reais(self):
        for tipo in ("pocos", "loggers"):
            arq = Path(__file__).resolve().parents[1] / "dados" / (tipo + ".csv")
            linhas = ler(tipo, arq.name, arq.read_bytes())
            base = [dict(r, id=str(i)) for i, r in enumerate(linhas)]
            excel = ler(tipo, "base.xlsx", exportar(tipo, base))
            for entrada in (linhas, excel):
                gravar, previa, ausentes = comparar(base, entrada)
                self.assertFalse(gravar or ausentes)
                self.assertEqual({r["Situação"] for r in previa}, {"Inalterado"})

    def test_mesclar(self):
        gravar, _, ausentes = comparar([A, B], [dict(A, id="", detalhe="novo"), dict(B, id="", codigo="C")])
        self.assertEqual([r["id"] for r in gravar], ["a", None])
        self.assertEqual(ausentes, [B])

    def test_ambiguos(self):
        base = [A, dict(A, id="b")]
        for chave in ("", "inexistente"):
            gravar, previa, _ = comparar(base, [dict(A, id=chave, latitude="-6")])
            self.assertFalse(gravar)
            self.assertEqual(previa[0]["Situação"], "Revisar")
        gravar, _, _ = comparar(base, [dict(A, id="b", latitude="-6")])
        self.assertEqual(gravar[0]["id"], "b")

    def test_validacao(self):
        for lat in ("0", "-91", "nan", ""):
            item = dict(A, latitude=lat)
            self.assertFalse(localizavel(item))
            self.assertEqual(comparar([A], [item])[1][0]["Situação"], "Revisar")
        self.assertEqual(ler("pocos", "teste.xlsx", exportar("pocos", [A])), [A])

    def test_csv_pt_br(self):
        csv = "IDENTIFICACAO_ATIVO;ENDERECO;MUNICIPIO;LATITUDE;LONGITUDE\nA;Rua São João;Teresina;-5,1;-42,8"
        r = ler("loggers", "teste.csv", csv.encode("latin1"))
        self.assertEqual(comparar([A], r)[0][0]["detalhe"], "Rua São João")
        with self.assertRaises(ValueError):
            ler("pocos", "teste.csv", csv.encode())

    def test_matricula(self):
        base = [dict(A, matricula="000123-4")]
        planilha = ler("pocos", "base.xlsx", exportar("pocos", base))
        self.assertEqual(planilha[0]["matricula"], "000123-4")
        for coluna in ("", ";Matrícula"):
            texto = "IDENTIFICACAO_ATIVO;NOME_POCO;MUNICIPIO;LATITUDE;LONGITUDE" + coluna
            texto += "\nA;Nome;Teresina;-5,1;-42,8" + (";" if coluna else "")
            itens = ler("pocos", "base.csv", texto.encode())
            self.assertEqual(comparar(base, itens)[0][0]["matricula"], "000123-4")

    def test_galaxia(self):
        texto = ("Galaxia ID;Nome;Endereço;Localidade;Latitude;Longitude;Tipo de Medição;Estado;Status\n"
                 "A;Novo;Rua;Teresina;-5,1;-42,8;Pressão;1 - Instalado;Desconectado\n"
                 "C;Novo;Rua;Teresina;-5,2;-42,9;Pressão;1 - Instalado;Conectado\n"
                 "D;Outro;Rua;Teresina;0;0;Pressão;2 - Roubado;Desconectado").encode()
        itens = ler("loggers", "dados.csv", texto)
        self.assertEqual(len(itens), 2)
        self.assertEqual([i["id_origem"] for i in itens], ["A", "C"])
        gravar, _, _ = comparar([A], itens)
        self.assertEqual([r["id"] for r in gravar], ["a", None])
        gravar[1]["id"] = "novo"
        self.assertFalse(comparar(gravar, itens)[0])
        itens[0]["codigo"] = "Renomeado"
        self.assertEqual(comparar(gravar, itens)[0][0]["id"], "a")
        gravar[1]["operacional"] = False
        reativado = comparar(gravar, itens[1:])[0][0]
        self.assertTrue(reativado["operacional"])
        self.assertEqual(reativado["id"], "novo")
        with self.assertRaises(ValueError):
            ler("loggers", "dados.csv", texto.replace(b"1 - Instalado", b"0 - Nao instalado"))
