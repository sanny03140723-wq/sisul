# 서울시설공단 시민 여론 관제 대시보드 (v1)

네이버 블로그·카페·뉴스 검색 결과에서 서울시설공단 32개 사업·시설에 대한 시민 의견을 매일 모아, 규칙으로 긍정·부정·중립을 판정하고 대시보드로 보여준다. 판정에 LLM이나 원문 학습 모델은 쓰지 않는다.

## 바로 보기 (설치 없이)

`미리보기/대시보드.html`을 더블클릭한다. 인터넷·Python·서버가 없어도 열린다. 대시보드와 원문 글 목록이 이 파일 하나에 들어 있어 이 파일만 전달하면 된다(압축 프로그램 안에서 바로 열어도 동작).

- 기간(1·7·14·30일, 달력), 채널, 사업 분야·세부 사업 필터와 모든 차트가 서버 화면과 똑같이 동작한다.
- 오른쪽 위 **원문 글 목록**에서 판정된 글과 근거 구절을 넘겨 보고, 제목을 누르면 원문이 열린다.
- 그래프의 막대·칸·점·단어를 누르면 말풍선이 뜨고, **원문 글 보기**로 그 숫자를 만든 글만 걸러진 원문 글 목록으로 간다(아래 "그래프에서 원문 글로").
- 자료는 만든 시점(왼쪽 아래 표시)에 고정된다. 판정 고치기 버튼은 없다.
- 미리보기는 매일 01:00 수집 뒤 자동으로 다시 만들어진다. 직접 만들려면 `python scripts/build_snapshot.py`.

## 그래프에서 원문 글로

그래프를 누르면 원래 동작(사업·채널 선택, 연결 강조)은 그대로 하고, 누른 자리에 말풍선을 띄운다. 말풍선의 링크는 대시보드의 기간·사업·채널·확실한 부정 의견만 설정에 누른 항목을 더해 원문 글 목록을 연다. 목록 위 **적용된 조건**에서 하나씩 ✕로 풀 수 있고, **← 대시보드**는 누르기 전 대시보드 화면으로 돌아간다.

| 그래프 | 원문 글 목록 조건 |
|---|---|
| 감성지수·관련 글/부정/긍정 | 판정 |
| 여론 파고 | 그 날짜 + 판정 |
| 채널별 여론 구성 | 그 채널 + 판정 |
| 연관어 네트워크 | 단어: 판정 근거 단어 / 사업: 그 사업 |
| 감성 키워드 버블 | 판정 근거 단어 + 부정·긍정 |
| 사업 분야 지도, 도로 노선별 감성 | 그 사업 + 판정 |
| 사업별 일자 열지도 | 그 사업 + 그 날짜 + 판정 |
| 무엇에 대한 의견인가 | 이슈 유형 + 부정·긍정 |
| 요일별 채널 리듬 | 그 채널 + 그 요일 |
| 부정 키워드 순위 흐름 | 판정 근거 단어 + 그 구간 기간 + 부정 |
| 타임스토리 | (점을 누르면 원문이 바로 열린다) |

원문 글 목록의 검색은 두 가지다. **제목·요약**은 글 제목과 요약에서 찾고(띄어쓰기·대소문자 무시), **판정 근거 단어**는 키워드 그래프와 같은 기준(판정 근거 구절에서 뽑은 단어)으로 찾는다. 말풍선의 건수는 목록 건수와 같다. 다만 키워드 버블·연관어 네트워크는 기사 하나를 한 번만 세고, 목록은 그 기사가 걸린 사업마다 한 줄씩 보여 주므로 목록이 더 많을 수 있다.

API: `/api/monitor/posts`에 `q`(검색어, 40자까지), `by=word`(판정 근거 단어 검색), `type`(이슈 유형), `weekday`(0=월 … 6=일)를 더할 수 있다.

## 처음 설정 (개발·운영 PC)

Windows, Python 3.12 이상. 외부 패키지는 필요 없다(표준 라이브러리만 사용).

