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
    ("contrast", r"차이|다른가|다르|(?<![해어아여려]\s)(?<!해)달라|대립|반대|갈라|비판"),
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
    aside: str              # 물은 관계는 없어 가까운 근거로 대신한 경우, 없는 것의 이름
    unknown: List[str]      # 질문에 나왔지만 그래프에 없는 이름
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


def direction(text):
    """영향의 방향. 시작 노드가 받은 쪽이면 t, 준 쪽이면 h, 가리지 않으면 빈 글."""
    give = r"영향을\s*(준|주|줬|미친|미치|미쳤|끼친|끼치|끼쳤)"
    if re.search(rf"(누구|누가\s*아니라\s*누구|어떤\s*\S+)(에게|한테)\s*{give}", text):
        return "h"
    if re.search(rf"(에게|한테)\s*{give}|영향을\s*받", text) and not re.search(r"(에게|한테)서?\s*영향을\s*받은", text):
        return "t"
    if re.search(rf"(에게서|에게|한테서|한테)\s*영향을\s*받은|(이|가|은|는)\s*{give}", text):
        return "h"
    return ""


PAIR = re.compile(r"([가-힣A-Za-z]{2,}?)(?:이랑|랑|하고|과|와)\s+([가-힣A-Za-z]{2,})")
NOT_NAMES = r"(무엇|무슨|어떤|어느|누구|어떻게|함께|같은|같이|다른|다르|달라|이것|저것|그것|서로|책|이\s|차이|관계|버핏|이어|닿|비교)"


def unknown_names(text, taken):
    """'갑과 을'에서 한쪽만 아는 이름이면 모르는 쪽을 돌려준다. 그 밖의 자리에 나온 낯선 이름은 알아채지 못한다."""
    free = lambda m, i: all(m.end(i) <= a or m.start(i) >= b for a, b in taken)
    out = []
    for m in PAIR.finditer(text):
        lone = [i for i in (1, 2) if free(m, i)]
        if len(lone) == 1 and not re.match(NOT_NAMES, m[lone[0]]):
            out.append(re.sub(r"(의|은|는|이|가|을|를)$", "", m[lone[0]]) if lone[0] == 2 else m[1])
    return out


# ── 조회 ────────────────────────────────────────────────────────────

def retrieve(g, s):
    """의도에 맞는 관계만 따라 근거를 모으고, 요구한 것이 있는지 본다."""
    seeds, intent, r = s["seeds"], s["intent"], s["radius"]
    out = dict(triples=[], path=[], enough=False, missing="", aside="")
    if seeds == ["버핏"] and intent in ("case", "explore", "contrast", "ask"):
        return {**out, "missing": "질문을 좁힐 개념이나 투자 장면"}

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
            if p and r < MAX_RADIUS and not all(e["r"] in IDEA for e in p):   # 더 길어도 모든 단계에 이유가 있으면 그 길
                full = g.path(a, b, max_hops=MAX_RADIUS + 2)
                if all(e["r"] in IDEA for e in full) and g.cost(full, a, b) < g.cost(p, a, b):
                    p = full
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
            out |= {k: alt[k] for k in ("triples", "path")} | {"aside": "둘이 어떻게 갈라지는지"}
        out["enough"] = bool(out["triples"])
    else:
        want = {"contrast": {"CONTRASTS_WITH"}, "influence": LINEAGE, "hexagram": BOOK_OF_CHANGES | {"EXPRESSED_IN", "READS"}, "case": {"ILLUMINATES"},
                "ask": {"ABOUT"}, "wrote": {"WROTE"}, "source": {"GROUNDED_IN", "FROM_WORK", "CITES"},
                "explore": IDEA}[intent]
        # 사상가는 그가 제시한 개념까지만 넓힌다. 개념에서 같은 사상가의 다른 개념으로는 건너가지 않는다
        core = {x for n in seeds for x in g.ideas_of(n)}
        if intent in ("contrast", "case", "ask", "explore"):
            edges = list({id(e): e for n in sorted(core) for _, e in g.around(n, want)}.values())
        elif intent == "source":
            edges = [e for n in sorted(core) for _, e in g.around(n, want) if e["r"] != "GROUNDED_IN" or e["h"] == n]
            if r > 1:
                edges += [e for p in dict.fromkeys(e["t"] for e in edges if e["r"] == "GROUNDED_IN") for _, e in g.around(p, {"FROM_WORK"})]
        else:
            edges, _ = g.spread(seeds, r, want)
        out["triples"] = [e for e in edges if e["r"] in want]
        if intent == "hexagram":                        # 경문에 닿은 개념까지 한 걸음 더 간다
            texts = [e["t"] for e in edges if e["r"] == "HAS_TEXT"]
            out["triples"] += [e for t in texts for _, e in g.around(t, {"EXPRESSED_IN"})]
            out["triples"] = out["triples"] if any(e["r"] in BOOK_OF_CHANGES for e in edges) else []
        if intent == "influence" and (side := direction(s["question"])):
            out["triples"] = [e for e in out["triples"] if e["r"] in ("INFLUENCED", "TAUGHT") and e[side] in seeds]
        if intent == "explore" and not out["triples"] and r > 1:
            edges, _ = g.spread(seeds, 1, CITE)
            out["triples"] = edges
        if intent in ("contrast", "ask", "case") and not out["triples"] and r == MAX_RADIUS:
            near = list({id(e): e for n in sorted(core) for _, e in g.around(n, IDEA)}.values())
            out |= {"triples": near, "aside": {"contrast": "무엇과 갈라지는지", "ask": "책이 남긴 물음", "case": "이어진 투자 장면"}[intent] if near else ""}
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


