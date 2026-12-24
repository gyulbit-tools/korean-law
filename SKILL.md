---
name: korean-law
description: Look up South Korean statutes, article text, article lists, precedents, and official statutory interpretations via law.go.kr. 한국 법령, 조문, 시행령, 판례, 법령해석례의 원문이나 출처가 필요할 때 사용한다.
---

# Korean Law Lookup

국가법령정보센터의 원문을 조회한다. 답변에 사용한 자료의 날짜와 판별 출처를 붙인다.

- Python 3.11 이상에서 `python "${CLAUDE_SKILL_DIR}/law_kr.py" search "자동차관리법" --json`처럼 실행한다. 법령명과 검색어는 각각 하나의 셸 인자로 전달한다.
- 법령 ID를 찾으려면 `search "검색어" --limit 10 --json`을 사용한다. `article "법령명 또는 ID" 제2조의2 --json`은 조문을, `law "법령명 또는 ID" --toc --json`은 목차를 조회한다. 검색의 `source_url_scope`가 `current`이면 판이 고정되지 않은 현행판 링크다. 특정 항은 조 번호 뒤에 `제1항`처럼 별도 인자로 붙인다.
- 날짜를 생략하면 한국 기준 오늘의 연혁을 사용한다. 과거 날짜는 `article "주택법 시행령" 제10조 --date 2026-11-19 --json`처럼 지정한다. 이 예시의 판은 2026-09-08 시행 제36657호다. 동명 후보가 여럿이면 후보 ID와 날짜 범위를 전달한다. `history "법령명 또는 ID" --limit 10 --json`은 공식 상태와 판별 링크를 표시한다. 법령 ID의 연혁 0건은 코드 0과 빈 배열이며 정확한 제명 미발견은 코드 1이다. 제명 검색의 판이 ID 연혁에 없거나 입력과 띄어쓰기가 같은 ID 연혁의 판이 제명 검색에 없으면 실패 이유와 확보한 판 링크를 전달한다. 같은 판의 공포 정보, 상태 또는 폐지 여부가 충돌해도 마찬가지다.
- 조문을 설명할 때 `reference_date`, 당시 제명, 조·항 번호, 판 시행일, 공포일·공포번호, `source_url`을 사용한다. 공포번호·공식 연혁 상태·폐지 여부 대조 불가 경고와 `history_promulgation_number`가 있으면 함께 전달한다. 공포일 누락이나 판·조문 정보 충돌로 코드 1이 나오면 판 링크와 실패 이유를 전달한다. 기준일 뒤 시행일이 적힌 조문, 폐지판이나 마지막 연혁판의 문구는 해당 상태와 `warnings`를 붙여 전달한다. `status`는 조문 시행일 필드와 기준일의 비교이며 `applicability: "unconfirmed"`는 실제 효력과 적용 여부가 미확인이라는 뜻이다. 단계 시행과 개별 사건 적용은 부칙·공식 원문에서 확인한다.
- `supplementary_provisions`는 선택 판의 부칙이다. `related_editions`에는 일련번호가 같은 단계 시행본도 포함한다. 인접 시행본과 폐지판의 부칙은 각 링크에서 확인한다. 요청한 조·항이 빠졌거나 원문 구조가 불완전할 때 `article`은 같은 판에 `JO`로 재조회할 수 있다. 재조회는 이미 확인한 단위·순서·문구·시행 및 개정 정보를 보존해야 한다. 판·조·항의 식별 정보가 충돌하거나 판·조문 구조가 모호하면 조회가 중단된다. 재조회 응답을 채택하면 `supplementary_status`는 `unconfirmed`다. 코드 1이 나오면 확보한 판 링크와 실패 이유를 전달한다. `lookup_error`와 `text_scope`를 보고 확보한 텍스트의 범위를 명시한다.
- 한 법령 목록 행의 법령 구분·소관 부처 또는 한 호·목 단위의 번호가 충돌하면 실패 이유를 전달한다. 부칙 공포일자나 번호가 충돌하면 `warnings`의 미확인 단위와 필드를 원문과 함께 전달한다. 해당 값은 빈 문자열이며 `supplementary_status`는 `unconfirmed`다.
- `prec "검색어" --json`은 사건명을, `interp "검색어" --json`은 안건명을 검색한다. 판례는 사건번호와 선고일, 해석례는 안건번호와 회신일을 확인하고 확보된 출처 링크에서 전문을 연다. 해석례 링크가 미확인이면 일련번호를 전달한다. 인용 필드 값이 충돌해 코드 1이 나오면 stderr의 필드명과 실패 이유를 전달한다.
- OC는 `LAW_OC` 또는 Windows의 `%LOCALAPPDATA%/korean-law/oc.txt`로 설정한다. 전체 요청 URL에는 OC가 들어가므로 저장하거나 공유하지 않는다. 답변에 출처를 넣을 때는 도구가 제공하는 공개 `source_url`을 사용한다. CLI는 응답에 되돌아온 인증값을 가리며, 유효한 날짜·검증된 ID·고정 상태값은 우연히 OC와 같아도 보존한다. 접근 거부 시 신청 승인과 **개발자LAB → IP 접속이력**의 등록·요청 IP를 확인한다.


