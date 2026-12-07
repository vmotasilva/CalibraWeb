from django.core.files.base import ContentFile
from django.test import TestCase

from shared.storage import DatabaseStorage


class DatabaseStorageTests(TestCase):
    def test_salvar_ler_existir_apagar(self):
        st = DatabaseStorage()
        nome = st.save("certificados/a.pdf", ContentFile(b"%PDF-1.4 x"))
        self.assertTrue(st.exists(nome))
        self.assertEqual(st.size(nome), 10)
        with st.open(nome) as f:
            self.assertEqual(f.read(), b"%PDF-1.4 x")
        self.assertEqual(st.listdir("certificados"), ([], ["a.pdf"]))
        st.delete(nome)
        self.assertFalse(st.exists(nome))

    def test_nome_repetido_gera_outro_nome(self):
        st = DatabaseStorage()
        a = st.save("certificados/b.pdf", ContentFile(b"1"))
        b = st.save("certificados/b.pdf", ContentFile(b"2"))
        self.assertNotEqual(a, b)
