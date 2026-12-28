# Capability Profile — 슬롯 → 워커 배정 (가변층)

`routing.md`의 decision tree가 정하는 **능력 슬롯을 현재 어떤 워커가 맡는지**의 정본.
신모델 출시·판정 변경 시 **이 파일만 갱신**한다(근거·날짜 필수, 이력 append-only).
모델 식별자 자체의 표기·갱신은 `backends.json`·config 소관(design-basis D7) — 여기서는 배정만 다룬다.

## 현재 배정

> **2026-12-25: retired System A.** The table of workers and the update procedure at the end below belong to the old file-based system, whose agent `claude-main` was removed.
> The current assignments are in `policy/{roles,bindings,backends}.yaml`; this file still holds the dated evidence for them.

| 슬롯 | 담당 워커 | 배정 근거 요약 |
|------|----------|--------------|
| strategist | claude-main (경량은 Orchestrator 직접) | 설계·UI/UX 디자인·전략·문체 우위 |
| engineer | codex-main | 대규모 구현·테스트 철저, 비용·속도·토큰 효율 우위 |
| computer-use | codex-main | 브라우저 조작·복잡 워크플로우 수행 우위 |
| reviewer | codex-critic | 교차 벤더 독립 검증 (자기검수 회피) |
| multimodal | *(비활성)* → claude-main 또는 codex-main | gemini 비활성화 (D14) |
| document-reading | *(비활성)* → codex-main → claude-main | gemini 비활성화 (D14). Claude·Codex 주간 한도를 쓴다 |

## 배정 이력 (append-only)

- **2026-07-13** 초기 배정 + computer-use 슬롯 신설. 근거: 외부 리뷰 10건 종합 판정
  (Anthropic 최신 플래그십 vs OpenAI 최신 플래그십) — 디자인·전략·글쓰기 = Claude 우위,
  대규모 구현·테스트·브라우저 조작·비용·속도 = GPT 우위로 수렴. 요지는 design-basis D9.

- **2026-07-31** 위 「현재 배정」 표는 **변경 없음**. gemini는 System A에서 여전히 multimodal
  단독 담당이다. 이날의 확장은 **System B 바인딩 한정** — `agy-multimodal`·`agy-fast`가
  `bulk_worker`·`runner` 풀과 `critic`·`verifier`의 3순위 후보로 편입되었다. 근거: 2-family
  구성에서 different-family 후보가 역할당 1개뿐이라 벤더 장애가 독립 검증을 정지시키는
  단일 실패점 제거(design-basis D11). 성능 판정에 따른 재배정이 아니므로 표를 손대지 않는다 —
  Flash 티어의 저·중 추론 슬롯 승격 여부는 `tasks/agy-integration/artifacts/benchmark-plan.md`의
  사전 고정 결정 규칙으로 별도 판정한다(미실행).

- **2026-07-31 (2차)** `document-reading` 슬롯 **신설** → `gemini-reader`(agy, `gemini-3.6-flash-low`).
  근거: step 1 실측 48콜, {readable PDF, image} × {word-heavy, equation-heavy} 4케이스 ×
  4 arm × 3 repeat, 실패 0 (`tasks/agy-doc-benchmark/results/main/`). 정확도 g36-low 98.8%
  (유일 오답은 accept 목록이 좁았던 문항 결함 — 실질 100%) · codex-low 100% · claude-low 94.0%.
  **천장효과로 정확도는 변별력이 없으므로 "gemini가 우월"이 아니라 "동등"이다** — 배정 근거는
  성능 우위가 아니라 **쿼터 경제**다: agy는 별도 계정이라 **Claude·Codex 주간 한도를 소모하지
  않는다**(agy 자체 쿼터는 소모하므로 "0 소모"가 아니다). 우선순위 = gemini-reader 먼저,
  실패·부적합 시 codex-main → claude-main.

  **정정 3건 (codex-critic Sol xhigh 감사, 2026-07-31 반영)**:
  (a) `gemini-3.6-flash-medium` "완전열위" 표현은 **사전등록 채점 기준으로는 성립하지 않는다** —
      공식 점수는 g36-med 100% > g36-low 98.8%였고, 열위 주장은 E5를 문항 결함으로 본
      **사후 민감도 분석**에 의존한다. 배제 근거는 정확도가 아니라 **토큰·지연 2배**로 한정한다.
  (b) 근거 범위는 **문서 2건·문항 14개**이며 3회 반복은 새 문서에 대한 독립 표본이 아니다.
      정확한 진술은 "일반적 동등성 입증"이 아니라 **"이 두 문서에서는 차이를 검출하지 못했다"**.
  (c) 이 배정은 **아직 실행 불가**다 — `jq` 미설치로 디스패처가 모델 호출 전에 exit 5.

  문서읽기 외 저추론 과제(step 2, 117콜): 3 arm **전부 동일 100%**(공식 96.7%, 유일 오답 D04는
  정규화기가 정답 "A"를 불용어로 지운 하네스 버그 — 수정 완료). 토큰은 codex-low 47.8k ≪
  g36-low 442k ≪ claude-low 1,259k($0.45)로 **codex-low가 9~26배 효율적**이다. 따라서
  문서읽기 외 슬롯에 gemini를 우선 배치할 근거는 없으며 bindings 순서를 바꾸지 않았다.

