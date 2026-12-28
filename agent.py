"""서재의 길잡이: 책의 사유 그래프를 걸으며 답하고, 다음에 물을 것을 건네는 LangGraph 에이전트.

  python agent.py "베르그송의 지연은 버핏의 어떤 투자 태도와 이어지나?"
  python agent.py --llm "..."                 # Claude 가 근거를 문장으로 엮는다(.env 의 ANTHROPIC_API_KEY)
  python agent.py --graph before "..."        # 스키마를 바꾸기 전 그래프로 묻기
"""
import argparse
import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, List, TypedDict

from dotenv import load_dotenv
from langgraph.graph import END, START, StateGraph

from graph_store import BOOK_OF_CHANGES, CITE, IDEA, KO, LINEAGE, GraphStore

NO_EVIDENCE = "이 그래프에는 답할 근거가 없습니다."
MAX_RADIUS = 3
load_dotenv(Path(__file__).parent / ".env")      # 키는 저장소에 올리지 않는 .env 에 둔다
CLAUDE_MODEL = os.environ.get("CLAUDE_MODEL", "claude-haiku-5-5")
OPENAI_MODEL = os.environ.get("CHAT_MODEL", "gpt-5.6-luna")
STARTERS = ["베르그송의 지연은 버핏의 어떤 투자 태도와 이어지나?", "나비의 꿈과 생명의 약동은 어떤 길로 이어지나?",
            "베르그송과 주역의 차이는?"]
INTENTS = [   # 위에서부터 먼저 맞는 것을 고른다
    ("where", r"(어느|몇|무슨)\s*장(에|을|이|은|\?|$)|장은\s*어디|장이\s*어디"),
    ("influence", r"영향|배경|맥락|계보|스승|제자|비판(했|한)|응답"),
    ("contrast", r"차이|다른가|다르|달라|대립|반대|갈라|비판"),
    ("ask", r"더\s*깊이|파고|물어야|물음|토론"),
    ("source", r"각주|출처|원전|근거|인용"),
    ("wrote", r"저작|쓴\s*책|무슨\s*책|어떤\s*책"),
    ("case", r"투자|버핏|버크셔|장면|사례|경영"),
]


class State(TypedDict, total=False):
    question: str
    visited: List[str]      # 앞선 질문에서 지나온 노드. 다음 질문을 고를 때 피한다
    intent: str             # 질문이 원하는 것
    seeds: List[str]        # 질문에서 찾은 시작 노드
    radius: int             # 지금 조회 반경. 근거가 모자라면 늘린다
    triples: List[Any]      # 조회한 삼중항, 곧 근거
    path: List[str]         # 두 노드를 잇는 길
    enough: bool            # 질문이 요구한 것이 근거에 있는가
    missing: str            # 없다면 무엇이 없는가
    aside: bool             # 차이를 물었지만 이어지는 길만 찾은 경우
    answer: str
    reflect: str            # 책이 남긴 물음(독자가 스스로 생각할 것)
    next_questions: List[str]
    writer: str             # 답을 쓴 쪽: 틀 또는 LLM
    notice: str             # LLM을 쓰려 했으나 쓰지 못한 이유
    trace: List[str]


def josa(word, pair):
    """받침에 맞는 조사. 괄호와 기호는 빼고 마지막 한글로 고른다."""
    ko = re.findall(r"[가-힣]", re.sub(r"\([^)]*\)", "", word))
    a, b = pair.split("/")
    return a if ko and (ord(ko[-1]) - 0xAC00) % 28 else b


def q(n):
    return n if n.startswith("『") else f"‘{n}’"


def chapter(e):
    c = e.get("chapter")
    return "" if c is None else "저자 후기" if c == 30 else f"{c}장"


def origin(e):
    """이 관계가 누구의 말인지. 원전의 주장과 책 속 해석을 섞지 않으려고 답마다 붙인다."""
    if e.get("voice") == "위키백과":
        return f"위키백과 「{e['wiki']}」"
    return f"{chapter(e)}, {e['voice']}" if e.get("voice") else chapter(e)


