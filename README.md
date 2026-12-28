# 서재의 길잡이

**버핏의 한마디에서 철학 원전까지, 생각이 이어진 길을 함께 걷는 GraphRAG 학습 도우미**

> 나는 책의 그래프로 **독자**가 **버핏의 투자 장면에서 베르그송, 스피노자, 들뢰즈, 주역, 장자의 원전까지 스스로 질문을 이어 가도록** 돕는다. 이를 위해 그래프에 **개념 사이의 관계(공명, 대비, 계승, 비춤)와 각주, 책이 남긴 물음**을 더한다.

자료는 David Seungman Kang의 *The Wisest Investor Asks AI* 2판(2026) 본문과 각주 246개입니다.

## 왜 GraphRAG인가

철학 책을 읽다 막히는 곳은 "이 말이 몇 쪽에 있나"가 아니라 "이 생각이 저 생각과 왜 이어지나"입니다. 「나비의 꿈」은 12장에, 「생명의 약동」은 7장에 있습니다. 둘을 잇는 길(나비의 꿈 → 생성 → 생명의 약동)은 어느 한 문단에도 없고, 관계를 따라 걸어야 나옵니다.

| 독자가 겪는 일 | 길잡이가 하는 일 |
| --- | --- |
| 개념이 많아 서로 어떻게 엮이는지 놓친다 | 두 생각을 잇는 길을 단계마다 이유와 함께 보여 준다 |
| 해석인지 원전의 주장인지 헷갈린다 | 관계마다 누구의 말인지(저자, 책 속 Claude, 각주, 위키백과) 표시한다 |
| 답을 듣고 거기서 멈춘다 | 책이 답하지 않은 물음과, 답이 있는 다음 질문을 건넨다 |

## 실행

```bash
pip install -r requirements.txt
streamlit run app.py                 # 데모 화면
python visualize.py                  # 전후 비교 그림: output/compare.html
python run_checks.py                 # 확인 문항 10건
python -m pytest -q                  # 시험
```

API 키 없이도 돌아갑니다. 이때는 조회한 근거를 그대로 보여 줍니다.

### Claude 콘솔 API 키로 실행하기

1. [Claude 콘솔](https://platform.claude.com)에서 API 키를 만듭니다. 요금은 Claude 구독과 별도로 콘솔 크레딧에서 나갑니다.
2. `.env.example`을 `.env`로 복사하고 `ANTHROPIC_API_KEY=` 뒤에 키를 붙여 넣습니다. `.env`는 Git에 올라가지 않습니다.
3. 확인하고 실행합니다.

```bash
python agent.py --check-key          # 키와 모델이 통하는지 확인
streamlit run app.py                 # 화면에서 Claude가 답을 씀
python agent.py --llm "나비의 꿈과 생명의 약동은 어떤 길로 이어지나?"
python run_checks.py --llm           # 확인 문항 결과: output/checks_result_claude.csv
```

Windows에서는 `run.bat`을 두 번 누르면 설치부터 화면 열기까지 이어집니다. `.env`가 없으면 화면 왼쪽 칸에 키를 넣어도 됩니다.

기본 모델은 `claude-haiku-5-5`이고 `.env`의 `CLAUDE_MODEL`로 바꿀 수 있습니다. Claude는 조회한 근거만 받아 문장으로 엮으며, 근거 번호가 없거나 틀리면 그 답을 버립니다. 근거가 없는 질문에는 부르지 않습니다. 키를 넣은 채 화면을 인터넷에 공개하면 다른 사람의 사용료도 청구되니 주의하세요.

그래프를 다시 만들 때만 책 원고 저장소가 필요합니다.

```bash
python build_graph.py --book ../wisest-investor
```

## 파일

| 파일 | 하는 일 |
| --- | --- |
| `data/*.tsv` | 저작, 사상가, 개념, 투자 장면, 관계, 물음 표. 관계를 고치려면 여기를 고칩니다 |
| `build_graph.py` | 인용을 원고와 대조하고 전후 그래프를 만듭니다 |
| `graph_store.py`, `agent.py` | 그래프 조회와 LangGraph 에이전트 |
| `visualize.py`, `app.py` | 전후 비교 그림과 데모 화면 |
| `output/lineage.html`, `output/iching.html` | 사상의 계보 지도, 상경 30괘와 경문 지도 |
| `data/checks.csv`, `data/judgments.csv` | 확인 문항과 판정 |
| `REPORT.md` | 과제 보고서 |

## 64괘 확장판

이 갈래(`iching64`)는 `main`에 있는 과제 제출본에 다음을 더한 판입니다. 과제 채점은 `main`을 봐 주세요.

- 64괘의 괘사, 효사, 대상전 전체와 공자의 십익, 정이 『이천역전』, 주희 『주역본의』
- `reader/`: 설치 없이 여는 독자용 페이지(`index.html`, `iching.json`)
- 에이전트: `python agent.py "항괘(恒) 구삼을 정이와 주희는 어떻게 풀이했나?"`

```bash
python iching/build_iching.py --src ../src                              # 원전을 자리마다 정렬
python iching/enrich.py --src ../src --book ../wisest-investor          # 풀이, 십익, 1권과의 연결
python iching/extend_graph.py                                           # data/graph_full.json
```

`../src`에는 [Kanseki Repository](https://www.kanripo.org/)의 KR1a0001(周易), KR1a0016(伊川易傳), KR1a0032(周易本義)를 둡니다. 원전은 저작권이 끝난 고전이지만 전산본 저장소에서 이용 조건 표시를 찾지 못했습니다. 다시 쓰려는 분은 직접 확인하세요. 우리말 풀이 가운데 '초벌'과 두 주석의 한 줄 요지는 AI가 쓴 초안입니다.

## 저작권과 고지

책 원고 전문은 이 저장소에 없습니다. 근거 인용과 주역 경문(한문 포함)은 본문과 각주 글자의 9.1%이며(`main` 기준) 저작권은 저자에게 있습니다. 책은 가상 대화이고 워런 버핏, 버크셔 해서웨이와 무관합니다. 책 속 Claude의 답변은 AI가 쓴 글을 저자가 편집한 것입니다. 사상가 사이의 관계 가운데 7건은 [한국어 위키백과](https://ko.wikipedia.org)의 「앙리 베르그송」, 「질 들뢰즈」, 「바뤼흐 스피노자」, 「장자」 문서를 참고해 다시 썼습니다(CC BY-SA 4.0).
