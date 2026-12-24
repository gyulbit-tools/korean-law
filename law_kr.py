"""Read-only command-line client for the Korean law.go.kr DRF API."""

import argparse
from datetime import date, datetime, timedelta, timezone
import http.client
import json
import os
from pathlib import Path
import re
import sys
import unicodedata
from urllib.error import HTTPError, URLError
from urllib.parse import quote, unquote, urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener
import xml.etree.ElementTree as ET


ORIGIN = "https://www.law.go.kr"
TIMEOUT = 20
MAX_RESPONSE = 32 * 1024 * 1024
PAGE_LIMIT = 100
ARTICLE_PATTERN = re.compile(r"(?:제\s*)?([0-9]{1,4})\s*(?:조\s*)?(?:의\s*([0-9]{1,2}))?")
ARTICLE_HEADING = re.compile(
    r"^제\s*([0-9]{1,4})\s*조(?:\s*의\s*([0-9]{1,2}))?(?=\s*(?:\(|(?:삭제|이동)(?=$|[\s<\[])|$))"
)
PARAGRAPH_PATTERN = re.compile(r"(?:제\s*)?([0-9]{1,4})\s*항?|\(([0-9]{1,4})\)")
CONTENT_TAGS = {"조문내용", "항내용", "호내용", "목내용"}
NESTED_TEXT = {"항": ("항번호", "항내용"), "호": ("호번호", "호내용"), "목": ("목번호", "목내용")}
LIST_ROOTS = {"eflaw": "LawSearch", "prec": "PrecSearch", "expc": "Expc"}
ACCESS_CHECK = "OC와 대상별 신청 승인 상태, 개발자LAB → IP 접속이력의 등록·요청 IP를 확인하세요."
URL_IN_LABEL = re.compile(r"https?://|/DRF/", re.IGNORECASE)
NOTE_TAGS = {"조문참고자료", "항참고자료"}
ARTICLE_METADATA_FIELDS = (
    "조문시행일자", "조문시행일자문자열", "조문제개정유형", "조문이동이전", "조문이동이후",
)
PARAGRAPH_METADATA_FIELDS = ("항제개정유형", "항제개정일자문자열")
ARTICLE_METADATA_TAGS = {*ARTICLE_METADATA_FIELDS, *PARAGRAPH_METADATA_FIELDS}
SUPPLEMENT_PREVIEW_LIMIT = 2400
REVISION_MARKER = re.compile(r"^(?:제\s*\d+\s*조(?:\s*의\s*\d+)?(?:\([^\n]*?\))?\s*)?(?:삭제|이동)(?=$|[\s<\[])")
AMENDMENT_NOTE = re.compile(r"(?:<\s*|\[\s*)(?:(?:일부|전부|전문|제목)?개정|(?:본조)?신설)\s+\d{4}\.\s*\d{1,2}\.\s*\d{1,2}\.(?:\s*,\s*\d{4}\.\s*\d{1,2}\.\s*\d{1,2}\.)*\s*(?:>|\])")


class InputError(Exception):
    """Invalid command syntax or arguments."""


class LawError(Exception):
    """A lookup error with a message for the CLI."""


class EditionConflict(LawError):
    """Two sources disagree on the edition being cited."""


class IncompleteDocument(LawError):
    """The response could not supply a complete document."""


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise InputError("인자를 확인하세요. 명령별 사용법은 --help로 볼 수 있습니다.")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # OC travels in the URL, so only the fixed origin may receive it.
        return None


class ResponseElement(ET.Element):
    __slots__ = ("_safe_text",)

    def __init__(self, tag, attributes, safe_text):
        super().__init__(tag, attributes)
        self._safe_text = safe_text

    def itertext(self):
        # Join mixed XML text before scrubbing so fragments cannot reassemble an OC.
        # Scrub at extraction, before links, JSON escaping or text previews can transform the echo.
        text = "".join(super().itertext())
        if typed_response_value(self.tag, text.strip()):
            yield text
        else:
            cleaned = self._safe_text(text)
            # A redacted docket cannot identify a public interpretation link.
            yield "" if self.tag == "안건번호" and cleaned != text else cleaned


class NoDoctype(ET.TreeBuilder):
    def doctype(self, name, pubid, system):
        raise LawError("DRF 응답에 지원하지 않는 XML 문서 유형이 있습니다.")


def read_oc():
    oc = os.environ.get("LAW_OC", "").strip()
    if not oc:
        appdata = os.environ.get("LOCALAPPDATA")
        if appdata:
            try:
                oc = (Path(appdata) / "korean-law" / "oc.txt").read_text(encoding="utf-8-sig").strip()
            except FileNotFoundError:
                pass
            except (OSError, UnicodeError, ValueError):
                raise LawError("OC 설정 파일을 읽을 수 없습니다. UTF-8 파일인지 확인하세요.") from None

    if not oc:
        raise LawError("OC가 설정되어 있지 않습니다. LAW_OC 또는 %LOCALAPPDATA%의 korean-law/oc.txt를 설정하세요.")
    if any(character.isspace() or not character.isprintable() for character in oc):
        raise LawError("OC는 공백이나 제어 문자 없이 한 줄에 입력하세요.")
    return oc


def raw_value(node, key):
    child = node.find(key)
    return "" if child is None else "".join(child.itertext())


def value(node, key):
    return raw_value(node, key).strip()


def source_text(node):
    # Compare the XML evidence before redaction can change it.
    return "".join(ET.Element.itertext(node)).strip()


def source_value(node, key):
    child = node.find(key)
    return "" if child is None else source_text(child)


def source_fragments(node, key, *, keep_empty=False):
    return (text for child in node.findall(key) if (text := source_text(child)) or keep_empty)


def calendar_date(text):
    if not re.fullmatch(r"[0-9]{8}", text):
        raise ValueError
    return datetime.strptime(text, "%Y%m%d").date()


def korea_today():
    return datetime.now(timezone(timedelta(hours=9))).date()


def check_unique_fields(node, fields):
    for field in fields:
        if len(node.findall(field)) > 1:
            raise LawError(f"DRF 응답 필드가 중복됩니다 ({field}).")


def check_law_list_row(node):
    check_unique_fields(node, ("법령ID", "법령일련번호", "법령명한글", "시행일자", "공포일자",
                               "제개정구분명", "현행연혁코드"))
    check_promulgation_numbers(node)


def check_promulgation_numbers(node):
    numbers = {normalize_promulgation_number(source_text(field)) for field in node.findall("공포번호")}
    if len(numbers) > 1:
        raise LawError("DRF 응답의 중복 공포번호가 충돌합니다.")


def field_values_conflict(node, field, normalize=str):
    return len({normalize(source_text(element)) for element in node.findall(field)}) > 1


def list_page(root, target):
    check_unique_fields(root, ("target", "page", "totalCnt"))
    if root.tag != LIST_ROOTS[target] or value(root, "target").lower() != target:
        raise LawError("DRF 목록 응답의 형식이 예상과 다릅니다.")
    entries = root.findall("law" if target == "eflaw" else target)
    count = value(root, "totalCnt")
    if (not re.fullmatch(r"[0-9]{1,12}", count) or int(count) < len(entries)
            or (int(count) > 0 and not entries)):
        raise LawError("DRF 목록 응답의 건수가 잘못됐거나 목록이 불완전합니다.")
    return entries, int(count)