def chapter_name(e):
    return "저자 후기" if e["chapter"] == 30 else f"{e['chapter']}장"


def line(e, i):
    tag = f" [T{i}]"
    if e.get("why"):
        return f"{q(e['h'])}{josa(e['h'], '과/와')} {q(e['t'])}: {e['why']}. ({origin(e)}){tag}"
    return f"{q(e['h'])}{josa(e['h'], '이/가')} {q(e['t'])}{josa(e['t'], '을/를')} {KO[e['r']]}.{tag}"


def chapter_order(n):
    return 30 if n == "저자 후기" else int(re.match(r"\d+", n)[0])


# ── 조회 ────────────────────────────────────────────────────────────

def retrieve(g, s):
    """의도에 맞는 관계만 따라 근거를 모으고, 요구한 것이 있는지 본다."""
    seeds, intent, r = s["seeds"], s["intent"], s["radius"]
    out = dict(triples=[], path=[], enough=False, missing="", aside=False)
    if seeds == ["버핏"] and intent in ("case", "explore", "contrast", "ask"):
        return {**out, "missing": "질문을 좁힐 개념이나 투자 장면"}

    if intent == "comment":
        want = f"{next(n for n in seeds if g.kind(n) == 'Hexagram')} {place_of(s['question'])}"
        head = [e for n in seeds if g.kind(n) == "Hexagram" for o, e in g.around(n, {"HAS_TEXT"}) if o == want]
        who = [w for w in ("공자", "정이", "주희") if w in s["question"]]
        notes = [e for e in (e for _, e in g.around(want, {"EXPLAINED_BY"})) if not who or g.nodes[e["t"]]["by"] in who]
        return {**out, "triples": head + notes, "enough": bool(head and notes), "missing": "그 자리의 주석"}
    if intent == "where":
        edges, reached = g.spread(seeds, r, CITE)
        hit = [n for n in reached if g.kind(n) == "Chapter"]
        keep = [e for e in edges if e["h"] in hit or e["t"] in hit]
        mid = {x for e in keep for x in (e["h"], e["t"])}
        out["triples"] = [e for e in edges if e in keep or (e["h"] in mid and e["t"] in reached and r > 1)]
        out["enough"], out["path"] = bool(hit), sorted(hit, key=chapter_order)
        out["missing"] = "이 이름이 나오는 장"
        if not hit and r == MAX_RADIUS:                 # 각주는 없어도 맥락을 적은 관계에 장이 남아 있다
            near = [e for n in seeds for _, e in g.around(n) if e.get("chapter")]
            out |= {"triples": near, "path": sorted({chapter_name(e) for e in near}, key=chapter_order), "enough": bool(near)}
    elif intent == "connect":
        for a, b in zip(seeds, seeds[1:]):
            p = g.path(a, b, max_hops=r + 2)
            if p:
                walk = [a]
                for e in p:
                    walk.append(e["t"] if e["h"] == walk[-1] else e["h"])
                out["path"] += walk if not out["path"] else walk[1:]
                out["triples"] += [e for e in p if e not in out["triples"]]
        out["enough"], out["missing"] = bool(out["triples"]), "두 항목을 잇는 길"
    elif intent == "contrast" and len(seeds) > 1:
        A, B = g.ideas_of(seeds[0]), g.ideas_of(seeds[1])
        out["triples"] = [e for a in sorted(A) for o, e in g.around(a, {"CONTRASTS_WITH"}) if o in B]
        out["missing"] = "두 항목이 갈라지는 관계(CONTRASTS_WITH)"
        if not out["triples"] and r == MAX_RADIUS:   # 차이가 적혀 있지 않으면 이어지는 길이라도 보여 준다
            alt = retrieve(g, {**s, "intent": "connect"})
            out |= {k: alt[k] for k in ("triples", "path")} | {"aside": True}
        out["enough"] = bool(out["triples"])
    else:
        want = {"contrast": {"CONTRASTS_WITH"}, "influence": LINEAGE, "hexagram": BOOK_OF_CHANGES | {"EXPRESSED_IN", "READS"}, "case": {"ILLUMINATES"},
                "ask": {"ABOUT"}, "wrote": {"WROTE"}, "source": {"GROUNDED_IN", "FROM_WORK", "CITES"},
                "explore": IDEA}[intent]
        through = {"HOLDS"} if intent in ("contrast", "case", "ask", "explore", "source") else set()
        edges, _ = g.spread(seeds, r, want | through)
        out["triples"] = [e for e in edges if e["r"] in want]
        if intent == "hexagram":                        # 경문에 닿은 개념까지 한 걸음 더 간다
            texts = [e["t"] for e in edges if e["r"] == "HAS_TEXT"]
            out["triples"] += [e for t in texts for _, e in g.around(t, {"EXPRESSED_IN"})]
            out["triples"] = out["triples"] if any(e["r"] in BOOK_OF_CHANGES for e in edges) else []
        if intent == "influence" and re.search(r"(에게|한테)\s*영향을\s*(준|미친|끼친)", s["question"]):
            out["triples"] = [e for e in out["triples"] if e["r"] in ("INFLUENCED", "TAUGHT") and e["t"] in seeds]
        if intent == "explore" and not out["triples"] and r > 1:
            edges, _ = g.spread(seeds, 1, CITE)
            out["triples"] = edges
        out["enough"] = bool(out["triples"])
        out["missing"] = f"질문이 요구한 관계({', '.join(sorted(want))})"
    if any(e["r"] in IDEA for e in out["triples"]):     # 해석이 딛고 선 각주를 근거에 함께 담는다
        names = [x for e in out["triples"][:6] for x in (e["h"], e["t"])]
        out["triples"] = out["triples"] + notes_under(g, dict.fromkeys(names))
    return out


