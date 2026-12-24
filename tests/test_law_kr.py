"""Offline CLI tests for edition checks, retries and output using synthetic and excerpted DRF XML."""

from contextlib import redirect_stderr, redirect_stdout
from datetime import date
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, quote, quote_plus, unquote, urlsplit
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape

import law_kr


FIXTURES = Path(__file__).resolve().parent / "fixtures"
FAKE_OC = "unit+oc/private"


class CliTestCase(unittest.TestCase):
    def setUp(self):
        temporary = self.enterContext(tempfile.TemporaryDirectory(prefix="korean-law-test-appdata-"))
        self.appdata = Path(temporary)
        self.enterContext(patch.dict(os.environ, {"LAW_OC": FAKE_OC, "LOCALAPPDATA": temporary}))
        for name in ("socket.socket", "socket.create_connection", "socket.getaddrinfo"):
            self.enterContext(patch(name, side_effect=AssertionError("Network is disabled in the tests.")))

        self.enterContext(patch.object(law_kr, "korea_today", return_value=date(2026, 12, 2), create=True))
        self.transport = Mock()
        self.transport.open.side_effect = AssertionError("Each request needs a synthetic response.")
        self.opener_factory = self.enterContext(patch.object(law_kr, "build_opener", return_value=self.transport))

    def mock_bodies(self, *fixtures):
        self.transport.open.side_effect = [io.BytesIO((FIXTURES / filename).read_bytes()) for filename in fixtures]

    def run_cli(self, *args):
        with redirect_stdout(io.StringIO()) as stdout, redirect_stderr(io.StringIO()) as stderr:
            status = law_kr.main(list(args))
        return status, stdout.getvalue(), stderr.getvalue()

    def success(self, *args):
        status, stdout, stderr = self.run_cli(*args)
        self.assertEqual((status, stderr), (0, ""))
        return stdout

    def failure(self, code, *args):
        status, stdout, stderr = self.run_cli(*args)
        self.assertEqual((status, stdout), (code, ""))
        self.assertEqual(len(stderr.splitlines()), 1)
        self.assertTrue(stderr.startswith("오류 상태: "))
        self.assertNotIn("Traceback", stderr)
        return stderr

    def partial_result(self, *args):
        status, stdout, stderr = self.run_cli(*args)
        self.assertEqual(status, 1)
        self.assertTrue(stderr.startswith("오류 상태: "))
        self.assertTrue(stdout)
        return stdout, stderr

    def assert_no_oc(self, output, oc=FAKE_OC):
        for secret in {oc, quote(oc), quote_plus(oc)}:
            self.assertNotIn(secret, output)

    def check_request(self, index, endpoint, target, **params):
        actual = self.transport.open.call_args_list[index]
        request = actual.args[0]
        self.assertEqual(request.get_method(), "GET")
        self.assertEqual(actual.kwargs, {"timeout": law_kr.TIMEOUT})
        url = urlsplit(request.full_url)
        self.assertEqual((url.scheme, url.netloc, url.path), ("https", "www.law.go.kr", f"/DRF/{endpoint}.do"))
        expected = {"OC": FAKE_OC, "target": target, "type": "XML", **params}
        self.assertEqual(parse_qs(url.query), {key: [str(value)] for key, value in expected.items()})

    def mock_current_details(self, *payloads, retry=None):
        history = self.history_xml([("101", "20251007", "20250406")])
        responses = [io.BytesIO(body) for payload in payloads for body in (history, payload)]
        if retry is not None:
            responses.append(io.BytesIO(retry))
        self.transport.open.side_effect = responses