class DrfClient:
    def __init__(self, oc):
        self._oc = oc
        self._echo = credential_pattern(oc)
        self._redaction = " " if self._echo.search("[가림]") else "[가림]"
        self.opener = build_opener(NoRedirect())

    def request(self, endpoint, target, **params):
        query = urlencode({"OC": self._oc, "target": target, "type": "XML", **params})
        request = Request(f"{ORIGIN}/DRF/{endpoint}.do?{query}", method="GET")
        try:
            with self.opener.open(request, timeout=TIMEOUT) as response:
                payload = response.read(MAX_RESPONSE + 1)
        except HTTPError as error:
            error.close()
            if error.code in (401, 403):
                raise LawError(f"DRF가 접근을 거부했습니다. {ACCESS_CHECK}") from None
            if error.code == 429:
                raise LawError("DRF 호출이 제한되었습니다. 잠시 뒤 다시 시도하세요.") from None
            raise LawError(f"DRF 요청에 실패했습니다 (HTTP {error.code}).") from None
        except (URLError, OSError, http.client.HTTPException):
            raise LawError("DRF에 연결하지 못했거나 응답을 끝까지 받지 못했습니다.") from None

        if len(payload) > MAX_RESPONSE:
            raise IncompleteDocument("DRF 응답이 허용 크기를 초과했습니다.")
        try:
            def response_element(tag, attributes):
                return ResponseElement(tag, attributes, self.safe_text)

            root = ET.fromstring(payload, parser=ET.XMLParser(target=NoDoctype(element_factory=response_element)))
        except (ET.ParseError, LookupError, ValueError):
            raise IncompleteDocument("DRF에서 읽을 수 있는 XML 응답을 받지 못했습니다.") from None

        codes = root.findall("resultCode")
        messages = root.findall("resultMsg")
        # Status fields are checked as received and their contents are never echoed.
        if (len(codes) > 1 or len(messages) > 1
                or (codes and source_text(codes[0]) != "00")
                or (messages and source_text(messages[0]).casefold() not in {"", "success"})):
            raise LawError(f"DRF가 오류를 반환했습니다. {ACCESS_CHECK}")
        return root

    def safe_text(self, text):
        redacted = self._echo.sub(self._redaction, text)
        if "%" not in redacted:
            return redacted
        # A producer can percent-escape the hex digits too. Inspect that spelling without decoding the output.
        decoded = redacted
        for _ in range(4):
            next_layer = unquote(re.sub(r"%(?:25)+(?=[0-9a-fA-F]{2})", "%", decoded))
            if next_layer == decoded:
                return redacted
            if self._echo.search(next_layer):
                return self._redaction
            decoded = next_layer
        return self._redaction if unquote(decoded) != decoded else redacted

    def search(self, target, query, limit):
        params = {"nw": 3} if target == "eflaw" else {}
        root = self.request("lawSearch", target, search=1, query=query, display=limit, page=1, **params)
        entries, _ = list_page(root, target)
        if value(root, "page") != "1":
            raise LawError("DRF 검색 목록 응답의 페이지 번호가 요청과 다릅니다.")
        entries = entries[:limit]
        if target == "eflaw":
            for node in entries:
                check_law_list_row(node)
                if source_value(node, "현행연혁코드") not in {"", "현행"}:
                    raise LawError("DRF 현행 검색 결과에 현행이 아닌 연혁 상태가 포함되어 있습니다.")
        return entries

    def law_pages(self, **params):
        received = 0
        page = 1
        total = None
        seen_versions = set()
        while total is None or received < total:
            root = self.request("lawSearch", "eflaw", nw="1,2,3", display=PAGE_LIMIT, page=page, **params)
            entries, count = list_page(root, "eflaw")
            if (total is not None and count != total) or received + len(entries) > count:
                raise LawError("DRF 연혁 목록 응답의 건수가 예상과 다릅니다.")
            for node in entries:
                check_law_list_row(node)
            versions = {
                (value(node, "법령ID").lstrip("0"), value(node, "법령일련번호"), value(node, "시행일자"))
                for node in entries
            }
            if (value(root, "page") != str(page) or len(versions) != len(entries)
                    or seen_versions.intersection(versions)):
                raise LawError("DRF 연혁 목록 응답의 페이지 번호가 다르거나 판이 중복됩니다.")
            seen_versions.update(versions)
            total = count
            received += len(entries)
            yield entries
            page += 1

    def history(self, law_id, limit=None, named_editions=(), requested_name=""):
        rows = []
        for entries in self.law_pages(LID=law_id, sort="efdes"):
            for node in entries:
                row = history_row(node)
                if row["law_id"].lstrip("0") != law_id.lstrip("0"):
                    raise LawError("DRF 연혁의 법령 ID가 올바르지 않습니다.")
                rows.append(row)
            if limit is not None and len(rows) > limit:
                dates = [row["effective_date"] for row in rows]
                # efdes only sorts by effective date. Read past ties before applying the limit.
                if dates == sorted(dates, reverse=True) and dates[limit - 1] > dates[-1]:
                    break
        rows.sort(key=lambda row: (row["effective_date"], row["promulgation_date"]), reverse=True)
        cutoff = rows[limit - 1]["effective_date"] if limit is not None and len(rows) >= limit else ""
        for row in rows:
            if row["effective_date"] >= cutoff:
                check_history_promulgation(row)
        check_named_editions(named_editions, rows, cutoff, requested_name)
        return rows[:limit]

    def statute(self, version, article=None):
        params = {"chrClsCd": "010201", "MST": version["mst"], "efYd": version["effective_date"]}
        # JO responses can omit supplementary provisions. Use JO only as a fallback.
        if article is not None:
            params["JO"] = f"{article[0]:04d}{article[1]:02d}"
        root = self.request("lawService", "eflaw", **params)
        info = root.find("기본정보")
        if root.tag != "법령" or info is None:
            raise IncompleteDocument("DRF 법령 본문 응답의 형식이 예상과 다릅니다.")
        check_unique_fields(root, ("기본정보",))
        check_unique_fields(info, ("법령ID", "법령명_한글", "시행일자", "공포일자", "제개정구분",
                                   "현행연혁코드", "조문시행일자문자열"))
        check_promulgation_numbers(info)
        warnings = compare_editions(version, detail_edition(info), "연혁 목록과 본문", "목록", "본문")
        articles = []
        for node in root.findall("./조문/조문단위"):
            check_unique_fields(node, ("조문여부",))
            kind = value(node, "조문여부")
            if kind == "조문":
                check_unique_fields(node, ("조문번호", "조문가지번호", "조문제목", *ARTICLE_METADATA_FIELDS))
                number = article_numbers(node)
                check_paragraph_headings(node)
                articles.append((number, node))
            elif kind == "전문":
                if (re.fullmatch(r"[0-9]{6}1", node.get("조문키", ""))
                        or any(ARTICLE_HEADING.match(line.lstrip()) for text in source_fragments(node, "조문내용")
                               for line in text.splitlines())
                        or any(child.tag in NESTED_TEXT for child in node.iter())):
                    raise EditionConflict("DRF 응답의 조문여부가 조문 식별 근거와 충돌합니다.")
            else:
                raise LawError("DRF 응답의 조문단위 구분이 없거나 올바르지 않습니다.")
        return info, articles, root.findall("./부칙/부칙단위"), warnings


