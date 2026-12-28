"""그래프 조회 함수. LangGraph 노드가 여기 있는 함수로만 그래프를 읽는다."""
import heapq
import json
import math
import re
from collections import defaultdict
from pathlib import Path

DATA = Path(__file__).parent / "data"
IDEA = {"RESONATES_WITH", "CONTRASTS_WITH", "DEVELOPS", "ILLUMINATES"}   # 왜 이어지는지를 아는 관계
LINEAGE = {"INFLUENCED", "STUDIED", "CRITICIZED", "TAUGHT", "RESPONDED_TO", "WORKED_WITH"}   # 사상가의 배경
BOOK_OF_CHANGES = {"HAS_TEXT", "UPPER", "LOWER", "NEXT", "INVERTED", "OPPOSITE"}   # 괘의 짜임과 경문
CITE = {"READS", "CITES", "MENTIONS", "HAS_NOTE", "FROM_WORK", "GROUNDED_IN", "WROTE", "HOLDS"}
KO = {"RESONATES_WITH": "공명한다", "CONTRASTS_WITH": "갈라진다", "DEVELOPS": "이어받아 바꾼다", "ILLUMINATES": "비춘다",
      "HOLDS": "제시했다", "GROUNDED_IN": "각주에 근거한다", "HAS_NOTE": "각주를 단다", "FROM_WORK": "에서 가져왔다",
      "WROTE": "썼다", "READS": "읽는다", "EXPRESSED_IN": "괘에 담겼다", "ASKS": "묻는다", "ABOUT": "에 관한 물음이다",
      "INFLUENCED": "영향을 주었다", "STUDIED": "다시 해석했다", "CITES": "인용한다", "MENTIONS": "언급한다",
      "CRITICIZED": "비판했다", "TAUGHT": "가르쳤다", "RESPONDED_TO": "응답했다", "WORKED_WITH": "함께 썼다",
      "HAS_TEXT": "경문으로 갖는다", "UPPER": "위에 둔다", "LOWER": "아래에 둔다", "NEXT": "다음 차례로 둔다",
      "INVERTED": "뒤집으면 된다", "OPPOSITE": "음양을 바꾸면 된다"}
# 경로 비용. 이유가 적힌 관계가 가장 싸고, 같은 장이나 같은 저작에 함께 있다는 관계는 비싸다
COST = {**dict.fromkeys(IDEA, 1.0), "HOLDS": 1.8, "EXPRESSED_IN": 2.5,
        "GROUNDED_IN": 3.0, "FROM_WORK": 3.0, "WROTE": 3.0, "ABOUT": 3.0, "MENTIONS": 3.0, "CITES": 3.0,
        **dict.fromkeys(LINEAGE, 5.0), **dict.fromkeys(BOOK_OF_CHANGES, 3.0), "HAS_NOTE": 4.0, "READS": 4.0, "ASKS": 4.0}
HAN = r"\u3400-\u9fff"


def alias_pattern(a):
    """단어 첫머리에서만 찾고, 띄어쓰기 차이는 눈감아 준다. 한자는 어디서든 찾는다."""
    body = r"\s*".join(re.escape(c) for c in re.sub(r"\s+", "", a))
    return re.compile(body if re.search(f"[{HAN}]", a) else r"(?<![가-힣A-Za-z0-9])" + body, re.I)