class CliTests(CliTestCase):
    def test_search_returns_metadata_and_honors_limit(self):
        self.mock_bodies("law-search.xml")
        rows = json.loads(self.success("search", "자동차관리법", "--limit", "1", "--json"))
        self.check_request(0, "lawSearch", "eflaw", nw=3, search=1, query="자동차관리법", display=1, page=1)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0], {
            "law_id": "005013",
            "name": "자동차관리법 시행령",
            "category": "대통령령",
            "ministry": "국토교통부",
            "effective_date": "20251007",
            "promulgation_date": "20250406",
            "source_url": rows[0]["source_url"],
        })
        self.assertEqual(rows[0]["source_url"], "https://www.law.go.kr/lsInfoP.do?lsiSeq=100001&efYd=20251007")

    def test_search_human_output_uses_public_source_without_oc(self):
        self.mock_bodies("law-search.xml")
        output = unquote(self.success("search", "자동차관리법"))
        self.assertIn("자동차관리법 (법령 ID 001747) | 법률 | 국토교통부", output)
        self.assertIn("시행일 20251007 | 공포일 20250406", output)
        self.assertIn("출처 국가법령정보센터 https://www.law.go.kr/lsInfoP.do?lsiSeq=100002&efYd=20251007", output)
        self.assertNotIn("OC=", output)

    def test_search_missing_version_identifiers_marks_current_link(self):
        node = ET.fromstring("<law><법령ID>1</법령ID><법령명한글>시험법</법령명한글><시행일자>20251007</시행일자></law>")
        row = law_kr.search_row(node, "eflaw")
        self.assertEqual(row["source_url_scope"], "current")
        self.assertIn("현행판 링크", law_kr.human_output("search", [row]))

    def test_current_links_keep_each_law_id(self):
        urls = []
        for law_id in ("1", "2"):
            node = ET.fromstring(f"<law><법령ID>{law_id}</법령ID><법령명한글>동명법</법령명한글></law>")
            urls.append(law_kr.search_row(node, "eflaw")["source_url"])
        self.assertEqual(urls, ["https://www.law.go.kr/lsInfoP.do?lsId=1", "https://www.law.go.kr/lsInfoP.do?lsId=2"])

    def test_empty_paragraph_preserves_article(self):
        body = (FIXTURES / "law-detail.xml").read_text(encoding="utf-8")
        body = body.replace("<항내용>① 첫째 항의 예시.</항내용>", "")
        body = body.replace("<호내용>1. 첫째 호의 예시.</호내용>", "").replace("<목내용>가. 하위 목의 예시.</목내용>", "")
        self.mock_current_details(body.encode(), retry=body.encode())
        stdout, _ = self.partial_result("article", "1747", "2조의2", "1", "--json")
        result = json.loads(stdout)
        self.assertEqual(result["text_scope"], "article")
        self.assertIn("둘째 항", result["text"])
        self.assertIn("제1항", result["lookup_error"])

    def test_paragraph_without_own_text_reports_partial_article(self):
        body = (FIXTURES / "law-detail.xml").read_text(encoding="utf-8")
        body = body.replace("<항내용>① 첫째 항의 예시.</항내용>", "")
        self.mock_current_details(body.encode(), retry=body.encode())
        stdout, stderr = self.partial_result("article", "1747", "2조의2", "1", "--json")
        result = json.loads(stdout)
        self.assertEqual(result["text_scope"], "article")
        self.assertIn("제1항", stderr)
        self.assertIn("둘째 항", result["text"])
        self.assertIn("첫째 호", result["text"])
        self.assertIn("lsiSeq=101", result["source_url"])

    def test_repeated_supplementary_content(self):
        unit = ET.fromstring("<부칙단위><부칙내용>제1조 시행일</부칙내용><부칙내용>제2조 경과조치</부칙내용></부칙단위>")
        result = law_kr.supplement_fields([unit])
        self.assertEqual(result["supplementary_provisions"][0]["text"], "제1조 시행일\n제2조 경과조치")
        self.assertEqual(result["supplementary_status"], "present")

    def test_missing_promulgation_number_is_unconfirmed(self):
        for listed, detail in (("", "00000"), ("00000", ""), ("", "")):
            with self.subTest(listed=listed, detail=detail):
                row = self.law_row("001747", "자동차관리법", "101", "20251007", "20250406", listed)
                body = self.law_body("001747", "자동차관리법", "20251007", "20250406", detail, "일부개정")
                self.transport.open.side_effect = [io.BytesIO(self.law_list([row])), io.BytesIO(body)]
                result = json.loads(self.success("article", "1747", "2", "--json"))
                self.assertIn("공포번호 대조 불가", result["warnings"][0])
                self.assertTrue(result["source_url"])

    def test_branch_article_resolves_exact_law_name_and_returns_nested_text(self):
        history = self.history_xml([("101", "20251007", "20250406")])
        detail = (FIXTURES / "law-detail.xml").read_bytes()
        self.transport.open.side_effect = [io.BytesIO(body) for body in (history, history, detail)]
        article = json.loads(self.success("article", "자동차관리법", "제2조의2", "--json"))
        self.check_request(0, "lawSearch", "eflaw", nw="1,2,3", search=1, query='"자동차관리법"', display=100, page=1)
        self.check_request(1, "lawSearch", "eflaw", LID="001747", nw="1,2,3", sort="efdes", display=100, page=1)
        self.check_request(2, "lawService", "eflaw", MST="101", efYd="20251007", chrClsCd="010201")
        self.assertEqual(self.transport.open.call_count, 3)
        self.assertEqual(article["article"], "제2조의2")
        self.assertEqual(article["article_effective_date"], "20260101")
        self.assertEqual(article["text_format"], "original")
        self.assertIsNone(article["paragraph"])
        self.assertEqual(article["text"].splitlines(), [
            "제2조의2(가지 조문)", "① 첫째 항의 예시.", "1. 첫째 호의 예시.",
            "가. 하위 목의 예시.", "② 둘째 항의 예시.",
        ])
        self.assertTrue(article["source_url"].endswith("lsiSeq=101&efYd=20251007"))

    def test_select_paragraph_and_keep_descendants(self):
        for hint in ("1", "제1항", "①"):
            with self.subTest(hint=hint):
                self.transport.reset_mock()
                self.mock_current_details((FIXTURES / "law-detail.xml").read_bytes())
                article = json.loads(self.success("article", "1747", "2조의 2", hint, "--json"))
                self.check_request(1, "lawService", "eflaw", MST="101", efYd="20251007", chrClsCd="010201")
                self.assertEqual(article["paragraph"], 1)
                self.assertEqual(article["text"].splitlines(), ["① 첫째 항의 예시.", "1. 첫째 호의 예시.", "가. 하위 목의 예시."])

    def test_article_human_output_cites_statute_article_and_both_dates(self):
        self.mock_current_details((FIXTURES / "law-detail.xml").read_bytes())
        output = unquote(self.success("article", "001747", "제2조의2", "제2항"))
        self.assertIn("자동차관리법 / 법령 시행일 20251007", output)
        self.assertIn("제2조의2 제2항 / 조문 시행일 20260101", output)
        self.assertIn("https://www.law.go.kr/lsInfoP.do?lsiSeq=101&efYd=20251007", output)
        self.assertIn("② 둘째 항의 예시.", output)
        self.assertNotIn("첫째 항", output)

    def test_article_without_paragraph_keeps_direct_item(self):
        self.mock_current_details((FIXTURES / "law-detail.xml").read_bytes())
        article = json.loads(self.success("article", "1747", "2", "--json"))
        self.check_request(1, "lawService", "eflaw", MST="101", efYd="20251007", chrClsCd="010201")
        self.assertEqual(article["article"], "제2조")
        self.assertIn("조에 직접 붙은 호의 예시.", article["text"])
        self.assertNotIn("둘째 항", article["text"])

    def test_toc_by_name_shows_titles_and_article_dates(self):
        history = self.history_xml([("101", "20251007", "20250406")])
        detail = (FIXTURES / "law-detail.xml").read_bytes()
        self.transport.open.side_effect = [io.BytesIO(body) for body in (history, history, detail)]
        output = self.success("law", "자동차관리법", "--toc")
        self.check_request(2, "lawService", "eflaw", MST="101", efYd="20251007", chrClsCd="010201")
        self.assertEqual(output.split("\n\n")[1].splitlines(), [
            "제2조 기본 조문 [조문 시행일 20251007]", "제2조의2 가지 조문 [조문 시행일 20260101]",
        ])
        self.assertIn("법령 시행일 20251007", output)
        self.assertIn("lsiSeq=101&efYd=20251007", output)

    def test_toc_json_by_id(self):
        self.mock_current_details((FIXTURES / "law-detail.xml").read_bytes())
        result = json.loads(self.success("law", "1747", "--toc", "--json"))
        self.check_request(1, "lawService", "eflaw", MST="101", efYd="20251007", chrClsCd="010201")
        self.assertEqual(result["articles"], [
            {"number": "제2조", "title": "기본 조문", "article_effective_date": "20251007", "status": "effective_date_reached", "applicability": "unconfirmed"},
            {"number": "제2조의2", "title": "가지 조문", "article_effective_date": "20260101", "status": "effective_date_reached", "applicability": "unconfirmed"},
        ])

    def test_prec_supports_both_output_modes(self):
        self.mock_bodies("prec-search.xml", "prec-search.xml")
        row = json.loads(self.success("prec", "담보권", "--json"))[0]
        self.check_request(0, "lawSearch", "prec", search=1, query="담보권", display=20, page=1)
        self.assertEqual(row["id"], "228541")
        self.assertEqual(row["source_url"], "https://www.law.go.kr/LSW/precInfoP.do?precSeq=228541")
        output = self.success("prec", "담보권")
        self.assertIn("선고일 20250406", output)
        self.assertIn("대법원", output)
        self.assertIn("출처 국가법령정보센터", output)

    def test_interp_supports_both_output_modes(self):
        self.mock_bodies("interp-search.xml", "interp-search.xml")
        row = json.loads(self.success("interp", "임차", "--json"))[0]
        self.check_request(0, "lawSearch", "expc", search=1, query="임차", display=20, page=1)
        self.assertEqual(row["id"], "330471")
        self.assertIn("/법령해석례/(24-1234)", unquote(row["source_url"]))
        output = self.success("interp", "임차")
        self.assertIn("회신일 20250406", output)
        self.assertIn("법제처", output)
        self.assertIn("출처 국가법령정보센터", output)

    def test_interp_links_distinguish_unnumbered_same_title_results(self):
        root = ET.parse(FIXTURES / "interp-search.xml").getroot()
        root.find("totalCnt").text = "2"
        first = root.find("expc")
        first.remove(first.find("안건번호"))
        second = ET.fromstring(ET.tostring(first, encoding="utf-8"))
        second.find("법령해석례일련번호").text = "330472"
        root.append(second)
        payload = ET.tostring(root, encoding="utf-8")
        self.transport.open.side_effect = [io.BytesIO(payload), io.BytesIO(payload)]
        rows = json.loads(self.success("interp", "임차", "--json"))
        self.assertEqual([row["name"] for row in rows], ["임차 관련 시험 안건"] * 2)
        self.assertEqual([row["id"] for row in rows], ["330471", "330472"])
        for row in rows:
            self.assertIsNone(row["source_url"])
            self.assertEqual(row["source_url_scope"], "unconfirmed")
        human = self.success("interp", "임차")
        for serial in ("330471", "330472"):
            self.assertIn(f"출처 링크 미확인 (해석례 일련번호 {serial})", human)

    def test_interp_requires_numeric_serial_for_citation(self):
        root = ET.parse(FIXTURES / "interp-search.xml").getroot()
        for serial in ("", "wrong"):
            with self.subTest(serial=serial):
                root.find("expc/법령해석례일련번호").text = serial
                self.transport.open.side_effect = [io.BytesIO(ET.tostring(root, encoding="utf-8"))]
                self.assertIn("법령해석례일련번호", self.failure(1, "interp", "임차", "--json"))

    def test_no_results_is_success_in_both_formats(self):
        self.mock_bodies("empty-search.xml", "empty-search.xml")
        self.assertEqual(json.loads(self.success("search", "미발견", "--json")), [])
        self.assertEqual(self.success("search", "미발견").strip(), "검색 결과가 없습니다.")

    def test_unknown_and_invalid_arguments_fail_before_credentials_or_network(self):
        with patch.dict(os.environ, {"LAW_OC": ""}):
            for args in (
                (), ("search",), ("search", " "), ("search", "법", "--limit", "101"),
                ("search", "법", "--limit", "0"), ("search", "법", "--limit", FAKE_OC),
                ("article", "1747", "제0조"), ("article", "1747", "제1조의0"),
                ("article", "1747", "제2조", "제0항"), ("law", "1747"),
            ):
                with self.subTest(command=args):
                    self.failure(2, *args)
        self.opener_factory.assert_not_called()

    def test_law_without_exact_name_does_not_pick_first_result(self):
        self.mock_bodies("law-search.xml")
        self.assertIn("법령 ID", self.failure(1, "article", "자동차", "2"))
        self.assertEqual(self.transport.open.call_count, 1)

    def test_missing_article_and_paragraph_report_lookup_error_and_preserve_source(self):
        detail = (FIXTURES / "law-detail.xml").read_bytes()
        for args, expected in ((("3",), "요청한 조문"), (("제2조의2", "3"), "요청한 항")):
            with self.subTest(args=args):
                self.mock_current_details(detail, retry=detail)
                stdout, stderr = self.partial_result("article", "1747", *args, "--json")
                result = json.loads(stdout)
                self.assertIn(expected, stderr)
                self.assertIn(expected, result["lookup_error"])
                self.assertIn("lsiSeq=101", result["source_url"])
                if len(args) == 1:
                    self.assertIsNone(result["text"])
                else:
                    self.assertEqual(result["text_scope"], "article")
                    self.assertIn("둘째 항", result["text"])

    def test_missing_article_in_default_output_keeps_error_and_edition_link(self):
        self.mock_bodies("housing-history.xml", "housing-september-article.xml", "housing-september-article.xml")
        output, error = self.partial_result("article", "004949", "제999조", "--date", "2026-11-19")
        self.assertIn("제999조", output)
        self.assertIn("요청한 조문을 고른 판에서 하나로 확인할 수 없습니다.", output)
        self.assertIn("요청한 조문을 고른 판에서 하나로 확인할 수 없습니다.", error)
        self.assertIn("lsiSeq=289499&efYd=20260908", output)

    def test_unexpected_statute_id_fails(self):
        history = self.law_list([self.law_row("000123", "시험법", "101", "20251007", "20250406")])
        detail = (FIXTURES / "law-detail.xml").read_bytes()
        self.transport.open.side_effect = [io.BytesIO(history), io.BytesIO(detail)]
        self.assertIn("일치하지", self.failure(1, "law", "123", "--toc"))

    def test_application_error_is_not_mistaken_for_no_results(self):
        self.mock_bodies("error-response.xml")
        self.assertIn("DRF가 오류", self.failure(1, "search", "법"))

    def test_error_message_in_normal_root_without_code_is_not_empty_results(self):
        root = ET.parse(FIXTURES / "empty-search.xml").getroot()
        root.remove(root.find("resultCode"))
        root.find("resultMsg").text = "접근 거부"
        self.transport.open.side_effect = [io.BytesIO(ET.tostring(root, encoding="utf-8"))]
        self.assertIn("DRF가 오류", self.failure(1, "search", "법", "--json"))

    def test_search_rejects_wrong_or_missing_response_page(self):
        root = ET.parse(FIXTURES / "prec-search.xml").getroot()
        root.find("page").text = "2"
        wrong = ET.tostring(root, encoding="utf-8")
        root.remove(root.find("page"))
        self.transport.open.side_effect = [io.BytesIO(wrong), io.BytesIO(ET.tostring(root, encoding="utf-8"))]
        for page in ("wrong", "missing"):
            with self.subTest(page=page):
                self.assertIn("페이지", self.failure(1, "prec", "담보권", "--json"))

    def test_http_errors_are_safe_and_close_the_response(self):
        for code, expected in ((403, "접근을 거부"), (429, "호출이 제한"), (503, "HTTP 503")):
            with self.subTest(code=code):
                body = io.BytesIO(FAKE_OC.encode())
                url = f"https://www.law.go.kr/DRF/lawSearch.do?OC={quote_plus(FAKE_OC)}"
                self.transport.open.side_effect = HTTPError(url, code, FAKE_OC, None, body)
                message = self.failure(1, "search", "법")
                self.assertIn(expected, message)
                self.assert_no_oc(message)
                if code == 403:
                    self.assertIn("개발자LAB → IP 접속이력", message)
                self.assertTrue(body.closed)

    def test_network_error_reports_connection_failure(self):
        self.transport.open.side_effect = URLError("connection failed")
        self.assertIn("연결", self.failure(1, "prec", "담보권"))

    def test_unexpected_responses_fail_cleanly(self):
        for body, expected in (
            (b"<html>not XML", "XML 응답"),
            (b"<Unexpected/>", "목록 응답"),
            (b'<!DOCTYPE foo [<!ENTITY x "value">]><foo>&x;</foo>', "XML 문서 유형"),
        ):
            with self.subTest(body=body):
                self.transport.open.side_effect = [io.BytesIO(body)]
                self.assertIn(expected, self.failure(1, "search", "법"))

    def test_too_large_response_fails(self):
        self.mock_bodies("law-search.xml")
        with patch.object(law_kr, "MAX_RESPONSE", 20):
            self.assertIn("크기", self.failure(1, "search", "법"))

    def test_oc_file_is_read_only_from_isolated_localappdata(self):
        target = self.appdata / "korean-law" / "oc.txt"
        target.parent.mkdir()
        target.write_text(FAKE_OC + "\n", encoding="utf-8-sig")
        self.mock_bodies("law-search.xml")
        with patch.dict(os.environ, {"LAW_OC": " "}):
            self.success("search", "자동차관리법")
        self.check_request(0, "lawSearch", "eflaw", nw=3, search=1, query="자동차관리법", display=20, page=1)

    def test_environment_oc_wins_over_file(self):
        target = self.appdata / "korean-law" / "oc.txt"
        target.parent.mkdir()
        target.write_text("file-only-value", encoding="utf-8")
        self.mock_bodies("law-search.xml")
        self.success("search", "자동차관리법")
        self.check_request(0, "lawSearch", "eflaw", nw=3, search=1, query="자동차관리법", display=20, page=1)

    def test_missing_or_invalid_oc_does_not_construct_opener(self):
        target = self.appdata / "korean-law" / "oc.txt"
        target.parent.mkdir()
        with patch.dict(os.environ, {"LAW_OC": ""}):
            self.assertIn("설정되어 있지", self.failure(1, "search", "법"))
            target.write_bytes(b"\xff")
            self.assertIn("UTF-8", self.failure(1, "search", "법"))
        with patch.dict(os.environ, {"LAW_OC": "two words"}):
            self.assertIn("한 줄", self.failure(1, "search", "법"))
        self.opener_factory.assert_not_called()

    def history_xml(self, rows, page=1):
        return self.law_list(
            [self.law_row("001747", "자동차관리법", mst, effective, published)
             for mst, effective, published in rows], page=page,
        )

    def test_reference_date_selects_effective_version_inclusive(self):
        rows = [("101", "20260804", "20260701"), ("100", "20250101", "20241201"), ("102", "20270101", "20261201")]
        detail = (FIXTURES / "law-detail.xml").read_bytes()
        cases = (
            ("2026-11-19", "20260804", "101", "개정 문구"),
            ("2026-08-03", "20250101", "100", "종전 문구"),
            ("2026-08-04", "20260804", "101", "개정 문구"),
        )
        for day, expected, mst, wording in cases:
            with self.subTest(day=day):
                self.transport.open.reset_mock()
                published = next(published for row_mst, _, published in rows if row_mst == mst)
                payload = detail.replace(b"20251007", expected.encode()).replace(b"20250406", published.encode())
                payload = payload.replace("조에 직접 붙은 호의 예시.".encode(), wording.encode())
                self.transport.open.side_effect = [
                    io.BytesIO(self.history_xml(rows)), io.BytesIO(payload), URLError("fixture"), URLError("fixture"),
                ]
                result = json.loads(self.success("article", "1747", "2", "--date", day, "--json"))
                self.assertEqual((result["reference_date"], result["selected_effective_date"], result["next_effective_date"]), (day, expected, "20260804" if mst == "100" else "20270101"))
                self.assertIn("lsiSeq=" + mst, result["source_url"])
                self.assertIn(wording, result["text"])
                self.check_request(1, "lawService", "eflaw", MST=mst, efYd=expected, chrClsCd="010201")

    def test_date_toc_and_human_metadata(self):
        rows = [("101", "20260804", "20260701")]
        detail = (FIXTURES / "law-detail.xml").read_bytes()
        detail = detail.replace(b"20251007", b"20260804").replace(b"20250406", b"20260701")
        self.transport.open.side_effect = [io.BytesIO(self.history_xml(rows)), io.BytesIO(detail)]
        out = self.success("law", "1747", "--toc", "--date", "2026-11-19")
        for text in ("기준일 2026-11-19", "고른 판의 시행일 20260804", "연혁상 다음 시행일 없음", "lsiSeq=101"):
            self.assertIn(text, out)

    def test_date_with_only_future_or_empty_history_fails(self):
        for rows in ([("101", "20270101", "20261201")], []):
            with self.subTest(rows=rows):
                self.transport.open.side_effect = [io.BytesIO(self.history_xml(rows))]
                self.assertIn("기준일에 시행된 판", self.failure(1, "law", "1747", "--toc", "--date", "2026-11-19"))

    def test_history_sorts_and_limits(self):
        rows = [("100", "20250101", "20241201"), ("101", "20260804", "20260701")]
        self.transport.open.side_effect = [io.BytesIO(self.history_xml(rows))]
        result = json.loads(self.success("history", "1747", "--limit", "1", "--json"))
        self.assertEqual([(x["effective_date"], x["promulgation_date"]) for x in result], [("20260804", "20260701")])
        self.check_request(0, "lawSearch", "eflaw", LID="1747", nw="1,2,3", sort="efdes", display=100, page=1)

    def test_date_validation_and_same_day_ambiguity(self):
        self.assertIn("YYYY-MM-DD", self.failure(2, "article", "1747", "2", "--date", "2026-02-29"))
        rows = [("100", "20260804", "20260701"), ("101", "20260804", "20260702")]
        self.transport.open.side_effect = [io.BytesIO(self.history_xml(rows))]
        error = self.failure(1, "article", "1747", "2", "--date", "2026-11-19")
        for evidence in ("여럿", "lsiSeq=100", "lsiSeq=101"):
            self.assertIn(evidence, error)

    def test_history_pagination_and_incomplete_response(self):
        first = self.history_xml([("100", "20250101", "20241201")]).replace(b"<totalCnt>1</totalCnt>", b"<totalCnt>2</totalCnt>")
        second = self.history_xml([("101", "20260804", "20260701")], page=2).replace(b"<totalCnt>1</totalCnt>", b"<totalCnt>2</totalCnt>")
        self.transport.open.side_effect = [io.BytesIO(first), io.BytesIO(second)]
        result = json.loads(self.success("history", "1747", "--json"))
        self.assertEqual(len(result), 2)
        self.check_request(1, "lawSearch", "eflaw", LID="1747", nw="1,2,3", sort="efdes", display=100, page=2)
        empty = self.history_xml([], page=2).replace(b"<totalCnt>0</totalCnt>", b"<totalCnt>2</totalCnt>")
        self.transport.open.side_effect = [io.BytesIO(first), io.BytesIO(empty)]
        self.assertIn("불완전", self.failure(1, "history", "1747"))


    def test_housing_regression_uses_september_revision_text(self):
        files = ("housing-name.xml", "housing-history.xml", "housing-september-article.xml")
        self.transport.open.side_effect = [io.BytesIO((FIXTURES / file).read_bytes()) for file in files] + [
            URLError("fixture"), URLError("fixture"),
        ]
        result = json.loads(self.success("article", "주택법 시행령", "제10조", "--date", "2026-11-19", "--json"))
        self.assertEqual((result["law_id"], result["selected_effective_date"], result["next_effective_date"]),
                         ("004949", "20260908", "20261124"))
        self.assertEqual(result["promulgation_number"], "36657")
        self.assertEqual(result["article_effective_date"], "20260908")
        self.assertEqual(result["article"], "제10조")
        self.assertIn("그 밖의 지역에 건설하는 경우: 6개층까지", result["text"])
        self.assertEqual(parse_qs(urlsplit(result["source_url"]).query), {"lsiSeq": ["289499"], "efYd": ["20260908"]})
        self.check_request(0, "lawSearch", "eflaw", nw="1,2,3", search=1, query='"주택법 시행령"', display=100, page=1)
        self.check_request(1, "lawSearch", "eflaw", LID="004949", nw="1,2,3", sort="efdes", display=100, page=1)
        self.check_request(2, "lawService", "eflaw", MST="289499", efYd="20260908", chrClsCd="010201")

    def housing_august_detail(self):
        detail = (FIXTURES / "housing-september-article.xml").read_text(encoding="utf-8")
        detail = detail.replace("20260908", "20260804").replace("36657", "36550")
        return detail.replace("<공포일자>20260804", "<공포일자>20260803").replace("6개층", "5개층").encode()

    def test_housing_effective_date_boundary_returns_each_editions_text(self):
        listed = (FIXTURES / "housing-name.xml").read_bytes()
        history = (FIXTURES / "housing-history.xml").read_bytes()
        september = (FIXTURES / "housing-september-article.xml").read_bytes()
        details = {"288361": self.housing_august_detail(), "289499": september}

        def respond(request, **kwargs):
            query = parse_qs(urlsplit(request.full_url).query)
            if "MST" in query:
                return io.BytesIO(details[query["MST"][0]])
            return io.BytesIO(listed if "query" in query else history)

        self.transport.open.side_effect = respond
        for day, mst, effective, floors in (
            ("2026-09-07", "288361", "20260804", "5개층"),
            ("2026-09-08", "289499", "20260908", "6개층"),
        ):
            with self.subTest(day=day):
                self.transport.reset_mock()
                result = json.loads(self.success("article", "주택법 시행령", "제10조", "--date", day, "--json"))
                self.check_request(2, "lawService", "eflaw", MST=mst, efYd=effective, chrClsCd="010201")
                self.assertEqual(result["selected_effective_date"], effective)
                self.assertIn(f"그 밖의 지역에 건설하는 경우: {floors}까지", result["text"])

    def test_named_edition_lookup_withholds_an_edition_missing_from_id_history(self):
        listed = (FIXTURES / "housing-name.xml").read_bytes()
        history = ET.parse(FIXTURES / "housing-history.xml").getroot()
        september = next(row for row in history.findall("law") if row.findtext("시행일자") == "20260908")
        history.remove(september)
        history.find("totalCnt").text = "4"
        for args in (("article", "주택법 시행령", "제10조"), ("law", "주택법 시행령", "--toc")):
            with self.subTest(command=args[0]):
                self.transport.reset_mock()
                self.transport.open.side_effect = [io.BytesIO(body) for body in (
                    listed, ET.tostring(history, encoding="utf-8"), self.housing_august_detail(),
                )]
                error = self.failure(1, *args, "--date", "2026-09-08", "--json")
                self.assertIn("제명 검색과 ID 연혁", error)
                self.assertIn("lsiSeq=289499&efYd=20260908", error)
                self.assertEqual(self.transport.open.call_count, 2)

    def test_named_edition_lookup_checks_serial_even_when_effective_dates_agree(self):
        listed = self.history_xml([("101", "20251007", "20250406")])
        history = self.history_xml([("102", "20251007", "20250406")])
        detail = (FIXTURES / "law-detail.xml").read_bytes()
        self.transport.open.side_effect = [io.BytesIO(body) for body in (listed, history, detail)]
        error = self.failure(1, "article", "자동차관리법", "2", "--json")
        self.assertIn("제명 검색과 ID 연혁", error)
        self.assertIn("lsiSeq=101&efYd=20251007", error)

    def test_body_title_must_match_selected_history_title(self):
        body = self.law_body("001747", "다른 법령", "20251007", "20250406", "00001", "일부개정")
        for args in (("article", "1747", "2"), ("law", "1747", "--toc")):
            with self.subTest(command=args[0]):
                self.mock_current_details(body)
                error = self.failure(1, *args, "--json")
                self.assertIn("법령명", error)
                self.assertIn("lsiSeq=101", error)

    def test_repeal_classification_conflicts_withhold_output_in_both_directions(self):
        for listed, detail in (("일부개정", "타법폐지"), ("타법폐지", "일부개정")):
            for args in (("article", "1747", "2"), ("law", "1747", "--toc")):
                with self.subTest(listed=listed, detail=detail, command=args[0]):
                    row = self.law_row("001747", "자동차관리법", "101", "20251007", "20250406", kind=listed)
                    body = self.law_body("001747", "자동차관리법", "20251007", "20250406", "00001", detail)
                    self.transport.open.side_effect = [io.BytesIO(self.law_list([row])), io.BytesIO(body)]
                    error = self.failure(1, *args, "--json")
                    for evidence in ("폐지 여부", listed, detail, "lsiSeq=101"):
                        self.assertIn(evidence, error)

    def test_empty_article_container_cannot_complete_a_toc(self):
        detail = ET.parse(FIXTURES / "law-detail.xml").getroot()
        detail.find("조문").clear()
        self.mock_current_details(ET.tostring(detail, encoding="utf-8"))
        error = self.failure(1, "law", "1747", "--toc", "--json")
        self.assertIn("조문", error)
        self.assertIn("lsiSeq=101", error)

    def test_empty_article_container_retries_same_edition_with_jo(self):
        history = self.history_xml([("101", "20251007", "20250406")])
        detail = ET.parse(FIXTURES / "law-detail.xml").getroot()
        detail.find("조문").clear()
        fragment = (FIXTURES / "law-detail.xml").read_bytes()
        empty = ET.tostring(detail, encoding="utf-8")
        self.transport.open.side_effect = [io.BytesIO(body) for body in (history, empty, fragment)]
        result = json.loads(self.success("article", "1747", "제2조의2", "--json"))
        self.check_request(2, "lawService", "eflaw", MST="101", efYd="20251007", chrClsCd="010201", JO="000202")
        self.assertIn("첫째 항", result["text"])
        self.assertEqual(result["supplementary_status"], "unconfirmed")

    def test_later_article_is_marked_and_keeps_text_and_evidence(self):
        rows = [("101", "20251007", "20250406")]
        note = "[가지 조문 시행일 확인 자료]"
        provision = "제2조의2는 2026년 1월 1일부터 시행한다."
        body = (FIXTURES / "law-detail.xml").read_text(encoding="utf-8").replace(
            "별도 부칙 예시", provision,
        ).replace(
            "제2조의2(가지 조문)]]></조문내용>",
            f"제2조의2(가지 조문)]]></조문내용><조문참고자료>{note}</조문참고자료>",
        ).encode()
        self.mock_history_and_detail(rows, body)
        toc = json.loads(self.success("law", "1747", "--toc", "--date", "2025-11-19", "--json"))
        self.assertEqual(toc["articles"][1]["status"], "not_yet_effective")
        args = ("article", "1747", "제2조의2", "--date", "2025-11-19")
        for flags in ((), ("--json",)):
            self.mock_history_and_detail(rows, body)
            output = self.success(*args, *flags)
            self.assertIn("기준일 뒤", output if not flags else json.loads(output)["warnings"][0])
            if flags:
                result = json.loads(output)
                self.assertIn("첫째 항의 예시.", result["text"])
                self.assertEqual(result["article_notes"], [note])
                self.assertEqual(result["supplementary_provisions"][0]["text"], provision)
                self.assertIn("lsiSeq=101", result["source_url"])
            else:
                for evidence in (note, provision, "lsiSeq=101", "첫째 항의 예시."):
                    self.assertIn(evidence, output)
        self.mock_history_and_detail(rows, body)
        result = json.loads(self.success("article", "1747", "제2조의2", "--date", "2026-01-01", "--json"))
        self.assertIn("첫째 항", result["text"])

    def test_missing_article_effective_date_warns_in_both_outputs(self):
        rows = [("101", "20251007", "20250406")]
        body = (FIXTURES / "law-detail.xml").read_bytes()
        body = body.replace("<조문시행일자>20260101</조문시행일자>".encode(), b"")
        self.mock_history_and_detail(rows, body)
        result = json.loads(self.success("article", "1747", "제2조의2", "--date", "2025-11-19", "--json"))
        self.assertEqual(len(result["warnings"]), 1)
        self.assertIn("조문별 시행일 확인 불가", result["warnings"][0])
        self.mock_history_and_detail(rows, body)
        output = self.success("law", "1747", "--toc", "--date", "2025-11-19")
        self.assertIn("조문별 시행일 확인 불가", output)

    def test_repeal_boundary_uses_repeal_entry_not_empty_body(self):
        older = self.law_row("001695", "호적법", "75788", "20070405", "20061004", "08027", "타법개정")
        repeal = self.law_row("001695", "호적법", "78967", "20080101", "20070517", "08435", "타법폐지")
        history = self.law_list([repeal, older])
        body = self.law_body("001695", "호적법", "20070405", "20061004", "08027", "타법개정")
        provision = "2008년 8월 31일까지 일정한 신고 및 통보에는 종전 제109조를 적용한다."
        repeal_body = self.law_body("001695", "호적법", "20080101", "20070517", "08435", "타법폐지",
                                    self.appendix("20070517", "08435", provision))
        repeal_root = ET.fromstring(repeal_body)
        repeal_root.remove(repeal_root.find("조문"))
        repeal_body = ET.tostring(repeal_root, encoding="utf-8")
        self.transport.open.side_effect = [io.BytesIO(history), io.BytesIO(body), io.BytesIO(repeal_body)]
        self.success("article", "001695", "제2조", "--date", "2007-12-31")
        for day, args in (("2008-01-01", ("law", "001695", "--toc")), ("2008-02-01", ("article", "001695", "제109조"))):
            with self.subTest(day=day):
                self.transport.reset_mock()
                self.transport.open.side_effect = [io.BytesIO(item) for item in (history, repeal_body, body)]
                if args[0] == "law":
                    output = self.success(*args, "--date", day, "--json")
                else:
                    output, error = self.partial_result(*args, "--date", day, "--json")
                    self.assertIn("요청한 조문", error)
                result = json.loads(output)
                self.assertEqual(result["repeal_date"], "20080101")
                self.assertEqual(result["edition_status"], "repealed")
                self.assertNotIn("시험 조문", output)
                self.assertEqual(result["supplementary_provisions"][0]["text"], provision)
                self.assertIn("종전 규정 적용 여부", result["warnings"][0])
                self.check_request(1, "lawService", "eflaw", MST="78967", efYd="20080101", chrClsCd="010201")

    def test_last_historical_sunset_shows_continuing_application_provision(self):
        last = self.law_row("013179", "기업구조조정 촉진법", "231781", "20210420", "20210420",
                            "18113", "타법개정", "연혁")
        first = self.law_row("013179", "기업구조조정 촉진법", "204842", "20181016", "20181016",
                             "15855", "제정", "연혁")
        provision = ("제2조(유효기간) ① 이 법은 이 법 시행일부터 5년이 되는 날까지 효력을 가진다.\n"
                     "② 유효기간 중 협의회 소집을 통보하면 해당 관리절차에 이 법을 계속 적용한다.")
        body = self.law_body("013179", "기업구조조정 촉진법", "20210420", "20210420", "18113", "타법개정",
                             self.appendix("20181016", "15855", provision))
        for day in ("2022-01-01", "2023-10-15", "2023-10-16", "2023-11-19"):
            with self.subTest(day=day):
                history = self.law_list([last, first])
                previous = self.law_body("013179", "기업구조조정 촉진법", "20181016", "20181016", "15855", "제정")
                self.transport.open.side_effect = [io.BytesIO(item) for item in (history, body, previous)]
                result = json.loads(self.success("article", "013179", "제2조", "--date", day, "--json"))
                self.assertIn("마지막 판", result["warnings"][0])
                self.assertEqual(result["text"], "시험 조문")
                self.assertIn("유효기간 확인 필요", result["warnings"][0])
                self.assertEqual(result["supplementary_provisions"][0]["text"], provision)
                self.assertIn("lsiSeq=231781", result["source_url"])

    def test_reference_uses_id_history_before_rename(self):
        new = self.law_row("004949", "주택법 시행령", "57000", "20031130", "20031129")
        old = self.law_row("004949", "주택건설촉진법시행령", "56768", "20030701", "20030630",
                           "18046", status="연혁")
        body = self.law_body("004949", "주택건설촉진법시행령", "20030701", "20030630", "18046", "일부개정")
        following = self.law_body("004949", "주택법 시행령", "20031130", "20031129", "00001", "일부개정")
        common = [self.law_list([new, old]), body, following]
        for reference, listing in (("주택법 시행령", [self.law_list([new])]), ("004949", [])):
            with self.subTest(reference=reference):
                self.transport.open.side_effect = [io.BytesIO(item) for item in listing + common]
                out = self.success("law", reference, "--toc", "--date", "2003-07-01")
                self.assertIn("주택건설촉진법시행령", out)
                self.assertIn("법령 ID 004949", out)
                self.assertIn("lsiSeq=56768", out)

    def test_enactment_day_returns_text_and_original_staged_and_sunset_provisions(self):
        name = "전세사기피해자 지원 및 주거안정에 관한 특별법"
        rows = [self.law_row("014450", name, "251347", day, "20230601", "19425", "제정")
                for day in ("20230702", "20230601")]
        provision = ("제1조(시행일) 이 법은 공포한 날부터 시행한다. 다만, 제10조는 공포 후 1개월이 경과한 날부터 시행한다.\n"
                     "제2조(유효기간) 이 법은 시행 후 2년이 경과하는 날까지 효력을 가진다.")
        body = self.law_body("014450", name, "20230601", "20230601", "19425", "제정",
                             self.appendix("20230601", "19425", provision))
        body = body.replace("<조문번호>2</조문번호>".encode(), "<조문번호>1</조문번호>".encode())
        self.transport.open.side_effect = [io.BytesIO(self.law_list(rows)), io.BytesIO(body)]
        result = json.loads(self.success("article", "014450", "제1조", "--date", "2023-06-01", "--json"))
        self.assertEqual(result["text"], "시험 조문")
        self.assertEqual(result["selected_effective_date"], "20230601")
        self.assertIn("유효기간 확인 필요", result["warnings"][0])
        self.assertEqual(result["supplementary_provisions"][0]["text"], provision)

    def test_supplementary_exceptions_and_other_instrument_dates_are_not_applied(self):
        name = "시험법"
        row = self.law_row("001747", name, "165567", "20141230", "20141230", "12867", "제정")
        cases = [
            ("20150301", "제2조(유효기간) 이 법은 2015년 2월 28일까지 효력을 가진다. "
                         "다만, 제6조 및 제7조는 2016년 2월 29일까지 효력을 가진다."),
            ("20200101", "부칙 <다른 특별법 제100호>\n제2조(유효기간) 이 법은 2019년 12월 31일까지 효력을 가진다."),
        ]
        for day, provision in cases:
            with self.subTest(day=day):
                body = self.law_body("001747", name, "20141230", "20141230", "12867", "제정",
                                     self.appendix("20141230", "12867", provision))
                self.transport.open.side_effect = [io.BytesIO(self.law_list([row])), io.BytesIO(body)]
                out = self.success("article", "1747", "2", "--date",
                                   f"{day[:4]}-{day[4:6]}-{day[6:]}")
                self.assertIn("유효기간 확인 필요", out)
                self.assertIn(provision, out)

    def test_older_transition_remains_visible_with_selected_edition(self):
        provision = "제2조(경과조치) 시행 전에 접수한 신청에는 종전 규정을 적용한다."
        body = self.law_body("001747", "자동차관리법", "20251007", "20250406", "00001", "일부개정",
                             self.appendix("20240101", "10004", provision))
        self.mock_history_and_detail([("101", "20251007", "20250406")], body)
        result = json.loads(self.success("article", "1747", "2", "--date", "2025-11-19", "--json"))
        self.assertEqual(result["supplementary_provisions"][0]["text"], provision)
        self.assertIn("적용례, 경과조치", result["warnings"][0])

    def test_toc_marks_sunset_with_original_article_note_and_appendix(self):
        line = "[제2조의 개정규정은 2024년 12월 31일까지 유효함]"
        body = (FIXTURES / "law-detail.xml").read_text(encoding="utf-8")
        body = body.replace("</조문내용>\n      <호>", f"</조문내용>\n      <조문참고자료>{line}</조문참고자료>\n      <호>", 1)
        body = body.replace("별도 부칙 예시", "제2조(유효기간) 제2조의 개정규정은 2024년 12월 31일까지 효력을 가진다.")
        for args in (("law", "1747", "--toc"), ("article", "1747", "2")):
            with self.subTest(command=args[0]):
                self.mock_history_and_detail([("101", "20251007", "20250406")], body.encode())
                result = json.loads(self.success(*args, "--date", "2025-11-19", "--json"))
                item = result["articles"][0] if args[0] == "law" else result
                self.assertEqual(item["status"], "effective_date_reached")
                self.assertEqual(item["applicability"], "unconfirmed")
                self.assertEqual(item["article_notes"], [line])
                self.assertIn("유효기간 확인 필요", result["warnings"][0])
                self.assertIn("12월 31일까지", result["supplementary_provisions"][0]["text"])

    def test_announced_repeal_is_separate_from_supplementary_sunset(self):
        name = "유아교육지원특별회계법"
        older = self.law_row("012696", name, "273313", "20250814", "20250814", "21012", status="연혁")
        repeal = self.law_row("012696", name, "280395", "20260101", "20251223", "21228", "타법폐지", "연혁")
        body = self.law_body("012696", name, "20250814", "20250814", "21012", "일부개정",
                             self.appendix("20161220", "14395", "제2조(유효기간) 이 법은 2030년 12월 31일까지 효력을 가진다."))
        repeal_body = self.law_body("012696", name, "20260101", "20251223", "21228", "타법폐지")
        history = self.law_list([repeal, older])
        self.transport.open.side_effect = [io.BytesIO(item) for item in (history, body, repeal_body)]
        result = json.loads(self.success("article", "012696", "2", "--date", "2025-12-31", "--json"))
        self.assertEqual(result["repeal_date"], "20260101")
        self.assertIn("2030년 12월 31일", result["supplementary_provisions"][0]["text"])
        self.transport.open.side_effect = [io.BytesIO(item) for item in (history, repeal_body, body)]
        self.assertIn("폐지일 20260101", self.success("article", "012696", "2", "--date", "2026-01-01"))

    def test_annotations_survive_whole_article_and_selected_paragraph(self):
        body = (FIXTURES / "law-detail.xml").read_text(encoding="utf-8")
        note = "[단순위헌, 2021헌마1588]\n[헌법불합치, 2017헌바127]"
        body = body.replace("</조문내용>\n      <항>", f"</조문내용>\n      <조문참고자료>{note}</조문참고자료>\n      <항>")
        body = body.replace("</항내용>", "</항내용><항참고자료>첫 항 주석</항참고자료>", 1)
        body = body.replace("② 둘째 항의 예시.</항내용>", "② 둘째 항의 예시.</항내용><조문참고자료>둘째 항 주석</조문참고자료>")
        for paragraph, paragraphs in (((), ["첫 항 주석", "둘째 항 주석"]), (("2",), ["둘째 항 주석"])):
            with self.subTest(paragraph=paragraph):
                self.mock_current_details(body.encode(), body.encode())
                args = ("article", "1747", "제2조의2", *paragraph)
                result = json.loads(self.success(*args, "--json"))
                self.assertEqual(result["article_notes"], [note])
                self.assertEqual([item["text"] for item in result["paragraph_notes"]], paragraphs)
                self.assertIn("조문 또는 항 주석", result["warnings"][0])
                out = self.success(*args)
                self.assertIn(note, out)
                for text in paragraphs:
                    self.assertIn(text, out)
                if paragraph:
                    self.assertNotIn("첫 항 주석", out)

    def test_current_toc_and_article_apply_korean_today_to_returned_wording(self):
        detail = (FIXTURES / "law-detail.xml").read_bytes()
        with patch.object(law_kr, "korea_today", return_value=date(2025, 12, 31)):
            self.mock_current_details(detail, detail)
            result = json.loads(self.success("law", "1747", "--toc", "--json"))
            self.assertEqual(result["articles"][1]["status"], "not_yet_effective")
            self.assertEqual(result["reference_date"], "2025-12-31")
            output = self.success("article", "1747", "제2조의2")
            self.assertIn("기준일 뒤 시행일", output)
            self.assertIn("종전 문구", output)
        with patch.object(law_kr, "korea_today", return_value=date(2026, 1, 1)):
            self.mock_current_details(detail)
            self.assertIn("첫째 항", self.success("article", "1747", "제2조의2"))

    def test_same_mst_keeps_both_effective_dates(self):
        for day, effective, following in (("2026-12-31", "20261124", "20270101"), ("2027-01-01", "20270101", None)):
            with self.subTest(day=day):
                self.transport.open.reset_mock()
                body = self.law_body("004949", "주택법 시행령", effective, "20261124", "36860", "일부개정")
                self.transport.open.side_effect = [
                    io.BytesIO((FIXTURES / "housing-history.xml").read_bytes()), io.BytesIO(body), URLError("fixture"),
                ]
                result = json.loads(self.success("law", "004949", "--toc", "--date", day, "--json"))
                self.assertEqual((result["selected_effective_date"], result["next_effective_date"]), (effective, following))
                self.check_request(1, "lawService", "eflaw", MST="291993", efYd=effective, chrClsCd="010201")
                if effective == "20261124":
                    self.assertTrue(any(row["mst"] == "291993" and row["effective_date"] == "20270101" and "lsiSeq=291993&efYd=20270101" in row["source_url"] for row in result["related_editions"]))
                    self.transport.open.side_effect = [io.BytesIO((FIXTURES / "housing-history.xml").read_bytes()), io.BytesIO(body)]
                    self.assertIn("lsiSeq=291993&efYd=20270101", self.success("law", "004949", "--toc", "--date", day))
                if effective == "20270101":
                    self.assertEqual(result["history_status"], "시행예정")
                    self.assertEqual(
                        [(row["mst"], row["effective_date"]) for row in result["related_editions"]],
                        [("291993", "20261124")],
                    )
                    self.assertIn("lsiSeq=291993&efYd=20261124", result["related_editions"][0]["source_url"])
                    self.transport.open.side_effect = [
                        io.BytesIO((FIXTURES / "housing-history.xml").read_bytes()), io.BytesIO(body),
                    ]
                    output = self.success("law", "004949", "--toc", "--date", day)
                    self.assertIn("공식 연혁 상태 시행예정", output)
                    self.assertIn("lsiSeq=291993&efYd=20261124", output)

    def test_human_citation_includes_promulgation_date_and_number(self):
        for args in (("law", "1747", "--toc"), ("article", "1747", "2")):
            with self.subTest(command=args[0]):
                self.mock_current_details((FIXTURES / "law-detail.xml").read_bytes())
                out = self.success(*args)
                self.assertIn("공포일 20250406 / 공포번호 제00001호", out)

    def test_unknown_final_history_status_warns_in_unverified_edition(self):
        body = self.law_body("001747", "자동차관리법", "20251007", "20250406", "00001", "일부개정")
        for status in ("", "미상", "연혁"):
            with self.subTest(status=status):
                row = self.law_row("001747", "자동차관리법", "101", "20251007", "20250406", status=status)
                self.transport.open.side_effect = [io.BytesIO(self.law_list([row])), io.BytesIO(body)]
                out = self.success("law", "1747", "--toc", "--date", "2025-11-19")
                self.assertIn("마지막 판", out)

    def test_dated_list_and_detail_must_agree_on_promulgation(self):
        for published, number in (("20251201", "00001"), ("20250406", "00002")):
            with self.subTest(published=published, number=number):
                body = self.law_body("001747", "자동차관리법", "20251007", published, number, "일부개정")
                self.mock_history_and_detail([("101", "20251007", "20250406")], body)
                self.assertIn("공포일 또는 공포번호", self.failure(1, "article", "1747", "2", "--date", "2025-11-19"))

    def test_repeated_history_page_fails_for_page_number_or_duplicate_version(self):
        row = self.law_row("001747", "자동차관리법", "101", "20251007", "20250406")
        first = self.law_list([row], total=2)
        for second in (first, self.law_list([row], total=2, page=2)):
            with self.subTest(second=second):
                self.transport.open.side_effect = [io.BytesIO(first), io.BytesIO(second)]
                self.assertIn("연혁 목록 응답의 페이지", self.failure(1, "law", "1747", "--toc", "--date", "2024-01-01"))

    def test_selected_edition_keeps_every_supplement_and_links_neighbors(self):
        rows = [("103", "20270101", "20261215"), ("102", "20261124", "20261124"),
                ("101", "20260908", "20260908")]
        texts = ["\n  다른 법률의 개정\n", "공포한 날부터 시행한다."]
        units = "".join(self.appendix("20261124", number, text).removeprefix("<부칙>").removesuffix("</부칙>")
                        for number, text in zip(("09000", "00001"), texts))
        detail = self.law_body("001747", "자동차관리법", "20261124", "20261124", "00001", "일부개정",
                               f"<부칙>{units}</부칙>")
        self.mock_history_and_detail(rows, detail)
        result = json.loads(self.success("article", "1747", "2", "--date", "2026-12-02", "--json"))
        self.assertEqual([item["text"] for item in result["supplementary_provisions"]], texts)
        expected = [("101", "20260908"), ("103", "20270101")]
        self.assertEqual([(row["mst"], row["effective_date"]) for row in result["related_editions"]], expected)
        for row in result["related_editions"]:
            self.assertIn(f"lsiSeq={row['mst']}&efYd={row['effective_date']}", row["source_url"])
        self.assertEqual(self.transport.open.call_count, 2)
        self.assertEqual(len(result["warnings"]), 1)

    def test_supplement_preview_keeps_the_full_text_in_json(self):
        line = "부칙 " + "가" * 3000 + "끝 문장"
        detail = (FIXTURES / "law-detail.xml").read_text(encoding="utf-8").replace("별도 부칙 예시", line)
        self.mock_current_details(detail.encode(), detail.encode())
        args = ("article", "1747", "2")
        human = self.success(*args)
        result = json.loads(self.success(*args, "--json"))
        self.assertIn("부칙 1건 전체는 --json 또는 원문 링크", human)
        self.assertNotIn("끝 문장", human)
        self.assertEqual(result["supplementary_provisions"][0]["text"], line)

    def test_current_article_uses_full_response_and_reports_missing_supplements(self):
        detail = (FIXTURES / "law-detail.xml").read_text(encoding="utf-8")
        provision = "이 법 시행 후 최초로 체결되거나 갱신되는 계약부터 적용한다."
        detail = detail.replace("별도 부칙 예시", provision)
        for has_supplements in (True, False):
            with self.subTest(has_supplements=has_supplements):
                root = ET.fromstring(detail)
                if not has_supplements:
                    root.remove(root.find("부칙"))
                full = ET.tostring(root, encoding="utf-8")
                if root.find("부칙") is not None:
                    root.remove(root.find("부칙"))
                abridged = ET.tostring(root, encoding="utf-8")

                def respond(request, **kwargs):
                    query = parse_qs(urlsplit(request.full_url).query)
                    if "LID" in query:
                        return io.BytesIO(self.history_xml([("101", "20251007", "20250406")]))
                    return io.BytesIO(abridged if "JO" in query else full)

                self.transport.open.side_effect = respond
                args = ("article", "1747", "2")
                result = json.loads(self.success(*args, "--json"))
                human = self.success(*args)
                self.assertEqual(len(result["warnings"]), 1)
                self.assertIn("확인 필요", human)
                if has_supplements:
                    self.assertIn(provision, human)
                    self.assertEqual(result["supplementary_provisions"][0]["text"], provision)
                else:
                    self.assertIn("부칙 미확인", human)
                    self.assertEqual(result["supplementary_status"], "unconfirmed")

    def test_current_article_falls_back_to_jo_when_full_document_is_unavailable(self):
        fragment = (FIXTURES / "law-detail.xml").read_bytes()
        history = self.history_xml([("101", "20251007", "20250406")])
        payloads = (history, b"<response/>", fragment, history, b"<broken", fragment)
        self.transport.open.side_effect = [io.BytesIO(payload) for payload in payloads]
        args = ("article", "1747", "제2조의2", "1")
        result = json.loads(self.success(*args, "--json"))
        self.assertIn("첫째 항의 예시.", result["text"])
        self.assertEqual(result["supplementary_status"], "unconfirmed")
        self.assertIn("부칙 미확인", self.success(*args))
        self.check_request(1, "lawService", "eflaw", MST="101", efYd="20251007", chrClsCd="010201")
        self.check_request(2, "lawService", "eflaw", MST="101", efYd="20251007", JO="000202", chrClsCd="010201")

    def test_effect_dates_and_revision_markers_survive_in_both_outputs(self):
        day_field = "20270101:제2조의2제3항"
        unit_field = "20270201:제2조의2제3항제1호"
        detail = (FIXTURES / "law-detail.xml").read_text(encoding="utf-8").replace(
            "</기본정보>", f"<조문시행일자문자열>{day_field}</조문시행일자문자열></기본정보>",
        ).replace(
            "<조문제목>기본 조문</조문제목>",
            "<조문제목/><조문제개정유형>삭제</조문제개정유형>",
        ).replace(
            "<조문제목>가지 조문</조문제목>",
            "<조문제목>가지 조문</조문제목><조문이동이전>000300</조문이동이전><조문이동이후>000202</조문이동이후>",
        ).replace(
            "제2조(기본 조문) 표시를 확인하기 위한 예시 문장이다.", "제2조 삭제 <2025. 4. 6.>",
        ).replace("② 둘째 항의 예시.", "③ 셋째 항의 예시.").replace("<항번호>②</항번호>", "<항번호>③</항번호>")
        # Exercise the exact raw field in both the basic info and the article row.
        detail = detail.replace(
            "가지 조문</조문제목>",
            f"가지 조문</조문제목><조문시행일자문자열>{unit_field}</조문시행일자문자열>",
        )
        payload = detail.encode()
        self.mock_current_details(payload, payload, payload, payload)
        toc = json.loads(self.success("law", "1747", "--toc", "--json"))
        self.assertEqual(toc["article_effective_date_text"], day_field)
        self.assertEqual(toc["articles"][0]["article_revision_kind"], "삭제")
        self.assertIn("삭제 <2025. 4. 6.>", toc["articles"][0]["article_revision_text"])
        human_toc = self.success("law", "1747", "--toc")
        self.assertIn("삭제 <2025. 4. 6.>", human_toc)
        self.assertIn("조문 이동 이후 000202", human_toc)
        args = ("article", "1747", "제2조의2", "3")
        article = json.loads(self.success(*args, "--json"))
        self.assertEqual(article["article_effective_date_text"], day_field)
        self.assertEqual(article["article_unit_effective_date_text"], unit_field)
        self.assertEqual(article["article_moved_from"], "000300")
        self.assertEqual(article["article_moved_to"], "000202")
        self.assertEqual(len(article["warnings"]), 1)
        self.assertIn("단계 시행 확인 필요", article["warnings"][0])
        human = self.success(*args)
        self.assertIn(day_field, human)
        self.assertIn(unit_field, human)

    def test_body_keywords_do_not_override_warning_about_last_history_entry(self):
        row = self.law_row("001747", "자동차관리법", "101", "20251007", "20250406", status="연혁")
        provision = "이 영은 허가제도의 실효성을 높인다."
        note = "종전 문구 확인 자료"
        body = self.law_body("001747", "자동차관리법", "20251007", "20250406", "00001", "일부개정",
                             self.appendix("20250406", "00001", provision)).replace(
            "</조문내용>".encode(), f"</조문내용><조문참고자료>{note}</조문참고자료>".encode(),
        )
        self.transport.open.side_effect = [io.BytesIO(self.law_list([row])), io.BytesIO(body)]
        result = json.loads(self.success("article", "1747", "2", "--date", "2025-11-19", "--json"))
        self.assertIn("마지막 판", result["warnings"][0])
        self.assertEqual(result["text"], "시험 조문")
        self.assertEqual(result["article_effective_date"], "20251007")
        self.assertEqual(result["article_notes"], [note])
        self.assertEqual(result["supplementary_provisions"][0]["text"], provision)

    def test_modern_enactment_is_not_blocked_by_prior_repeal(self):
        name = "시험법"
        repeal = self.law_row("001747", name, "100", "20230101", "20220601", kind="폐지", status="연혁")
        modern = self.law_row("001747", name, "102", "20250101", "20250101", kind="제정")
        body = self.law_body("001747", name, "20250101", "20250101", "00001", "제정")
        old_body = self.law_body("001747", name, "20230101", "20220601", "00001", "폐지")
        self.transport.open.side_effect = [io.BytesIO(item) for item in (self.law_list([modern, repeal]), body, old_body)]
        result = json.loads(self.success("article", "1747", "2", "--date", "2025-03-01", "--json"))
        self.assertEqual(result["text"], "시험 조문")
        self.assertIsNone(result.get("repeal_date"))
        self.assertEqual(result["related_editions"][0]["revision_kind"], "폐지")
        self.assertNotIn("폐지일", result["warnings"][0])

    def test_current_future_law_uses_history_instead_of_quoting_future_text(self):
        expected = self.law_row("001747", "자동차관리법", "101", "20250101", "20250101")
        future = self.law_row("001747", "자동차관리법", "102", "20270101", "20261124", status="시행예정")
        current = self.law_body("001747", "자동차관리법", "20250101", "20250101", "00001", "일부개정")
        future_body = self.law_body("001747", "자동차관리법", "20270101", "20261124", "00001", "일부개정")
        bodies = {("101", "20250101"): current, ("102", "20270101"): future_body}

        def respond(request, **kwargs):
            query = parse_qs(urlsplit(request.full_url).query)
            if "LID" in query:
                return io.BytesIO(self.law_list([future, expected]))
            return io.BytesIO(bodies[query["MST"][0], query["efYd"][0]])

        for date_args in ((), ("--date", "2026-12-02")):
            with self.subTest(date_args=date_args):
                self.transport.open.reset_mock()
                self.transport.open.side_effect = respond
                status, stdout, stderr = self.run_cli("article", "1747", "2", "--json", *date_args)
                self.check_request(1, "lawService", "eflaw", MST="101", efYd="20250101", chrClsCd="010201")
                self.assertEqual((status, stderr), (0, ""))
                result = json.loads(stdout)
                self.assertEqual(result["effective_date"], "20250101")
                self.assertEqual(result["reference_date"], "2026-12-02")
                self.assertEqual(result["related_editions"][0]["history_status"], "시행예정")

    def test_one_page_duplicate_cannot_replace_the_correct_edition(self):
        history = (FIXTURES / "housing-history.xml").read_bytes()
        root = ET.fromstring(history)
        selected = next(row for row in root.findall("law") if row.findtext("시행일자") == "20260908")
        replacement = next(row for row in root.findall("law") if row.findtext("시행일자") == "20270101")
        index = list(root).index(selected)
        root.remove(selected)
        root.insert(index, replacement)
        body = self.law_body("004949", "주택법 시행령", "20260804", "20260804", "36550", "일부개정")
        self.transport.open.side_effect = [io.BytesIO(ET.tostring(root, encoding="utf-8")), io.BytesIO(body)]
        self.assertIn("중복", self.failure(1, "article", "004949", "2", "--date", "2026-11-19"))
        self.assertEqual(self.transport.open.call_count, 1)

    def test_dated_selection_reads_row_101(self):
        rows = [(str(200 + year), f"{year}0101", f"{year}0101") for year in range(2126, 2026, -1)]
        first = self.history_xml(rows).replace(b"<totalCnt>100</totalCnt>", b"<totalCnt>101</totalCnt>")
        second = self.history_xml([("101", "20251007", "20250406")], page=2).replace(
            b"<totalCnt>1</totalCnt>", b"<totalCnt>101</totalCnt>",
        )
        detail = (FIXTURES / "law-detail.xml").read_bytes()
        self.transport.open.side_effect = [io.BytesIO(first), io.BytesIO(second), io.BytesIO(detail), URLError("fixture")]
        result = json.loads(self.success("article", "1747", "2", "--date", "2025-11-19", "--json"))
        self.assertEqual(result["selected_effective_date"], "20251007")
        self.check_request(1, "lawSearch", "eflaw", LID="1747", nw="1,2,3", sort="efdes", display=100, page=2)
        self.check_request(2, "lawService", "eflaw", MST="101", efYd="20251007", chrClsCd="010201")

    def test_dated_name_lists_candidate_ids_across_pages_and_accepts_explicit_id(self):
        name = "동명 법령"
        old = self.law_row("001747", name, "101", "20230101", "20220101", kind="폐지", status="연혁")
        current = self.law_row("001748", name, "103", "20240101", "20240101")
        self.transport.open.side_effect = [
            io.BytesIO(self.law_list([old], total=2)),
            io.BytesIO(self.law_list([current], total=2, page=2)),
        ]
        error = self.failure(1, "article", name, "2", "--date", "2025-01-01", "--json")
        for evidence in ("001747", "001748", "20230101", "20240101"):
            self.assertIn(evidence, error)
        self.assertEqual(self.transport.open.call_count, 2)
        body = self.law_body("001748", name, "20240101", "20240101", "00001", "일부개정")
        self.transport.open.side_effect = [io.BytesIO(self.law_list([current])), io.BytesIO(body)]
        result = json.loads(self.success("article", "001748", "2", "--date", "2025-01-01", "--json"))
        self.assertEqual(result["law_id"], "001748")

    def test_wrong_effective_date_from_same_mst_is_rejected(self):
        other = self.law_body("004949", "주택법 시행령", "20270101", "20261124", "36860", "일부개정")
        self.transport.open.side_effect = [
            io.BytesIO((FIXTURES / "housing-history.xml").read_bytes()), io.BytesIO(other), URLError("fixture"),
        ]
        self.assertIn("시행일이 선택한 판과 일치하지 않습니다", self.failure(
            1, "article", "004949", "2", "--date", "2026-12-02", "--json",
        ))

    def appendix(self, published, number, text):
        return (f"<부칙><부칙단위><부칙공포일자>{published}</부칙공포일자><부칙공포번호>{number}</부칙공포번호>"
                f"<부칙내용>{escape(text)}</부칙내용></부칙단위></부칙>")

    def test_named_history_follows_pages_and_displays_same_name_candidate_ids(self):
        old = self.law_row("013179", "기업구조조정 촉진법", "231781", "20210420", "20210420", "18113", "타법개정")
        new = self.law_row("014555", "기업구조조정 촉진법", "257389", "20231226", "20231226", "19852", "제정")
        self.transport.open.side_effect = [
            io.BytesIO(self.law_list([new], total=2)), io.BytesIO(self.law_list([old], total=2, page=2)),
        ]
        error = self.failure(1, "history", "기업구조조정 촉진법")
        self.assertIn("013179", error)
        self.assertIn("014555", error)
        self.assertIn("20210420", error)
        self.assertIn("20231226", error)
        self.check_request(1, "lawSearch", "eflaw", nw="1,2,3", search=1, query='"기업구조조정 촉진법"', display=100, page=2)

    def test_version_promulgated_after_reference_is_withheld(self):
        earlier = self.law_row("002616", "교통사고처리특례법시행령", "14275", "19820630", "19820709", "10864", "제정")
        self.transport.open.side_effect = [io.BytesIO(self.law_list([earlier]))]
        error = self.failure(1, "law", "002616", "--toc", "--date", "1982-07-01")
        self.assertIn("19820709", error)
        self.assertIn("소급 적용", error)
        self.assertEqual(self.transport.open.call_count, 1)

    def test_json_pipe_uses_ascii_and_decodes_korean(self):
        self.mock_bodies("law-search.xml")
        output = self.success("search", "자동차관리법", "--json")
        self.assertTrue(output.isascii())
        self.assertIn("자동차관리법", [row["name"] for row in json.loads(output)])

    def test_prec_combined_docket_links_to_serial(self):
        body = b"""<PrecSearch><target>prec</target><totalCnt>1</totalCnt><page>1</page><prec>"""
        body += ("<판례일련번호>146813</판례일련번호><사건명>재산분할</사건명>"
                 "<사건번호>2009느합133,2010느합21</사건번호><선고일자>2010.09.17</선고일자>"
                 "</prec></PrecSearch>").encode()
        self.transport.open.side_effect = [io.BytesIO(body)]
        row = json.loads(self.success("prec", "재산분할", "--json"))[0]
        self.assertEqual(row["source_url"], "https://www.law.go.kr/LSW/precInfoP.do?precSeq=146813")

    def test_history_stops_after_boundary_and_reads_ties(self):
        latest = self.law_row("001747", "자동차관리법", "103", "20261124", "20261120")
        tie = self.law_row("001747", "자동차관리법", "104", "20261124", "20261121")
        earlier = self.law_row("001747", "자동차관리법", "101", "20260804", "20260804")
        for pages, selected in (([[latest, earlier]], "103"), ([[latest], [tie, earlier]], "104")):
            with self.subTest(pages=len(pages)):
                self.transport.reset_mock()
                self.transport.open.side_effect = [
                    io.BytesIO(self.law_list(rows, total=101, page=i))
                    for i, rows in enumerate(pages, 1)
                ] + [URLError("Unused later page")]
                result = json.loads(self.success("history", "1747", "--limit", "1", "--json"))
                self.assertEqual([row["mst"] for row in result], [selected])
                self.assertEqual(self.transport.open.call_count, len(pages))

    def test_error_root_cannot_be_reported_as_empty_results(self):
        self.transport.open.side_effect = [io.BytesIO(
            b"<error><target>prec</target><totalCnt>0</totalCnt><message>denied</message></error>"
        )]
        self.assertIn("목록 응답", self.failure(1, "prec", "담보권", "--json"))

    def test_echoed_auth_url_is_redacted_in_output_and_not_used_for_public_link(self):
        prefix = "https://www.law.go.kr/DRF/lawSearch.do?target=eflaw&OC="
        name = escape(f"법령 {prefix}{quote_plus(FAKE_OC)} / {FAKE_OC} / {quote(FAKE_OC)}")
        payload = self.law_list([self.law_row("001747", name, "101", "20251007", "20250406")])
        self.transport.open.side_effect = [io.BytesIO(payload), io.BytesIO(payload)]
        output = self.success("search", "법령", "--json")
        result = json.loads(output)[0]
        self.assertIn("법령", result["name"])
        self.assert_no_oc(output)
        self.assert_no_oc(result["name"])
        human = self.success("search", "법령")
        self.assertIn("(법령 ID 001747)", human)
        self.assert_no_oc(human)
        self.assertEqual(parse_qs(urlsplit(result["source_url"]).query), {"lsiSeq": ["101"], "efYd": ["20251007"]})

    def test_repeated_oc_is_redacted_before_json_encoding_and_text_preview(self):
        oc = '비밀+"경로/값'
        encoded = quote_plus(oc).lower()
        provision = "가" * (law_kr.SUPPLEMENT_PREVIEW_LIMIT - 45) + f" {oc} / {encoded}"
        body = self.law_body("001747", "자동차관리법", "20251007", "20250406", "00001", "일부개정",
                             self.appendix("20250406", "00001", provision))
        self.mock_current_details(body, body)
        with patch.dict(os.environ, {"LAW_OC": oc}):
            output = json.loads(self.success("article", "1747", "2", "--json"))
            human = self.success("article", "1747", "2")
        self.assertEqual(output["text"], "시험 조문")
        for text in (output["supplementary_provisions"][0]["text"], human):
            self.assert_no_oc(text, oc)
            self.assertNotIn(encoded, text)
            self.assertNotIn(encoded[:12], text)

    def test_cli_error_redacts_oc_echoed_in_history_candidates(self):
        encoded = quote_plus(FAKE_OC)
        rows = [self.law_row("001747", escape(f"시험법 {secret}"), mst, "20251007", "20250406")
                for mst, secret in (("101", FAKE_OC), ("102", encoded))]
        self.transport.open.side_effect = [io.BytesIO(self.law_list(rows))]
        message = self.failure(1, "article", "1747", "2", "--json")
        for evidence in ("여럿", "lsiSeq=101", "lsiSeq=102"):
            self.assertIn(evidence, message)
        self.assert_no_oc(message)

    def test_old_id_uses_the_same_edition_link_and_warning_with_or_without_date(self):
        law_id = "013179"
        name = "기업구조조정 촉진법"
        body = self.law_body(law_id, name, "20210420", "20210420", "18113", "타법개정")
        history = self.law_list([self.law_row(
            law_id, name, "231781", "20210420", "20210420", "18113", "타법개정", "연혁",
        )])

        def respond(request, **kwargs):
            query = parse_qs(urlsplit(request.full_url).query)
            return io.BytesIO(history if "LID" in query else body)

        self.transport.open.side_effect = respond
        args = ("article", law_id, "2", "--json")
        for date_args in ((), ("--date", "2026-12-02")):
            with self.subTest(date_args=date_args):
                status, stdout, stderr = self.run_cli(*args, *date_args)
                result = json.loads(stdout)
                self.assertEqual(result.get("history_status"), "연혁")
                self.assertIn("lsiSeq=231781&efYd=20210420", result["source_url"])
                self.assertIn("마지막 판", result["warnings"][0])
                self.assertEqual(result["text"], "시험 조문")
                self.assertEqual((status, stderr), (0, ""))

    def test_today_reports_already_announced_repeal_and_links_to_it(self):
        law_id = "012696"
        name = "유아교육지원특별회계법"
        current = self.law_row(law_id, name, "273313", "20250814", "20250814", "21012")
        repeal = self.law_row(law_id, name, "280395", "20260101", "20251223", "21228", "타법폐지")
        bodies = {
            ("273313", "20250814"): self.law_body(law_id, name, "20250814", "20250814", "21012", "일부개정"),
            ("280395", "20260101"): self.law_body(law_id, name, "20260101", "20251223", "21228", "타법폐지"),
        }

        def respond(request, **kwargs):
            query = parse_qs(urlsplit(request.full_url).query)
            if "LID" in query:
                return io.BytesIO(self.law_list([repeal, current]))
            return io.BytesIO(bodies[query["MST"][0], query["efYd"][0]])

        self.transport.open.side_effect = respond
        with patch.object(law_kr, "korea_today", return_value=date(2025, 12, 31)):
            args = ("article", law_id, "2", "--json")
            implicit = self.run_cli(*args)
            explicit = self.run_cli(*args, "--date", "2025-12-31")
        for index in (1, 3):
            self.check_request(index, "lawService", "eflaw", MST="273313", efYd="20250814", chrClsCd="010201")
        self.assertEqual(implicit, explicit)
        status, stdout, stderr = implicit
        self.assertEqual((status, stderr), (0, ""))
        implicit = json.loads(stdout)
        self.assertEqual(implicit["repeal_date"], "20260101")
        self.assertTrue(any("lsiSeq=280395" in row["source_url"] for row in implicit["related_editions"]))

    def test_same_name_lists_all_candidates_even_if_one_id_history_is_empty(self):
        name = "동명 법령"
        missing = self.law_row("001747", name, "101", "20230101", "20220101", status="연혁")
        current = self.law_row("001748", name, "103", "20240101", "20240101")
        responses = {
            ("query", f'"{name}"'): self.law_list([missing, current]),
            ("LID", "001747"): self.law_list([]),
            ("LID", "001748"): self.law_list([current]),
            ("MST", "103"): self.law_body("001748", name, "20240101", "20240101", "00001", "일부개정"),
        }

        def respond(request, **kwargs):
            params = parse_qs(urlsplit(request.full_url).query)
            key = next(key for key in ("MST", "LID", "query") if key in params)
            return io.BytesIO(responses[key, params[key][0]])

        self.transport.open.side_effect = respond
        error = self.failure(1, "article", name, "2", "--date", "2025-01-01", "--json")
        for evidence in ("동명", "001747", "001748", "20230101", "20240101"):
            self.assertIn(evidence, error)
        self.assertEqual(self.transport.open.call_count, 1)

    def test_conflicting_detail_status_stops_article_and_toc(self):
        body = ET.fromstring(self.law_body("001747", "자동차관리법", "20251007", "20250406", "00001", "일부개정"))
        ET.SubElement(body.find("기본정보"), "현행연혁코드").text = "연혁"
        for args in (("article", "1747", "2"), ("law", "1747", "--toc")):
            with self.subTest(command=args[0]):
                self.mock_current_details(ET.tostring(body, encoding="utf-8"))
                error = self.failure(1, *args, "--json")
                for evidence in ("공식 연혁 상태", "현행", "연혁", "lsiSeq=101"):
                    self.assertIn(evidence, error)

    def test_deleted_article_keeps_evidence_when_old_paragraph_is_requested(self):
        body = self.law_body("001747", "자동차관리법", "20251007", "20250406", "00001", "일부개정",
                             self.appendix("20250406", "00001", "삭제 부칙"))
        body = body.decode().replace("시험 조문</조문내용>", "제2조 삭제</조문내용><조문참고자료>결정 주석</조문참고자료>")
        self.mock_history_and_detail([("101", "20251007", "20250406")], body.encode())
        status, output, error = self.run_cli("article", "1747", "2", "1", "--date", "2026-12-02", "--json")
        self.assertEqual(status, 1)
        self.assertIn("요청한 항", error)
        self.assertTrue(output)
        result = json.loads(output)
        self.assertEqual((result["text_scope"], result["text"]), ("article", "제2조 삭제"))
        self.assertEqual(result["article_notes"], ["결정 주석"])
        self.assertEqual(result["supplementary_provisions"][0]["text"], "삭제 부칙")
        self.assertIn("lsiSeq=101", result["source_url"])

    def test_raw_paragraph_revision_fields_in_whole_article_and_selected_paragraph(self):
        body = (FIXTURES / "law-detail.xml").read_text(encoding="utf-8").replace(
            "<항번호>①</항번호>",
            "<항번호>①</항번호><항제개정유형> 일부개정 </항제개정유형>"
            "<항제개정일자문자열> 2025. 6. 1. </항제개정일자문자열>",
        ).encode()
        for paragraph in ((), ("1",)):
            with self.subTest(paragraph=paragraph):
                args = ("article", "1747", "제2조의2", *paragraph, "--date", "2026-12-02")
                self.mock_history_and_detail([("101", "20251007", "20250406")], body)
                result = json.loads(self.success(*args, "--json"))
                self.assertEqual(result.get("paragraph_revisions"), [{
                    "paragraph": "①", "revision_kind": " 일부개정 ", "revision_date_text": " 2025. 6. 1. ",
                }])
                self.mock_history_and_detail([("101", "20251007", "20250406")], body)
                human = self.success(*args)
                self.assertIn("항 제개정 유형", human)
                self.assertIn("2025. 6. 1.", human)

    def test_toc_and_repeal_keep_received_article_and_paragraph_notes(self):
        for kind, status in (("일부개정", "연혁"), ("타법폐지", "연혁")):
            with self.subTest(kind=kind):
                row = self.law_row("001747", "자동차관리법", "101", "20251007", "20250406", kind=kind, status=status)
                body = self.law_body("001747", "자동차관리법", "20251007", "20250406", "00001", kind)
                body = body.decode().replace("</조문내용>", "</조문내용><조문참고자료>결정 주석</조문참고자료>"
                                             "<항><항번호>①</항번호><항내용>항 원문</항내용>"
                                             "<항참고자료>항 주석</항참고자료></항>").encode()
                for args in (("law", "1747", "--toc"), ("article", "1747", "2", "1")):
                    with self.subTest(command=args[0]):
                        self.transport.open.side_effect = [io.BytesIO(self.law_list([row])), io.BytesIO(body)]
                        rc, stdout, stderr = self.run_cli(*args, "--date", "2026-12-02", "--json")
                        result = json.loads(stdout)
                        if args[0] == "law":
                            self.assertTrue(result["articles"])
                            item = result["articles"][0]
                        else:
                            item = result
                        self.assertEqual(item.get("article_notes"), ["결정 주석"])
                        self.assertEqual(item.get("paragraph_notes"), [{"paragraph": "①", "text": "항 주석"}])
                        self.assertIn("폐지" if kind == "타법폐지" else "마지막 판", result["warnings"][0])
                        self.assertEqual((rc, stderr), (0, ""))

    def test_future_moved_article_has_one_body_field_and_clear_status(self):
        body = self.law_body("001747", "자동차관리법", "20251007", "20250406", "00001", "일부개정")
        body = body.decode().replace("<조문시행일자>20251007</조문시행일자>",
                                     "<조문시행일자>20270101</조문시행일자><조문제개정유형>이동</조문제개정유형>")
        self.mock_history_and_detail([("101", "20251007", "20250406")], body.encode())
        rc, stdout, stderr = self.run_cli("article", "1747", "2", "--date", "2026-12-02", "--json")
        result = json.loads(stdout)
        self.assertNotIn("article_revision_text", result)
        self.assertEqual((result["status"], result["text"]), ("not_yet_effective", "시험 조문"))
        self.assertIn("기준일 뒤", result["warnings"][0])
        self.assertNotIn("withheld_reason", result)
        self.assertEqual((rc, stderr), (0, ""))

    def test_all_next_same_day_editions_are_linked(self):
        rows = [("103", "20270101", "20261215"), ("102", "20270101", "20261201"),
                ("101", "20251007", "20250406")]

        def respond(request, **kwargs):
            query = parse_qs(urlsplit(request.full_url).query)
            if "LID" in query:
                return io.BytesIO(self.history_xml(rows))
            _, effective, published = next(row for row in rows if row[0] == query["MST"][0])
            return io.BytesIO(self.law_body("001747", "자동차관리법", effective, published, "00001", "일부개정"))

        self.transport.open.side_effect = respond
        result = json.loads(self.success("article", "1747", "2", "--date", "2026-12-20", "--json"))
        self.assertEqual([row["mst"] for row in result["related_editions"]], ["103", "102"])
        for row in result["related_editions"]:
            self.assertIn("lsiSeq=" + row["mst"], row["source_url"])
        self.assertEqual(self.transport.open.call_count, 2)

    def test_oversize_full_version_retries_same_mst_and_effective_date_with_jo(self):
        rows = [("101", "20251007", "20250406")]
        detail = self.law_body("001747", "자동차관리법", "20251007", "20250406", "00001", "일부개정")
        self.transport.open.side_effect = [io.BytesIO(self.history_xml(rows)), io.BytesIO(b"x" * 1025), io.BytesIO(detail)]
        with patch.object(law_kr, "MAX_RESPONSE", 1024):
            result = json.loads(self.success("article", "1747", "2", "--date", "2025-11-19", "--json"))
        self.check_request(1, "lawService", "eflaw", MST="101", efYd="20251007", chrClsCd="010201")
        self.check_request(2, "lawService", "eflaw", MST="101", efYd="20251007", JO="000200", chrClsCd="010201")
        self.assertEqual((result["text"], result["supplementary_status"]), ("시험 조문", "unconfirmed"))
        self.assertIn("lsiSeq=101&efYd=20251007", result["source_url"])

    def test_human_toc_and_history_include_official_dates_and_statuses(self):
        self.mock_history_and_detail([("101", "20251007", "20250406")], (FIXTURES / "law-detail.xml").read_bytes())
        toc = self.success("law", "1747", "--toc", "--date", "2026-12-02")
        with self.subTest(command="law"):
            self.assertRegex(toc, r"제2조 기본 조문[^\n]*20251007")
            self.assertRegex(toc, r"제2조의2 가지 조문[^\n]*20260101")
        self.mock_bodies("housing-history.xml")
        history = self.success("history", "004949", "--limit", "2")
        with self.subTest(command="history"):
            self.assertRegex(history, r"20270101[^\n]*시행예정")
            self.assertRegex(history, r"20261124[^\n]*현행")

    def mock_history_and_detail(self, rows, detail):
        self.transport.open.side_effect = [io.BytesIO(self.history_xml(rows)), io.BytesIO(detail)]

    def law_row(self, law_id, name, mst, effective, published, number="00001", kind="일부개정", status="현행"):
        return (f"<law><법령ID>{law_id}</법령ID><법령명한글>{name}</법령명한글><법령일련번호>{mst}</법령일련번호>"
                f"<시행일자>{effective}</시행일자><공포일자>{published}</공포일자><공포번호>{number}</공포번호>"
                f"<제개정구분명>{kind}</제개정구분명><현행연혁코드>{status}</현행연혁코드></law>")

    def law_list(self, rows, total=None, page=1):
        count = len(rows) if total is None else total
        return (f"<LawSearch><target>eflaw</target><totalCnt>{count}</totalCnt><page>{page}</page>"
                + "".join(rows) + "</LawSearch>").encode()

    def law_body(self, law_id, name, effective, published, number, kind, appendix=""):
        return (f"<법령><기본정보><법령ID>{law_id}</법령ID><법령명_한글>{name}</법령명_한글><시행일자>{effective}</시행일자>"
                f"<공포일자>{published}</공포일자><공포번호>{number}</공포번호><제개정구분>{kind}</제개정구분></기본정보>"
                f"<조문><조문단위><조문번호>2</조문번호><조문여부>조문</조문여부><조문시행일자>{effective}</조문시행일자>"
                f"<조문내용>시험 조문</조문내용></조문단위></조문>{appendix}</법령>").encode()

    def test_credential_echo_in_interpretation_docket_never_becomes_a_link(self):
        root = ET.parse(FIXTURES / "interp-search.xml").getroot()
        encoded = quote_plus(FAKE_OC)
        for echo in (encoded, quote(encoded, safe=""), quote(quote(encoded, safe=""), safe=""),
                     encoded.replace("%2B", "%25%32%42").replace("%2F", "%25%32%46")):
            with self.subTest(echo=echo):
                root.find("expc/안건번호").text = echo
                payload = ET.tostring(root, encoding="utf-8")
                self.transport.open.side_effect = [io.BytesIO(payload), io.BytesIO(payload)]
                output = self.success("interp", "임차", "--json")
                row = json.loads(output)[0]
                human = self.success("interp", "임차")
                self.assert_no_oc(output)
                self.assert_no_oc(human)
                self.assertNotIn(quote(echo, safe=""), output)
                self.assertNotIn(quote(echo, safe=""), human)
                self.assertIsNone(row["source_url"])
                self.assertEqual(row["source_url_scope"], "unconfirmed")
                self.assertIn("330471", human)

    def test_credential_echo_split_across_xml_text_segments_never_becomes_a_link(self):
        root = ET.parse(FIXTURES / "interp-search.xml").getroot()
        docket = root.find("expc/안건번호")
        docket.text = "unit"
        ET.SubElement(docket, "span").text = "%2Boc%2F"
        docket[0].tail = "private"
        payload = ET.tostring(root, encoding="utf-8")
        self.transport.open.side_effect = [io.BytesIO(payload), io.BytesIO(payload)]
        row = json.loads(self.success("interp", "임차", "--json"))[0]
        human = self.success("interp", "임차")
        self.assert_no_oc(row["number"])
        self.assert_no_oc(human)
        self.assertIsNone(row["source_url"])
        self.assertEqual(row["source_url_scope"], "unconfirmed")

    def test_oc_does_not_change_independent_dates_links_or_fixed_status(self):
        with self.subTest(oc="2026"), patch.dict(os.environ, {"LAW_OC": "2026"}):
            history = (FIXTURES / "housing-history.xml").read_bytes()
            root = ET.parse(FIXTURES / "housing-september-article.xml").getroot()
            ET.SubElement(root.find("기본정보"), "조문시행일자문자열").text = "2026. 9. 8."
            detail = ET.tostring(root, encoding="utf-8")
            self.transport.open.side_effect = [io.BytesIO(body) for body in (history, detail, history, detail)]
            row = json.loads(self.success("law", "004949", "--toc", "--date", "2026-11-23", "--json"))
            human = self.success("law", "004949", "--toc", "--date", "2026-11-23")
            self.assertEqual(row["reference_date"], "2026-11-23")
            self.assertEqual(row["article_effective_date_text"], "2026. 9. 8.")
            self.assertIn("고른 판의 시행일 20260908", human)
            self.assertEqual(row["selected_effective_date"], "20260908")
            self.assertTrue(row["source_url"].endswith("lsiSeq=289499&efYd=20260908"))
        root = ET.parse(FIXTURES / "interp-search.xml").getroot()
        root.find("expc/안건번호").text = ""
        with self.subTest(oc="unconfirmed"), patch.dict(os.environ, {"LAW_OC": "unconfirmed"}):
            self.transport.open.side_effect = [io.BytesIO(ET.tostring(root, encoding="utf-8"))]
            row = json.loads(self.success("interp", "임차", "--json"))[0]
            self.assertEqual(row["source_url_scope"], "unconfirmed")

    def test_whole_article_with_missing_paragraph_text_retries_and_requires_complete_text(self):
        root = ET.parse(FIXTURES / "law-detail.xml").getroot()
        paragraph = root.find(".//항")
        paragraph.remove(paragraph.find("항내용"))
        incomplete = ET.tostring(root, encoding="utf-8")
        history = self.history_xml([("101", "20251007", "20250406")])
        complete = (FIXTURES / "law-detail.xml").read_bytes()
        for retry, label in ((io.BytesIO(complete), "complete"), (io.BytesIO(incomplete), "incomplete"),
                             (URLError("fixture"), "unavailable")):
            with self.subTest(retry=label):
                self.transport.reset_mock()
                self.transport.open.side_effect = [io.BytesIO(history), io.BytesIO(incomplete), retry]
                command = ("article", "1747", "제2조의2", "--json")
                if label == "complete":
                    result = json.loads(self.success(*command))
                    self.assertIn("첫째 항", result["text"])
                    self.assertEqual(result["supplementary_status"], "unconfirmed")
                else:
                    output, error = self.partial_result(*command)
                    result = json.loads(output)
                    self.assertIn("불완전", error)
                    self.assertIn("불완전", result["lookup_error"])
                    self.assertIn("lsiSeq=101", result["source_url"])
                self.check_request(2, "lawService", "eflaw", MST="101", efYd="20251007",
                                   chrClsCd="010201", JO="000202")

    def test_named_lookup_stops_when_two_searches_disagree_on_promulgation(self):
        root = ET.parse(FIXTURES / "housing-name.xml").getroot()
        september = next(row for row in root.findall("law") if row.findtext("시행일자") == "20260908")
        september.find("공포일자").text = "20260909"
        listed = ET.tostring(root, encoding="utf-8")
        history = (FIXTURES / "housing-history.xml").read_bytes()
        detail = (FIXTURES / "housing-september-article.xml").read_bytes()
        commands = (("article", "주택법 시행령", "제10조", "--date", "2026-09-08"),
                    ("law", "주택법 시행령", "--toc", "--date", "2026-09-08"),
                    ("history", "주택법 시행령", "--limit", "10"))
        for command in commands:
            with self.subTest(command=command[0]):
                self.transport.reset_mock()
                self.transport.open.side_effect = [io.BytesIO(body) for body in (listed, history, detail)]
                error = self.failure(1, *command, "--json")
                for evidence in ("제명 검색과 ID 연혁", "공포일", "20260908", "20260909", "lsiSeq=289499"):
                    self.assertIn(evidence, error)
                self.assertEqual(self.transport.open.call_count, 2)

    def test_named_history_detects_a_missing_edition_inside_limit(self):
        root = ET.parse(FIXTURES / "housing-history.xml").getroot()
        september = next(row for row in root.findall("law") if row.findtext("시행일자") == "20260908")
        root.remove(september)
        root.find("totalCnt").text = "4"
        listed = (FIXTURES / "housing-name.xml").read_bytes()
        self.transport.open.side_effect = [io.BytesIO(listed), io.BytesIO(ET.tostring(root, encoding="utf-8"))]
        error = self.failure(1, "history", "주택법 시행령", "--limit", "10", "--json")
        self.assertIn("제명 검색과 ID 연혁", error)
        self.assertIn("lsiSeq=289499&efYd=20260908", error)

    def test_one_sided_repeal_classification_has_a_comparison_warning(self):
        for listed, detail in (("", "타법폐지"), ("타법폐지", "")):
            with self.subTest(listed=listed):
                row = self.law_row("001747", "자동차관리법", "101", "20251007", "20250406", kind=listed)
                body = self.law_body("001747", "자동차관리법", "20251007", "20250406", "00001", detail)
                self.transport.open.side_effect = [io.BytesIO(self.law_list([row])), io.BytesIO(body)]
                result = json.loads(self.success("article", "1747", "2", "--json"))
                self.assertIn("폐지 여부 대조 불가", result["warnings"][0])
                self.assertEqual(result["revision_kind"], listed)
                self.assertEqual(result.get("repeal_date"), "20251007" if listed else None)

    def test_missing_requested_article_retries_even_when_another_article_exists(self):
        root = ET.parse(FIXTURES / "law-detail.xml").getroot()
        container = root.find("조문")
        container.remove(container.findall("조문단위")[-1])
        incomplete = ET.tostring(root, encoding="utf-8")
        history = self.history_xml([("101", "20251007", "20250406")])
        complete = (FIXTURES / "law-detail.xml").read_bytes()
        self.transport.open.side_effect = [io.BytesIO(body) for body in (history, incomplete, complete)]
        result = json.loads(self.success("article", "1747", "제2조의2", "--json"))
        self.assertIn("첫째 항", result["text"])
        self.assertEqual(result["supplementary_status"], "unconfirmed")
        self.check_request(2, "lawService", "eflaw", MST="101", efYd="20251007", chrClsCd="010201", JO="000202")

    def test_toc_identifies_visible_damage_and_discloses_unverifiable_omissions(self):
        root = ET.parse(FIXTURES / "law-detail.xml").getroot()
        paragraph = root.find(".//항")
        paragraph.remove(paragraph.find("항내용"))
        self.mock_current_details(ET.tostring(root, encoding="utf-8"))
        with self.subTest("visible damage"):
            self.assertIn("불완전", self.failure(1, "law", "1747", "--toc", "--json"))
        container = root.find("조문")
        container.remove(container.findall("조문단위")[-1])
        self.mock_current_details(ET.tostring(root, encoding="utf-8"))
        with self.subTest("silent omission"):
            result = json.loads(self.success("law", "1747", "--toc", "--json"))
            self.assertEqual([row["number"] for row in result["articles"]], ["제2조"])
            self.assertIn("조문단위 누락 여부", result["warnings"][0])

    def test_success_code_does_not_override_an_error_message(self):
        root = ET.parse(FIXTURES / "empty-search.xml").getroot()
        self.assertEqual(root.findtext("resultCode"), "00")
        root.find("resultMsg").text = "접근 거부"
        self.transport.open.side_effect = [io.BytesIO(ET.tostring(root, encoding="utf-8"))]
        self.assertIn("DRF가 오류", self.failure(1, "search", "없는법", "--json"))

    def test_jo_preserves_known_units_and_text(self):
        complete = (FIXTURES / "law-detail.xml").read_bytes()
        initial = ET.fromstring(complete)
        paragraph = initial.find(".//항")
        paragraph.remove(paragraph.find("항내용"))
        incomplete = ET.tostring(initial, encoding="utf-8")
        args = ("article", "1747", "제2조의2", "--json")

        for change in ("drop_unit", "change_text", "reorder_units", "repair_only"):
            with self.subTest(change=change):
                retry = ET.fromstring(complete)
                article = retry.findall("./조문/조문단위")[-1]
                first, second = article.findall("항")
                if change == "drop_unit":
                    article.remove(first)
                elif change == "change_text":
                    second.find("항내용").text = "② 다른 문구."
                elif change == "reorder_units":
                    article.remove(first)
                    article.append(first)
                self.transport.reset_mock()
                self.mock_current_details(incomplete, retry=ET.tostring(retry, encoding="utf-8"))
                if change == "repair_only":
                    result = json.loads(self.success(*args))
                    self.assertIn("첫째 항", result["text"])
                    self.assertEqual(result["supplementary_status"], "unconfirmed")
                else:
                    output, error = self.partial_result(*args)
                    result = json.loads(output)
                    self.assertIn("충돌", error)
                    self.assertIn("lsiSeq=101", result["source_url"])
                    self.assertIn("둘째 항", result["text"])
                    self.assertNotIn("다른 문구", result["text"])
                self.check_request(2, "lawService", "eflaw", MST="101", efYd="20251007",
                                   chrClsCd="010201", JO="000202")

    def test_unnumbered_leaf_requires_body(self):
        history = (FIXTURES / "housing-history.xml").read_bytes()
        complete = (FIXTURES / "housing-september-article.xml").read_bytes()
        root = ET.fromstring(complete)
        root.find(".//목내용").text = ""
        incomplete = ET.tostring(root, encoding="utf-8")
        day = ("--date", "2026-09-08", "--json")
        args = ("article", "004949", "제10조", *day)

        for retry in (complete, incomplete):
            with self.subTest(repair=retry == complete):
                self.transport.reset_mock()
                self.transport.open.side_effect = [io.BytesIO(body) for body in (history, incomplete, retry)]
                if retry == complete:
                    self.assertIn("6개층", json.loads(self.success(*args))["text"])
                else:
                    output, error = self.partial_result(*args)
                    self.assertIn("불완전", error)
                    self.assertIn("lsiSeq=289499", json.loads(output)["source_url"])
                self.check_request(2, "lawService", "eflaw", MST="289499", efYd="20260908",
                                   chrClsCd="010201", JO="001000")
        self.transport.open.side_effect = [io.BytesIO(history), io.BytesIO(incomplete)]
        self.assertIn("불완전", self.failure(1, "law", "004949", "--toc", *day))

    def test_article_identity_checks_key_and_heading_independently(self):
        for evidence in ("key_and_heading", "key", "heading"):
            with self.subTest(evidence=evidence):
                root = ET.parse(FIXTURES / "law-detail.xml").getroot()
                article = root.findall("./조문/조문단위")[-1]
                article.find("조문번호").text = "3"
                if evidence == "key":
                    article.find("조문내용").text = "제3조의2(가지 조문)"
                elif evidence == "heading":
                    del article.attrib["조문키"]
                body = ET.tostring(root, encoding="utf-8")
                for command in (("article", "1747", "제3조의2"), ("law", "1747", "--toc")):
                    with self.subTest(command=command[0]):
                        self.mock_current_details(body)
                        error = self.failure(1, *command, "--json")
                        self.assertIn("조 번호", error)
                        self.assertIn("lsiSeq=101", error)

    def test_unvalidated_date_cannot_bypass_redaction(self):
        for bad_date in ("1" * 10, "2026" + "0230"):
            with self.subTest(digits=len(bad_date)), patch.dict(os.environ, {"LAW_OC": bad_date}):
                for fixture, target, field in (("prec-search.xml", "prec", "선고일자"),
                                                ("interp-search.xml", "expc", "회신일자")):
                    root = ET.parse(FIXTURES / fixture).getroot()
                    root.find(f"{target}/{field}").text = bad_date
                    body = ET.tostring(root, encoding="utf-8")
                    self.transport.open.side_effect = [io.BytesIO(body), io.BytesIO(body)]
                    command = "prec" if target == "prec" else "interp"
                    row = json.loads(self.success(command, "검색", "--json"))[0]
                    self.assert_no_oc(row["date"], bad_date)
                    self.assert_no_oc(self.success(command, "검색"), bad_date)

    def test_missing_body_promulgation_date_is_unconfirmed(self):
        root = ET.parse(FIXTURES / "housing-september-article.xml").getroot()
        root.find("기본정보/공포일자").text = ""
        for args in (("article", "004949", "제10조"), ("law", "004949", "--toc")):
            with self.subTest(command=args[0]):
                self.transport.open.side_effect = [
                    io.BytesIO((FIXTURES / "housing-history.xml").read_bytes()),
                    io.BytesIO(ET.tostring(root, encoding="utf-8")),
                ]
                error = self.failure(1, *args, "--date", "2026-09-08", "--json")
                for evidence in ("공포일", "대조 불가", "lsiSeq=289499&efYd=20260908"):
                    self.assertIn(evidence, error)

    def test_matching_title_survives_output_redaction(self):
        overlapping = "주" + "택"
        title = f"{overlapping}법 시행령"
        with patch.dict(os.environ, {"LAW_OC": overlapping}):
            for args in (("article", title, "제10조", "--date", "2026-09-08"),
                         ("law", title, "--toc", "--date", "2026-09-08"),
                         ("history", title, "--limit", "1")):
                with self.subTest(command=args[0]):
                    fixtures = ["housing-name.xml", "housing-history.xml"]
                    if args[0] != "history":
                        fixtures.append("housing-september-article.xml")
                    self.mock_bodies(*fixtures)
                    result = json.loads(self.success(*args, "--json"))
                    row = result[0] if isinstance(result, list) else result
                    self.assertEqual(row["name"], "[가림]법 시행령")
                    self.assertNotIn("requested_name", row)
                    self.assert_no_oc(json.dumps(result, ensure_ascii=False), overlapping)
                    self.mock_bodies(*fixtures)
                    self.assert_no_oc(self.success(*args), overlapping)

            body = ET.parse(FIXTURES / "housing-september-article.xml").getroot()
            body.find("기본정보/법령명_한글").text = "[가림]법 시행령"
            self.transport.open.side_effect = [
                io.BytesIO((FIXTURES / "housing-history.xml").read_bytes()),
                io.BytesIO(ET.tostring(body, encoding="utf-8")),
            ]
            error = self.failure(1, "article", "004949", "제10조", "--date", "2026-09-08", "--json")
            self.assertIn("법령명이", error)
            self.assert_no_oc(error, overlapping)

    def test_missing_requested_paragraph_uses_same_edition_jo(self):
        complete = (FIXTURES / "law-detail.xml").read_bytes()
        root = ET.fromstring(complete)
        article = root.findall("./조문/조문단위")[-1]
        article.remove(article.find("항"))
        self.mock_current_details(ET.tostring(root, encoding="utf-8"), retry=complete)
        result = json.loads(self.success("article", "1747", "제2조의2", "제1항", "--json"))
        self.assertEqual(result["text_scope"], "paragraph")
        self.assertIn("첫째 항", result["text"])
        self.assertNotIn("둘째 항", result["text"])
        self.assertEqual(self.transport.open.call_count, 3)
        self.check_request(2, "lawService", "eflaw", MST="101", efYd="20251007",
                           chrClsCd="010201", JO="000202")

    def test_duplicate_response_status_is_rejected(self):
        for field, statuses in (("resultMsg", ("접근 거부", "success")),
                                ("resultCode", ("99", "00"))):
            for repeated in statuses:
                with self.subTest(field=field, repeated=repeated):
                    root = ET.parse(FIXTURES / "empty-search.xml").getroot()
                    ET.SubElement(root, field).text = repeated
                    self.transport.open.side_effect = [io.BytesIO(ET.tostring(root, encoding="utf-8"))]
                    self.assertIn("DRF가 오류", self.failure(1, "search", "없는법", "--json"))
        self.mock_bodies("empty-search.xml")
        self.assertEqual(json.loads(self.success("search", "없는법", "--json")), [])

    def test_named_history_validates_only_comparison_window(self):
        listed = ET.parse(FIXTURES / "housing-name.xml").getroot()
        history = ET.parse(FIXTURES / "housing-history.xml").getroot()
        oldest = listed.findall("law")[-1]
        oldest.find("공포일자").text = ""
        title = "주택법 시행령"
        args = ("history", title, "--json", "--limit")
        for limit in ("1", "5"):
            with self.subTest(limit=limit):
                self.transport.reset_mock()
                self.transport.open.side_effect = [
                    io.BytesIO(ET.tostring(root, encoding="utf-8")) for root in (listed, history)
                ]
                if limit == "1":
                    rows = json.loads(self.success(*args, limit))
                    self.assertEqual([row["effective_date"] for row in rows], ["20270101"])
                else:
                    error = self.failure(1, *args, limit)
                    self.assertIn("공포일", error)
                    self.assertIn("lsiSeq=287309&efYd=20260701", error)
                self.assertEqual(self.transport.open.call_count, 2)

        for root in (listed, history):
            row = next(row for row in root.findall("law") if row.findtext("법령일련번호") == "287309")
            row.find("시행일자").text = "20270101"
        self.transport.open.side_effect = [
            io.BytesIO(ET.tostring(root, encoding="utf-8")) for root in (listed, history)
        ]
        error = self.failure(1, *args, "1")
        self.assertIn("공포일", error)
        self.assertIn("lsiSeq=287309&efYd=20270101", error)

    def test_readme_toc_commands_cross_the_november_boundary_with_mocked_bodies(self):
        history = (FIXTURES / "housing-history.xml").read_bytes()
        september = (FIXTURES / "housing-september-article.xml").read_bytes()
        november = self.law_body("004949", "주택법 시행령", "20261124", "20261124", "36860", "일부개정")
        for day, effective, mst, body in (("2026-11-23", "20260908", "289499", september),
                                          ("2026-11-24", "20261124", "291993", november)):
            with self.subTest(day=day):
                self.transport.reset_mock()
                self.transport.open.side_effect = [io.BytesIO(history), io.BytesIO(body)]
                result = json.loads(self.success("law", "004949", "--toc", "--date", day, "--json"))
                self.assertEqual((result["reference_date"], result["selected_effective_date"]), (day, effective))
                self.assertTrue(result["source_url"].endswith(f"lsiSeq={mst}&efYd={effective}"))
                self.check_request(1, "lawService", "eflaw", MST=mst, efYd=effective, chrClsCd="010201")

    def test_jo_cannot_change_or_drop_article_and_paragraph_metadata(self):
        fields = (
            ("조문시행일자", "20260101", "20251007"),
            ("조문시행일자문자열", "2026. 1. 1.", "2025. 10. 7."),
            ("조문제개정유형", "일부개정", "전부개정"),
            ("조문이동이전", "000103", "000104"),
            ("조문이동이후", "000300", "000400"),
            ("항/항제개정유형", "일부개정", "전부개정"),
            ("항/항제개정일자문자열", "2026. 1. 1.", "2025. 10. 7."),
        )
        for path, original, updated in fields:
            for replacement in (updated, None):
                with self.subTest(path=path, replacement=replacement):
                    initial = ET.parse(FIXTURES / "law-detail.xml").getroot()
                    target = initial.findall("./조문/조문단위")[-1]
                    parent = target.find("항") if "/" in path else target
                    field = path.rsplit("/", 1)[-1]
                    existing = parent.find(field)
                    if existing is None:
                        existing = ET.SubElement(parent, field)
                    existing.text = original
                    retry = ET.fromstring(ET.tostring(initial, encoding="utf-8"))
                    newer = retry.findall("./조문/조문단위")[-1]
                    newer_parent = newer.find("항") if "/" in path else newer
                    if replacement is None:
                        newer_parent.remove(newer_parent.find(field))
                    else:
                        newer_parent.find(field).text = replacement
                    missing = target.find("항")
                    missing.remove(missing.find("항내용"))
                    self.transport.reset_mock()
                    self.mock_current_details(ET.tostring(initial, encoding="utf-8"),
                                              retry=ET.tostring(retry, encoding="utf-8"))
                    output, error = self.partial_result(
                        "article", "1747", "제2조의2", "--date", "2025-11-19", "--json")
                    self.assertIn("충돌", error)
                    result = json.loads(output)
                    self.assertEqual(result["status"], "not_yet_effective")
                    self.assertIn("둘째 항", result["text"])
                    self.assertNotIn("첫째 항의 예시", result["text"])

    def test_jo_cannot_drop_the_known_edition_schedule(self):
        initial = ET.parse(FIXTURES / "law-detail.xml").getroot()
        first = initial.findall("./조문/조문단위")[-1].find("항")
        first.remove(first.find("항내용"))
        schedule = "2026. 1. 1."
        ET.SubElement(initial.find("기본정보"), "조문시행일자문자열").text = schedule
        complete = (FIXTURES / "law-detail.xml").read_bytes()
        self.mock_current_details(ET.tostring(initial, encoding="utf-8"), retry=complete)
        output, error = self.partial_result("article", "1747", "제2조의2", "--json")
        self.assertIn("단계 시행 정보가 충돌", error)
        self.assertEqual(json.loads(output)["article_effective_date_text"], schedule)

    def test_unclassified_unit_cannot_discard_known_article_evidence(self):
        complete = ET.parse(FIXTURES / "law-detail.xml").getroot()
        first = complete.find("./조문/조문단위")
        first.remove(first.find("조문여부"))
        retry = ET.parse(FIXTURES / "law-detail.xml").getroot()
        retry.findall("./조문/조문단위")[-1].find("항/항내용").text = "① 재조회에서 달라진 문구."
        self.mock_current_details(ET.tostring(complete, encoding="utf-8"), retry=ET.tostring(retry, encoding="utf-8"))
        status, output, error = self.run_cli("article", "1747", "제2조의2", "--json")
        self.assertEqual(status, 1)
        self.assertIn("lsiSeq=101", output + error)
        self.assertNotIn("재조회에서 달라진 문구", output)

    def test_conflicting_paragraph_markers_cannot_be_used_as_body(self):
        root = ET.parse(FIXTURES / "law-detail.xml").getroot()
        first, second = root.findall("./조문/조문단위")[-1].findall("항")
        first.find("항번호").text, second.find("항번호").text = "2", "1"
        for args in (("article", "1747", "제2조의2", "제1항"),
                     ("article", "1747", "제2조의2"), ("law", "1747", "--toc")):
            with self.subTest(args=args):
                body = ET.tostring(root, encoding="utf-8")
                self.mock_current_details(body, retry=body)
                status, output, error = self.run_cli(*args, "--json")
                self.assertEqual((status, output), (1, ""))
                self.assertIn("충돌", error)
                self.assertIn("lsiSeq=101", error)

    def test_title_only_article_remains_incomplete_until_body_is_restored(self):
        complete = (FIXTURES / "law-detail.xml").read_bytes()
        root = ET.fromstring(complete)
        article = root.findall("./조문/조문단위")[-1]
        for paragraph in article.findall("항"):
            article.remove(paragraph)
        heading_only = ET.tostring(root, encoding="utf-8")
        args = ("article", "1747", "제2조의2", "--json")
        self.mock_current_details(heading_only, retry=heading_only)
        output, error = self.partial_result(*args)
        self.assertIn("불완전", error)
        self.assertIn("lsiSeq=101", json.loads(output)["source_url"])
        self.mock_current_details(heading_only, retry=complete)
        self.assertIn("첫째 항", json.loads(self.success(*args))["text"])
        self.mock_current_details(heading_only)
        self.assertIn("불완전", self.failure(1, "law", "1747", "--toc"))

    def test_duplicate_effective_dates_in_both_histories_fail_before_selection(self):
        named = ET.parse(FIXTURES / "housing-name.xml").getroot()
        history = ET.parse(FIXTURES / "housing-history.xml").getroot()
        for root in (named, history):
            september = next(row for row in root.findall("law") if row.findtext("법령일련번호") == "289499")
            september.find("시행일자").text = "20261201"
            ET.SubElement(september, "시행일자").text = "20260908"
        august = next(row for row in history.findall("law") if row.findtext("시행일자") == "20260804")
        detail = self.law_body("004949", "주택법 시행령", "20260804", august.findtext("공포일자"),
                               august.findtext("공포번호"), august.findtext("제개정구분명"))
        detail = detail.decode().replace("<조문번호>2</조문번호>", "<조문번호>10</조문번호>")
        detail = detail.replace("시험 조문", "5개층")
        responses = (ET.tostring(named, encoding="utf-8"), ET.tostring(history, encoding="utf-8"), detail.encode())
        self.transport.open.side_effect = [io.BytesIO(response) for response in responses]
        error = self.failure(1, "article", "주택법 시행령", "제10조", "--date", "2026-11-19", "--json")
        self.assertIn("중복", error)
        self.assertIn("시행일자", error)
        self.assertEqual(self.transport.open.call_count, 1)

    def test_law_list_accepts_equivalent_but_rejects_conflicting_promulgation_numbers(self):
        listed = ET.parse(FIXTURES / "housing-history.xml").getroot()
        newest = listed.find("law")
        number = newest.findtext("공포번호")
        repeated = ET.SubElement(newest, "공포번호")
        repeated.text = "0" + number
        self.transport.open.side_effect = [io.BytesIO(ET.tostring(listed, encoding="utf-8"))]
        args = ("history", "004949", "--limit", "1", "--json")
        self.assertEqual(json.loads(self.success(*args))[0]["promulgation_number"], number)
        repeated.text = "9" + number
        self.transport.open.side_effect = [io.BytesIO(ET.tostring(listed, encoding="utf-8"))]
        self.assertIn("공포번호가 충돌", self.failure(1, *args))

    def test_duplicate_list_headers_cannot_be_reported_as_empty_search(self):
        for field, second in (("target", "prec"), ("page", "2"), ("totalCnt", "5")):
            with self.subTest(field=field):
                root = ET.parse(FIXTURES / "empty-search.xml").getroot()
                ET.SubElement(root, field).text = second
                self.transport.open.side_effect = [io.BytesIO(ET.tostring(root, encoding="utf-8"))]
                error = self.failure(1, "search", "없는법", "--json")
                self.assertIn("중복", error)
                self.assertIn(field, error)
        self.mock_bodies("empty-search.xml")
        self.assertEqual(json.loads(self.success("search", "없는법", "--json")), [])

    def test_id_history_validates_promulgation_through_the_effective_date_limit(self):
        history = ET.parse(FIXTURES / "housing-history.xml").getroot()
        oldest = next(row for row in history.findall("law") if row.findtext("법령일련번호") == "287309")
        oldest.find("공포일자").text = ""
        self.transport.open.side_effect = [io.BytesIO(ET.tostring(history, encoding="utf-8"))]
        args = ("history", "004949", "--json", "--limit", "1")
        result = json.loads(self.success(*args))
        self.assertEqual([row["effective_date"] for row in result], ["20270101"])
        oldest.find("시행일자").text = "20270101"
        self.transport.open.side_effect = [io.BytesIO(ET.tostring(history, encoding="utf-8"))]
        self.assertIn("공포일", self.failure(1, *args))

    def test_current_search_rejects_explicitly_noncurrent_editions(self):
        for status in ("시행예정", "연혁"):
            with self.subTest(status=status):
                row = self.law_row("004949", "주택법 시행령", "291993", "20270101", "20261124", status=status)
                self.transport.open.side_effect = [io.BytesIO(self.law_list([row]))]
                self.assertIn("현행", self.failure(1, "search", "주택법 시행령", "--json"))
                self.transport.open.side_effect = [io.BytesIO(self.law_list([row]))]
                result = json.loads(self.success("history", "004949", "--json"))
                self.assertEqual(result[0]["history_status"], status)

    def test_name_history_groups_padded_spellings_of_the_same_law_id(self):
        name = "자동차관리법"
        listing = self.law_list([
            self.law_row("001747", name, "102", "20260101", "20250406"),
            self.law_row("1747", name, "101", "20251007", "20250406"),
        ])
        self.transport.open.side_effect = [io.BytesIO(listing), io.BytesIO(listing)]
        rows = json.loads(self.success("history", name, "--json"))
        self.assertEqual([row["law_id"] for row in rows], ["001747", "1747"])
        self.check_request(1, "lawSearch", "eflaw", LID="001747", nw="1,2,3", sort="efdes", display=100, page=1)

    def test_every_date_argument_must_be_valid_even_when_overridden(self):
        for command in (("article", "1747", "제2조"), ("law", "1747", "--toc")):
            with self.subTest(command=command):
                self.mock_current_details((FIXTURES / "law-detail.xml").read_bytes())
                dates = ("--date", "2026-02-29", "--date", "2026-09-08")
                self.assertIn("--date", self.failure(2, *command, *dates, "--json"))

    def test_conflicting_article_unit_kinds_cannot_hide_the_known_article(self):
        original = ET.parse(FIXTURES / "law-detail.xml").getroot()
        article = original.findall("./조문/조문단위")[-1]
        article.find("조문여부").text = "전문"
        ET.SubElement(article, "조문여부").text = "조문"
        retry = ET.parse(FIXTURES / "law-detail.xml").getroot()
        retry.findall("./조문/조문단위")[-1].find("항/항내용").text = "① 재조회에서 달라진 문구."
        self.mock_current_details(ET.tostring(original, encoding="utf-8"), retry=ET.tostring(retry, encoding="utf-8"))
        error = self.failure(1, "article", "1747", "제2조의2", "--json")
        self.assertIn("조문여부", error)
        self.assertIn("lsiSeq=101", error)

    def test_all_paragraph_body_fields_must_agree_with_the_paragraph_number(self):
        original = ET.parse(FIXTURES / "law-detail.xml").getroot()
        paragraph = original.findall("./조문/조문단위")[-1].find("항")
        more = ET.SubElement(paragraph, "항내용")
        more.text = "② 다른 항의 예시."
        args = ("article", "1747", "제2조의2", "제1항", "--json")
        self.mock_current_details(ET.tostring(original, encoding="utf-8"))
        error = self.failure(1, *args)
        self.assertIn("충돌", error)
        self.assertIn("lsiSeq=101", error)
        more.text = "첫째 항 본문 계속."
        self.mock_current_details(ET.tostring(original, encoding="utf-8"))
        self.assertIn(more.text, json.loads(self.success(*args))["text"])
        paragraph.find("항내용").text = ""
        self.mock_current_details(ET.tostring(original, encoding="utf-8"))
        result = json.loads(self.success(*args))
        self.assertEqual(result["text_scope"], "paragraph")
        self.assertIn(more.text, result["text"])

    def test_header_only_detection_does_not_depend_on_the_structured_title(self):
        original = ET.parse(FIXTURES / "law-detail.xml").getroot()
        article = original.findall("./조문/조문단위")[-1]
        article.find("조문제목").text = "그 밖의 제목"
        for paragraph in article.findall("항"):
            article.remove(paragraph)
        heading = "제2조의2(가지 조문(중첩 (괄호)))"
        article.find("조문내용").text = heading
        body = ET.tostring(original, encoding="utf-8")
        self.mock_current_details(body, retry=body)
        output, error = self.partial_result("article", "1747", "제2조의2", "--json")
        self.assertIn("불완전", error)
        self.assertEqual(json.loads(output)["text"], heading)
        ET.SubElement(article, "조문내용").text = "(별도 본문)"
        self.mock_current_details(ET.tostring(original, encoding="utf-8"))
        self.assertIn("별도 본문", json.loads(self.success("article", "1747", "제2조의2", "--json"))["text"])

    def test_duplicate_detail_effective_date_cannot_confirm_an_edition(self):
        original = ET.parse(FIXTURES / "law-detail.xml").getroot()
        ET.SubElement(original.find("기본정보"), "시행일자").text = "20261201"
        self.mock_current_details(ET.tostring(original, encoding="utf-8"))
        error = self.failure(1, "article", "1747", "제2조의2", "--json")
        self.assertIn("시행일자", error)
        self.assertIn("중복", error)
        self.assertIn("lsiSeq=101", error)

    def test_later_article_fragment_identity(self):
        root = ET.parse(FIXTURES / "law-detail.xml").getroot()
        unit = root.findall("./조문/조문단위")[-1]
        extra = ET.SubElement(unit, "조문내용")
        for command in (("article", "1747", "제2조의2"), ("law", "1747", "--toc")):
            extra.text = "제3조(다른 조문) 본문"
            self.mock_current_details(ET.tostring(root, encoding="utf-8"))
            self.assertIn("충돌", self.failure(1, *command, "--json"))
            extra.text = "이어지는 정상 문구"
            self.mock_current_details(ET.tostring(root, encoding="utf-8"))
            self.success(*command, "--json")

    def test_preamble_cannot_hide_article(self):
        root = ET.parse(FIXTURES / "law-detail.xml").getroot()
        unit = root.findall("./조문/조문단위")[-1]
        for command in (("article", "1747", "제2조의2"), ("law", "1747", "--toc")):
            unit.find("조문여부").text = "전문"
            self.mock_current_details(ET.tostring(root, encoding="utf-8"), retry=(FIXTURES / "law-detail.xml").read_bytes())
            self.assertIn("충돌", self.failure(1, *command, "--json"))
            unit.find("조문여부").text = "조문"
            self.mock_current_details(ET.tostring(root, encoding="utf-8"))
            self.success(*command, "--json")

    def test_retry_detail_metadata_conflicts(self):
        for field, first, second in (("제개정구분", "폐지", "일부개정"),
                                     ("현행연혁코드", "연혁", "현행"),
                                     ("공포번호", "00001", "00002")):
            with self.subTest(field=field):
                history = ET.fromstring(self.history_xml([("101", "20251007", "20250406")]))
                list_field = {"제개정구분": "제개정구분명", "현행연혁코드": "현행연혁코드", "공포번호": "공포번호"}[field]
                row = history.find("law")
                for item in row.findall(list_field):
                    row.remove(item)
                full = ET.parse(FIXTURES / "law-detail.xml").getroot()
                retry = ET.parse(FIXTURES / "law-detail.xml").getroot()
                for root, text in ((full, first), (retry, second)):
                    info = root.find("기본정보")
                    item = info.find(field)
                    if item is None:
                        item = ET.SubElement(info, field)
                    item.text = text
                full.findall("./조문/조문단위")[-1].find("항/항내용").text = ""
                def run():
                    self.transport.open.side_effect = [io.BytesIO(ET.tostring(root, encoding="utf-8")) for root in (history, full, retry)]
                    return self.run_cli("article", "1747", "제2조의2", "제1항", "--json")
                status, _, error = run()
                self.assertEqual(status, 1, (field, error))
                self.assertIn("충돌", error)
                retry.find("기본정보/" + field).text = first
                status, _, error = run()
                self.assertEqual(status, 0, error)

    def test_revision_markers_are_not_article_body(self):
        for marker in ("<개정 2025. 1. 1.>", "[전문개정 2025. 1. 1.]"):
            with self.subTest(marker=marker):
                self.assertTrue(law_kr.only_article_heading("제2조의2(가지 조문) " + marker))
                self.assertFalse(law_kr.only_article_heading("제2조의2(가지 조문) 본문 " + marker))
                self.assertFalse(law_kr.only_article_heading("제2조 삭제"))

    def test_revision_heading_cli_retries_and_toc_fails(self):
        for marker in ("<개정 2025. 1. 1.>", "[전문개정 2025. 1. 1.]"):
            with self.subTest(marker=marker):
                root = ET.parse(FIXTURES / "law-detail.xml").getroot()
                unit = root.findall("./조문/조문단위")[-1]
                for paragraph in unit.findall("항"):
                    unit.remove(paragraph)
                unit.find("조문내용").text = "제2조의2(가지 조문) " + marker
                body = ET.tostring(root, encoding="utf-8")
                self.transport.reset_mock()
                self.mock_current_details(body, retry=body)
                self.partial_result("article", "1747", "제2조의2", "--json")
                self.assertEqual(self.transport.open.call_count, 3)
                self.mock_current_details(body)
                self.assertIn("불완전", self.failure(1, "law", "1747", "--toc", "--json"))

    def test_opener_disables_redirects_to_keep_oc_at_fixed_origin(self):
        self.mock_bodies("law-search.xml")
        self.success("search", "법")
        handler, = self.opener_factory.call_args.args
        request = self.transport.open.call_args.args[0]
        self.assertIsNone(handler.redirect_request(request, None, 302, "Found", {}, "https://example.invalid/"))


    def test_first_heading_and_citations(self):
        for space in ("", " "):
            root = ET.parse(FIXTURES / "law-detail.xml").getroot()
            unit = root.findall("./조문/조문단위")[-1]
            for para in unit.findall("항"):
                unit.remove(para)
            unit.find("조문내용").text = "제3조(목적)" + space + "이 법은 신고 절차를 정한다."
            body = ET.tostring(root, encoding="utf-8")
            for args in (("article", "1747", "제2조의2"), ("article", "1747", "제2조"), ("law", "1747", "--toc")):
                with self.subTest(space=space, args=args):
                    self.mock_current_details(body)
                    self.assertIn("충돌", self.failure(1, *args, "--json"))
        for separator in (" ", "\n"):
            for citation in ("제3조(정의)를 준용한다.", "제3조(정의) 를 준용한다.", "제3조(정의) 및 제4조에 따른다.", "제3조(정의)로 정한 바에 따른다."):
                root = ET.parse(FIXTURES / "law-detail.xml").getroot()
                unit = root.findall("./조문/조문단위")[-1]
                unit.find("조문내용").text = "제2조의2(가지 조문) 이 경우" + separator + citation
                self.mock_current_details(ET.tostring(root, encoding="utf-8"))
                with self.subTest(separator=separator, citation=citation):
                    result = json.loads(self.success("article", "1747", "제2조의2", "--json"))
                    self.assertIn(citation, result["text"])

    def test_retry_and_split_citation(self):
        initial = ET.parse(FIXTURES / "law-detail.xml").getroot()
        unit = initial.findall("./조문/조문단위")[-1]
        for para in unit.findall("항"):
            unit.remove(para)
        unit.find("조문내용").text = ""
        retry = ET.parse(FIXTURES / "law-detail.xml").getroot()
        retry_unit = retry.findall("./조문/조문단위")[-1]
        for para in retry_unit.findall("항"):
            retry_unit.remove(para)
        retry_unit.find("조문내용").text = "제3조(목적)이 법은 신고 절차를 정한다."
        self.mock_current_details(ET.tostring(initial, encoding="utf-8"), retry=ET.tostring(retry, encoding="utf-8"))
        self.assertIn("충돌", self.failure(1, "article", "1747", "제2조의2", "--json"))
        for gap in ("", " "):
            root = ET.parse(FIXTURES / "law-detail.xml").getroot()
            unit = root.findall("./조문/조문단위")[-1]
            unit.find("조문내용").text = "제2조의2(가지 조문) 이 경우"
            extra = ET.Element("조문내용")
            extra.text = "제3조(정의)" + gap + "및 제4조에 따른다."
            unit.insert(list(unit).index(unit.find("항")), extra)
            self.mock_current_details(ET.tostring(root, encoding="utf-8"))
            result = json.loads(self.success("article", "1747", "제2조의2", "--json"))
            self.assertLess(result["text"].index("제3조(정의)"), result["text"].index("첫째 항"))

    def test_nested_duplicate_and_items(self):
        for mode in ("nested", "item", "retry_nested", "retry_item"):
            root = ET.parse(FIXTURES / "law-detail.xml").getroot()
            unit = root.findall("./조문/조문단위")[-1]
            para = unit.find("항")
            if mode.endswith("nested"):
                nested = ET.SubElement(para, "항")
                ET.SubElement(nested, "항번호").text = "제1항"
                ET.SubElement(nested, "항내용").text = "① 이를 허용하지 아니한다."
                if not mode.startswith("retry"):
                    para.find("항내용").text = "① 이를 허용한다."
            else:
                item = ET.SubElement(para, "호")
                ET.SubElement(item, "호번호").text = "1."
                ET.SubElement(item, "호내용").text = "1. 이를 허용하지 아니한다."
            bad = ET.tostring(root, encoding="utf-8")
            if mode.startswith("retry"):
                initial = ET.parse(FIXTURES / "law-detail.xml").getroot()
                initial.findall("./조문/조문단위")[-1].find("항/호/목/목내용").text = ""
                with self.subTest(mode=mode):
                    self.mock_current_details(ET.tostring(initial, encoding="utf-8"), retry=bad)
                    self.assertIn("중복", self.failure(1, "article", "1747", "제2조의2", "--json"))
            else:
                for args in (("article", "1747", "제2조의2", "제1항"), ("article", "1747", "제2조의2"), ("law", "1747", "--toc")):
                    with self.subTest(mode=mode, args=args):
                        self.mock_current_details(bad)
                        self.assertIn("중복", self.failure(1, *args, "--json"))
        grouping = ET.fromstring("<조문단위><항><호><호내용>첫째</호내용></호></항><항><호><호내용>둘째</호내용></호></항></조문단위>")
        law_kr.check_paragraph_headings(grouping)
        root = ET.parse(FIXTURES / "law-detail.xml").getroot()
        unit = root.findall("./조문/조문단위")[-1]
        unit.append(ET.fromstring("<항><호><호번호>1.</호번호><호내용>1. 묶음의 정상 호.</호내용></호></항>"))
        self.mock_current_details(ET.tostring(root, encoding="utf-8"))
        self.assertIn("묶음의 정상 호", json.loads(self.success("article", "1747", "제2조의2", "--json"))["text"])

    def test_preamble_later_line_and_normal_chapter(self):
        root = ET.parse(FIXTURES / "law-detail.xml").getroot()
        unit = root.findall("./조문/조문단위")[-1]
        unit.attrib.clear()
        unit.find("조문여부").text = "전문"
        for para in unit.findall("항"):
            unit.remove(para)
        unit.find("조문내용").text = "제2장 적용 범위\n제2조의2(가지 조문) 이를 허용한다."
        retry = ET.parse(FIXTURES / "law-detail.xml").getroot()
        retry.findall("./조문/조문단위")[-1].find("조문내용").text = "제2조의2(가지 조문) 이를 허용하지 아니한다."
        body = ET.tostring(root, encoding="utf-8")
        for args in (("article", "1747", "제2조의2"), ("law", "1747", "--toc")):
            with self.subTest(args=args):
                self.mock_current_details(body, retry=ET.tostring(retry, encoding="utf-8"))
                self.assertIn("충돌", self.failure(1, *args, "--json"))
        unit.find("조문내용").text = "제2장 적용 범위\n제1절 총칙"
        self.mock_current_details(ET.tostring(root, encoding="utf-8"))
        self.success("law", "1747", "--toc", "--json")

    def test_heading_identity_and_citation(self):
        for mode in ("nested", "newline"):
            root = ET.parse(FIXTURES / "law-detail.xml").getroot()
            unit = root.findall("./조문/조문단위")[-1]
            if mode == "nested":
                ET.SubElement(unit.find("항"), "조문내용").text = "제3조(다른 조문) 다른 문구."
            else:
                unit.find("조문내용").text += "\n제3조(다른 조문) 이 규정을 따른다."
            body = ET.tostring(root, encoding="utf-8")
            for args in (("article", "1747", "제2조의2", "제1항"), ("law", "1747", "--toc")):
                with self.subTest(mode=mode, args=args):
                    self.mock_current_details(body)
                    self.assertIn("충돌", self.failure(1, *args, "--json"))
        for split in (False, True):
            root = ET.parse(FIXTURES / "law-detail.xml").getroot()
            unit = root.findall("./조문/조문단위")[-1]
            unit.find("조문내용").text = "제2조의2(가지 조문) 이 경우" + ("" if split else " 제3조(제2항은 제외한다)를 준용한다.")
            if split:
                ET.SubElement(unit, "조문내용").text = "제3조(제2항은 제외한다)를 준용한다."
            for args in (("article", "1747", "제2조의2"), ("law", "1747", "--toc")):
                self.mock_current_details(ET.tostring(root, encoding="utf-8"))
                self.success(*args, "--json")

    def test_duplicate_paragraphs(self):
        root = ET.parse(FIXTURES / "law-detail.xml").getroot()
        unit = root.findall("./조문/조문단위")[-1]
        duplicate = ET.fromstring(ET.tostring(unit.find("항"), encoding="utf-8"))
        duplicate.find("항번호").text = "제1항"
        unit.append(duplicate)
        body = ET.tostring(root, encoding="utf-8")
        for args in (("article", "1747", "제2조의2"), ("law", "1747", "--toc")):
            self.mock_current_details(body)
            self.assertIn("중복", self.failure(1, *args, "--json"))
        incomplete = ET.parse(FIXTURES / "law-detail.xml").getroot()
        incomplete.findall("./조문/조문단위")[-1].find("항/항내용").text = ""
        self.mock_current_details(ET.tostring(incomplete, encoding="utf-8"), retry=body)
        self.assertIn("중복", self.failure(1, "article", "1747", "제2조의2", "--json"))
        grouping = ET.fromstring("<조문단위><항><호><호내용>첫째</호내용></호></항><항><호><호내용>둘째</호내용></호></항></조문단위>")
        law_kr.check_paragraph_headings(grouping)

    def test_preamble_structure(self):
        for tag in ("항", "호", "목"):
            root = ET.parse(FIXTURES / "law-detail.xml").getroot()
            unit = root.findall("./조문/조문단위")[0]
            unit.attrib.clear()
            unit.find("조문여부").text = "전문"
            unit.find("조문내용").text = "다음 각 호를 따른다."
            ET.SubElement(unit, tag)
            self.mock_current_details(ET.tostring(root, encoding="utf-8"))
            self.assertIn("충돌", self.failure(1, "law", "1747", "--toc", "--json"))

    def test_retry_preserves_detail_evidence(self):
        for field, text in (("제개정구분", "폐지"), ("현행연혁코드", "연혁"), ("공포번호", "00001")):
            history = ET.fromstring(self.history_xml([("101", "20251007", "20250406")]))
            row = history.find("law")
            for item in row.findall({"제개정구분": "제개정구분명", "현행연혁코드": "현행연혁코드", "공포번호": "공포번호"}[field]):
                row.remove(item)
            full = ET.parse(FIXTURES / "law-detail.xml").getroot()
            retry = ET.parse(FIXTURES / "law-detail.xml").getroot()
            for root in (full, retry):
                info = root.find("기본정보")
                item = info.find(field)
                if item is None:
                    item = ET.SubElement(info, field)
                item.text = text if root is full else ""
            full.findall("./조문/조문단위")[-1].find("항/항내용").text = ""
            self.transport.open.side_effect = [io.BytesIO(ET.tostring(root, encoding="utf-8")) for root in (history, full, retry)]
            status, output, error = self.run_cli("article", "1747", "제2조의2", "제1항", "--json")
            with self.subTest(field=field):
                self.assertEqual(status, 1, (output, error))
                self.assertIn("대조 불가", error)
                self.assertTrue(output)
                key = {"제개정구분": "detail_revision_kind", "현행연혁코드": "detail_history_status", "공포번호": "promulgation_number"}[field]
                self.assertEqual(json.loads(output)[key], text)

    def test_amendment_notes(self):
        for marker in ("<개정 2023. 1. 1., 2025. 1. 1.>", "[본조신설 2025. 1. 1.]", "<신설 2025. 1. 1.>"):
            root = ET.parse(FIXTURES / "law-detail.xml").getroot()
            unit = root.findall("./조문/조문단위")[-1]
            for paragraph in unit.findall("항"):
                unit.remove(paragraph)
            unit.find("조문내용").text = "제2조의2(가지 조문) " + marker
            body = ET.tostring(root, encoding="utf-8")
            with self.subTest(marker=marker):
                self.mock_current_details(body, retry=body)
                self.partial_result("article", "1747", "제2조의2", "--json")
                self.mock_current_details(body)
                self.failure(1, "law", "1747", "--toc", "--json")
                self.assertFalse(law_kr.only_article_heading("제2조의2(가지 조문) 본문 " + marker))


