"""책 원고와 표(data/*.tsv)로 '바꾸기 전' 그래프와 '바꾼 뒤' 그래프를 만든다.

  python build_graph.py --book ../wisest-investor

원고 전문은 저장소에 넣지 않는다. 이 스크립트는 원고를 읽어 인용을 대조하고,
짧은 근거 인용만 담은 data/graph_before.json, data/graph_after.json 을 남긴다.
"""
import argparse
import json
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).parent
DATA = ROOT / "data"

HEX = ["건乾", "곤坤", "둔屯", "몽蒙", "수需", "송訟", "사師", "비比", "소축小畜", "리履", "태泰", "비否", "동인同人",
       "대유大有", "겸謙", "예豫", "수隨", "고蠱", "임臨", "관觀", "서합噬嗑", "비賁", "박剝", "복復", "무망无妄",
       "대축大畜", "이頤", "대과大過", "감坎", "리離"]
HEX_CHAPTER = {n: 14 + (n - 1) // 2 for n in range(1, 31)}


def hex_name(n):
    ko = re.match(r"[가-힣]+", HEX[n - 1])[0]
    return f"{n}. {ko}괘({HEX[n - 1][len(ko):]})"


def rows(name):
    for line in (DATA / name).read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            yield [c.strip() for c in line.split("\t")]


def split(s, sep):
    return [x.strip() for x in s.split(sep) if x.strip()]


def plain(s):
    """마크다운 기호와 각주 표시를 떼고 공백을 정리한다. 인용 대조는 이 형태로 한다."""
    s = re.sub(r"\[\^[^\]]+\]", "", s)
    s = re.sub(r"^\s*>+\s?", "", s, flags=re.M).replace("*", "")
    s = s.replace("“", '"').replace("”", '"').replace("’", "'").replace("‘", "'")
    return re.sub(r"\s+", " ", s)


def read_book(book):
    """장마다 본문을 목소리(버핏 회장·저자, Claude, 각주)로 나눠 읽는다."""
    chapters, notes = {}, {}
    for f in sorted((book / "en").glob("*.md")):
        m = re.search(r"_ch(\d+)\.md$", f.name)
        no = int(m[1]) if m else {"29_epilogue.md": 29, "29b_afterword.md": 30}.get(f.name)
        if no is None:
            continue
        text = f.read_text(encoding="utf-8").replace("\r", "")
        part = {"Claude 답변": [], "저자": [], "각주": []}
        for line in text.split("\n"):
            note = re.match(r"\[\^([^\]]+)\]: (.*)", line)
            if note:
                notes[note[1]] = no
                part["각주"].append(note[2])
            elif line.startswith(">"):
                part["Claude 답변"].append(line)
            else:
                part["저자"].append(line)
        chapters[no] = {k: plain("\n".join(v)) for k, v in part.items()}
    return chapters, notes


def chapter_name(no):
    return "저자 후기" if no == 30 else f"{no}장"


def locate(quote, chapters):
    """인용이 원고의 어느 장, 누구의 말에 있는지 찾는다. 없으면 None."""
    q = plain(quote)
    for no, part in chapters.items():
        for voice, text in part.items():
            if q in text:
                return no, voice
    return None


def ledger(book):
    out = {}
    for line in (book / "citations.md").read_text(encoding="utf-8").replace("\r", "").split("\n"):
        c = [x.strip() for x in line.strip("|").split("|")]
        if len(c) >= 3 and re.fullmatch(r"[a-z0-9]+", c[0] or "-"):
            out[c[0]] = c[2].replace("**", "").replace('\\"', '"')
    out.update({k: v for k, v in rows("passages_extra.tsv")})
    return out


KEY_HEX = dict(qian=1, tianxing=1, qianlines=1, lishuang=2, kunlines=2, zhun=3, meng=4, xusong=5, xulines=5, song=6, shi=7, bi=8,
               xiaochu=9, lu=10, tai=11, pi=12, tongren=13, dayou=14, qianmodest=15, yu=16, sui=17, gu=18, lin=19, guan=20, lunyu=20,
               shihe=21, biadorn=22, bo=23, fu=24, wuwang=25, dachu=26, yi=27, daguo=28, kan=29, kanlines=29, li=30, xian=31,
               heng=32, feng=55, zhongfu=61, jiji=63)
SEQ_NOTE = dict(xusong=(4, 5, 6), shibi=(6, 7, 8), xclv=(8, 9, 10), xtp=(10, 11, 12), xtd=(12, 13, 14, 15), qianmodest=(15, 16),
                xsg=(16, 17, 18), xlg=(18, 19, 20), xsb=(20, 21, 22), xbf=(22, 23, 24), xwd=(24, 25, 26), xyd=(26, 27, 28),
                xkl=(28, 29, 30), zhun=(2, 3), jiji=(62, 63, 64))
PLACE = [("Commentary on the Judgment", "단전"), ("Great Image", "대상전"), ("Judgment", "괘사"), ("Using Nines", "용구"),
         ("first line", "초효"), ("second line", "이효"), ("third line", "삼효"), ("fourth line", "사효"), ("fifth line", "오효"), ("top line", "상효")]
LABEL = re.compile("|".join(e for e, _ in PLACE), re.I)
QUOTED = re.compile(r'[:,] "([^"]+)" \(([^)]*[\u3400-\u9fff][^)]*)\)')


def scripture(book, notes):
    """각주에서 괘사, 효사, 단전, 대상전을 하나씩 꺼낸다. (괘 번호, 자리, 한문, 영역, 각주 키)"""
    out = {}
    for f in sorted((book / "en").glob("*.md")):
        for k, text in re.findall(r"^\[\^([^\]]+)\]: (.*)$", f.read_text(encoding="utf-8").replace("\r", ""), flags=re.M):
            text = plain(text)
            if k == "genjian":
                parts = [(52, text.split("Great Image of Hexagram 53")[0]), (53, "Great Image of Hexagram 53" + text.split("Great Image of Hexagram 53")[1])]
            else:
                parts = [(KEY_HEX[k], text)] if k in KEY_HEX else []
            for n, t in parts:
                marks = [*LABEL.finditer(t)]
                for m, nxt in zip(marks, [*marks[1:], None]):
                    # 자리 이름부터 다음 자리 이름까지만 읽어, 옆 효의 원문이 섞이지 않게 한다
                    hit = QUOTED.search(t[m.end():nxt.start() if nxt else None])
                    if not hit:
                        continue
                    en, han = hit.groups()
                    place = next(ko for e, ko in PLACE if e.lower() == m[0].lower())
                    old = out.get((n, place))
                    if old is None or len(han) > len(old[0]):
                        out[(n, place)] = (han, en, k)
    return out


def add_changes(g, book, notes, pname):
    """64괘의 짜임(팔괘, 차례, 뒤집은 괘, 음양이 반대인 괘)과 책에 나온 경문을 더한다."""
    info = {h["n"]: h for h in json.loads((DATA / "hexagrams.json").read_text(encoding="utf-8"))}
    name = {n: hex_name(n) if n <= 30 else f"{n}. {h['ko']}괘({h['hanja']})" for n, h in info.items()}
    kos = Counter(h["ko"] for h in info.values())
    for n, h in info.items():
        g.node(name[n], "Hexagram", number=n, canon="상경" if n <= 30 else "하경",
               aliases=[f"{h['ko']}괘({h['hanja']})", f"{n}번째 괘", f"{h['hanja']}괘"] + ([f"{h['ko']}괘"] if kos[h["ko"]] == 1 else []))
        for side, rel in (("upper", "UPPER"), ("lower", "LOWER")):
            t = h[side]
            g.node(f"{t['img']}({t['hanja']})", "Trigram", aliases=[f"팔괘 {t['ko']}"])
            g.edge(name[n], rel, f"{t['img']}({t['hanja']})")
    by_lines = {h["lines"]: n for n, h in info.items()}
    flip = str.maketrans("01", "10")
    link = {(a, b): k for k, ns in SEQ_NOTE.items() for a, b in zip(ns, ns[1:])}
    for n, h in info.items():
        if n < 64:
            k = link.get((n, n + 1))
            g.edge(name[n], "NEXT", name[n + 1], **({"chapter": notes[k], "note_keys": [k]} if k else {}))
        for rel, m in (("INVERTED", by_lines[h["lines"][::-1]]), ("OPPOSITE", by_lines[h["lines"].translate(flip)])):
            if n < m:
                g.edge(name[n], rel, name[m])
    texts = scripture(book, notes)
    for (n, place), (han, en, k) in texts.items():
        t = f"{name[n]} {place}"
        g.node(t, "Text", gist=han, en=en, place=place)
        g.edge(name[n], "HAS_TEXT", t, chapter=notes[k])
        g.edge(t, "GROUNDED_IN", pname[k], chapter=notes[k])
    squash = lambda s: re.sub(r"\s", "", s).replace("無", "无")
    for c, d in list(g.nodes.items()):
        if d["type"] == "Concept":
            keys = [squash(a) for a in d["aliases"] if re.fullmatch(r"[\u3400-\u9fff]{3,}", a)]
            for (n, place), (han, _, k) in texts.items():
                if any(a in squash(han) for a in keys):
                    g.edge(c, "EXPRESSED_IN", f"{name[n]} {place}", chapter=notes[k])
    return texts


class Graph:
    def __init__(self):
        self.nodes, self.edges, self.seen = {}, [], set()

    def node(self, name, kind, **kw):
        if name in self.nodes and self.nodes[name]["type"] != kind:
            raise ValueError(f"이름이 겹칩니다: {name} ({self.nodes[name]['type']} / {kind})")
        self.nodes.setdefault(name, {"type": kind, "aliases": []}).update(kw)

    def edge(self, h, r, t, **kw):
        for x in (h, t):
            if x not in self.nodes:
                raise ValueError(f"없는 노드: {x} ({h} {r} {t})")
        if (h, r, t) not in self.seen:
            self.seen.add((h, r, t))
            self.edges.append({"h": h, "r": r, "t": t, **kw})

    def drop_isolated(self):
        used = {x for e in self.edges for x in (e["h"], e["t"])}
        gone = {n: d["type"] for n, d in self.nodes.items() if n not in used}
        for n in gone:
            del self.nodes[n]
        return gone

    def save(self, path):
        path.write_text(json.dumps({"nodes": self.nodes, "edges": self.edges}, ensure_ascii=False, indent=1),
                        encoding="utf-8")


def base_nodes(g):
    """두 그래프가 함께 쓰는 노드: 장, 사상가, 저작, 개념, 투자 장면, 괘."""
    for no in range(1, 31):
        g.node(chapter_name(no), "Chapter", aliases=[f"Chapter {no}"] if no < 30 else ["Afterword"])
    for name, al in rows("thinkers.tsv"):
        g.node(name, "Thinker", aliases=split(al, ";"))
    for name, author, al, _ in rows("works.tsv"):
        g.node(f"『{name}』", "Work", aliases=[name, *split(al, ";")], author=author)
    for r in rows("concepts.tsv"):
        g.node(r[0], "Concept", aliases=split(r[2], ";"))
    for name, al, _ in rows("cases.tsv"):
        g.node(name, "Case", aliases=split(al, ";"))
    for n in range(1, 31):
        ko = re.match(r"[가-힣]+", HEX[n - 1])[0]
        g.node(hex_name(n), "Hexagram", aliases=[f"{ko}괘({HEX[n-1][len(ko):]})", f"{n}번째 괘", f"Hexagram {n},"]
               + ([f"{ko}괘"] if sum(h.startswith(ko) for h in HEX) == 1 else []))


def shared_edges(g):
    for name, author, _, _ in rows("works.tsv"):
        g.edge(author, "WROTE", f"『{name}』")
    for n in range(1, 31):
        g.edge(chapter_name(HEX_CHAPTER[n]), "READS", hex_name(n))


def mentioned(node, d, text):
    """본문에 영어 이름이나 한자가 나오는지 본다. 책이 영문이므로 한글 별칭은 건너뛴다."""
    for a in d["aliases"]:
        a = plain(a)
        if re.search(r"[가-힣]", a):
            continue
        if re.search(r"[A-Za-z]", a):
            if re.search(r"(?<![A-Za-z])" + re.escape(a), text, flags=0 if a[0].isupper() else re.I):
                return True
        elif len(a) >= 2 and a in text:
            return True
    return False


def build_before(chapters, notes):
    """찾아보기 그래프: 무엇이 몇 장에 나오는지, 몇 장이 어느 저작을 인용하는지만 안다."""
    g = Graph()
    base_nodes(g)
    shared_edges(g)
    for name, _, _, keys in rows("works.tsv"):
        by = {}
        for k in split(keys, ","):
            by.setdefault(notes[k], []).append(k)
        for no, ks in by.items():
            g.edge(chapter_name(no), "CITES", f"『{name}』", note_keys=ks)
    for no, part in chapters.items():
        text = " ".join(part.values())
        for n, d in list(g.nodes.items()):
            if d["type"] in ("Thinker", "Concept", "Case") and mentioned(n, d, text):
                g.edge(chapter_name(no), "MENTIONS", n)
    return g, g.drop_isolated()


def build_after(chapters, notes, label, book):
    """사유 그래프: MENTIONS 와 CITES 를 빼고, 각주를 Passage 로 꺼내고, 개념 사이의 관계를 더한다."""
    g = Graph()
    base_nodes(g)
    shared_edges(g)
    rejected = []
    pname = {}
    for k, no in notes.items():
        pname[k] = f"각주 {no}:{k}" if no < 30 else f"각주 후기:{k}"
        g.node(pname[k], "Passage", gist=label.get(k, ""), key=k)
        g.edge(chapter_name(no), "HAS_NOTE", pname[k], chapter=no)
    for name, _, _, keys in rows("works.tsv"):
        for k in split(keys, ","):
            g.edge(pname[k], "FROM_WORK", f"『{name}』", chapter=notes[k])
    for r in rows("concepts.tsv"):
        name, holders, _, keys, hexes = (r + [""] * 5)[:5]
        ks = split(keys, ",")
        for h in split(holders, ";"):
            g.edge(h, "HOLDS", name, note_keys=ks)
        for k in ks:
            g.edge(name, "GROUNDED_IN", pname[k], chapter=notes[k])
        for n in split(hexes, ","):
            g.edge(name, "EXPRESSED_IN", hex_name(int(n)), chapter=HEX_CHAPTER[int(n)])
    for name, _, keys in ((r + [""] * 3)[:3] for r in rows("cases.tsv")):
        for k in split(keys, ","):
            g.edge(name, "GROUNDED_IN", pname[k], chapter=notes[k])
    for h, r, t, why, quote in rows("edges.tsv"):
        at = locate(quote, chapters)
        if at is None:
            rejected.append((h, r, t, quote))
            continue
        g.edge(h, r, t, why=why, quote=quote, chapter=at[0], voice=at[1])
    for q, about, quote in rows("questions.tsv"):
        at = locate(quote, chapters)
        if at is None:
            rejected.append((q, "ASKS", about, quote))
            continue
        g.node(q, "Question", quote=quote, chapter=at[0])
        g.edge(chapter_name(at[0]), "ASKS", q, chapter=at[0], quote=quote, voice=at[1])
        for a in split(about, ";"):
            g.edge(q, "ABOUT", a, chapter=at[0])
    add_changes(g, book, notes, pname)
    for h, r, t, why, quote in rows("thinker_edges.tsv"):
        at = locate(quote, chapters)
        if at is None:
            rejected.append((h, r, t, quote))
            continue
        g.edge(h, r, t, why=why, quote=quote, chapter=at[0], voice=at[1])
    for h, r, t, why, page in rows("wiki_facts.tsv"):
        g.edge(h, r, t, why=why, voice="위키백과", wiki=page)
    return g, g.drop_isolated(), rejected


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", type=Path, required=True, help="원고 저장소 폴더(en/, citations.md 가 있는 곳)")
    a = ap.parse_args()
    chapters, notes = read_book(a.book)
    label = ledger(a.book)
    before, gone_b = build_before(chapters, notes)
    after, gone_a, rejected = build_after(chapters, notes, label, a.book)
    before.save(DATA / "graph_before.json")
    after.save(DATA / "graph_after.json")

    book_chars = sum(len(t) for p in chapters.values() for t in p.values())
    quoted = sum(len(e.get("quote", "")) for e in after.edges) + sum(len(d.get("en", "")) + len(d.get("gist", "")) for d in after.nodes.values() if d["type"] == "Text")
    report = {
        "각주": len(notes), "요지가 빈 각주": [k for k in notes if not label.get(k)],
        "저작에 잇지 못한 각주": sorted(k for k in notes if k not in {x for *_, ks in rows("works.tsv") for x in split(ks, ",")}),
        "버린 관계(원고에 인용이 없음)": rejected,
        "저장소에 담긴 원문 글자 비율": f"{quoted}/{book_chars} = {quoted / book_chars:.1%}",
        "가장 긴 인용(단어)": max(len(e["quote"].split()) for e in after.edges if e.get("quote")),
        "괘별 경문": dict(sorted(Counter(int(n.split(".")[0]) for n, d in after.nodes.items() if d["type"] == "Text").items())),
        "관계의 목소리": Counter(e["voice"] for e in after.edges if e.get("voice") and e["r"] != "ASKS"),
        "before": {"nodes": Counter(d["type"] for d in before.nodes.values()), "edges": Counter(e["r"] for e in before.edges), "빠진 노드": gone_b},
        "after": {"nodes": Counter(d["type"] for d in after.nodes.values()), "edges": Counter(e["r"] for e in after.edges), "빠진 노드": gone_a},
    }
    (DATA / "build_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