def public_url(*parts):
    return ORIGIN + "/" + "/".join(quote(part, safe="(),") for part in parts)


def version_url(mst, effective):
    return ORIGIN + "/lsInfoP.do?" + urlencode({"lsiSeq": mst, "efYd": effective})


def statute_url(law_id, name):
    return ORIGIN + "/lsInfoP.do?" + urlencode({"lsId": law_id})


def is_repeal(version):
    return version["revision_kind"].endswith("폐지")


def select_version(rows, reference_date):
    eligible = [row for row in rows if row["effective_date"] <= reference_date]
    if not eligible:
        raise LawError("기준일에 시행된 판을 연혁에서 찾을 수 없습니다.")
    selected = eligible[0]
    matches = [row for row in eligible if row["effective_date"] == selected["effective_date"]]
    if len(matches) != 1:
        candidates = " / ".join(history_line(row) for row in matches)
        raise LawError(f"같은 시행일의 판이 여럿입니다. {candidates}")
    if selected["promulgation_date"] > reference_date:
        raise LawError(f"공포일({selected['promulgation_date']})이 기준일 뒤입니다. 소급 적용 여부를 확인하세요. {selected['source_url']}")
    return selected


def nearby_versions(history, selected, reference_date):
    older = [row for row in history if row["effective_date"] < selected["effective_date"]]
    future = [row for row in history if row["effective_date"] > reference_date]
    previous_date = older[0]["effective_date"] if older else None
    next_date = future[-1]["effective_date"] if future else None
    repeal_date = min(
        (row["effective_date"] for row in [selected, *future] if is_repeal(row)
         and row["promulgation_date"] <= reference_date),
        default=None,
    )
    related = [row for row in older if row["effective_date"] == previous_date]
    related.extend(row for row in future if row["effective_date"] == next_date
                   or (row["effective_date"] == repeal_date and is_repeal(row)
                       and row["promulgation_date"] <= reference_date))
    return next_date, repeal_date, related


def supplement_fields(appendices, *, warnings=None):
    provisions = []
    conflicts = []
    fields = (("promulgation_date", "부칙공포일자", str),
              ("promulgation_number", "부칙공포번호", normalize_promulgation_number))
    for index, unit in enumerate(appendices, start=1):
        provision = {}
        for key, field, normalize in fields:
            if field_values_conflict(unit, field, normalize):
                provision[key] = ""
                conflicts.append(f"부칙 {index}번째 단위 {field} 충돌로 미확인")
            else:
                provision[key] = value(unit, field)
        provision["text"] = "\n".join("".join(item.itertext()) for item in unit.findall("부칙내용"))
        provisions.append(provision)
    if warnings is not None:
        warnings.extend(conflicts)
    complete = bool(provisions) and not conflicts and all(item["text"].strip() for item in provisions)
    return {
        "supplementary_provisions": provisions,
        "supplementary_status": "present" if complete else "unconfirmed",
    }


def search_row(node, target):
    if target == "eflaw":
        for field in ("법령구분명", "소관부처명"):
            if field_values_conflict(node, field):
                raise LawError(f"DRF 목록의 중복 필드 값이 충돌합니다 ({field}).")
        name = value(node, "법령명한글")
        law_id = value(node, "법령ID")
        if not source_value(node, "법령명한글") or not re.fullmatch(r"[0-9]+", law_id):
            raise LawError("DRF 목록에 법령명 또는 유효한 법령 ID가 없습니다.")
        mst = value(node, "법령일련번호")
        effective = value(node, "시행일자")
        try:
            calendar_date(effective)
            has_version = bool(re.fullmatch(r"[0-9]+", mst))
        except ValueError:
            has_version = False
        return {
            **({} if has_version else {"source_url_scope": "current"}),
            "law_id": law_id,
            "name": name,
            "category": value(node, "법령구분명"),
            "ministry": value(node, "소관부처명"),
            "effective_date": value(node, "시행일자"),
            "promulgation_date": value(node, "공포일자"),
            "source_url": version_url(mst, effective) if has_version else statute_url(law_id, name),
        }

    if target == "prec":
        fields = {
            "id": "판례일련번호",
            "name": "사건명",
            "number": "사건번호",
            "date": "선고일자",
            "authority": "법원명",
        }
    else:
        fields = {
            "id": "법령해석례일련번호",
            "name": "안건명",
            "number": "안건번호",
            "date": "회신일자",
            "authority": "회신기관명",
        }
        source_kind = "법령해석례"

    for field in fields.values():
        values = {source_text(element) for element in node.findall(field)}
        if len(values) > 1:
            raise LawError(f"DRF 응답의 중복 필드 값이 충돌합니다 ({field}).")

    row = {key: value(node, field) for key, field in fields.items()}
    if not row["name"]:
        raise LawError("DRF 목록의 자료명이 비어 있습니다.")
    if target == "prec":
        if not re.fullmatch(r"[0-9]+", row["id"]):
            raise LawError("DRF 목록에 유효한 판례일련번호가 없습니다.")
        row["source_url"] = ORIGIN + "/LSW/precInfoP.do?" + urlencode({"precSeq": row["id"]})
    else:
        if not re.fullmatch(r"[0-9]+", row["id"]):
            raise LawError("DRF 목록에 유효한 법령해석례일련번호가 없습니다.")
        part = row["number"]
        if part and not URL_IN_LABEL.search(part):
            row["source_url"] = public_url(source_kind, f"({part})")
        else:
            row.update(source_url=None, source_url_scope="unconfirmed")
    return row


def name_key(name):
    return "".join(unicodedata.normalize("NFC", name).split())


def history_row(node):
    row = search_row(node, "eflaw")
    mst = value(node, "법령일련번호")
    if "source_url_scope" in row:
        raise LawError("DRF 연혁의 시행일 또는 일련번호가 올바르지 않습니다.")
    name = source_value(node, "법령명한글")
    return {**row, "mst": mst, "_name": unicodedata.normalize("NFC", name.strip()), "_name_key": name_key(name),
            "promulgation_number": value(node, "공포번호"),
            "revision_kind": value(node, "제개정구분명"), "history_status": value(node, "현행연혁코드")}


def check_history_promulgation(row):
    try:
        calendar_date(row["promulgation_date"])
    except ValueError:
        raise LawError(f"DRF 연혁의 공포일을 확인할 수 없습니다. {row['source_url']}") from None


def public_history_row(row):
    return {key: value for key, value in row.items() if key not in ("_name", "_name_key")}


def historical_names(client, reference):
    candidates = {}
    lookup = name_key(reference)
    for entries in client.law_pages(search=1, query=f'"{reference}"'):
        for node in entries:
            if name_key(source_value(node, "법령명한글")) == lookup:
                row = history_row(node)
                candidates.setdefault(row["law_id"].lstrip("0"), []).append(row)
    if not candidates:
        raise LawError("연혁에서 정확한 법령명을 찾을 수 없습니다. 국가법령정보센터에서 법령 ID를 확인하세요.")
    return candidates