class CitationFieldTests(CliTestCase):
    CASES = (
        ("prec", "prec", "판례상세링크", "선고일",
         {"판례일련번호": "228542", "사건명": "다른 시험 사건", "사건번호": "2024다54321",
          "선고일자": "20250407", "법원명": "서울고등법원"},
         "https://www.law.go.kr/LSW/precInfoP.do?precSeq=228541"),
        ("interp", "expc", "법령해석례상세링크", "회신일",
         {"법령해석례일련번호": "330472", "안건명": "다른 시험 안건", "안건번호": "24-4321",
          "회신일자": "20250407", "회신기관명": "국토교통부"},
         "https://www.law.go.kr/%EB%B2%95%EB%A0%B9%ED%95%B4%EC%84%9D%EB%A1%80/(24-1234)"),
    )

    def mock_citation_rows(self, root, count=1):
        payload = ET.tostring(root, encoding="utf-8")
        self.transport.open.side_effect = [io.BytesIO(payload) for _ in range(count)]

    def test_conflicting_fields_withhold_results_in_both_formats(self):
        for command, target, _, _, alternatives, _ in self.CASES:
            for field, different in alternatives.items():
                root = ET.parse(FIXTURES / f"{command}-search.xml").getroot()
                ET.SubElement(root.find(target), field).text = different
                self.mock_citation_rows(root, count=2)
                for flags in ((), ("--json",)):
                    with self.subTest(command=command, field=field, flags=flags):
                        error = self.failure(1, command, "시험", *flags)
                        self.assertIn("충돌", error)
                        self.assertIn(field, error)

    def test_blank_and_nonblank_fields_conflict_in_either_order(self):
        for command, target, _, _, fields, _ in self.CASES:
            number = next(field for field in fields if field in ("사건번호", "안건번호"))
            for blank_first in (False, True):
                with self.subTest(command=command, blank_first=blank_first):
                    root = ET.parse(FIXTURES / f"{command}-search.xml").getroot()
                    row = root.find(target)
                    first = row.find(number)
                    second = ET.SubElement(row, number)
                    first.text, second.text = (" \t ", first.text) if blank_first else (first.text, " \t ")
                    self.mock_citation_rows(root)
                    error = self.failure(1, command, "시험", "--json")
                    self.assertIn("충돌", error)
                    self.assertIn(number, error)

    def test_conflict_diagnostic_omits_values_even_when_redaction_would_make_them_equal(self):
        root = ET.parse(FIXTURES / "interp-search.xml").getroot()
        row = root.find("expc")
        row.find("안건번호").text = FAKE_OC
        encoded = quote(quote(FAKE_OC, safe=""), safe="")
        ET.SubElement(row, "안건번호").text = encoded
        self.mock_citation_rows(root)
        error = self.failure(1, "interp", "시험", "--json")
        self.assertIn("충돌", error)
        self.assertIn("안건번호", error)
        self.assert_no_oc(error)
        self.assertNotIn(encoded, error)

    def test_equal_fields_and_unused_detail_links_preserve_exact_output(self):
        for command, target, detail_link, date_label, fields, url in self.CASES:
            root = ET.parse(FIXTURES / f"{command}-search.xml").getroot()
            row = root.find(target)
            serial, name, number, date_value, authority = (row.findtext(field) for field in fields)
            text = f"{name} | {number} | {authority}\n{date_label} {date_value}\n출처 국가법령정보센터 {url}\n"
            result = {"id": serial, "name": name, "number": number, "date": date_value,
                      "authority": authority, "source_url": url}
            for repeated in (False, True):
                with self.subTest(command=command, repeated=repeated):
                    if repeated:
                        for field in fields:
                            ET.SubElement(row, field).text = f" \t{row.findtext(field)}\n"
                        ET.SubElement(row, detail_link).text = "/different-unused-detail"
                    self.mock_citation_rows(root, count=2)
                    self.assertEqual(self.success(command, "시험").encode("utf-8"), text.encode("utf-8"))
                    self.assertEqual(self.success(command, "시험", "--json").encode("utf-8"),
                                     (json.dumps([result], ensure_ascii=True, indent=2) + "\n").encode("utf-8"))

    def test_equal_blank_dockets_preserve_unconfirmed_link(self):
        root = ET.parse(FIXTURES / "interp-search.xml").getroot()
        row = root.find("expc")
        row.find("안건번호").text = ""
        self.mock_citation_rows(root)
        normal = self.success("interp", "시험", "--json")
        self.assertIsNone(json.loads(normal)[0]["source_url"])
        ET.SubElement(row, "안건번호").text = " \t "
        self.mock_citation_rows(root)
        self.assertEqual(self.success("interp", "시험", "--json"), normal)


