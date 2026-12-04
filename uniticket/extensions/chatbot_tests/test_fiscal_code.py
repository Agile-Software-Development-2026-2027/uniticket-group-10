from unittest import TestCase

from assistant.fiscal_code import decode_taxpayer_id


class FiscalCodeTests(TestCase):
    def test_italian_birthplace_and_omocodia(self):
        for code in (" cccfba85d03l219p ", "CCCFBAURDLPLNMVU"):
            with self.subTest(code=code):
                self.assertEqual(decode_taxpayer_id(code), {
                    "taxpayer_id": code.strip().upper(),
                    "date": "1985-04-03",
                    "gender": "male",
                    "province": "TO",
                    "city": "Torino",
                    "country": "Italia",
                })

    def test_foreign_birthplace(self):
        self.assertEqual(decode_taxpayer_id("RSSMRA90H55Z110L"), {
            "taxpayer_id": "RSSMRA90H55Z110L",
            "date": "1990-06-15",
            "gender": "female",
            "province": "EE",
            "city": None,
            "country": "Francia",
        })

    def test_invalid_or_absent_code_has_no_data(self):
        for code in ("", "12345678901", "CCCFBA85D03L219A", "CCCFBA85B31L219P"):
            with self.subTest(code=code):
                self.assertIsNone(decode_taxpayer_id(code))