PLACES = ["괘사", "단전", "대상전", "초효", "이효", "삼효", "사효", "오효", "상효", "용구"]


def write_hexagram(g, s):
    """괘 하나를 짜임, 경문, 경문에서 길어 올린 개념, 차례 순으로 편다."""
    me, tri = s["seeds"][0], s["triples"]
    num = {id(e): i for i, e in enumerate(tri, 1)}
    pick = lambda r, side: [e for e in tri if e["r"] == r and e[side] == me]
    up, low = pick("UPPER", "h")[0], pick("LOWER", "h")[0]
    out = [f"위 {up['t']}, 아래 {low['t']}. [T{num[id(up)]}] [T{num[id(low)]}]"]
    texts = sorted(pick("HAS_TEXT", "h"), key=lambda e: PLACES.index(g.nodes[e["t"]]["place"]))
    if texts:
        out.append("**책이 인용한 경문**\n\n" + "\n".join(
            f"- {g.nodes[e['t']]['place']}: {g.nodes[e['t']]['gist']} — {g.nodes[e['t']]['en']} ({chapter(e)}) [T{num[id(e)]}]" for e in texts))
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
    if s.get("aside"):
        rest = write_plain(g, {**s, "aside": "", "intent": "connect" if s["path"] else "explore"})
        what = s["aside"]
        lead = "대신 이렇게 닿습니다." if s["path"] else f"대신 {q(seeds[0])}에 직접 이어진 관계입니다."
        return f"{what}{josa(what, '은/는')} 이 그래프에 없습니다. {lead}\n\n{rest}"
    if intent == "where":
        rows = []
        for n in seeds:                                 # 대상마다 따로 찾는다. 합치면 남의 장이 섞인다
            for rad in range(1, MAX_RADIUS + 1):
                one = retrieve(g, {**s, "seeds": [n], "radius": rad})
                if one["enough"]:
                    break
            rows.append(f"{q(n)}{josa(n, '을/를')} 다루며 근거가 연결된 곳은 {', '.join(one['path'])}입니다." if one["enough"]
                        else f"{q(n)}에 근거가 연결된 장은 찾지 못했습니다.")
        tail = "\n\n이름만 스치듯 나오는 장은 빠져 있을 수 있습니다." if g.name == "after" else ""
        return "\n".join(rows) + tail
    if intent == "connect" and not any(e["r"] in IDEA for e in tri):
        mids = [n for n in s["path"] if n not in seeds]
        return (f"{' → '.join(s['path'])}\n\n{', '.join(q(m) for m in mids)}{josa(mids[-1], '을/를')} 거쳐 닿기는 하지만, "
                "왜 이어지는지는 이 그래프에 없습니다.") if mids else line(tri[0], 1)
    if intent == "ask":
        qs = list(dict.fromkeys(e["h"] for e in tri))
        return "책이 답하지 않고 남겨 둔 물음입니다.\n\n" + "\n".join(
            f"- {x} ({chapter(next(e for e in tri if e['h'] == x))}) [T{next(i for i, e in enumerate(tri, 1) if e['h'] == x)}]" for x in qs[:4])
    if intent == "wrote":
        by = {n: [e["t"] for e in tri if e["h"] == n] for n in seeds}
        return "\n".join(f"이 책이 인용한 {q(n)}의 저작은 {', '.join(w)}입니다." if w else f"이 책이 인용한 {q(n)}의 저작은 찾지 못했습니다."
                         for n, w in by.items()) if any(by.values()) else f"{', '.join(q(e['t']) for e in tri)}의 지은이는 {', '.join(dict.fromkeys(e['h'] for e in tri))}입니다."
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