# ── 답 쓰기 ─────────────────────────────────────────────────────────

def notes_under(g, names, limit=3):
    """근거에 나온 개념이 딛고 선 각주. 답 끝에서 원전으로 내려가는 길을 연다."""
    out = []
    for n in names:
        for o, e in g.around(n, {"GROUNDED_IN"}):
            if e["h"] == n and o not in [x["t"] for x in out]:
                out.append(e)
                break                                   # 개념마다 하나씩, 고르게 담는다
    return out[:limit]


PLACES = ["괘사", "단전", "대상전", "초효", "이효", "삼효", "사효", "오효", "상효", "용구", "용육"]


def place_of(text):
    """질문이 가리키는 자리. '초육', '구이'처럼 효의 이름으로 물어도 알아듣는다."""
    m = re.search(r"용구|용육|대상전|괘사|(초|이|삼|사|오|상)효|초[구육]|상[구육]|[구육][이삼사오]", text)
    if not m:
        return "괘사"
    w = m[0]
    return w if w in ("용구", "용육", "대상전", "괘사") or w.endswith("효") else next(c for c in w if c not in "구육") + "효"


def write_comment(g, s):
    """한 자리의 경문과 공자, 정이, 주희의 풀이를 나란히 놓는다."""
    head = next(e for e in s["triples"] if e["r"] == "HAS_TEXT")
    t = g.nodes[head["t"]]
    out = [f"**{head['t']}** {t['gist']}\n\n{t.get('ko', '')} ({t.get('by', '')}) [T1]"]
    for i, e in enumerate(s["triples"], 1):
        if e["r"] == "EXPLAINED_BY":
            c = g.nodes[e["t"]]
            say = f"{c['say']}. " if c.get("say") else ""
            out.append(f"**{c['by']}** {say}{c['gist'][:300]}{'…' if len(c['gist']) > 300 else ''} [T{i}]")
    return "\n\n".join(out)


