"""Offline checks for title search and ID history with spelling variants."""

import io
import json
import os
from unittest.mock import patch

import test_law_kr


class NameSpacingTests(test_law_kr.CliTestCase):
    law_row = test_law_kr.CliTests.law_row
    law_list = test_law_kr.CliTests.law_list
    law_body = test_law_kr.CliTests.law_body

    def test_same_id_old_spacing_missing_from_title_search(self):
        for name, old_name in (("상가건물 임대차보호법", "상가건물임대차보호법"),
                               ("외국인투자 촉진법", "외국인투자촉진법")):
            current = self.law_row("001747", name, "101", "20251007", "20250406")
            old = self.law_row("001747", old_name, "99", "20200101", "20200101", status="연혁")
            body = self.law_body("001747", name, "20251007", "20250406", "00001", "일부개정")
            for args in (("article", name, "제2조"), ("law", name, "--toc")):
                with self.subTest(name=name, command=args[0]):
                    self.transport.open.side_effect = [io.BytesIO(x) for x in
                        (self.law_list([current]), self.law_list([current, old]), body)]
                    output = json.loads(self.success(*args, "--json"))
                    self.assertEqual(output["law_id"], "001747")

    def test_different_ids_are_ambiguous_even_for_old_or_repealed_names(self):
        name = "시험 법"
        current = self.law_row("001747", name, "101", "20251007", "20250406")
        for kind, status in (("일부개정", "현행"), ("일부개정", "연혁"), ("폐지", "연혁")):
            other = self.law_row("001748", "시험법", "102", "20200101", "20200101", kind=kind, status=status)
            with self.subTest(kind=kind, status=status):
                self.transport.open.side_effect = [io.BytesIO(self.law_list([current, other]))]
                self.assertIn("동명 법령", self.failure(1, "law", name, "--toc"))

    def test_missing_same_spelling_fails_when_title_contains_the_credential(self):
        name = "한 FTA 법"
        current = self.law_row("001747", name, "101", "20251007", "20250406")
        old = self.law_row("001747", name, "99", "20200101", "20200101", status="연혁")
        for args in (("law", name, "--toc"), ("history", name)):
            with self.subTest(command=args[0]), patch.dict(os.environ, {"LAW_OC": "FTA"}):
                self.transport.open.side_effect = [io.BytesIO(self.law_list(rows)) for rows in ([current], [current, old])]
                self.assertIn("제명 검색과 ID 연혁", self.failure(1, *args))

    def test_missing_same_spelling_still_fails(self):
        name = "시험 법"
        current = self.law_row("001747", name, "101", "20251007", "20250406")
        old = self.law_row("001747", name, "99", "20200101", "20200101", status="연혁")
        self.transport.open.side_effect = [io.BytesIO(self.law_list(rows)) for rows in ([current], [current, old])]
        self.assertIn("제명 검색과 ID 연혁", self.failure(1, "law", name, "--toc"))
