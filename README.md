# Korean Law CLI

[한국어](README.ko.md)

Even when AI plausibly quotes a current provision, you still need to check whether it was in force on the date in question. Given a date, Korean Law CLI selects the edition in force that day and shows the official text, effective date, and official link.

A read-only Python 3.11+ client for the Ministry of Government Legislation's [Korean Law Information Center Open API](https://open.law.go.kr/LSO/openApi/guideList.do). It retrieves official source material and provides no legal advice.

## Why I built it

The official law MCP's answers looked wrong, so I built this CLI. In one lookup as of Nov 19, 2026, it called the Aug 4 edition of the Enforcement Decree of the Housing Act, which had already taken effect, "not yet in force." For Article 27 as of the same date, this CLI returns the Sep 8 edition and its official link.

On Dec 23, 2026, the official law MCP also returned the Sep 8 edition for Article 27 as of that date.

If the history list and the edition body disagree on the promulgation date or number, Korean Law CLI returns an error with the edition link instead of the article and exits with code `1`. Article and TOC results include the selected edition's official link and the dates and links of the previous edition and the first edition after the reference date (`related_editions`).

## One day, different editions

Example law: Enforcement Decree of the Housing Act (주택법 시행령, law ID `004949`). These JSON field excerpts come from live API lookups run on 2026-12-22. Moving the reference date by one day selected a different edition.

```text
python law_kr.py law 004949 --toc --date 2026-11-23 --json
... "selected_effective_date": "20260908" ...
python law_kr.py law 004949 --toc --date 2026-11-24 --json
... "selected_effective_date": "20261124" ...
```

## Install

Use Python 3.11 or newer as the documented baseline; the CLI uses only the Python standard library and requires no third-party packages. Keep law_kr.py in the project directory and configure access below.

## Configure access