def write_hexagram(g, s):
    """괘 하나를 짜임, 경문, 경문에서 길어 올린 개념, 차례 순으로 편다."""
    me, tri = s["seeds"][0], s["triples"]
    num = {id(e): i for i, e in enumerate(tri, 1)}
    pick = lambda r, side: [e for e in tri if e["r"] == r and e[side] == me]
    up, low = pick("UPPER", "h")[0], pick("LOWER", "h")[0]
    out = [f"위 {up['t']}, 아래 {low['t']}. [T{num[id(up)]}] [T{num[id(low)]}]"]
    texts = sorted(pick("HAS_TEXT", "h"), key=lambda e: PLACES.index(g.nodes[e["t"]]["place"]))
    if texts:
        out.append("**경문**\n\n" + "\n".join(
            f"- {g.nodes[e['t']]['place']}: {g.nodes[e['t']]['gist']} — {g.nodes[e['t']].get('ko') or g.nodes[e['t']]['en']}{' (' + chapter(e) + ')' if chapter(e) else ''} [T{num[id(e)]}]" for e in texts))
    else:
        out.append("이 괘의 경문은 2판 1권에 인용되지 않아 짜임과 차례만 보여 드립니다.")
    ideas = [e for e in tri if e["r"] == "EXPRESSED_IN"]
    if ideas:
        out.append("**여기서 길어 올린 생각**: " + ", ".join(dict.fromkeys(q(e["h"]) for e in ideas)))
    near = [("앞", pick("NEXT", "t"), "h"), ("다음", pick("NEXT", "h"), "t")]
    near += [("뒤집은 괘", [e for e in tri if e["r"] == "INVERTED"], None), ("음양이 반대인 괘", [e for e in tri if e["r"] == "OPPOSITE"], None)]
    out.append("**이웃한 괘**: " + ", ".join(f"{k} {e[side] if side else e['t'] if e['h'] == me else e['h']}" for k, es, side in near for e in es))
    return "\n\n".join(out)


def write_plain(g, s):
    """LLM 없이 근거만으로 쓰는 답. 삼중항에 적힌 이유와 출처를 그대로 옮긴다."""
    tri, intent, seeds = s["triples"], s["intent"], s["seeds"]
    if intent == "comment":
        return write_comment(g, s)
    if s.get("aside"):
        rest = write_plain(g, {**s, "aside": False, "intent": "connect"})
        return f"둘이 어떻게 갈라지는지는 이 그래프에 없습니다. 대신 이렇게 닿습니다.\n\n{rest}"
    if intent == "where":
        return f"{q(seeds[0])}{josa(seeds[0], '을/를')} 다루는 곳은 {', '.join(s['path'])}입니다."
    if intent == "connect" and not any(e["r"] in IDEA for e in tri):
        mids = [n for n in s["path"] if n not in seeds]
        return (f"{' → '.join(s['path'])}\n\n{', '.join(q(m) for m in mids)}{josa(mids[-1], '을/를')} 거쳐 닿기는 하지만, "
                "왜 이어지는지는 이 그래프에 없습니다.") if mids else line(tri[0], 1)
    if intent == "ask":
        qs = list(dict.fromkeys(e["h"] for e in tri))
        return "책이 답하지 않고 남겨 둔 물음입니다.\n\n" + "\n".join(
            f"- {x} ({chapter(next(e for e in tri if e['h'] == x))}) [T{next(i for i, e in enumerate(tri, 1) if e['h'] == x)}]" for x in qs[:4])
    if intent == "wrote":
        return f"이 책이 인용한 {q(seeds[0])}의 저작은 {', '.join(e['t'] for e in tri)}입니다."
    if intent == "influence":
        name = {"INFLUENCED": "영향", "STUDIED": "재해석", "CRITICIZED": "비판", "TAUGHT": "가르침", "RESPONDED_TO": "응답", "WORKED_WITH": "공저"}
        return "\n".join(f"- **{e['h']} → {e['t']} ({name[e['r']]})** {e['why']}. ({origin(e)}) [T{i}]" for i, e in enumerate(tri[:12], 1))
    if intent == "hexagram":
        return write_hexagram(g, s)
    if intent == "source":
        return "\n".join(f"- {q(e['h'])} → {g.nodes[e['t']].get('gist') or e['t']} ({chapter(e) or e['h']}) [T{i}]"
                         for i, e in enumerate(tri[:8], 1))
    head = ""
    if intent == "connect":
        head = " → ".join(s["path"]) + "\n\n"
    ideas = [(i, e) for i, e in enumerate(tri, 1) if e["r"] != "GROUNDED_IN"]
    notes = [(i, e) for i, e in enumerate(tri, 1) if e["r"] == "GROUNDED_IN"]
    body = "\n".join(f"- {line(e, i)}" for i, e in ideas[:6])
    more = f"\n\n이 밖에 관계 {len(ideas) - 6}개를 더 찾았습니다. 삼중항 표에서 볼 수 있습니다." if len(ideas) > 6 else ""
    down = "\n\n딛고 선 각주\n" + "\n".join(
        f"- {q(e['h'])}: {g.nodes[e['t']]['gist']} ({chapter(e)}) [T{i}]" for i, e in notes) if notes else ""
    return head + body + more + down