- **2026-07-31 (3차)** `document-reading` 슬롯을 **모델 독립 계약**으로 정형화 (vault task `^bdmport`).
  표는 변경 없음 — 담당 워커가 아니라 **계약의 소재**가 바뀐 것이다.

  읽기·추출 규칙(페이지 완전 커버 · 수식 전량 · `\tag{}` · 페이지 furniture · 자기보고)이
  subagent 정의 4개와 드라이버 스크립트에 **중복 서술**되어 있었고, 실제로 **표류했다**:
  vault `paper-reviewer.md`에는 나머지 셋이 가진 수식 완전성·`\tag{}`·furniture 규칙이
  **누락된 상태**였다. 중복된 산문은 표류를 diff로 잡을 수 없다 — 그 파일들은 호스트 계층이
  **서로 달라야 정상**이기 때문이다. 단일 계약은 checksum으로 잡힌다.

  - **계약 정본**: `20_Notes/_shared/contracts/document-note.md` (vault 상주 → 홈·vault 양
    변종과 드라이버가 모두 도달 가능). 호스트 무관 — 도구·경로·파일쓰기를 일절 언급하지 않는다.
  - **Claude 호스트 어댑터**: `.claude/agents/{book-summarizer,paper-reviewer}.md` 4개
    변종이 런타임에 계약을 **읽는다**. 각 변종은 Zotero 해석·경로 변환·frontmatter·wikilink·
    figure·검증·파일쓰기만 보유 (변종 간 차이는 여기에만 존재).
  - **Gemini 호스트 어댑터**: `_shared/adapters/gemini_raw_build.py` — agy는 MCP가 없고
    일회용 cwd에서 돌므로 계약을 **인라인**한다. `run_sections.py`(landau 실증)의 정형화.
  - 남은 비대칭: agy 경로는 Zotero·vault에 도달할 수 없으므로 **Orchestrator가 전후를 감싼다**.
    이는 결함이 아니라 분리의 정의다 — 계약이 담당하는 것은 "읽기"뿐이다.

- **2026-08-26** `agy`(gemini) **전면 비활성**. `multimodal`·`document-reading` 두 슬롯의 담당을
  codex-main → claude-main으로 되돌린다. 근거: 사용자 지시. 성능 판정 변경이 아니라 **백엔드 철회**다 —
  두 슬롯의 *정의*는 그대로 두고 담당만 비운다. 제거 범위: `_shared/backends.json`의 `gemini`·
  `gemini-reader` 워커, `policy/bindings.yaml`의 `agy-multimodal`·`agy-fast` 후보(critic·verifier
  3순위, bulk_worker·runner 풀). 남긴 것: `policy/backends.yaml`의 `agy-*` 레지스트리 항목과 엔진의
  `_agy_cli` 빌더 — 어떤 바인딩도 참조하지 않아 도달 불가하며, 복원 시 재작성을 피하려 보존한다.
  **대가**: 2026-07-31에 기록한 배정 근거(별도 agy 계정이라 Claude·Codex 주간 한도를 소모하지 않음)가
  사라진다. 문서읽기가 이제 Claude·Codex 쿼터를 쓴다. 또한 D11의 3번째 family 장애 대비 후보가
  없어져 critic·verifier의 different-family 후보가 다시 각 1개다(D14).