def historical_reference(client, reference):
    if re.fullmatch(r"[0-9]+", reference):
        return reference, ()
    candidates = historical_names(client, reference)
    if len(candidates) != 1:
        spans = []
        for editions in sorted(candidates.values(), key=lambda rows: rows[0]["law_id"]):
            law_id = editions[0]["law_id"]
            dates = [row["effective_date"] for row in editions]
            spans.append(f"{law_id} ({min(dates)}~{max(dates)})")
        raise LawError(f"동명 법령이 여럿입니다. 이름이 확인된 연혁의 시행일과 ID: {', '.join(spans)}. 법령 ID를 사용하세요.")
    (editions,) = candidates.values()
    return editions[0]["law_id"], editions


def normalize_promulgation_number(text):
    return bool(text), text.lstrip("0")


def detail_edition(info):
    return {
        "law_id": value(info, "법령ID"), "_name_key": name_key(source_value(info, "법령명_한글")),
        "effective_date": value(info, "시행일자"), "promulgation_date": value(info, "공포일자"),
        "promulgation_number": value(info, "공포번호"), "revision_kind": value(info, "제개정구분"),
        "history_status": value(info, "현행연혁코드"),
    }


def compare_editions(listed, observed, sources, left, right, *, reject_missing=False):
    if not re.fullmatch(r"[0-9]+", observed["law_id"]) or listed["law_id"].lstrip("0") != observed["law_id"].lstrip("0"):
        raise EditionConflict(f"DRF {sources}의 법령 ID가 요청과 일치하지 않습니다.")
    if listed["effective_date"] != observed["effective_date"]:
        raise EditionConflict(f"DRF {sources}의 시행일이 선택한 판과 일치하지 않습니다.")
    if listed["_name_key"] != observed["_name_key"]:
        raise EditionConflict(f"DRF {sources}의 법령명이 선택한 연혁과 일치하지 않습니다.")

    warnings = []
    for key, label, normalize in (
        ("promulgation_date", "공포일 또는 공포번호", str),
        ("promulgation_number", "공포일 또는 공포번호", normalize_promulgation_number),
        ("revision_kind", "폐지 여부", lambda text: text.endswith("폐지")),
        ("history_status", "공식 연혁 상태", str),
    ):
        first, second = listed[key], observed[key]
        if first and second and normalize(first) != normalize(second):
            raise EditionConflict(f"DRF {sources}의 {label}가 충돌합니다 ({left} {first}, {right} {second}).")
        one_sided = bool(first) != bool(second)
        if one_sided and (reject_missing or key == "promulgation_date"):
            raise EditionConflict(f"DRF {sources}의 {label} 대조 불가 ({left} {first or '미확인'}, {right} {second or '미확인'}).")
        if (key == "revision_kind" and not (first and second)) or (key == "history_status" and one_sided):
            warnings.append(f"{label} 대조 불가 ({left} {first or '미확인'}, {right} {second or '미확인'})")
    return warnings


def edition_key(row):
    return row["effective_date"], row["mst"]


def check_named_editions(named_editions, history, cutoff, requested_name):
    if not named_editions:
        return
    lookup = unicodedata.normalize("NFC", requested_name.strip())
    by_title = {edition_key(row): row for row in named_editions if row["effective_date"] >= cutoff}
    by_id = {edition_key(row): row for row in history if row["effective_date"] >= cutoff}
    # ID history can also include earlier titles after a rename.
    # A title search may index different spacing separately.
    unmatched = (by_title.keys() - by_id.keys()) | {
        key for key in by_id.keys() - by_title.keys()
        if by_id[key]["_name"] == lookup
    }
    if unmatched:
        links = [(by_title.get(key) or by_id[key])["source_url"] for key in sorted(unmatched, reverse=True)]
        raise LawError(f"DRF 제명 검색과 ID 연혁의 판 정보가 일치하지 않습니다. 대조가 필요한 판: {' / '.join(links)}")
    for key in sorted(by_title, reverse=True):
        named, listed = by_title[key], by_id[key]
        check_history_promulgation(named)
        try:
            compare_editions(named, listed, "제명 검색과 ID 연혁", "제명 검색", "ID 연혁", reject_missing=True)
        except EditionConflict as error:
            raise LawError(f"{error} {named['source_url']}") from None


def only_article_heading(body):
    heading = ARTICLE_HEADING.match(body)
    if heading is None:
        return False
    rest = body[heading.end():].strip()
    if not rest:
        return True
    if not rest.startswith("("):
        return False
    depth = 0
    for index, char in enumerate(rest):
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                tail = rest[index + 1:].strip()
                return not AMENDMENT_NOTE.sub("", tail).strip()
    return False


def has_article_revision_marker(fragments):
    fragments = tuple(fragment.strip() for fragment in fragments)
    if fragments and REVISION_MARKER.match(fragments[0]):
        return True

    parts = [fragment for fragment in fragments if fragment]
    if parts and only_article_heading(parts[0]):
        parts = parts[1:]
    body = "\n".join(parts)
    marker = REVISION_MARKER.match(body)
    # A split revision consists of the marker and any date or location notes.
    return bool(marker and re.fullmatch(r"(?:\s*(?:<[^<>]*>|\[[^\[\]]*\]))*\s*", body[marker.end():]))


def incomplete_article(node):
    body = "\n".join(source_fragments(node, "조문내용"))
    if not body or incomplete_descendants(node):
        return True
    # DRF can put unnumbered grouping elements between an article and its items.
    return only_article_heading(body) and not any(child.tag in NESTED_TEXT for child in node)


def incomplete_descendants(node):
    for tag, (number, body) in NESTED_TEXT.items():
        for child in node.iter(tag):
            if not any(source_fragments(child, body)) and (source_value(child, number)
                                                           or not any(unit.tag in NESTED_TEXT for unit in child)):
                return True
    return False


def article_evidence(node):
    evidence = {}
    metadata = {}

    def collect(parent, path):
        counts = {}
        for child in parent:
            tag = child.tag
            label = source_value(child, NESTED_TEXT[tag][0]) if tag in NESTED_TEXT else ""
            if tag == "항":
                label = paragraph_number(label) or label
            key = tag, label
            counts[key] = counts.get(key, 0) + 1
            child_path = (*path, (tag, label, counts[key]))
            if tag in CONTENT_TAGS or tag in NOTE_TAGS or tag == "조문제목":
                if text := source_text(child):
                    evidence[child_path] = text
            elif tag in ARTICLE_METADATA_TAGS:
                if text := source_text(child):
                    metadata[child_path] = text
            else:
                if tag in NESTED_TEXT:
                    evidence[child_path] = ""
                collect(child, child_path)

    collect(node, ())
    return evidence, metadata


def article_match(articles, article):
    matches = [node for number, node in articles if number == article]
    return matches[0] if len(matches) == 1 else None


def paragraph_matches(node, number):
    return [child for child in node.findall("항") if paragraph_number(value(child, "항번호")) == number]