PROMPT = """너는 철학 독서를 돕는 길잡이다. 아래 근거만 써서 질문에 한국어로 답하라.
1. 근거에 없는 인물, 저작, 주장을 쓰지 마라. 근거로 답할 수 없으면 '근거가 부족합니다'라고만 답하라.
2. 문장마다 쓴 근거의 번호를 [T1]처럼 붙여라.
3. 'Claude 답변'은 책 속 해석이고 '각주'는 저자의 조사이며 '위키백과'는 바깥 자료다. 해석을 원전의 주장처럼 쓰지 마라.
4. 네 문장 안으로 쓰고, 단정하기보다 왜 그렇게 읽히는지를 설명하라.

근거:
{evidence}

질문: {question}
답:"""


def evidence_text(g, tri):
    rows = []
    for i, e in enumerate(tri[:20], 1):
        gist = g.nodes[e["t"]].get("gist")
        rows.append(f"[T{i}] ({e['h']}, {e['r']}, {e['t']}) {e.get('why', '')} "
                    + (f"원문: \"{e['quote']}\" " if e.get("quote") else "") + (f"각주: {gist} " if gist else "") + f"<{origin(e)}>")
    return "\n".join(rows)


def reply_text(msg):
    """모델에 따라 답이 글 하나로도, 조각 목록으로도 온다. 글 조각만 모은다."""
    c = msg.content
    return c if isinstance(c, str) else "".join(b if isinstance(b, str) else b.get("text", "") for b in c
                                                if isinstance(b, str) or b.get("type") == "text")


def explain(err):
    """API 오류를 고칠 수 있는 말로 바꾼다. 오류 원문은 화면에 내보내지 않는다."""
    code = getattr(err, "status_code", None)
    if code == 400 and "credit" in str(err).lower():
        return "Claude 콘솔의 크레딧이 부족합니다. 결제 화면에서 충전해 주세요."
    return {401: "API 키가 올바르지 않습니다. 콘솔에서 키를 다시 확인해 주세요.", 403: "이 키에는 모델을 쓸 권한이 없습니다.",
            404: f"모델 이름({CLAUDE_MODEL})을 찾지 못했습니다. CLAUDE_MODEL 값을 확인해 주세요.",
            429: "호출 한도를 넘었습니다. 잠시 뒤 다시 시도해 주세요."}.get(code, f"LLM을 부르지 못했습니다({type(err).__name__}). 네트워크를 확인해 주세요.")


def tags_ok(text, n):
    """LLM이 붙인 근거 번호가 실제로 건넨 근거인지 본다."""
    used = [int(x) for x in re.findall(r"T(\d+)", text)]
    return bool(used) and all(1 <= x <= n for x in used)