Sign in to the [Law Open Data portal](https://open.law.go.kr/), apply under **OPEN API 신청** for the datasets you need, and check approval. Find your OC under **마이페이지 → API인증키관리**. Keep it private. [Official access guide](https://open.law.go.kr/LSO/information/guide.do)

Use PowerShell on Windows to create the configuration directory and open the file.

```powershell
$lawConfig = Join-Path $env:LOCALAPPDATA 'korean-law'
New-Item -ItemType Directory -Path $lawConfig -Force | Out-Null
notepad (Join-Path $lawConfig 'oc.txt')
```

Save your OC alone on one line as UTF-8. You can also set `LAW_OC` in the process environment, including on non-Windows systems. A nonblank `LAW_OC` takes precedence. If access is denied, compare the registered and request IPs under **개발자LAB → IP 접속이력**. [Official IP access history guide](https://open.law.go.kr/LSO/support/noticeView.do?seq=6)

The CLI redacts raw and repeatedly percent-encoded credential echoes in API text before building results, errors or public links. Title lookup compares the original titles internally. Valid calendar dates, validated IDs and the CLI's fixed status values retain their meaning if they happen to match the OC. Other date text is subject to redaction. The API request carries the OC in its URL, so external debug logs and proxy records that capture full request URLs may include it.

First run from the project directory:

```text
python law_kr.py search "자동차관리법" --limit 5
```

## Commands

Run the CLI from the project directory.

```text
python law_kr.py search "자동차관리법" --limit 5
python law_kr.py article "자동차관리법" 제2조
python law_kr.py article "자동차관리법" 제45조의3
python law_kr.py law 001747 --toc
python law_kr.py article "주택법 시행령" 제10조 --date 2026-11-19
python law_kr.py law "주택법 시행령" --toc --date 2026-11-19 --json
python law_kr.py history 004949 --limit 10
python law_kr.py prec "담보권"
python law_kr.py interp "임차" --json
```

- `search` looks up in-force statutes and shows the law ID, name, kind, ministry, effective date and promulgation date. With a serial number and valid effective date, `source_url` identifies that edition; otherwise it links to the current edition by law ID and JSON sets `source_url_scope: "current"`. If the response provides an official history status other than current, the search returns exit code `1`.
- `article` accepts `2`, `제2조` or `제2조의2`. Add a separate paragraph such as `1` or `제1항` to show that paragraph, its subordinate items and the parent article notes. `law --toc` lists article numbers, titles, effective dates, deletion and move markers, and notes in API order.
- Both commands accept `--date YYYY-MM-DD` and default to today's date in Korea. Each supplied date must be valid. A title lookup accepts indexed historical titles and ignores whitespace and Unicode composition in comparisons. Leading zeros do not distinguish law IDs. If several law IDs share a title, the error lists the IDs and matching dates. The CLI compares editions found by title and by ID. A title-search row missing from ID history, or an ID-history row with the entered spacing missing from title search, stops the lookup with available edition links, as does a disagreement about the same edition. Other spacing variants in ID history may be absent from title search. A tie on the selected date or a promulgation after the reference date also stops the lookup.
- Both commands request the original publication form and report the edition's `source_url`, `reference_date`, effective date, promulgation date and number, and the next effective date in history. The selected history row and body must agree on identity and promulgation date. The CLI also checks the promulgation number, official history status and repeal when both sources supply them. A missing promulgation date or conflicting information returns code 1 with the edition link. `history_status` comes from the list, and `detail_history_status` appears when the body provides it. If a promulgation number, history status or repeal classification cannot be compared, check `warnings`. `history_promulgation_number` preserves the list number when comparison is unavailable. `repeal_date` is based on the history list and includes only repeals promulgated by the reference date.
- `supplementary_provisions` contains every supplementary provision returned for the selected edition, in API order. The default display previews up to 2,400 characters. Use `--json` or the edition link for the full text. `related_editions` lists dates, statuses and links for neighboring editions and identified repeal entries, including editions that share a serial number across different effective dates and all editions tied at a neighboring date. Follow each link for its supplementary provisions.
- If a supplementary unit repeats its promulgation date or number with conflicting values, the CLI leaves the conflicting field empty and identifies the unit and field in `warnings`. It sets `supplementary_status` to `unconfirmed` and preserves the supplementary text and the article or table of contents.
- The output preserves raw article date strings, article and paragraph notes, and paragraph revision types and date strings. `effective_date_reached` compares an article's effective-date field with the reference date. Each identified article result and table-of-contents entry has `applicability: "unconfirmed"`: actual legal effect and applicability have not been determined. Text with a later date and text from a repealed or historical edition appear with the relevant status or warning. Use `warnings` and the official text to check staged commencement, application rules, transitional provisions and time limits.
- `history` sorts by effective date descending and shows the promulgation date and number, official status, revision type and edition link. It reads through ties at the `--limit` cutoff (1–100). Rows tied on that date beyond the limit are omitted from output without a warning. It validates promulgation dates and compares title and ID edition details through that same effective date, subject to the spacing rule above, and reports missing editions, missing metadata and conflicts with available edition links. An ID with no history returns `[]` in JSON with exit code `0`. A title without an exact match returns exit code `1`.
- `prec` searches case titles. `interp` searches interpretation titles. Results show the decision or reply date. Precedent links use the decision's serial ID, including for consolidated cases. Interpretation links use the docket number. When a public address is unconfirmed, the result shows the interpretation serial number and the JSON fields `source_url: null` and `source_url_scope: "unconfirmed"`.
- If a precedent or interpretation row repeats a citation field with conflicting values after trimming leading and trailing whitespace, the search exits with code `1` and names the field on stderr. The CLI accepts matching duplicates.
- Conflicting statute kinds or ministries within a law list row cause a lookup failure. Conflicting item or subitem numbers within one XML unit stop article and table-of-contents lookups and report the edition link. Matching duplicates of these fields are accepted.
- All commands accept `--json`. Search and history return arrays. Article and TOC results are objects. API dates usually retain their `YYYYMMDD` format. Piped and redirected JSON escapes non-ASCII characters so Windows PowerShell 5.1 can parse Korean with `ConvertFrom-Json`.
- Exit code `0` indicates successful retrieval or an empty search, `2` invalid arguments, and `1` a lookup failure. If the requested article or paragraph is missing, ambiguous or still incomplete after an applicable retry, the CLI reports a failure. When a lookup returns a partial result, both output formats show the link and failure reason on stdout. JSON uses `lookup_error` and identifies the scope of any available text with `text_scope`. A hard failure such as a missing promulgation date or an article number conflict reports the reason and any available edition link on stderr. The CLI rejects duplicate API status fields and error messages that accompany a success code.

## Claude Code skill

To make the skill discoverable in Claude Code, place `SKILL.md` and `law_kr.py` together in `.claude/skills/korean-law/` within your project. It can then respond to Korean search requests or be invoked with `/korean-law`. [Claude Code skills documentation](https://code.claude.com/docs/en/skills)

## Tests

```text
python -B -m unittest discover -s tests
```

The offline suite uses synthetic XML and a credential-free excerpt of the Housing Act Enforcement Decree history and article 10. It blocks network access and removes its credential directories from the operating system's temporary location.

## Known limits

- A malformed article number, a conflict with a recognized article key or heading, or a paragraph text fragment that starts with an explicit marker for another paragraph fails the lookup with the available edition link. An ambiguous repeated field in the edition or article structure also fails validation. These checks also apply to units outside the requested article.

- Public list searches return the first page and validate the response page number, target and result count. Duplicate list headers and ambiguous edition fields cause a lookup failure. Historical title lookup depends on DRF indexing. A missing edition can escape detection if both lookups omit it, only the ID lookup is used, or the ID history omits a spacing variant absent from title search. Use the law ID for a shared title and follow the candidate links when several editions share an effective date.
- If the full response exceeds the size limit, is unreadable, lacks the requested article or paragraph, or shows incomplete text structure, `article` retries with `JO` for the same `MST` and `efYd`. An explicit deletion or move marker can establish why a paragraph is absent. The retry must fill the gap and preserve the known units, order, text, effective-date evidence and revision information of the requested article. A parsed response with an unclassified article unit returns an error with the edition link. A usable retry marks supplementary provisions unconfirmed. `law --toc` reports detectable gaps, including a heading with no body and an empty unnumbered leaf. A DRF response can silently omit an entire article unit without leaving evidence of the omission. Check the edition link when you need to confirm the complete table of contents.
- If a usable `JO` retry replaces an incomplete response that contained supplementary provisions, those provisions may be missing from the result. Check the edition link for the complete text.
- If the HTTP client detects an interrupted transfer while reading the full edition, the lookup can fail before a `JO` retry. Retry the command.
- `search`, `prec`, and `interp` send the query as entered; title lookups for `article`, `law`, and `history` wrap the entered title in double quotation marks before sending it to DRF. Use NFC for decomposed Korean input if the expected title is missing.
- In Windows PowerShell 5.1, set `[Console]::OutputEncoding = [System.Text.Encoding]::UTF8` before capturing or piping plain text. For parsed JSON, use `--json` and `ConvertFrom-Json`.
- Consult the official text for expiry, staged commencement, transitional provisions, prior wording and annexes. Follow available precedent and interpretation links for the full text.
- The CLI detects repeated pages and duplicate editions. Compare with the official history if an expected edition is missing from otherwise consistent pages. Numeric quotas and the full range of DRF error payloads remain unverified. [API notes](docs/api-notes.md)

The project code and documentation are licensed under the [MIT License](LICENSE).
Instagram: [@gyulbit.music](https://www.instagram.com/gyulbit.music/) · X: [@gyulbit_music](https://x.com/gyulbit_music) · YouTube: [@gyulbit_music](https://www.youtube.com/@gyulbit_music)