def document_issue(articles, version, article, paragraph):
    if article is None:
        numbers = {number for number, _ in articles}
        if (not articles and not is_repeal(version)) or len(numbers) != len(articles):
            return "DRF 전체 법령 본문에 조문이 없거나 조 번호가 중복되어 불완전합니다."
        if any(incomplete_article(node) for _, node in articles):
            return "DRF 전체 법령 본문의 조문 구조가 불완전합니다."
        return None
    node = article_match(articles, article)
    if node is None and not (is_repeal(version) and not articles):
        return "요청한 조문을 고른 판에서 하나로 확인할 수 없습니다."
    if node is not None:
        if paragraph is None and incomplete_article(node):
            return "DRF 응답의 조문 본문이 불완전합니다."
        if paragraph is not None:
            matches = paragraph_matches(node, paragraph)
            if (not matches and not any(child.tag in NESTED_TEXT for child in node)
                    and has_article_revision_marker(source_fragments(node, "조문내용", keep_empty=True))):
                return None
            if len(matches) != 1:
                return f"요청한 항(제{paragraph}항)을 하나로 확인할 수 없습니다."
            if incomplete_descendants(matches[0]):
                return f"요청한 항(제{paragraph}항)의 본문이 불완전합니다."
    return None


def read_edition(client, version, article, paragraph):
    try:
        full = None
        try:
            full = client.statute(version)
            issue = document_issue(full[1], version, article, paragraph)
        except IncompleteDocument as error:
            issue = str(error)
        if issue is None:
            return full, False, None
        if article is None:
            raise IncompleteDocument(issue)
        try:
            fragment = client.statute(version, article=article)
        except EditionConflict:
            raise
        except LawError as error:
            if full is None:
                raise
            return full, False, f"{issue} 같은 판 조문 재조회 실패 ({error})"

        fragment_issue = document_issue(fragment[1], version, article, paragraph)
        target = article_match(fragment[1], article)
        if fragment_issue is None and target is not None:
            retry_evidence, retry_metadata = article_evidence(target)
            if full is not None:
                first_edition, retry_edition = detail_edition(full[0]), detail_edition(fragment[0])
                compare_editions(first_edition, retry_edition,
                                 "전체 응답과 조문 재조회", "전체", "재조회")
                for key in ("promulgation_number", "revision_kind", "history_status"):
                    if first_edition[key] and not retry_edition[key]:
                        return full, False, "전체 응답과 같은 판 조문 재조회 사이에서 확인한 판 정보 대조 불가."
                known_schedule = source_value(full[0], "조문시행일자문자열")
                if known_schedule and known_schedule != source_value(fragment[0], "조문시행일자문자열"):
                    return full, False, "전체 응답과 같은 판 조문 재조회 사이에서 확인한 단계 시행 정보가 충돌합니다."
            # A retry can fill gaps but must preserve known text, unit order and metadata values.
            for number, node in (() if full is None else full[1]):
                if number == article:
                    known, known_metadata = article_evidence(node)
                    if (list(known.items()) != [(key, text) for key, text in retry_evidence.items() if key in known]
                            or any(retry_metadata.get(key) != text for key, text in known_metadata.items())):
                        return full, False, "전체 응답과 같은 판 조문 재조회 사이에서 확인한 조문 구조 또는 문구가 충돌합니다."
            return fragment, True, None
        if full is not None:
            return full, False, f"{issue} 같은 판 조문 재조회에서도 요청 원문을 확인할 수 없습니다."
        return fragment, True, fragment_issue or issue
    except LawError as error:
        raise LawError(f"{error} {version['source_url']}") from None


def article_annotations(article, paragraphs):
    article_notes = [
        text for child in article if child.tag != "항"
        for node in child.iter() if node.tag in NOTE_TAGS
        if (text := "".join(node.itertext())).strip()
    ]
    paragraph_notes = [
        {"paragraph": value(paragraph, "항번호"), "text": text}
        for paragraph in paragraphs
        for node in paragraph.iter() if node.tag in NOTE_TAGS
        if (text := "".join(node.itertext())).strip()
    ]
    annotations = {}
    if article_notes:
        annotations["article_notes"] = article_notes
    if paragraph_notes:
        annotations["paragraph_notes"] = paragraph_notes
    paragraph_revisions = []
    for paragraph in paragraphs:
        kind = raw_value(paragraph, "항제개정유형")
        date_text = raw_value(paragraph, "항제개정일자문자열")
        if kind or date_text:
            paragraph_revisions.append({
                "paragraph": value(paragraph, "항번호"), "revision_kind": kind, "revision_date_text": date_text,
            })
    if paragraph_revisions:
        annotations["paragraph_revisions"] = paragraph_revisions
    return annotations


def article_metadata(number, node, reference_date, paragraphs):
    row = {"number": article_label(*number), "title": value(node, "조문제목"),
           "applicability": "unconfirmed", **article_annotations(node, paragraphs)}
    effective = value(node, "조문시행일자")
    try:
        calendar_date(effective)
    except ValueError:
        row.update(article_effective_date=effective, status="effective_date_unknown")
    else:
        status = "not_yet_effective" if effective > reference_date else "effective_date_reached"
        row.update(article_effective_date=effective, status=status)
    if (date_text := raw_value(node, "조문시행일자문자열")).strip():
        row["article_unit_effective_date_text"] = date_text
    if kind := value(node, "조문제개정유형"):
        row["article_revision_kind"] = kind
    for key, tag in (("article_moved_from", "조문이동이전"), ("article_moved_to", "조문이동이후")):
        if location := value(node, tag):
            row[key] = location
    return row


def effect_warning(source, rows, comparisons):
    reasons = list(comparisons)
    if source.get("promulgation_number_unconfirmed"):
        reasons.append("공포번호 대조 불가")
    if source["supplementary_status"] != "present":
        reasons.append("선택 판 부칙 미확인")
    if source.get("edition_status") == "repealed":
        reasons.append(f"폐지일 {source['repeal_date']}, 종전 규정 적용 여부 확인 필요")
    elif source["next_effective_date"] is None and source["history_status"] not in {"현행", "시행예정"}:
        reasons.append(f"마지막 판의 공식 연혁 상태 {source['history_status'] or '미확인'}, 기준일 효력 확인 필요")
    if source.get("article_effective_date_text") or any(row.get("article_unit_effective_date_text") for row in rows):
        reasons.append("단계 시행 확인 필요")
    if any(row["status"] == "effective_date_unknown" for row in rows):
        reasons.append("조문별 시행일 확인 불가")
    if any(row["status"] == "not_yet_effective" for row in rows):
        reasons.append("기준일 뒤 시행일이 있는 조문 원문 포함, 종전 문구 확인 필요")
    if any(row.get("article_notes") or row.get("paragraph_notes") for row in rows):
        reasons.append("조문 또는 항 주석")
    return " | ".join([*reasons, "부칙의 단계 시행, 적용례, 경과조치와 유효기간 확인 필요"])


def parse_article(text):
    match = ARTICLE_PATTERN.fullmatch(text)
    if match:
        number, branch = (int(part or "0") for part in match.groups())
        if number and (match[2] is None or branch):
            return number, branch
    raise InputError("조 번호는 제2조 또는 제2조의2 형식으로 입력하세요.")


def parse_reference_date(text):
    try:
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", text):
            raise ValueError
        date.fromisoformat(text)
    except ValueError:
        raise InputError("--date는 유효한 YYYY-MM-DD 날짜여야 합니다.") from None
    return text