def suggest(g, s, limit=3):
    """아직 가 보지 않은 이웃으로 다음 질문을 만든다. 그래프에 답이 있는 질문만 낸다."""
    been = set(s.get("visited", [])) | set(s["seeds"]) | set(s["path"])
    here = list(dict.fromkeys([*s["seeds"], *s["path"], *(x for e in s["triples"][:6] for x in (e["h"], e["t"]))]))
    here = [n for n in here if n in g.nodes and g.kind(n) in ("Concept", "Case")]
    here += [e["h"] for e in s["triples"] if e["r"] == "EXPRESSED_IN" and e["h"] not in here]
    here += [c for t in s["seeds"] if g.kind(t) == "Thinker" for c in sorted(g.ideas_of(t) - {t}) if c not in here]
    out, used = [], set()
    for rels, form in (({"CONTRASTS_WITH"}, "{a}{wa} {b}{eun} 어떻게 다른가?"),
                       ({"RESONATES_WITH", "DEVELOPS"}, "{a}{wa} {b}{eun} 어떻게 이어지나?"),
                       ({"ILLUMINATES"}, "{a}{wa} {b}{eun} 왜 이어지나?")):
        for n in here:
            found = next(((o, e) for o, e in g.around(n, rels) if o not in been | used and e not in s["triples"]), None)
            if found:
                o = found[0]
                used.add(o)
                out.append(form.format(a=q(n), wa=josa(n, "과/와"), b=q(o), eun=josa(o, "은/는")))
                break
    return out[:limit]


# ── LangGraph ───────────────────────────────────────────────────────

def build_agent(graph="after", llm=None):
    g = GraphStore(graph)

    def understand(s: State):
        text = s["question"]
        seeds = g.find(text)
        intent = next((k for k, p in INTENTS if re.search(p, text)), "explore")
        ideas = [n for n in seeds if n != "버핏"]
        if ideas:                      # '버핏'은 모든 장에 나오는 허브라 다른 단서가 있으면 뺀다
            seeds = ideas
        if len(seeds) == 1 and g.kind(seeds[0]) == "Hexagram" and intent != "where":
            intent = "hexagram"
        if any(g.kind(n) == "Hexagram" for n in seeds) and re.search(r"주석|풀이|공자|정이|주희|[초이삼사오상]효|초[구육]|상[구육]|[구육][이삼사오]|용[구육]", text):
            intent = "comment"
        if len(seeds) > 1 and intent in ("explore", "case", "ask", "source"):
            intent = "connect"
        return {"seeds": seeds, "intent": intent, "radius": 1, "visited": s.get("visited", []),
                "triples": [], "path": [], "trace": [f"understand: 의도={intent}, 시작 노드={seeds}"]}

    def look(s: State):
        out = retrieve(g, s)
        return {**out, "trace": s["trace"] + [f"retrieve(반경 {s['radius']}): 삼중항 {len(out['triples'])}개, 충분={out['enough']}"]}

    def deepen(s: State):
        return {"radius": s["radius"] + 1, "trace": s["trace"] + [f"deepen: 반경 {s['radius']} → {s['radius'] + 1}"]}

    def no_evidence(s: State):
        why = "질문에서 책의 사상가, 저작, 개념, 투자 장면을 찾지 못했습니다." if not s["seeds"] else \
              f"{', '.join(q(x) for x in s['seeds'])}{josa(s['seeds'][-1], '은/는')} 찾았지만 {s['missing']}{josa(s['missing'], '이/가')} 없습니다."
        return {"answer": f"{NO_EVIDENCE} {why}", "triples": [], "path": [], "writer": "답하지 않음", "notice": "",
                "reflect": "", "next_questions": STARTERS, "trace": s["trace"] + ["no_evidence: LLM을 부르지 않음"]}

    def compose(s: State):
        text, writer, note, notice = write_plain(g, s), "틀", "compose: 근거를 그대로 옮김", ""
        if llm is not None:
            try:
                draft = reply_text(llm.invoke(PROMPT.format(evidence=evidence_text(g, s["triples"]), question=s["question"])))
                if tags_ok(draft, min(20, len(s["triples"]))):
                    text, writer, note = draft, "LLM", "compose: LLM이 쓰고 근거 번호를 확인함"
                else:
                    notice = "LLM 답의 근거 번호가 맞지 않아 쓰지 않았습니다."
                    note = "compose: LLM 답의 근거 번호가 맞지 않아 틀로 되돌림"
            except Exception as err:   # 키나 네트워크 문제로 화면이 멈추지 않게 한다
                notice = explain(err)
                note = f"compose: LLM 호출 실패({type(err).__name__}), 틀로 되돌림"
        return {"answer": text, "writer": writer, "notice": notice, "trace": s["trace"] + [note]}

    def guide(s: State):
        names = [*s["seeds"], *s["path"], *(x for e in s["triples"][:6] for x in (e["h"], e["t"]))]
        asked = [] if s["intent"] == "ask" else [e["h"] for n in dict.fromkeys(names) if n in g.nodes for _, e in g.around(n, {"ABOUT"})]
        nxt = suggest(g, s)
        return {"reflect": asked[0] if asked else "", "next_questions": nxt,
                "trace": s["trace"] + [f"guide: 다음 질문 {len(nxt)}개"]}

    def enough(s: State):
        if s["enough"]:
            return "compose"
        return "deepen" if s["radius"] < MAX_RADIUS else "no_evidence"

    b = StateGraph(State)
    for name, fn in [("understand", understand), ("retrieve", look), ("deepen", deepen),
                     ("no_evidence", no_evidence), ("compose", compose), ("guide", guide)]:
        b.add_node(name, fn)
    b.add_edge(START, "understand")
    b.add_conditional_edges("understand", lambda s: "retrieve" if s["seeds"] else "no_evidence", ["retrieve", "no_evidence"])
    b.add_conditional_edges("retrieve", enough, ["compose", "deepen", "no_evidence"])
    b.add_edge("deepen", "retrieve")
    b.add_edge("compose", "guide")
    b.add_edge("guide", END)
    b.add_edge("no_evidence", END)
    app = b.compile()
    app.store = g
    return app