## 갱신 절차

1. 새 판정 자료 확보 (리뷰 종합 · 벤치마크 · 자체 실측)
2. 「현재 배정」 표 갱신 + 「배정 이력」에 날짜·근거 추가 (기존 이력 삭제 금지)
3. 담당명 병기 사본을 **전부** 이 표와 동기화 — `routing.md`(트리 · Worker 역할 상세의 슬롯 표기 · 최소 Worker Set), `CLAUDE.md`(Architecture 워커 풀), `README.md`(Workers 목록), `.claude/agents/claude-main.md`(description·역할). 병기는 편의 사본 — 슬롯 정의는 불변
4. 시스템 구조 파일(orchestrator-rules·invariants 등)은 손대지 않는다

- **2026-09-23** Opus 5.5 vs Opus 5 벤치마크 (`tasks/2026-09-23-opus-55-benchmark/`, 정본은
  `~/.claude/multiagent`). 「현재 배정」 표는 **변경 없음** — 슬롯→워커 배정이 아니라 Claude
  core/frontier 백엔드의 **모델 핀** 판정이다(식별자 갱신은 `backends.yaml`·config 소관, D7).
  근거: implementer 형태 10문항(숨김 `unittest` 채점, 엔진 `_claude_cli` argv 그대로) × 3 arm
  × 3 repeat = 90콜, 전송 실패·재시도 0. `opus5-high` 29/30 = 96.7%(유일 오답 E03 r1은 마커 안에
  ```` ```python ```` 펜스를 넣은 **형식 실수** — 펜스 제거 시 10/10 통과; 사후 민감도이며 공식
  점수에 반영하지 않음), `opus55-high` 30/30, `opus55-med` 30/30. 사전등록 게이트 3개(정확도
  −5 pp · 계약 −5 pp · 반복 산포 +1) **전부 통과**. 비용 $0.089 → $0.066/콜(−27%), medium
  $0.053(−41%); 중앙 지연 29.7 → 22.3 s(medium 17.7 s). **천장효과로 정확도는 변별력이 없다** —
  판정은 "동등 이상이면서 더 싸고 빠르다"이지 "우월"이 아니다. 팀 계정에서도 서빙 확인(probe 1콜).
  **권고**: `claude-core`·`claude-core-team`·`claude-frontier` → `claude-opus-5-5`(implementer
  effort는 high 유지) + 세션 레버 동반 갱신(`multiagent/.claude/settings.json`, installer
  `CONDUCTOR_MODEL`, `~/.claude/agents/deep-reasoner.md`). `claude-main.md`는 `opus` 별칭이라
  **이미** 5.5로 이동했다(routing.md:179의 설계 — 단, 측정 전에 움직였다). 핀 변경은 사용자 결정
  대기, 이 작업은 `policy/`를 건드리지 않았다. **미완**: 교차 벤더 critic(`codex-ceiling`) —
  Codex 한도 소진(2026-09-28 18:24 재개), dispatch `d4306e44` exit 1 기록; 동일 family 대체
  검토는 하지 않았으므로 위 판정은 **미검토** 상태다.

- **2026-09-27**: Applied the user-requested model refresh: `codex-core` now uses
  `gpt-6-sol`; `claude-core`, `claude-core-team`, and `claude-frontier` use
  `claude-opus-5-5`. Implementer effort remains high; account and role preferences
  are unchanged. This supersedes the September 23 pending-pin decision, not its
  outstanding critic review. Evidence and limitations are recorded in
  `~/.claude/skills/multiagent/references/model-refresh-2026-09-27.md`.

- **2026-09-29**: Sonnet 5.5 check (`tasks/2026-09-29-sonnet-55-check/`, same frozen 10 items and
  hidden graders as 09-23, team account, 90 calls, 0 failures). `opus55-high`, `sonnet55-high` and
  `sonnet55-med` all 30/30, contract 100%, spread 0, so both Sonnet arms pass the three pre-registered
  gates against same-day `opus55-high`. Per call: $0.062 / $0.024 / $0.020; median 27.2 / 12.1 /
  10.1 s; output 2291 / 1474 / 1099 tokens. Ceiling again: the items cannot separate the models.
  **Applied by the user's decision**: `claude-mid` and `claude-mid-team` → `claude-sonnet-5-5` at
  medium, plus the book driver's default job model. Core (`implementer`) stays on Opus 5.5: nothing
  here separates the two on hard work, and the vendor's hardest coding benchmark (FrontierCode 1.1:
  Opus 5.5 54.4% vs Sonnet 5.5 46.2% at max effort) favors Opus. The vault agents'
  `model: sonnet` alias had already floated to Sonnet 5.5 (CLI 2.1.284) before this check.

- **2026-11-10**: `claude-ceiling` (critic) moves from `claude-fable-5-1` to `claude-fable-5-2`
  (released 2026-11-09); effort stays high. Evidence: the vendor announcement
  (https://www.anthropic.com/claude-fable-and-mythos-5-2), self-reported, no local run. Fable 5.2
  leads Fable 5.1 on every published row (FrontierCode 2.0 49.1% vs 32.4%, FrontierSWE v2 69.9% vs
  56.3%, Humanity's Last Exam with tools 74.2% vs 65.6%), costs less ($8/$40 vs $10/$50 per MTok),
  and generates output up to 30% faster. No row measures review, which is the critic's job, so the
  case is "the successor is better and cheaper on everything measured," not a measured review gain.
  Anthropic's effort guidance for Fable 5.2 is to start at high and use xhigh only where a gain is
  measured, which matches the binding. Core and frontier stay on Opus 5.5: at high effort, Fable 5.2
  scores 45.3% on FrontierCode 2.0 against Opus 5.5's 45.5% at xhigh, the "half the cost per task"
  claim compares against Opus at xhigh rather than the high effort the implementer runs, and moving
  core would take `claude-core-team` off the team login unless it serves Fable, and it does not (the user confirmed
  on 2026-11-10 that the team login has no Fable).

- **2026-11-15**: the fast tier (`claude-fast`, `claude-fast-team`; roles `runner` and
  `bulk_worker`) moves from `claude-haiku-4-5` to `claude-haiku-5-5`; effort stays low. Evidence:
  `tasks/2026-11-15-haiku-55-check/` (plan fixed before the run; the 09-23 harness, same frozen 10
  items and hidden graders, team account, 60 calls, 0 failed). `haiku45-low` 24/30 = 80.0%
  (per repeat 9/7/8, spread 2), `haiku55-low` 30/30 (spread 0); contract 100% in both arms, so
  all three pre-registered gates pass against same-day `haiku45-low`. Per call: $0.0318 against
  $0.0012 (26x); median 16.2 s against 8.3 s; output 4880 against 1630 tokens. Both logins serve
  the model, and the `haiku` alias already resolved to it (CLI 2.1.325), so native
  `model: "haiku"` spawns were already on Haiku 5.5 and only the engine pin was behind. Limits:
  the items are small code changes, harder than fast-tier work, so this says "not worse, and here
  better, on harder work", not a direct measurement of lookups or extraction; 3 repeats of the
  same items are not independent samples. `runner` keeps `codex-fast` first: that order rests on
  the 2026-07-31 token-efficiency measurement, which this check did not repeat (OPEN_ITEMS A18).

- **2026-11-15 (2nd)**: the `runner` order stays `codex-fast` first, and OPEN_ITEMS A18 (named in
  the entry above) is closed without a re-measurement: the order rests on capability, not price
  (design-basis D19).

- **2026-12-15**: the Codex ceiling and frontier (`codex-ceiling`, `codex-frontier`) move from
  `gpt-6-astra` to `gpt-6.3-astra` (released 2026-12-11), effort stays medium; `codex-core`
  (implementer) moves from `gpt-6.1-sol` to `gpt-6.2-sol`, effort stays high. Nothing else moves:
  `gpt-6.1-terra` is still the newest Terra, and neither Anthropic nor Google lists a model newer
  than the current pins. Evidence: vendor pages, self-reported, no local benchmark
  (https://openai.com/index/introducing-gpt-6-3-astra/,
  https://openai.com/index/introducing-gpt-6-2-astra-sol,
  https://developers.openai.com/api/docs/models).
  Astra: the price falls from $10/$50 to $8/$40 per MTok (cached input $1 to $0.40). The 6.3
  announcement has no row against an earlier Astra, so the case is a chain: 6.2 over 6 (Agents'
  Last Exam +5.2 points at under a third of the cost; GDPval v2 +6.2 points with 22% fewer output
  tokens), then 6.3 over 6.2 (served 25% faster, three times the plan usage allowance, same
  price). Against the Claude pins, at an effort the table does not state: Terminal-Bench 4.1
  67.3% (Fable 5.2 and Opus 5.5 both 65.8%), FrontierCode-AA 2.0 48.4% (Fable 5.2 48.8%). No row
  measures review, which is the critic's job. The announcement admits that 6.3 was "more likely
  to continue past warnings or take actions beyond what the user had asked" in some evaluations;
  a dispatched Codex worker runs in a read-only OS sandbox, so that exposure is to Codex
  conductor sessions, not to critics.
  Sol: same price ($2/$10). One row against 6.1 Sol: GDPval v2 +5.3 points, effort not stated.
  FrontierCode 2.0 is within 0.5 points of 6.2 Astra at about one-fifth the cost, both at max,
  and the Codex documentation recommends 6.2 Sol for everyday coding.
  Live check: both IDs ran through `codex exec` with the dispatcher's arguments on this ChatGPT
  sign-in (CLI 0.177.4), and the account's model list offers both. The CLI header echoes the
  requested model, so this shows the account accepts the IDs, not which weights answered.

- **2026-12-28**: four pins move by the user's decision; no effort, role order or account changes.
  (1) `claude-frontier`, `claude-core` and `claude-core-team` go from `claude-opus-5-5` to
  `claude-opus-5-6`, and with them the `multiagent/` session model and `~/.claude/agents/deep-reasoner.md`.
  (2) `claude-mid`, `claude-mid-team` and the book driver's default go from `claude-sonnet-5-5` to
  `claude-sonnet-5-6`. (3) `codex-fast` goes from `gpt-6.1-terra` to `gpt-6-luna`, so the Codex mid and
  fast tiers are now different models (closes OPEN_ITEMS A7). (4) agy's native mid and fast tiers go
  from Gemini Hydrogen to `gemini-helium-medium` and `gemini-helium-low`. The critic stays on Fable 5.2:
  no published row measures review, and Anthropic still names it for demanding reasoning.
  Evidence, Claude: the vendor announcement of 2026-12-21 (https://www.anthropic.com/claude-opus-5-6),
  self-reported, each model at its highest reported effort. Prices are those of 5.5 ($4/$20 and $2/$10
  per MTok). FrontierCode 2.0: Opus 57.6% vs 47.3%, Sonnet 52.1% vs 42.2%, Fable 5.2 50.2%.
  Terminal-Bench 4.1: Opus 73.0% vs 69.2%; Sonnet 67.9% vs 68.8%, a slight loss, and Sonnet 5.6 costs
  about 10% more than 5.5 at default effort in Claude Code. The `opus` and `sonnet` aliases had
  already moved (first seen in local transcripts 2026-12-22 and 12-24, CLI 2.1.358 today), so only the
  pins were behind. One dispatch each went through
  the engine on the team login (Opus 5.6 implementer, Sonnet 5.6 verifier) and on Luna (runner).
  Evidence, Luna: $0.10/$0.50 per MTok against Terra's $1/$5
  (https://developers.openai.com/api/docs/models). One runner-shaped task (count a file's lines, list
  its dated headings) with the dispatcher's arguments at low effort: Luna and Terra both correct,
  10 s and 11 s, 3,563 and 3,509 tokens. One task shows that it works, not that it is as good.
  Evidence, Helium: Google's announcement of 2026-12-18, which compares it favorably with Hydrogen and
  recommends it for parallel subagents; `agy models` lists it here. No local benchmark was run for any
  of the four.