def paragraph_number(text):
    match = PARAGRAPH_PATTERN.fullmatch(unicodedata.normalize("NFKC", text))
    return int(match[1] or match[2]) if match else 0


def check_paragraph_headings(article):
    def check_units(parent, ancestors):
        seen = set()
        for child in parent:
            if child.tag in NESTED_TEXT:
                field = NESTED_TEXT[child.tag][0]
                if child.tag in {"호", "목"} and field_values_conflict(child, field):
                    raise EditionConflict(f"DRF 응답의 중복 필드 값이 충돌합니다 ({field}).")
                label = source_value(child, field)
                if child.tag == "항":
                    label = paragraph_number(label) or label
                else:
                    label = unicodedata.normalize("NFKC", label).strip()
                key = (child.tag, label)
                if label and (key in seen or key in ancestors):
                    raise EditionConflict(f"DRF 응답의 {child.tag} 번호가 중복됩니다.")
                if label:
                    seen.add(key)
                check_units(child, ancestors | {key} if label else ancestors)
            else:
                check_units(child, ancestors)

    check_units(article, set())
    for node in article.iter("항"):
        check_unique_fields(node, ("항번호", *PARAGRAPH_METADATA_FIELDS))
        number = paragraph_number(source_value(node, "항번호"))
        if number:
            for text in source_fragments(node, "항내용"):
                marker = re.match(r"[①-⑳㉑-㉟㊱-㊿]", text)
                if marker and number != paragraph_number(marker[0]):
                    raise EditionConflict("DRF 응답의 항 번호가 원문 표지와 충돌합니다.")


def article_heading_match(text, previous=""):
    match = ARTICLE_HEADING.match(text)
    if match is None:
        return None
    # The first source heading is identity evidence even if its body starts without a space.
    if not previous or previous.rstrip().endswith((".", "。", ")", "]")):
        return match
    tail = text[match.end():].lstrip()
    if tail.startswith("("):
        depth = 0
        for index, char in enumerate(tail):
            depth += (char == "(") - (char == ")")
            if depth == 0:
                remainder = tail[index + 1:]
                if re.match(r"\s*(?:을|를|에|의|와|과|은|는|이|가|로|으로|부터|까지|도|,|·|및)(?=\s|[가-힣.,;·]|$)", remainder):
                    return None
                break
    return match


def article_numbers(node):
    number = value(node, "조문번호")
    branch = value(node, "조문가지번호") or "0"
    if not (re.fullmatch(r"[0-9]{1,4}", number) and re.fullmatch(r"[0-9]{1,2}", branch)):
        raise LawError("DRF 응답의 조 번호를 해석할 수 없습니다.")
    identity = int(number), int(branch)
    key = re.fullmatch(r"([0-9]{4})([0-9]{2})1", node.get("조문키", ""))
    if any(child.tag == "조문내용" for parent in node.iter() if parent is not node for child in parent):
        raise EditionConflict("DRF 응답의 조문내용 위치가 조문 구조와 충돌합니다.")
    previous = ""
    headings = []
    for text in source_fragments(node, "조문내용"):
        for line in text.splitlines():
            headings.append(article_heading_match(line.lstrip(), previous))
            previous += " " + line
    if any(tuple(int(part or "0") for part in match.groups()) != identity for match in (key, *headings) if match):
        raise EditionConflict("DRF 응답의 조 번호가 조문키 또는 원문 표제와 충돌합니다.")
    return identity


def article_label(number, branch):
    base = f"제{number}조"
    return f"{base}의{branch}" if branch else base


def statute_result(client, reference, article, paragraph, reference_date=None):
    day = reference_date or korea_today().isoformat()
    reference_day = day.replace("-", "")
    law_id, named_editions = historical_reference(client, reference)
    history = client.history(law_id, named_editions=named_editions, requested_name=reference)
    version = select_version(history, reference_day)
    next_date, repeal_date, related = nearby_versions(history, version, reference_day)
    (info, articles, appendices, comparisons), article_only, issue = read_edition(client, version, article, paragraph)
    name = value(info, "법령명_한글")

    source = {
        "law_id": law_id, "name": name, "effective_date": version["effective_date"], "text_format": "original",
        "promulgation_date": version["promulgation_date"], "promulgation_number": value(info, "공포번호"),
        "revision_kind": version["revision_kind"], "source_url": version["source_url"],
        "reference_date": day, "selected_effective_date": version["effective_date"],
        "next_effective_date": next_date, "history_status": version["history_status"],
        "related_editions": [public_history_row(row) for row in related],
        **supplement_fields(appendices, warnings=comparisons),
    }
    if not value(info, "공포번호") or not version["promulgation_number"]:
        source["promulgation_number_unconfirmed"] = True
        source["history_promulgation_number"] = version["promulgation_number"]
    if article_only:
        source["supplementary_status"] = "unconfirmed"
    if date_text := raw_value(info, "조문시행일자문자열"):
        source["article_effective_date_text"] = date_text
    if status := value(info, "현행연혁코드"):
        source["detail_history_status"] = status
    if detail_kind := value(info, "제개정구분"):
        source["detail_revision_kind"] = detail_kind
    if is_repeal(version):
        source["edition_status"] = "repealed"
        repeal_date = version["effective_date"]
    if repeal_date:
        source["repeal_date"] = repeal_date
    if not re.fullmatch(r"[0-9]+", reference) and name_key(reference) != version["_name_key"]:
        source["requested_name"] = client.safe_text(reference)

    if article is None:
        rows = []
        for number, node in articles:
            row = article_metadata(number, node, reference_day, node.findall("항"))
            fragments = ["".join(field.itertext()) for field in node.findall("조문내용")]
            evidence = fragments if len(fragments) == 1 else source_fragments(node, "조문내용", keep_empty=True)
            if row.get("article_revision_kind") in ("삭제", "이동") or has_article_revision_marker(evidence):
                row["article_revision_text"] = (fragments[0] if len(fragments) == 1
                                                else "\n".join(part for part in fragments if part.strip()))
            rows.append(row)
        coverage = "목차는 응답에 포함된 조문 기준이며, 조문단위 누락 여부는 응답만으로 확인할 수 없습니다."
        return {**source, "articles": rows, "warnings": [effect_warning(source, rows, [*comparisons, coverage])]}

    result = {**source, "article": article_label(*article), "paragraph": paragraph, "text": None}
    node = article_match(articles, article)
    if node is None:
        result["warnings"] = [effect_warning(source, [], comparisons)]
        return {**result, "lookup_error": issue or "요청한 조문을 고른 판에서 하나로 확인할 수 없습니다."}

    if issue:
        result["lookup_error"] = issue
    paragraphs = node.findall("항")
    if paragraph is not None:
        matching = paragraph_matches(node, paragraph)
        if len(matching) == 1 and any("".join(field.itertext()).strip() for field in matching[0].findall("항내용")):
            paragraphs = matching
            node_to_read = matching[0]
        else:
            result.setdefault("lookup_error", f"요청한 항(제{paragraph}항)을 확인할 수 없어 확보한 조문을 표시합니다.")
            node_to_read = node
    else:
        node_to_read = node
    row = article_metadata(article, node, reference_day, paragraphs)
    result.update({key: val for key, val in row.items() if key != "number"})
    result["warnings"] = [effect_warning(source, [row], comparisons)]
    result["text_scope"] = "article" if node_to_read is node else "paragraph"
    parts = ("".join(field.itertext()) for field in node_to_read.iter() if field.tag in CONTENT_TAGS)
    result["text"] = "\n".join(part for part in parts if part.strip()) or None
    if result["text"] is None:
        result.setdefault("lookup_error", "DRF 응답에 요청한 조문 본문이 없습니다.")
    return result