class GraphStore:
    def __init__(self, name):
        raw = json.loads((DATA / f"graph_{name}.json").read_text(encoding="utf-8"))
        self.name, self.nodes, self.edges = name, raw["nodes"], raw["edges"]
        self.adj = defaultdict(list)
        for e in self.edges:
            self.adj[e["h"]].append((e["t"], e))
            self.adj[e["t"]].append((e["h"], e))
        self.names = []
        for n, d in self.nodes.items():
            if d["type"] in ("Passage", "Question", "Text"):
                continue
            forms = {n, re.sub(r"\([^)]*\)$", "", n), *d["aliases"]}
            for a in forms:
                a = a.strip(" ,;*(")
                if len(a) >= 2 or re.fullmatch(f"[{HAN}]", a):
                    self.names.append((len(re.sub(r"\s", "", a)), alias_pattern(a), n))
        rank = {"Case": 0, "Concept": 1, "Work": 2, "Hexagram": 3, "Trigram": 3, "Thinker": 4, "Chapter": 5}
        self.names.sort(key=lambda x: (-x[0], rank[self.kind(x[2])]))   # 길이가 같으면 더 구체적인 쪽

    def kind(self, n):
        return self.nodes[n]["type"]

    def find(self, text, prefer=None):
        """질문에서 노드를 찾는다. 긴 이름이 자리를 먼저 차지하고, '베르그송의 지연'처럼
        사상가가 개념을 꾸미면 더 구체적인 개념만 남긴다. prefer 종류는 길이가 같을 때 먼저 잡는다."""
        return self.scan(text, prefer)[0]

    def scan(self, text, prefer=None):
        """찾은 노드와, 질문에서 이름이 차지한 자리."""
        taken, hits = [], []
        names = sorted(self.names, key=lambda x: (-x[0], self.kind(x[2]) != prefer)) if prefer else self.names
        for _, pat, n in names:
            for m in pat.finditer(text):
                if all(m.end() <= a or m.start() >= b for a, b in taken):
                    taken.append(m.span())
                    hits.append((m.start(), m.end(), n))
        hits.sort()
        out = []
        for i, (_, end, n) in enumerate(hits):
            nxt = hits[i + 1] if i + 1 < len(hits) else None
            modifies = nxt and self.kind(n) == "Thinker" and re.fullmatch(r"(의|에서|에게서)\s*['‘\"“『]?", text[end:nxt[0]])
            if not modifies and n not in out:
                out.append(n)
        return out, taken

    def cost(self, edges, a, b):
        """경로 비용. path 가 고를 때 쓰는 셈과 같다."""
        total, x = 0.0, a
        for e in edges:
            x = e["t"] if e["h"] == x else e["h"]
            total += COST[e["r"]] + (0 if x == b else 0.25 * math.log(1 + len(self.adj[x])))
        return total

    def around(self, node, rels=None):
        return [(o, e) for o, e in self.adj[node] if rels is None or e["r"] in rels]

    def spread(self, seeds, radius, rels):
        """시작 노드에서 radius 홉까지 rels 로만 넓혀 간다."""
        seen, out, frontier, reached = set(), [], list(seeds), {s: 0 for s in seeds}
        for hop in range(1, radius + 1):
            nxt = []
            for n in frontier:
                for o, e in self.around(n, rels):
                    if id(e) not in seen:
                        seen.add(id(e))
                        out.append(e)
                    if o not in reached:
                        reached[o] = hop
                        nxt.append(o)
            frontier = nxt
        return out, reached

    def ideas_of(self, node):
        """사상가라면 그가 제시한 개념까지, 개념이면 자기 자신만."""
        return {node} | ({e["t"] for _, e in self.around(node, {"HOLDS"}) if e["h"] == node}
                         if self.kind(node) == "Thinker" else set())

    def path(self, a, b, max_hops=5):
        """이유가 적힌 관계를 우선하고 허브를 피하는 최소 비용 경로."""
        heap, best, tick = [(0.0, 0, a, [])], {}, 0
        while heap:
            cost, _, n, edges = heapq.heappop(heap)
            if n == b:
                return edges
            if best.get((n, len(edges)), 1e9) <= cost or len(edges) >= max_hops:
                continue
            best[(n, len(edges))] = cost
            used = {a} | {x for e in edges for x in (e["h"], e["t"])}
            for o, e in self.adj[n]:
                if o not in used:
                    tick += 1
                    hub = 0 if o == b else 0.25 * math.log(1 + len(self.adj[o]))
                    heapq.heappush(heap, (cost + COST[e["r"]] + hub, tick, o, edges + [e]))
        return []