class RemainingFirstValueTests(CliTestCase):
    def list_fixture(self):
        root = ET.parse(FIXTURES / "law-search.xml").getroot()
        root.remove(root.find("law"))
        root.find("totalCnt").text = "1"
        row = root.find("law")
        row.find("법령일련번호").text = "101"
        ET.SubElement(row, "공포번호").text = "00001"
        return root

    def detail_fixture(self):
        return ET.parse(FIXTURES / "law-detail.xml").getroot()

    def mock_roots(self, *roots):
        self.transport.open.side_effect = [
            io.BytesIO(ET.tostring(root, encoding="utf-8")) for root in roots
        ]

    def detail_with_supplements(self):
        root = self.detail_fixture()
        first = root.find("부칙/부칙단위")
        ET.SubElement(first, "부칙공포일자").text = "20240130"
        ET.SubElement(first, "부칙공포번호").text = "00007"
        ET.SubElement(first, "부칙내용").text = "첫 부칙의 두 번째 원문 조각"
        root.find("부칙").append(ET.fromstring(
            "<부칙단위><부칙공포일자>20240229</부칙공포일자><부칙공포번호>01002</부칙공포번호>"
            "<부칙내용>별개의 부칙 원문</부칙내용></부칙단위>"
        ))
        return root

    def test_conflicting_list_metadata_withholds_results(self):
        for field, alternate in (("법령구분명", "대통령령"), ("소관부처명", "다른 기관")):
            root = self.list_fixture()
            ET.SubElement(root.find("law"), field).text = alternate
            for command in ("search", "history"):
                with self.subTest(field=field, command=command):
                    self.mock_roots(root)
                    error = self.failure(1, command, "1747", "--json")
                    self.assertIn(field, error)
                    self.assertIn("충돌", error)

    def test_conflicting_supplement_metadata_warns_and_preserves_text(self):
        for field, key, alternate, retained_key, retained in (
            ("부칙공포일자", "promulgation_date", "2024-01-30", "promulgation_number", "00007"),
            ("부칙공포번호", "promulgation_number", "", "promulgation_date", "20240130"),
        ):
            root = self.detail_with_supplements()
            ET.SubElement(root.find("부칙/부칙단위"), field).text = alternate
            for args in (("article", "1747", "2"), ("law", "1747", "--toc")):
                with self.subTest(field=field, args=args):
                    history = self.list_fixture()
                    self.mock_roots(history, root, history, root)
                    result = json.loads(self.success(*args, "--json"))
                    self.assertEqual(result["supplementary_status"], "unconfirmed")
                    first, second = result["supplementary_provisions"]
                    self.assertEqual(first[key], "")
                    self.assertEqual(first[retained_key], retained)
                    self.assertEqual(first["text"], "별도 부칙 예시\n첫 부칙의 두 번째 원문 조각")
                    self.assertEqual(second, {"promulgation_date": "20240229", "promulgation_number": "01002",
                                              "text": "별개의 부칙 원문"})
                    self.assertIn("lsiSeq=101", result["source_url"])
                    summary = f"부칙 1번째 단위 {field} 충돌"
                    self.assertIn(summary, result["warnings"][0])
                    human = self.success(*args)
                    self.assertIn(summary, human)
                    self.assertIn("별개의 부칙 원문", human)
                    self.assertNotIn("20240130" if key == "promulgation_date" else "00007", human)

    def test_conflicting_nested_numbers_withhold_structure(self):
        for path, field, alternate in (
            ("항/호", "호번호", "2."),
            ("항/호/목", "목번호", "나."),
        ):
            root = self.detail_fixture()
            unit = root.findall("조문/조문단위")[-1]
            ET.SubElement(unit.find(path), field).text = alternate
            for args in (("article", "1747", "제2조의2", "제1항"), ("law", "1747", "--toc")):
                with self.subTest(field=field, args=args):
                    self.transport.open.reset_mock()
                    self.mock_roots(self.list_fixture(), root)
                    error = self.failure(1, *args, "--json")
                    self.assertIn(field, error)
                    self.assertIn("충돌", error)
                    self.assertIn("lsiSeq=101", error)
                    self.assertEqual(self.transport.open.call_count, 2)

            with self.subTest(field=field, mode="JO"):
                initial = self.detail_fixture()
                initial.findall("조문/조문단위")[-1].find("항/호/목/목내용").text = ""
                self.transport.open.reset_mock()
                self.mock_roots(self.list_fixture(), initial, root)
                error = self.failure(1, "article", "1747", "제2조의2", "--json")
                self.assertIn(field, error)
                self.assertIn("충돌", error)
                self.check_request(2, "lawService", "eflaw", MST="101", efYd="20251007", chrClsCd="010201", JO="000202")

    def test_equal_list_metadata_preserves_exact_output(self):
        normal = self.list_fixture()
        repeated = self.list_fixture()
        row = repeated.find("law")
        for field in ("법령구분명", "소관부처명"):
            ET.SubElement(row, field).text = f" \t{row.findtext(field)}\n"
        for command in ("search", "history"):
            for flags in ((), ("--json",)):
                with self.subTest(command=command, flags=flags):
                    self.mock_roots(normal, repeated)
                    expected = self.success(command, "1747", *flags).encode("utf-8")
                    self.assertEqual(self.success(command, "1747", *flags).encode("utf-8"), expected)

    def test_equal_detail_fields_preserve_exact_output(self):
        normal = self.detail_with_supplements()
        repeated = self.detail_with_supplements()
        appendix = repeated.find("부칙/부칙단위")
        ET.SubElement(appendix, "부칙공포일자").text = " 20240130 "
        ET.SubElement(appendix, "부칙공포번호").text = " 7 "
        unit = repeated.findall("조문/조문단위")[-1]
        ET.SubElement(unit.find("항/호"), "호번호").text = " 1. "
        ET.SubElement(unit.find("항/호/목"), "목번호").text = " 가. "
        for args in (("article", "1747", "제2조의2"), ("law", "1747", "--toc")):
            for flags in ((), ("--json",)):
                with self.subTest(args=args, flags=flags):
                    history = self.list_fixture()
                    self.mock_roots(history, normal, history, repeated)
                    expected = self.success(*args, *flags).encode("utf-8")
                    self.assertEqual(self.success(*args, *flags).encode("utf-8"), expected)


