# 국가법령정보센터 DRF API 명세

공식 문서 확인일은 2026-12-02이다. 법제처 공동활용 가이드의 요청 예시, 응답 필드 표와 활용방법의 XML 화면을 확인했다. 가이드 내용과 실계정 응답을 아래에 기록했다. [Open API 활용가이드](https://open.law.go.kr/LSO/openApi/guideList.do) · [Open API 활용방법](https://open.law.go.kr/LSO/openApi/openApiManual.do)

## 공식 문서에서 확인

목록은 `GET /DRF/lawSearch.do`, 본문은 `GET /DRF/lawService.do`에 쿼리 문자열로 요청한다. 활용방법은 `https://www.law.go.kr/DRF/` 주소를 사용한다. 개별 가이드의 예시에는 HTTP가 쓰여 있다. [Open API 활용방법](https://open.law.go.kr/LSO/openApi/openApiManual.do)

| 대상 | 경로와 `target` | 문서가 명시한 형식 | 공식 가이드 |
| --- | --- | --- | --- |
| 시행일 기준 법령 목록과 본문 | `lawSearch.do`, `lawService.do`의 `eflaw` | HTML, XML, JSON. 본문 표에는 MD도 기재 | [목록](https://open.law.go.kr/LSO/openApi/guideResult.do?htmlName=lsEfYdListGuide), [본문](https://open.law.go.kr/LSO/openApi/guideResult.do?htmlName=lsEfYdInfoGuide) |
| 공포일 기준 법령 목록과 본문 | 두 경로의 `law` | HTML, XML, JSON | [목록](https://open.law.go.kr/LSO/openApi/guideResult.do?htmlName=lsNwListGuide), [본문](https://open.law.go.kr/LSO/openApi/guideResult.do?htmlName=lsNwInfoGuide) |
| 조, 항, 호, 목 본문 | `lawService.do`의 `eflawjosub`(시행일), `lawjosub`(공포일) | HTML, XML, JSON | [시행일](https://open.law.go.kr/LSO/openApi/guideResult.do?htmlName=lsEfYdJoListGuide), [공포일](https://open.law.go.kr/LSO/openApi/guideResult.do?htmlName=lsNwJoListGuide) |
| 법령 연혁 | 두 경로의 `lsHistory` | HTML | [목록](https://open.law.go.kr/LSO/openApi/guideResult.do?htmlName=lsHstListGuide), [본문](https://open.law.go.kr/LSO/openApi/guideResult.do?htmlName=lsHstInfoGuide) |
| 판례 | 두 경로의 `prec` | HTML, XML, JSON. 국세청 판례 본문은 HTML만 지원 | [목록](https://open.law.go.kr/LSO/openApi/guideResult.do?htmlName=precListGuide), [본문](https://open.law.go.kr/LSO/openApi/guideResult.do?htmlName=precInfoGuide) |
| 법령해석례 | 두 경로의 `expc` | HTML, XML, JSON | [목록](https://open.law.go.kr/LSO/openApi/guideResult.do?htmlName=expcListGuide), [본문](https://open.law.go.kr/LSO/openApi/guideResult.do?htmlName=expcInfoGuide) |

### OC 발급과 이용 제한

- `OC`는 필수 API 인증값이다. 공동활용 사이트에서 회원가입하고 로그인한 뒤 **OPEN API 신청**에서 필요한 데이터 종류를 선택해 이용 신청한다. 공식 이용안내는 승인 뒤 이용할 수 있다고 설명한다. **마이페이지 → API인증키관리**에서 현재 OC를 확인하거나 변경할 수 있다. 화면에는 이메일 계정과 OC가 별도 항목으로 표시된다. [이용안내](https://open.law.go.kr/LSO/information/guide.do) · [OPEN API 신청](https://open.law.go.kr/LSO/openApi/cuAskList.do) · [API인증키관리](https://open.law.go.kr/LSO/usr/usrOcInfoMod.do)
- 법령, 판례, 법령해석례 목록의 `display`는 페이지당 기본 20건, 최대 100건이고 `page` 기본값은 1이다. 과도한 트래픽으로 시스템 부하가 생기면 이용을 제한할 수 있다. **미확인**은 DRF의 일일 및 초당 숫자 한도, 키나 IP별 적용 기준과 초기화 시점이다. 데이터포털 게이트웨이 한도는 DRF에 적용할 근거로 쓰지 않았다. [법령 목록](https://open.law.go.kr/LSO/openApi/guideResult.do?htmlName=lsEfYdListGuide) · [판례 목록](https://open.law.go.kr/LSO/openApi/guideResult.do?htmlName=precListGuide) · [법령해석례 목록](https://open.law.go.kr/LSO/openApi/guideResult.do?htmlName=expcListGuide) · [이용안내](https://open.law.go.kr/LSO/information/guide.do)

### 현행, 시행일 및 조문 조회

- `eflaw` 목록은 `nw=3` 현행, `nw=2` 시행예정, `nw=1` 연혁을 구분하며 기본은 전체다. 목록의 `efYd`는 시행일자 범위를 거른다. 본문은 `ID`로 현행판을 가져오며, 특정 시행본에는 목록의 법령일련번호를 `MST`로, 그 시행일을 `efYd=YYYYMMDD`로 전달한다. 가이드상 `ID`를 보내면 `efYd`를 사용하지 않는다. `chrClsCd=010201`은 원문, `010202`는 한글 보기다. CLI는 원문을 명시 요청한다. [시행일 목록](https://open.law.go.kr/LSO/openApi/guideResult.do?htmlName=lsEfYdListGuide) · [시행일 본문](https://open.law.go.kr/LSO/openApi/guideResult.do?htmlName=lsEfYdInfoGuide)
- `eflaw` 본문은 `JO`로 조문을 고른다. 조 번호 4자리와 가지 번호 2자리를 붙여 제2조는 `000200`, 제2조의2는 `000202`로 보낸다. `JO` 생략 시 조문 전체를 받는다. `eflawjosub`와 `lawjosub`는 `JO`가 필수이며 `HANG`과 `HO`로 항과 호를 지정할 수 있다. 제1항은 `000100`, 제2호는 `000200`이다. `MOK`는 UTF-8로 URL 인코딩한 한글 목 문자다. [시행일 본문](https://open.law.go.kr/LSO/openApi/guideResult.do?htmlName=lsEfYdInfoGuide) · [시행일 조항호목](https://open.law.go.kr/LSO/openApi/guideResult.do?htmlName=lsEfYdJoListGuide) · [공포일 조항호목](https://open.law.go.kr/LSO/openApi/guideResult.do?htmlName=lsNwJoListGuide)
- 판례와 법령해석례 목록은 `search=1`로 제목 또는 안건명, `search=2`로 본문을 검색한다. 판례의 `search=3`은 참조판례 검색이다. 본문에는 해당 자료의 일련번호를 `ID`로 전달한다. [판례 목록](https://open.law.go.kr/LSO/openApi/guideResult.do?htmlName=precListGuide) · [판례 본문](https://open.law.go.kr/LSO/openApi/guideResult.do?htmlName=precInfoGuide) · [법령해석례 목록](https://open.law.go.kr/LSO/openApi/guideResult.do?htmlName=expcListGuide) · [법령해석례 본문](https://open.law.go.kr/LSO/openApi/guideResult.do?htmlName=expcInfoGuide)

### 응답과 오류

- 활용방법의 목록 XML 화면에는 `LawSearch` 아래 `target`, `totalCnt`, `resultCode=00`, `resultMsg=success` 및 반복되는 `law`가 보인다. 본문 XML 화면은 `법령` 아래 `기본정보`, `조문/조문단위`를 보여 준다. 성공 화면의 상세 링크에도 `OC`가 들어갈 수 있다. 출처 링크에는 별도 한글주소 서비스를 쓸 수 있다. [Open API 활용방법](https://open.law.go.kr/LSO/openApi/openApiManual.do) · [법령한글주소](https://open.law.go.kr/LSO/lab/hangulAddr.do)
- DRF 공통 오류 코드표와 XML, JSON, HTML 오류 본문의 전체 구조, 인증 및 한도 오류의 HTTP 상태 조합은 미확인이다. 접근 거부 시 공동활용 사이트의 개발자LAB → IP 접속이력에서 등록·요청 IP를 비교할 수 있다. [오류자가진단](https://open.law.go.kr/LSO/lab/selfDiagnosis.do), [IP 접속이력 안내](https://open.law.go.kr/LSO/support/noticeView.do?seq=6)

## 실계정 응답에서 확인

| 조회 | 실제 응답 |
| --- | --- |
| 주택법 시행령 연혁 `004949` | `LawSearch`의 `page`와 `totalCnt` 및 각 `law`의 법령ID, 법령일련번호, 시행일자, 공포일자, 공포번호, 제개정구분명, 현행연혁코드가 있었다. 247건을 100/100/47건으로 받았다. 2026-07-01, 08-04, 09-08, 11-24, 2027-01-01 시행본을 확인했다. 2026-11-19에는 시행일·공포일 모두 2026-09-08인 제36657호(일련번호 289499)가 해당한다. 11월 24일과 다음 해 1월 1일 판은 일련번호 291993을 공유한다. |
| 주택법 시행령 제10조 | `법령/기본정보`에 법령ID, 시행일자, 공포일자, 공포번호, 제개정구분이 있었다. `조문/조문단위/조문시행일자`는 20260908이었다. 9월 판의 제10조에는 그 밖의 지역에서 6개층까지 건설할 수 있는 문구가 있고 8월 판은 5개층 기준을 사용한다. |
| 호적법 `001695` | 폐지 행과 본문의 구분은 `타법폐지`이고 시행일자는 20080101, 공포일자는 20070517이다. 목록의 `제개정구분명`, 본문의 `제개정구분`을 확인했다. |
| 구 기업구조조정 촉진법 `013179` | 연혁의 마지막 행은 20210420 `타법개정`이다. 전체 본문의 `부칙/부칙단위`에 `부칙공포번호`, `부칙공포일자`, `부칙내용`이 있었다. 2018-10-16 제정 부칙이 법 전체의 5년 유효기간을 명시했고, 2023-10-15 일몰은 금융위원회 자료에서도 확인했다. 별도 폐지·실효일 응답 필드는 해당 응답에 없었다. |
| 헌법 제1조 | 같은 판에서 원문 요청은 `第1條`, 한글 보기 요청은 `제1조`를 반환했다. |
| 판례와 해석례 | 판례 목록·0건 응답의 루트는 `PrecSearch`, 해석례 목록은 `Expc`였다. 병합 사건 2009느합133,2010느합21의 `판례일련번호`는 146813이었다. 해석례 응답에 `법령해석례일련번호`와 회신일자가 있었다. |
| 누락 조문과 기준일 이후 공포 | 주택법 시행령에 존재하지 않는 `JO`를 요청하면 `기본정보`만 반환됐다. 교통사고처리특례법 시행령 제정판은 시행일자 19820630, 공포일자 19820709였다. |

[주택법 시행령 9월 판](https://www.law.go.kr/lsInfoP.do?lsiSeq=289499&efYd=20260908), [호적법 폐지 판](https://www.law.go.kr/LSW/lsInfoP.do?lsiSeq=78967), [구 기업구조조정 촉진법 부칙](https://www.law.go.kr/lsInfoP.do?efYd=20210420&lsiSeq=231781), [금융위원회 일몰 자료](https://www.fsc.go.kr/po010104/80903), [병합 판례](https://law.go.kr/LSW/precInfoP.do?precSeq=146813)

## 조문 주석, 유효기간과 시행 이력

| 사례 | 확인한 응답 |
| --- | --- |
| 민법 제999조, 형법 제269조 | 전체 본문과 `JO` 모두 조문단위 `조문참고자료`에 각각 단순위헌 `2021헌마1588`, 헌법불합치 `2017헌바127`가 있었다. `JO` 응답에는 부칙이 없었다. |
| 평창 시행령 제4조·제49조와 지방교육재정교부금법 구 제14조 | `조문시행일자`와 별도로 `조문참고자료`와 `부칙내용`에 유효기간이 있었다. 별도의 구조화된 조문 종료일 필드는 표본에서 발견되지 않았다. |
| 전세사기피해자법 제정판 | 법률 제19425호는 `MST=251347`로 2023-06-01과 2023-07-02 두 시행본을 반환했다. 첫 판 제10조·제23조·제24조의 `조문시행일자`는 20230601이지만 부칙은 별도 시행 시점을 명시한다. 유효기간과 만료 뒤 경과조치도 부칙에 있었다. |
| 유아교육지원특별회계법 | 2025년 판 부칙은 2030년까지의 원래 기한을 담고 있었다. 별도의 연혁 행은 공포일 20251223, 시행일 20260101, 제개정구분명 타법폐지였다. |
| 2003-07-01 주택법 시행령 연혁 | ID 004949의 본문은 법령명 주택건설촉진법시행령, 시행일 20030701, 공포일 20030630, 공포번호 18046을 반환했다. |
| 연혁 페이지 및 두 시행본 | `page`, `현행연혁코드`, `법령일련번호`, `시행일자`, `공포일자`, `공포번호`를 확인했다. 주택법 시행령은 MST 291993에서 시행일 20261124와 20270101의 별도 본문을 반환했다. |

[시행일 본문 필드](https://open.law.go.kr/LSO/openApi/guideResult.do?htmlName=lsEfYdInfoGuide), [시행일 목록 필드](https://open.law.go.kr/LSO/openApi/guideResult.do?htmlName=lsEfYdListGuide), [전세사기피해자법 제정·개정문](https://www.law.go.kr/LSW/lsRvsDocListP.do?lsId=014450&lsRvsGubun=all)

## 전체 본문, 부칙과 조문별 응답

| 조회 | 확인한 응답 |
| --- | --- |
| 현행 주택법 시행령, 상가건물 임대차보호법 | 주택법 시행령의 전체 `ID` 응답에는 부칙 61건이 있었고, 같은 판 제21조의 `ID+JO` 응답에는 부칙이 없었다. 상가건물 임대차보호법 전체 응답은 부칙 18건을 반환했다. 두 현행 조문 조회에서 각각 조합원 자격과 계약 갱신에 관한 부칙을 확인했다. |
| 주택법 시행령의 인접 공포판과 단계 시행 | 2026-11-19 기준 9월 8일 판은 부칙 60건, 인접한 8월 4일 판과 11월 24일 판은 각각 59건과 61건을 반환했다. 2020-10-01 기준 제31033호 응답에는 제30864호의 제24조의5부터 제24조의7까지를 언급한 단계 시행 부칙이 있었다. 2027-01-01 판의 공식 연혁 상태는 `시행예정`이었다. |
| 호적법 폐지판과 국세기본법 시행령 | 호적법의 2008-01-01 폐지판은 종전 제109조 등을 적용하는 예외를 담은 부칙 1건을 반환했다. 국세기본법 시행령의 2022-02-15 판 제4조의2 원문에 삭제 표시가 있었다. |
| 현행 민법 제999조 | 법령 ID `001706`으로 전체 응답을 조회해 부칙 37건과 해당 조문의 결정 주석을 함께 확인했다. |
| 조·항별 시행일 원문 | 공식 본문 가이드에 `조문시행일자문자열`이 있다. 오프라인 회귀 시험은 기본정보와 조문단위에 별도 날짜가 들어온 응답을 합성해 양쪽 원문을 검증한다. |

[시행일 본문 필드](https://open.law.go.kr/LSO/openApi/guideResult.do?htmlName=lsEfYdInfoGuide), [주택법 시행령 9월 판](https://www.law.go.kr/lsInfoP.do?lsiSeq=289499&efYd=20260908), [호적법 폐지 개정문](https://law.go.kr/LSW/lsRvsDocListP.do?chrClsCd=010202&lsId=001695&lsRvsGubun=all)

## 구현 판단과 검증 범위

- 일반 이름 검색은 `eflaw`, `nw=3`이다. 응답에 현행 이외의 공식 연혁 상태가 있으면 코드 1을 반환한다. 일련번호와 유효한 시행일이 있으면 `source_url`은 해당 판을 가리킨다. 없으면 법령 ID로 현행판을 연결하고 `source_url_scope: "current"`를 표시한다. `article`, `law --toc`, `history`의 제명 입력은 `nw=1,2,3`의 전체 페이지에서 원문 제명을 대조한다. 법령 ID의 선행 0 차이는 같은 ID로 본다. 동명 ID가 여럿이면 후보 ID와 시행일 범위를 표시한다. 하나의 ID로 확인되면 개명 전 연혁도 그 ID로 조회한다. 제명 검색과 ID 연혁은 MST·시행일로 판을 맞추고 제명, 공포일·공포번호, 공식 연혁 상태, 폐지 여부를 비교한다. `history --limit`을 채운 경우 ID 연혁의 공포일과 제명 검색의 판 상세 정보는 제한 경계 시행일까지 검증한다. 제명 검색의 판이 ID 연혁에 없거나 입력과 띄어쓰기까지 같은 ID 연혁의 판이 제명 검색에 없으면 코드 1과 판 링크를 반환한다. ID 연혁에서 띄어쓰기만 다른 판은 제명 검색에 없어도 된다. 같은 판의 비교 필드가 빠지거나 충돌해도 코드 1이다. ID 연혁 0건은 코드 0과 빈 배열, 정확한 제명 미발견은 코드 1이다.
- `article`과 `law --toc`는 한국 기준 오늘 또는 입력 날짜에 맞는 판을 `LID` 연혁에서 고른다. 시행일이 같은 판이 여럿이면 판별 링크를 나열한다. 공포일이 기준일 뒤면 소급 적용 확인을 안내하고 조회를 중단한다. 본문은 `MST`, `efYd`, `chrClsCd=010201`로 요청한다. 법령 ID, 시행일, 공포일, 당시 제명을 대조하며, 공포번호·현행연혁코드·폐지 구분은 두 값이 있을 때 비교한다. 공포일이 빠졌거나 판 정보가 충돌하면 이유와 판 링크를 표시하고 코드 1을 반환한다. 선택한 목록과 본문 사이에 공포번호나 폐지 구분이 빠졌거나 공식 상태가 한쪽에만 있으면 대조 불가를 경고하고 연혁 값을 보존한다. 본문에만 폐지 구분이 있으면 그 값은 `detail_revision_kind`에 싣고 폐지일 산정에는 연혁 목록을 사용한다.
- 전체 XML을 크기나 형식 때문에 읽을 수 없거나 요청한 조·항이 빠지거나 원문 구조가 불완전하면 `article`은 같은 판의 `MST`와 `efYd`를 사용해 `JO`로 재조회한다. 삭제·이동 표제로 항의 부재를 확인할 수 있다. 재조회 응답이 결손을 채우고 요청 조문에서 이미 확인한 단위·순서·문구·시행 및 개정 정보의 확인된 값을 보존하면 채택한다. 수신한 부칙을 싣고 `supplementary_status: "unconfirmed"`로 표시한다. 응답이 남긴 결손이나 원문 충돌은 코드 1과 판 링크를 반환한다. `law --toc`는 비폐지판의 빈 조문, 본문 없는 조문 표제, 중복 조 번호, 번호와 관계없이 본문이 빈 말단 등 확인 가능한 결손에 실패한다. 유효한 자식을 감싸는 번호 없는 중간 단위는 허용한다. 조 번호·가지번호와 확인 가능한 조문키·원문 표제의 충돌 및 항 번호와 각 원문 조각 첫머리의 원형 숫자 표지의 충돌은 조문·목차 조회를 중단한다. 전체 XML을 읽을 수 있으나 조문 구분이 없거나 판·조·항의 단일 필드가 중복된 경우가 있으면 판 링크와 함께 실패한다. 흔적 없이 빠진 조문단위는 `warnings`에서 확인 한계를 알린다.
- 선택 판의 모든 `부칙단위`를 순서대로 `supplementary_provisions`에 담는다. 기본 출력은 선택 판의 부칙을 2,400자까지 보여 준다. `related_editions`에는 가장 가까운 이전 및 다음 시행일의 전체 행(선택 판과 MST가 같은 단계 시행본 포함), 기준일까지 공포된 해당 폐지 행의 연혁 정보와 링크가 들어간다. 인접 판의 부칙은 각 링크에서 확인한다. 조·항 조회가 부분 결과를 반환하면 기본 출력과 JSON 모두 선택 판 링크와 실패 이유를 stdout에 표시한다. 본문 공포일 누락이나 조 번호 충돌로 중단하면 stderr에 이유와 판 링크를 표시한다.
- 확인된 조문 결과와 목차의 각 조문에는 `applicability: "unconfirmed"`가 포함된다. 실제 효력과 적용 여부는 판정하지 않으며 기존 `status`는 조문 시행일 필드와 기준일의 비교 결과다.
- 연혁 목록의 `현행연혁코드`, 본문 응답의 별도 상태와 제개정 구분, 조·항 주석, `조문시행일자문자열`, `항제개정유형`, `항제개정일자문자열`, 삭제·이동 정보와 확보한 원문을 표시한다. 이후 시행일, 폐지, 마지막 연혁 상태와 대조 불가를 `warnings`에 모은다. 요청 원문을 확인하지 못해도 확보한 텍스트가 있으면 코드 1로 반환하며 `lookup_error`와 `text_scope`로 실패 이유와 텍스트 범위를 표시한다.
- 첫 직계 `조문내용` 조각이 삭제·이동 표지로 시작하면 뒤 조각과 무관하게 표시로 판정한다. 그 밖에 조문 전체의 표시가 여러 조각으로 나뉜 경우 앞쪽의 빈 조각과 표제를 감안해 판정한다. 본문 속 인용이나 일부 항의 삭제 표시는 조 전체의 표시로 보지 않는다. 삭제·이동을 확인하면 없는 항을 재조회하지 않고 조문 원문과 항 미발견 이유를 반환한다. 목차의 `article_revision_text`는 비어 있지 않은 직계 원문 조각을 응답 순서대로 표시한다.
- 목록의 루트, `target`, `totalCnt`, 응답 `page`를 검사한다. 공통 필드 `target`, `totalCnt`, `page`는 각각 한 번만 있어야 한다. 법령 행의 판 식별·상태 필드가 중복되거나 공포번호가 서로 충돌하면 목록을 거부한다. 본문에서도 기본정보, 판 식별·상태 필드와 조·항의 단일 구조 필드에 같은 중복 검사를 적용한다. 선행 0만 다른 공포번호는 같은 값으로 보고, 반복 원문과 주석은 순서대로 보존한다. 연혁은 페이지 안팎의 (법령 ID, MST, 시행일) 중복도 확인한다. `resultCode`와 `resultMsg`는 각각 한 번까지 허용한다. `resultCode`가 있으면 `00`이어야 하고, `resultMsg`가 비어 있지 않다면 `success`여야 한다. 성공 코드와 오류 메시지가 함께 오거나 상태 필드가 중복되는 경우를 모의 시험으로 확인했다. 실서비스 발생 여부는 미확인이다. 판례 링크는 `precInfoP.do?precSeq=…`, 법령 판 링크는 `lsInfoP.do?lsiSeq=…&efYd=…`로 만든다. 해석례에 안전한 안건번호가 없으면 일련번호와 링크 미확인 상태를 표시한다. 목록의 상세링크는 OC를 포함할 수 있다. CLI는 원시·퍼센트 인코딩·재인코딩된 인증값이 되돌아온 응답 텍스트를 결과, 오류, 공개 링크를 만들기 전에 가린다. 유효한 달력 날짜와 검증한 ID는 유지한다.
- 판례·해석례 검색은 각 출력 대상 행의 일련번호, 사건번호·안건번호, 제목, 날짜와 기관을 링크 생성 전에 검사한다. 반복 필드는 가림 처리 전 원문의 앞뒤 공백을 제거해 대조한다. 빈 값과 값이 함께 오면 충돌로 본다. 값이 모두 같으면 기존 출력이 그대로 나오고, 충돌하면 결과 출력 없이 고정된 필드명과 이유를 stderr에 표시하며 코드 1로 끝난다. 공개 링크는 일련번호나 안건번호로 생성하므로 API 목록의 상세링크 필드는 사용하지 않는다.
- 법령 행의 `법령구분명`·`소관부처명`, 한 호·목 단위의 `호번호`·`목번호`, 한 부칙단위의 `부칙공포일자`·`부칙공포번호`도 앞뒤 공백을 제거한 원문으로 비교한다. 부칙 공포번호의 선행 0 차이는 공포번호 검사와 같이 허용한다. 법령 행은 목록 오류, 호·목은 판 링크를 포함한 구조 오류로 처리한다. 부칙은 충돌한 필드를 빈 문자열로 표시하고 `supplementary_status`로 미확인 상태를 알린다. `warnings`에 부칙 순번과 필드명을 넣고 부칙 원문과 조문·목차는 계속 표시한다. 서로 다른 행이나 하위 단위의 정상 반복과 한 단위 내 같은 값의 반복은 허용한다.
- 오프라인 회귀에는 인증 정보 없이 발췌한 주택법 시행령 연혁 및 제10조가 들어 있다. 8월 4일 판은 위 조사에서 확인한 공포 정보와 제10조의 5개층 문구를 바탕으로 구성했다. 시험은 9월 7일과 8일에 5개층과 6개층이 각각 표시되는지 확인한다. README의 11월 23일·24일 목차 예시는 동일 연혁 fixture에 각각 9월 발췌 본문과 11월 합성 본문을 공급해 검증한다. DRF의 수치화된 호출 한도와 전체 오류 구조는 미확인이다.