def annotation_lines(result):
    lines = []
    if result.get("article_notes"):
        lines.extend(["조문 주석", *result["article_notes"]])
    for note in result.get("paragraph_notes", []):
        lines.extend([f"항 주석 {note['paragraph']}".rstrip(), note["text"]])
    return lines


def supplement_preview(edition):
    units = edition["supplementary_provisions"]
    text = "\n\n".join(
        f"부칙 원문 {item['promulgation_date']} {item['promulgation_number']}".rstrip() + "\n" + item["text"]
        for item in units
    )
    if len(text) > SUPPLEMENT_PREVIEW_LIMIT:
        return text[:SUPPLEMENT_PREVIEW_LIMIT] + f"\n\n부칙 {len(units)}건 전체는 --json 또는 원문 링크"
    return text


def article_evidence_lines(row):
    lines = []
    if row.get("article_revision_kind"):
        lines.append(f"조문 제개정 유형 {row['article_revision_kind']}")
    if row.get("article_unit_effective_date_text"):
        lines.append(f"조문단위 시행일 원문 {row['article_unit_effective_date_text']}")
    for key, label in (("article_moved_from", "조문 이동 이전"), ("article_moved_to", "조문 이동 이후")):
        if row.get(key, "").strip("0"):
            lines.append(f"{label} {row[key]}")
    for revision in row.get("paragraph_revisions", []):
        paragraph = revision["paragraph"]
        if revision["revision_kind"]:
            lines.append(f"항 제개정 유형 {paragraph} {revision['revision_kind']}")
        if revision["revision_date_text"]:
            lines.append(f"항 제개정 날짜 원문 {paragraph} {revision['revision_date_text']}")
    return lines + annotation_lines(row)


def history_line(row):
    return (f"{row['name']} | 시행일 {row['effective_date']} | 공포일 {row['promulgation_date']} | "
            f"공포번호 {row['promulgation_number'] or '-'} | {row['revision_kind'] or '-'} | "
            f"공식 연혁 상태 {row['history_status'] or '-'} | {row['source_url']}")


def human_output(command, result):
    if command == "history":
        return "\n".join(map(history_line, result)) or "연혁이 없습니다."
    if command in ("search", "prec", "interp"):
        if not result:
            return "검색 결과가 없습니다."
        lines = []
        for row in result:
            if command == "search":
                lines.append(f"{row['name']} (법령 ID {row['law_id']}) | {row['category'] or '-'} | {row['ministry'] or '-'}")
                lines.append(f"시행일 {row['effective_date'] or '-'} | 공포일 {row['promulgation_date'] or '-'}")
            else:
                date_label = "선고일" if command == "prec" else "회신일"
                lines.append(f"{row['name']} | {row['number'] or '-'} | {row['authority'] or '-'}")
                lines.append(f"{date_label} {row['date'] or '-'}")
            scope = " (현행판 링크)" if row.get("source_url_scope") == "current" else ""
            if row["source_url"] is None:
                lines.append(f"출처 링크 미확인 (해석례 일련번호 {row['id']})")
            else:
                lines.append(f"출처 국가법령정보센터 {row['source_url']}{scope}")
        return "\n".join(lines)

    source = f"출처 국가법령정보센터 {result['name']} / 법령 시행일 {result['effective_date']}"
    source += (f" / 기준일 {result['reference_date']} / 고른 판의 시행일 {result['selected_effective_date']}"
               f" / 연혁상 다음 시행일 {result['next_effective_date'] or '없음'}")
    if command == "article":
        source += f" / {result['article']}"
        if result.get("text_scope") == "paragraph":
            source += f" 제{result['paragraph']}항"
        article_date = result.get("article_effective_date")
        if article_date and article_date != result["effective_date"]:
            source += f" / 조문 시행일 {article_date}"
    publication_number = f"제{result['promulgation_number']}호" if result["promulgation_number"] else "-"
    source += (f" / 공포일 {result['promulgation_date'] or '-'} / 공포번호 {publication_number}"
               f" / 법령 ID {result['law_id']}")
    if result.get("requested_name"):
        source += f" / 입력 제명 {result['requested_name']}"
    if result.get("repeal_date"):
        source += f" / 기준일까지 공포된 폐지일 {result['repeal_date']}"
    source += f" / 공식 연혁 상태 {result['history_status'] or '-'}"
    if result.get("detail_history_status"):
        source += f" / 본문 공식 상태 {result['detail_history_status']}"
    if result.get("detail_revision_kind"):
        source += f" / 본문 제개정 구분 {result['detail_revision_kind']}"

    header_lines = [source + " / 원문 표기", result["source_url"], *result["warnings"]]
    if result.get("article_effective_date_text"):
        header_lines.append(f"법령 기본정보의 조문 시행일 원문 {result['article_effective_date_text']}")
    header = "\n".join(header_lines)
    if command == "law":
        lines = []
        for row in result["articles"]:
            line = f"{row['number']} {row['title']}".rstrip()
            when = row["article_effective_date"] or "-"
            line += f" [조문 시행일 {when}]"
            if row.get("article_revision_text"):
                lines.extend([line, row["article_revision_text"]])
            else:
                lines.append(line)
            lines.extend(article_evidence_lines(row))
        body = "\n".join(lines) or "표시할 본칙 조문이 없습니다."
    else:
        body = "\n".join(part for part in (result.get("lookup_error"), result["text"], *article_evidence_lines(result)) if part)

    sections = [header, body, supplement_preview(result)]
    if result["related_editions"]:
        sections.append("\n".join(["인접 판 및 공포된 폐지판 링크", *map(history_line, result["related_editions"])]))
    return "\n\n".join(section for section in sections if section)


def credential_pattern(oc):
    # Re-encoding URL text escapes its percent signs while leaving the hex digits intact.
    characters = []
    for character in oc:
        encoded = "".join(f"%(?:25)*{byte:02x}" for byte in character.encode("utf-8"))
        characters.append(f"(?:(?i:{encoded})|{re.escape(character)})")
    return re.compile("".join(characters))


def typed_response_value(tag, text):
    if tag in {"법령ID", "법령일련번호", "판례일련번호", "법령해석례일련번호",
               "공포번호", "부칙공포번호", "조문번호", "조문가지번호",
               "조문이동이전", "조문이동이후", "page", "totalCnt"}:
        return bool(re.fullmatch(r"[0-9]+", text))
    if tag in {"시행일자", "공포일자", "선고일자", "회신일자", "부칙공포일자", "조문시행일자",
               "조문시행일자문자열", "항제개정일자문자열"}:
        return typed_response_date(tag, text)
    if tag == "항번호":
        return bool(paragraph_number(text))
    if tag in {"제개정구분", "제개정구분명", "조문제개정유형", "항제개정유형"}:
        return text in {"제정", "일부개정", "전부개정", "타법개정", "폐지", "타법폐지", "폐지제정", "삭제", "이동"}
    return text in {
        "현행연혁코드": {"현행", "연혁", "시행예정"},
        "조문여부": {"조문", "전문"},
        "target": LIST_ROOTS.keys(),
    }.get(tag, ())