## 긴 JSON 결과 처리

`--json` 조회는 전체 stdout을 로컬 프로세스에서 캡처해 JSON으로 파싱한 뒤 필요한 값만 전달한다. 아래 코드를 Python의 `-c` 인자로 실행하고 그 뒤에 조회 인자를 각각 별도 인자로 붙인다. 예를 들어 코드 뒤에 `article "법령명 또는 ID" 제2조 제1항`을 붙인다. `--json`은 코드가 추가한다. 종료 코드 1이어도 stdout을 먼저 파싱해 `lookup_error`, `text_scope`, `source_url`을 텍스트보다 먼저 보여 주고 stderr도 확인한다. 요청 텍스트와 경고 및 판 정보는 이어서 전달한다. 부칙이나 인접 판이 필요하면 아래 코드의 `rest`에 해당 키를 추가해 캡처한 JSON에서 골라 확인한다. 출력이 없거나 JSON이 잘못되면 오류를 보고하고 0이 아닌 코드로 종료한다. 그 외에는 조회 명령의 종료 코드를 전달한다. 예제 출력은 UTF-8이다.

```python
import json
from pathlib import Path
import subprocess
import sys

for stream in (sys.stdout, sys.stderr):
    if hasattr(stream, "reconfigure"):
        stream.reconfigure(encoding="utf-8")

command = [sys.executable, str(Path(r"${CLAUDE_SKILL_DIR}") / "law_kr.py"), *sys.argv[1:], "--json"]
result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8")
print("exit_code:", result.returncode)
valid_json = False
if result.stdout.strip():
    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError:
        print("JSON 파싱 실패")
    else:
        valid_json = True
        if isinstance(data, dict):
            first = ("lookup_error", "text_scope", "source_url")
            rest = ("name", "law_id", "article", "paragraph", "reference_date", "effective_date",
                    "selected_effective_date", "promulgation_date", "promulgation_number",
                    "history_promulgation_number", "history_status", "detail_history_status", "edition_status",
                    "repeal_date", "article_effective_date", "article_effective_date_text",
                    "article_unit_effective_date_text", "article_notes", "paragraph_notes", "paragraph_revisions",
                    "status", "applicability", "warnings", "text", "articles")
            for key in first:
                if key in data:
                    print(json.dumps({key: data[key]}, ensure_ascii=False))
            if result.stderr:
                print("stderr:", result.stderr)
            for key in rest:
                if key in data:
                    print(json.dumps({key: data[key]}, ensure_ascii=False))
        else:
            print(json.dumps(data, ensure_ascii=False))
else:
    print("stdout 없음")
if result.stderr and (not result.stdout.strip() or not isinstance(locals().get("data"), dict)):
    print("stderr:", result.stderr)
sys.exit(result.returncode or (0 if valid_json else 1))
```

## Known limits

일반 검색은 응답이 요청한 첫 페이지인지 확인한다. 목록 공통 필드나 상태 필드가 중복되거나 성공 코드와 오류 메시지가 함께 오면 조회 실패로 처리한다. 현행 법령 검색에 현행 이외의 공식 연혁 상태가 들어오면 실패 이유를 전달한다. 이름 조회는 DRF가 색인한 제명에 의존한다. `law --toc`는 본문 없는 조문 표제처럼 확인 가능한 조문 구조 결손에 실패한다. 조문단위가 흔적 없이 누락됐는지는 판 링크에서 확인한다. 유효기간, 단계 시행, 경과조치, 종전 조문, 별표는 공식 자료에서 확인한다. 파이프로 받은 JSON은 파싱한 뒤 한글을 표시한다.