{state}근거:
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


def draft_problem(g, text, tri, question):
    """LLM 답을 문장마다 근거와 맞춰 보고, 걸리는 것이 있으면 그 까닭을 돌려준다. 뜻이 맞는지까지는 보지 못한다."""
    rows = tri[:20]
    if not tags_ok(text, len(rows)):
        return "근거 번호가 맞지 않아"
    for part in re.split(r"(?<=[.?!])\s+(?!\[T)|\n+", text.strip()):
        if re.search(r"[가-힣]", part) and not re.search(r"\[T\d+", part):
            return "근거 번호가 없는 문장이 있어"
    source = evidence_text(g, rows) + question
    known = set(g.find(source))
    if any(g.kind(n) in ("Thinker", "Work") and n not in known for n in g.find(text)):
        return "근거에 없는 인물이나 저작이 나와"
    bare = re.sub(r"\[?T\d+\]?", "", text)
    if set(re.findall(r"\d+", bare)) - set(re.findall(r"\d+", re.sub(r"\[T\d+\]", "", source))):
        return "근거에 없는 숫자가 나와"
    return ""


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
        intent = next((k for k, p in INTENTS if re.search(p, text)), "explore")
        seeds, taken = g.scan(text, "Thinker" if intent == "influence" else None)
        unknown = unknown_names(text, taken) if seeds else []
        ideas = [n for n in seeds if n != "버핏"]
        if ideas:                      # '버핏'은 모든 장에 나오는 허브라 다른 단서가 있으면 뺀다
            seeds = ideas
        if len(seeds) == 1 and g.kind(seeds[0]) == "Hexagram" and intent != "where":
            intent = "hexagram"
        if len(seeds) > 1 and intent in ("explore", "case", "ask", "source"):
            intent = "connect"
        return {"seeds": seeds, "intent": intent, "radius": 1, "unknown": unknown, "visited": s.get("visited", []),
                "triples": [], "path": [], "trace": [f"understand: 의도={intent}, 시작 노드={seeds}" + (f", 모르는 이름={unknown}" if unknown else "")]}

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
                gap = [f"물은 것({s['aside']})은 근거에 없다. 먼저 그렇다고 밝히고 아래는 가까운 관계로만 소개하라."] if s["aside"] else []
                gap += [f"{', '.join(s['unknown'])}에 관한 근거는 없다. 그에 대해 쓰지 마라."] if s["unknown"] else []
                draft = reply_text(llm.invoke(PROMPT.format(state="조회 상태: " + " ".join(gap) + "\n\n" if gap else "",
                                                            evidence=evidence_text(g, s["triples"]), question=s["question"])))
                if re.match(r"\W*근거가\s*부족", draft):
                    notice, note = "Claude는 이 근거만으로는 답하기에 부족하다고 보았습니다.", "compose: LLM이 근거 부족으로 답함"
                elif why := draft_problem(g, draft, s["triples"], s["question"]):
                    notice, note = f"LLM 답에 {why} 쓰지 않았습니다.", f"compose: LLM 답에 {why} 틀로 되돌림"
                else:
                    text, writer, note = draft, "LLM", "compose: LLM이 쓰고 문장마다 근거를 확인함"
            except Exception as err:   # 키나 네트워크 문제로 화면이 멈추지 않게 한다
                notice = explain(err)
                note = f"compose: LLM 호출 실패({type(err).__name__}), 틀로 되돌림"
        if s["unknown"]:
            miss = ", ".join(q(x) for x in s["unknown"])
            text = f"{miss}{josa(s['unknown'][-1], '은/는')} 이 그래프에 없어, 찾은 쪽만 보여 드립니다.\n\n{text}"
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
def get_agent(graph="after", use_llm=False, api_key=None):
    return build_agent(graph, make_llm(api_key) if use_llm else None)


def ask(question, graph="after", use_llm=False, visited=(), api_key=None):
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
    ap.add_argument("--graph", choices=["before", "after"], default="after")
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