def typed_response_date(tag, text):
    if tag in {"조문시행일자문자열", "항제개정일자문자열"}:
        match = re.fullmatch(r"([0-9]{4})(?:\s*\.\s*|[-/])([0-9]{1,2})(?:\s*\.\s*|[-/])([0-9]{1,2})\.?", text)
        if match is None:
            return False
        year, month, day = match.groups()
        text = year + month.zfill(2) + day.zfill(2)
    try:
        calendar_date(text)
    except ValueError:
        return False
    return True


def make_parser():
    parser = Parser(description="국가법령정보센터의 법령, 판례, 법령해석례를 읽습니다.")
    commands = parser.add_subparsers(dest="command", required=True)
    for command, label in (("search", "현행 법령명"), ("prec", "판례명"), ("interp", "법령해석례명")):
        sub = commands.add_parser(command, help=f"{label} 검색")
        if command == "search":
            sub.epilog = ("판별 정보가 없는 결과는 현행판 링크로 표시합니다. 현행 검색에서 다른 연혁 상태가 확인되거나 "
                          "법령 구분 또는 소관 부처가 한 행 안에서 충돌하면 코드 1입니다.")
        else:
            sub.epilog = "한 행의 인용 필드에 서로 다른 값이 반복되면 필드명을 표시하고 코드 1로 종료합니다."
            if command == "interp":
                sub.epilog += " 안건번호로 공개 주소를 확인할 수 없으면 해석례 일련번호를 표시합니다."
        sub.add_argument("query", metavar="검색어")
        sub.add_argument("--limit", type=int, default=20, help="결과 수 (1–100, 기본 20)")
        sub.add_argument("--json", action="store_true", help="JSON으로 출력")
    article = commands.add_parser(
        "article", help="기준일 조문 원문과 출처",
        epilog=("전체 응답에서 요청한 조·항의 원문이 빠지거나 불완전하면 같은 판의 조문을 다시 조회하고 "
                "이미 확인한 단위·문구·시행 및 개정 정보를 대조합니다. 판·조·항·호·목 정보가 충돌하거나 요청 원문을 확인할 수 없으면 "
                "코드 1과 함께 이유와 판 링크를 표시합니다. 연혁 목록의 한 행 안에서 법령 구분 또는 소관 부처가 충돌해도 코드 1입니다. "
                "부칙의 공포일·번호가 충돌하면 해당 값은 미확인으로 알립니다. "
                "조문의 applicability는 실제 효력과 적용 여부 미확인입니다."),
    )
    article.add_argument("reference", metavar="법령명_또는_ID")
    article.add_argument("article", metavar="조")
    article.add_argument("paragraph", metavar="항", nargs="?")
    article.add_argument("--json", action="store_true", help="JSON으로 출력")
    article.add_argument("--date", type=parse_reference_date, help="기준일 (YYYY-MM-DD, 각 입력값을 검사, 생략 시 한국 기준 오늘)")
    law = commands.add_parser(
        "law", help="기준일 법령의 조 목록과 출처",
        epilog=("전체 응답의 조문으로 목차를 만듭니다. 판·조·항·호·목 정보 충돌이나 확인 가능한 조문 결손은 코드 1입니다. "
                "연혁 목록의 한 행 안에서 법령 구분 또는 소관 부처가 충돌해도 코드 1입니다. "
                "부칙의 공포일·번호가 충돌하면 해당 값은 미확인으로 알립니다. "
                "응답에서 통째로 빠진 조문단위는 별도 조문 목록 없이 확인하기 어렵습니다. "
                "인접 시행일의 판 링크는 일련번호가 같은 단계 시행본도 포함합니다. 조문별 applicability는 실제 효력과 적용 여부 미확인입니다."),
    )
    law.add_argument("reference", metavar="법령명_또는_ID")
    law.add_argument("--toc", required=True, action="store_true", help="조 번호와 제목 표시")
    law.add_argument("--json", action="store_true", help="JSON으로 출력")
    law.add_argument("--date", type=parse_reference_date, help="기준일 (YYYY-MM-DD, 각 입력값을 검사, 생략 시 한국 기준 오늘)")
    history = commands.add_parser(
        "history", help="법령 시행일 연혁",
        epilog=("제한 경계와 시행일이 같은 판까지 공포일을 검사합니다. 제명을 입력하면 같은 범위의 ID 연혁과 판을 대조합니다. "
                "법령 구분 또는 소관 부처가 한 행 안에서 충돌하면 코드 1입니다. "
                "법령 ID의 연혁 0건은 코드 0, 정확히 일치하는 제명이 없으면 코드 1입니다."),
    )
    history.add_argument("reference", metavar="법령명_또는_ID")
    history.add_argument("--limit", type=int, default=20, help="결과 수 (1–100, 기본 20)")
    history.add_argument("--json", action="store_true", help="JSON으로 출력")
    return parser


def run(args):
    targets = {"search": "eflaw", "prec": "prec", "interp": "expc"}
    is_search = args.command in targets
    reference = (args.query if is_search else args.reference).strip()
    if not reference:
        raise InputError("검색어 또는 법령명과 ID 중 하나를 입력하세요.")
    if (is_search or args.command == "history") and not 1 <= args.limit <= PAGE_LIMIT:
        raise InputError("--limit은 1부터 100까지의 정수여야 합니다.")

    article = paragraph = None
    if args.command == "article":
        article = parse_article(args.article.strip())
        if args.paragraph is not None:
            paragraph = paragraph_number(args.paragraph.strip())
            if not paragraph:
                raise InputError("항 번호는 1 또는 제1항 형식으로 입력하세요.")

    client = DrfClient(read_oc())
    if is_search:
        target = targets[args.command]
        result = [search_row(node, target) for node in client.search(target, reference, args.limit)]
    elif args.command == "history":
        law_id, named_editions = historical_reference(client, reference)
        rows = client.history(law_id, args.limit, named_editions=named_editions, requested_name=reference)
        result = [public_history_row(row) for row in rows]
    else:
        result = statute_result(client, reference, article, paragraph, args.date)

    if args.json:
        output = json.dumps(result, ensure_ascii=not sys.stdout.isatty(), indent=2)
    else:
        output = human_output(args.command, result)
    print(output, flush=True)
    if isinstance(result, dict) and result.get("lookup_error"):
        raise LawError(result["lookup_error"])


def main(argv=None):
    try:
        run(make_parser().parse_args(argv))
    except InputError as error:
        print(f"오류 상태: {error}", file=sys.stderr)
        return 2
    except LawError as error:
        print(f"오류 상태: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("오류 상태: 조회가 중단되었습니다.", file=sys.stderr)
        return 1
    except Exception:
        # Keep unexpected failures in the CLI error format.
        print("오류 상태: 조회를 완료하지 못했습니다.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
    sys.exit(main())