class DocumentationAndApplicabilityTests(unittest.TestCase):
    def test_example_exit_and_encoding(self):
        import subprocess
        import sys
        skill = Path("SKILL.md").read_text(encoding="utf-8")
        code = skill.split("```python\n", 1)[1].split("\n```", 1)[0]
        with tempfile.TemporaryDirectory(prefix="korean-law-example-") as folder:
            script = Path(folder) / "law_kr.py"
            script.write_text("import os, sys\nsys.stdout.buffer.write(os.environ['PAYLOAD'].encode('utf-8'))\nsys.exit(int(os.environ['CHILD_CODE']))\n", encoding="utf-8")
            def run(payload, child_code, encoding):
                env = dict(os.environ, PAYLOAD=payload,
                           CHILD_CODE=str(child_code), PYTHONIOENCODING=encoding)
                env.pop("CLAUDE_SKILL_DIR", None)
                expanded_code = code.replace("${CLAUDE_SKILL_DIR}", folder.replace("\\", "/"))
                return subprocess.run([sys.executable, "-B", "-c", expanded_code], env=env, capture_output=True)
            for payload, child_code, expected in (("{}", 1, 1), ("{}", 2, 2), ("bad", 0, 1), ("", 0, 1), ("[]", 0, 0)):
                with self.subTest(payload=payload, child_code=child_code):
                    self.assertEqual(run(payload, child_code, "utf-8").returncode, expected)
            result = run(json.dumps({"text": "㉑ 본문"}, ensure_ascii=False), 0, "cp949")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("㉑ 본문", result.stdout.decode("utf-8"))
            result = run(json.dumps({"text": "㉑ 본문"}, ensure_ascii=False), 0, "utf-8")
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_date_status_does_not_claim_applicability(self):
        node = ET.fromstring("<조문단위><조문시행일자>20230601</조문시행일자></조문단위>")
        for day in ("20230601", "20230701", "20230702"):
            with self.subTest(day=day):
                row = law_kr.article_metadata((10, 0), node, day, [])
                self.assertEqual(row["status"], "effective_date_reached")
                self.assertEqual(row.get("applicability"), "unconfirmed")
        node.find("조문시행일자").text = "20240101"
        row = law_kr.article_metadata((10, 0), node, "20230701", [])
        self.assertEqual((row["status"], row.get("applicability")), ("not_yet_effective", "unconfirmed"))

    def test_skill_captures_and_parses_complete_stdout_first(self):
        skill = Path("SKILL.md").read_text(encoding="utf-8")
        self.assertIn("```python\n", skill)
        code = skill.split("```python\n", 1)[1].split("\n```", 1)[0]
        payload = {"supplementary_provisions": [{"text": "가" * 1000} for _ in range(60)],
                   "lookup_error": "요청한 항 없음", "text_scope": "article",
                   "source_url": "https://www.law.go.kr/lsInfoP.do?lsiSeq=101", "text": "조문 원문"}
        result = Mock(returncode=1, stdout=json.dumps(payload, ensure_ascii=False), stderr="오류 상태: 요청한 항 없음")
        import sys
        import subprocess
        with patch.object(subprocess, "run", return_value=result), patch.object(sys, "argv", ["extract", "article", "1747", "2", "1"]), redirect_stdout(io.StringIO()) as out:
            with self.assertRaises(SystemExit) as exit_status:
                exec(compile(code.replace("${CLAUDE_SKILL_DIR}", "."), "SKILL.md", "exec"), {})
            self.assertEqual(exit_status.exception.code, 1)
        output = out.getvalue()
        self.assertLess(output.index("요청한 항 없음"), output.index("조문 원문"))
        self.assertLess(output.index("article"), output.index("조문 원문"))
        self.assertLess(output.index("https://www.law.go.kr/"), output.index("조문 원문"))
        self.assertNotIn("가" * 1000, output)

    def test_public_readmes_describe_present_tool(self):
        en = Path("README.md").read_text(encoding="utf-8")
        ko = Path("README.ko.md").read_text(encoding="utf-8")
        self.assertIn("make the skill discoverable", en)
        self.assertNotIn("the draft", en)
        self.assertIn("Python 3.11 이상이 필요합니다", ko)
        self.assertNotIn("기존 문서의 기준은", ko)


class ClockTests(unittest.TestCase):
    def test_current_day_is_korean_even_before_utc_midnight(self):
        from datetime import datetime, timezone

        with patch.object(law_kr, "datetime", wraps=datetime) as clock:
            moment = datetime(2025, 12, 31, 15, 0, tzinfo=timezone.utc)
            clock.now.side_effect = moment.astimezone
            self.assertEqual(law_kr.korea_today(), date(2026, 1, 1))


if __name__ == "__main__":
    unittest.main()
