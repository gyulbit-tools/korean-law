"""Offline regression checks for split article revision text."""

import io
import json
import xml.etree.ElementTree as ET

import test_law_kr


class ArticleRevisionTests(test_law_kr.CliTestCase):
    DETAIL = test_law_kr.FIXTURES / "law-detail.xml"
    ARTICLE = ("article", "1747", "2")
    TOC = ("law", "1747", "--toc")

    def test_first_fragment_marker_survives_later_fragments(self):
        for fragments in (
            ("제2조 삭제 <2025. 4. 6.>", "제2조(기본 조문) 다른 글이 온다."),
            ("제2조 삭제 <2025. 4. 6.>", "제2조 삭제 <2025. 4. 6.>"),
            ("제2조 삭제", "2025. 4. 6."),
            ("제2조 삭제 <2020. 1. 1.>", ", <2025. 4. 6.>"),
            ("제2조 삭제 <2025. 4. 6.>", "."),
        ):
            with self.subTest(fragments=fragments):
                self.mock_article(fragments)
                result = json.loads(self.success(*self.TOC, "--json"))
                self.assertEqual(result["articles"][0]["article_revision_text"], "\n".join(fragments))
                self.mock_article(fragments)
                self.partial_result(*self.ARTICLE, "1", "--json")
                self.assertEqual(self.transport.open.call_count, 2)

    def mock_article(self, fragments, revision_kind=None):
        root = ET.parse(self.DETAIL).getroot()
        unit = root.findall("조문/조문단위")[1]
        unit.remove(unit.find("호"))
        unit.remove(unit.find("조문내용"))
        for fragment in fragments:
            ET.SubElement(unit, "조문내용").text = fragment
        if revision_kind:
            ET.SubElement(unit, "조문제개정유형").text = revision_kind
        listing = ET.parse(test_law_kr.FIXTURES / "law-search.xml").getroot()
        listing.remove(listing.find("law"))
        listing.find("totalCnt").text = "1"
        row = listing.find("law")
        row.find("법령일련번호").text = "101"
        ET.SubElement(row, "공포번호").text = "00001"
        detail = ET.tostring(root, encoding="utf-8")
        self.transport.open.reset_mock()
        self.transport.open.side_effect = [
            io.BytesIO(ET.tostring(listing, encoding="utf-8")), io.BytesIO(detail), io.BytesIO(detail),
        ]

    def test_split_marker_skips_unnecessary_paragraph_retry(self):
        for leading in ("", " \t ", "제2조(기본 조문)"):
            for marker in ("삭제", "이동"):
                fragments = (leading, marker, "<2025. 4. 6.>")
                with self.subTest(leading=leading, marker=marker):
                    self.mock_article(fragments)
                    output, error = self.partial_result(*self.ARTICLE, "1", "--json")
                    result = json.loads(output)
                    self.assertEqual(result["text"], "\n".join(part for part in fragments if part.strip()))
                    self.assertEqual(result["text_scope"], "article")
                    self.assertIn("요청한 항", error)
                    self.assertEqual(self.transport.open.call_count, 2)

    def test_toc_keeps_all_revision_fragments(self):
        for fragments, kind in (
            (("", "제2조 삭제", " <2025. 4. 6.> "), None),
            (("제2조(기본 조문)", "이동", "[제2조에서 이동]"), None),
            (("제2조 삭제", "<2025. 4. 6.>"), None),
            (("제2조(기본 조문)", "제2조의 개정 전 원문"), "이동"),
        ):
            with self.subTest(fragments=fragments, kind=kind):
                self.mock_article(fragments, kind)
                result = json.loads(self.success(*self.TOC, "--json"))
                expected = "\n".join(part for part in fragments if part.strip())
                self.assertEqual(result["articles"][0].get("article_revision_text"), expected)
                self.mock_article(fragments, kind)
                self.assertIn(expected, self.success(*self.TOC))

    def test_normal_later_text_does_not_make_the_article_a_revision(self):
        heading = "제2조(기본 조문)"
        for fragments in (
            (heading + " 원문이다.", "「삭제」라는 말을 인용한다."),
            (heading, "삭제 절차는 대통령령으로 정한다."),
            (heading, "① 삭제", "② 남아 있는 항의 문구다."),
            (heading, "삭제", "뒤에 남아 있는 원문이다."),
            (heading + " 원문이다.", "삭제"),
        ):
            with self.subTest(fragments=fragments):
                self.mock_article(fragments)
                result = json.loads(self.success(*self.TOC, "--json"))
                self.assertNotIn("article_revision_text", result["articles"][0])
                self.mock_article(fragments)
                self.partial_result(*self.ARTICLE, "1", "--json")
                self.assertEqual(self.transport.open.call_count, 3)
                self.mock_article(fragments)
                result = json.loads(self.success(*self.ARTICLE, "--json"))
                self.assertEqual(result["text"], "\n".join(fragments))

    def test_single_fragment_preserves_original_bytes(self):
        for fragment, is_revision in (
            (" \n제2조 삭제 <2025. 4. 6.> \t", True),
            ("제2조 이동", True),
            ("제2조(기본 조문) 원문이다.", False),
        ):
            with self.subTest(fragment=fragment):
                for args in (self.TOC, self.ARTICLE):
                    self.mock_article((fragment,))
                    result = json.loads(self.success(*args, "--json"))
                    if args == self.TOC:
                        self.assertEqual(result["articles"][0].get("article_revision_text"),
                                         fragment if is_revision else None)
                    else:
                        self.assertEqual(result["text"], fragment)
                    self.mock_article((fragment,))
                    human = self.success(*args)
                    if args == self.ARTICLE or is_revision:
                        self.assertIn(fragment, human)