def make_llm(api_key=None):
    """Claude 콘솔 키(ANTHROPIC_API_KEY)를 먼저 쓰고, 없으면 OPENAI_API_KEY 를 쓴다. 둘 다 없으면 None."""
    key = api_key or os.environ.get("ANTHROPIC_API_KEY")
    if key:
        from langchain_anthropic import ChatAnthropic
        # 최신 Claude 모델은 temperature 를 받지 않으므로 넣지 않는다
        return ChatAnthropic(model=CLAUDE_MODEL, api_key=key, max_tokens=4000, timeout=60, max_retries=2)
    if os.environ.get("OPENAI_API_KEY"):
        from langchain_openai import ChatOpenAI
        return ChatOpenAI(model=OPENAI_MODEL, timeout=60, max_retries=2)
    return None


def has_key():
    return bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("OPENAI_API_KEY"))


@lru_cache(maxsize=6)
def get_agent(graph="full", use_llm=False, api_key=None):
    return build_agent(graph, make_llm(api_key) if use_llm else None)


def ask(question, graph="full", use_llm=False, visited=(), api_key=None):
    return get_agent(graph, use_llm, api_key).invoke({"question": question, "visited": list(visited)})


def check_key():
    """키와 모델이 통하는지 짧게 한 번 불러 본다."""
    llm = make_llm()
    if llm is None:
        return "키가 없습니다. .env.example 을 .env 로 복사하고 ANTHROPIC_API_KEY 를 적어 주세요."
    try:
        return f"연결됐습니다. 모델: {getattr(llm, 'model', None) or llm.model_name} / 응답: {reply_text(llm.invoke('한 단어로 인사해 줘.'))[:40]}"
    except Exception as err:
        return explain(err)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("question", nargs="?")
    ap.add_argument("--graph", choices=["before", "after", "full"], default="full")
    ap.add_argument("--llm", action="store_true", help="API 키로 LLM이 답을 쓴다")
    ap.add_argument("--check-key", action="store_true", help="API 키가 통하는지 확인한다")
    a = ap.parse_args()
    if a.check_key:
        raise SystemExit(print(check_key()))
    if not a.question:
        ap.error("질문을 적어 주세요")
    if a.llm and not has_key():
        ap.error("ANTHROPIC_API_KEY 가 없습니다. .env 파일을 확인해 주세요")
    r = ask(a.question, a.graph, a.llm)
    print(r["answer"])
    print(f"\n[답을 쓴 쪽: {r['writer']}] {r['notice']}".rstrip())
    if r["reflect"]:
        print("\n스스로 생각해 볼 물음:", r["reflect"])
    for x in r["next_questions"]:
        print("다음 질문:", x)
    print("\n" + "\n".join(r["trace"]))