1. `.env`에 네이버 검색 API 키를 넣는다. 키는 [네이버 개발자센터](https://developers.naver.com/apps/)의 애플리케이션(검색 API)에서 발급한다.
   ```
   NAVER_CLIENT_ID=발급받은 ID
   NAVER_CLIENT_SECRET=발급받은 Secret
   ```
2. 매일 수집과 대시보드 서버를 작업 스케줄러에 등록한다. 폴더를 옮겼을 때도 다시 실행하면 된다.
   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\install_tasks.ps1
   ```
   - `SisulOpinionDailyCollect` 매일 01:00: 새 글 수집·판정 → 30일 지난 글 삭제 → 미리보기 갱신. 로그는 `data/logs/collect-YYYYMMDD.log`.
   - `SisulOpinionDashboardServer` 로그인 시 + 5분마다 확인: 서버가 꺼져 있으면 다시 띄운다. 로그는 `data/logs/server.log`.
   - 로그인한 상태에서만 돈다(화면 잠금은 괜찮다). PC는 켜 두고 절전은 끈다.
   - 해제: `scripts\uninstall_tasks.ps1`
3. 대시보드: <http://127.0.0.1:8765/monitor>. 작업 등록 없이 띄우려면 `python app.py`.

열려 있는 대시보드는 5분마다 수집 시각을 확인해, 새 수집이 끝나면 새로고침 없이 다시 그린다.

## 전달용 압축

```sh
python scripts/make_package.py            # 코드 + 미리보기 + 수집 DB
python scripts/make_package.py --no-data  # 코드 + 미리보기만
python scripts/make_package.py --name 서울시설공단_여론_대시보드_v2   # 이름을 바꿔 새 버전으로
```

폴더 옆에 `서울시설공단_여론_대시보드_v1_YYYYMMDD.zip`이 생긴다. `.env`는 항상 빈 양식으로 들어가고 로그·캐시는 빠진다. 수집 DB에는 네이버 글의 제목·요약 원문이 들어 있으니 받는 사람에 맞게 고른다.

## 수집과 보관

| 항목 | 내용 |
|---|---|
| 대상 | 32개 사업·시설, 검색어 154개(`config/facilities.json`, 채널별 지정) |
| 출처 | 네이버 검색 API(블로그·카페·뉴스)의 제목·요약 200자. 본문은 받지 않는다 |
| 날짜 | 블로그 작성일, 뉴스 제공일. 카페는 날짜를 주지 않아 처음 발견한 날(새벽 수집이면 전날) |
| 기준일 | 수집일 전날. 12/1 01:00 수집이면 1일 보기는 11/30 |
| 보관 | 30일. 매일 수집 끝에 30일 지난 글을 지운다(검수자가 고친 글은 남긴다) |
| 저장 | `data/opinion.sqlite3` (SQLite) |

수동 실행:

```sh
python scripts/run_daily.py                                  # 정기 수집과 같은 동작
python -m opinion.collect --incremental --workers 4          # 수집·판정만
python -m opinion.refresh_local --from rules-v9 --apply      # 규칙을 바꾼 뒤 저장된 글 다시 판정
```

## 판정 방식 (`local/rules-v9`)

1. **선별**([opinion/screen.py](opinion/screen.py)): 시설명이 실제로 있는지, 관리 구간 밖·다른 지역·다른 기관이 아닌지, 부고·채용·부동산·광고·행사 결과 같은 무관한 글이 아닌지 본다. 침수 피해, 의원·감사 지적, 시설 결함, 운영 문제 보도, 이용자 불만은 이슈로 바로 부정 판정한다(채널별로 정밀도가 확인된 규칙만 적용).
2. **구절 판정**([opinion/local.py](opinion/local.py)): 시설을 평가하는 구절에서 감성 표현을 찾는다. 블로그·카페에서는 좌석·산책로·배차 같은 시설 속성 가까이에 있거나 시설명이 주어인 표현만 센다. 권유 문구(‘걷기 좋아요’), 장소 묘사(‘좁은 거리’), 대안으로 든 시설(‘따릉이나 타야겠다’), 해결된 과거 문제는 세지 않는다.
3. **확신도**([opinion/confidence.py](opinion/confidence.py), `config/confidence.json`): 판정 규칙마다 정답 표본에서 맞은 비율을 채널별로 재어 높음(60% 이상)·보통(40% 이상)·낮음으로 나눈다. 대시보드의 **확실한 부정 의견만**(기본 켬)은 낮음 등급의 부정·혼합 판정을 보류로 돌린다. 급증 경보는 늘 이 기준을 쓴다.
4. **검수**: 원문 글 목록의 **판정 고치기**로 고친 판정은 규칙 판정보다 우선하고, 다시 판정해도 덮어쓰지 않는다.

정확도(시험용 정답 표본, 전체 일치율): 대표 표본 84%, 블로그 68%, 카페 43%, 뉴스 49%. 부정 판정 둘 중 하나는 오판일 수 있으므로 건수·경보는 근거 구절과 원문으로 확인한다.

## 정확도 측정과 개선

```sh
python -m evaluation.calibrate --write      # 규칙별 정밀도 측정 → config/confidence.json
python -m evaluation.export_reviews         # 검수 결과 → evaluation/labels_reviewed.csv (calibrate가 우선 사용)
python -m evaluation.score evaluation/labels_live_v2_test.csv
```

`evaluation/labels_live_*_{dev,test}.csv`는 사람 기준으로 정답을 매긴 표본이다. 규칙은 dev로 고치고 test로 확인한다. 규칙을 바꾸면 `opinion/local.py`의 `model_id`를 올리고, 위 재판정과 `calibrate --write`를 실행한다.

## 테스트

```sh
python -m unittest discover -s tests
```

Node.js가 있으면 미리보기 스크립트(`dashboard/snapshot.js`)가 서버 집계(`opinion/monitor.py`)와 같은 결과를 내는지도 비교한다. 두 파일 중 하나의 집계를 바꾸면 다른 쪽도 같이 바꾼다.

## 폴더 구성

| 위치 | 내용 |
|---|---|
| `미리보기/` | 설치 없이 여는 대시보드·원문 목록 HTML |
| `app.py` | 대시보드 서버 시작 |
| `opinion/` | 수집(`source.py`, `collect.py`), 판정(`screen.py`, `local.py`, `classify.py`, `confidence.py`), 저장(`archive.py`), 집계·서버(`monitor.py`, `server.py`) |
| `dashboard/` | 대시보드 화면(`monitor.*`), 원문 목록(`posts.*`), 미리보기 집계(`snapshot.js`), d3 |
| `config/` | 대상 시설·검색어, 규칙별 확신도 |
| `scripts/` | 정기 수집, 서버 실행, 작업 등록·해제, 미리보기 생성, 전달용 압축 |
| `evaluation/` | 정답 표본, 정밀도 측정, 검색어 설계 기록(`query_tuning_v2.csv`) |
| `tests/` | 자동 테스트 |
| `data/` | 수집 DB, 예시 자료, 로그 |

## 다음 단계 메모

- PostgreSQL 이전: 저장은 `opinion/archive.py`, 집계 SQL은 `opinion/monitor.py`에 모여 있다. SQLite 전용 구문은 `json_extract`, `INDEXED BY`, `ON CONFLICT` 정도다.
- 채널 추가: `opinion/source.py`의 `NaverSource`와 같은 형태로 수집기를 만들고, 그 채널의 정답 표본(100~200건)으로 정밀도를 잰 뒤 붙인다.
