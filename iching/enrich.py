"""우리말 풀이, 두 주석의 요지, 십익의 나머지, 1권과의 연결을 더해 독자용 자료와 2권 집필 노트를 만든다.

  python iching/enrich.py --src ../src --book ../wisest-investor
"""
import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import build_graph as bg          # noqa: E402
from build_iching import LINES, clean, norm, raw   # noqa: E402

DATA, ROOT = HERE.parent / "data", HERE.parent
PLACES = ["괘사", "대상전", *LINES]
COMMON = {norm(x) for x in ("利有攸往", "利涉大川", "利見大人", "不利有攸往", "元亨利貞", "貞吉悔亡", "无不利", "君子有終", "吉无不利", "吉无咎", "貞吉无咎")}


FORMULA = "利貞吉凶亨元无咎有攸往涉大川勿用征悔亡厲吝如小人君子不"


def tsv(name):
    return [l.split("\t") for l in (HERE / name).read_text(encoding="utf-8").splitlines() if l.strip()]


def author_ko(book, hexes):
    """1권 한국어판 각주에서 저자의 번역을 가져온다."""
    names = [("단전", "단전"), ("대상전", "대상전"), ("괘사", "괘사"), ("용구", "용구"), ("초[구육]", "초효"), ("[구육]이", "이효"),
             ("[구육]삼", "삼효"), ("[구육]사", "사효"), ("[구육]오", "오효"), ("상[구육]", "상효")]
    lab, out = re.compile("|".join(k for k, _ in names)), {}
    for f in sorted((book / "ko").glob("*.md")):
        for k, t in re.findall(r"^\[\^([^\]]+)\]: (.*)$", f.read_text(encoding="utf-8").replace("\r", ""), flags=re.M):
            if k not in bg.KEY_HEX:
                continue
            n, t = bg.KEY_HEX[k], t.replace("*", "").replace("“", '"').replace("”", '"')
            ms = [*lab.finditer(t)]
            for m, x in zip(ms, [*ms[1:], None]):
                seg = t[m.end():x.start() if x else None]
                q = re.search(r'"([^"]+?)\s*\(([\u3400-\u9fff][^)]*)\)\.?"', seg)
                if q:
                    place = next(v for p, v in names if re.fullmatch(p, m[0]))
                    ref, a = norm(hexes[n - 1]["text"].get(place, "")), norm(q[2])
                    whole = len(a) >= 0.75 * (len(ref) - 2)
                    if a[:4] and a[:4] in ref:
                        out[(n, place)] = (q[1], whole)
    return out


def wings(src, h, blocks):
    """서괘전, 잡괘전, 그리고 이 괘의 효사를 풀이한 계사전 대목."""
    name, out = h["hanja"], {}
    seq = clean(raw(src, "KR1a0001", 68))
    seq = re.sub(r"^.*?(?=有天地)", "", seq, count=1)
    hit = re.search(r"[^。]*受之以《" + name.replace("无", "[无無]").replace("恒", "[恒恆]") + r"》[^受]*?(?=[^。]*受之|$)", seq)
    if hit:
        out["서괘전"] = re.sub("[《》]", "", hit[0])[:220]
    mixed = clean(raw(src, "KR1a0001", 69))
    s = next((x for x in re.split("(?<=。)", mixed) if re.search("《" + name.replace("恒", "[恒恆]") + "》", x)), None)
    if s:
        out["잡괘전"] = re.sub("[《》]", "", s)
    lines = [norm(re.sub(r"^.{2}[：、，]", "", t)) for k, t in h["text"].items() if k in LINES]
    for b in blocks:
        k = norm(b)
        # 효사 전체가 짧게 인용되었거나, 점사를 뺀 다섯 글자가 이어서 겹치면 그 효의 풀이로 본다
        if any(l == "亢龍有悔" and l in k or any(l[i:i + 5] in k and len(re.sub(f"[{FORMULA}]", "", l[i:i + 5])) >= 3
                                               for i in range(max(0, len(l) - 4))) for l in lines):
            out["계사전"] = (out.get("계사전", "") + re.sub("[《》]", "", b))[:700]
    return out


def shared(hexes):
    """서로 다른 괘에 되풀이되는 네 글자 이상의 말. 흔한 점사는 뺀다."""
    where = defaultdict(set)
    for h in hexes:
        for k in ("괘사", *LINES):
            t = norm(re.sub(r"^.{2}[：、，]", "", h["text"][k]) if k != "괘사" else h["text"][k][len(h["hanja"]):])
            for i in range(len(t) - 3):
                where[t[i:i + 4]].add((h["n"], k))
    pairs = {}
    for g, at in where.items():
        ns = {n for n, _ in at}
        if 2 <= len(ns) <= 3 and not any(g in c or c[:4] == g for c in COMMON):
            for a in at:
                for b in at:
                    if a[0] < b[0]:
                        pairs.setdefault((a, b), []).append(g)
    out = defaultdict(list)
    for (a, b), gs in pairs.items():
        text = gs[0] + "".join(y[-1] for x, y in zip(gs, gs[1:]) if x[1:] == y[:3])
        if len(re.sub(f"[{FORMULA}]", "", text)) < 2:       # 점사만 겹치는 것은 실마리가 아니다
            continue
        out[a[0]].append({"n": b[0], "place": b[1], "mine": a[1], "words": text})
        out[b[0]].append({"n": a[0], "place": a[1], "mine": b[1], "words": text})
    return out


def book_links(graph):
    """1권의 어떤 생각이 이 괘에서 나왔고, 그 생각이 무엇과 이어지는가."""
    inv = {f"각주 {no}:{k}": bg.KEY_HEX[k] for k in bg.KEY_HEX for no in range(1, 30)}
    by = defaultdict(dict)
    holds = {e["t"] for e in graph["edges"] if e["r"] == "HOLDS" and e["h"] == "주역"}
    for e in graph["edges"]:
        n = None
        if e["r"] == "EXPRESSED_IN":
            n = int(e["t"].split(".")[0])
        elif e["r"] == "GROUNDED_IN" and e["t"] in inv and e["h"] in holds:
            n = inv[e["t"]]
        if n:
            by[n].setdefault(e["h"], [])
            if e["h"] == "끝나지 않는 끝":
                by[64].setdefault(e["h"], [])
    for n, ideas in by.items():
        for c in ideas:
            ideas[c] = [{"to": e["t"] if e["h"] == c else e["h"], "r": e["r"], "why": e["why"], "ch": e["chapter"], "voice": e["voice"]}
                        for e in graph["edges"] if c in (e["h"], e["t"]) and e.get("why") and e["r"] in ("RESONATES_WITH", "CONTRASTS_WITH", "DEVELOPS", "ILLUMINATES")]
    return by


def questions(graph):
    out = defaultdict(list)
    for e in graph["edges"]:
        if e["r"] == "ASKS" and 14 <= e["chapter"] <= 28:
            out[e["chapter"]].append(e["t"])
    return out


def dossier(h, hexes):
    """2권 집필 노트 한 장. 채울 자리는 비워 둔다."""
    name = lambda n: f"{n}. {hexes[n - 1]['ko']}괘({hexes[n - 1]['hanja']})"
    o = [f"# {name(h['n'])}", "", f"위 {h['upper']['img']}({h['upper']['hanja']}), 아래 {h['lower']['img']}({h['lower']['hanja']}) · "
         f"뒤집은 괘 {name(h['inv'])} · 음양이 반대인 괘 {name(h['opp'])}", "", "## 경문", ""]
    for k in h["text"]:
        ko = h["ko_text"].get(k)
        o.append(f"- **{k}** {h['text'][k]}" + (f"  \n  {ko['t']} ({'1권 저자 번역' if ko['by'] == '저자' else '초벌 풀이'})" if ko else ""))
    o += ["", "## 두 주석의 갈래", "", f"- **정이:** {h['gist']['정이']}.", f"- **주희:** {h['gist']['주희']}.", ""]
    if h["shared"]:
        o += ["## 다른 괘와 겹치는 말", ""] + [f"- {x['mine']} “{x['words']}” ↔ {name(x['n'])} {x['place']}" + (" (1권에서 읽은 괘)" if x["n"] <= 30 else "") for x in h["shared"]] + [""]
    if h["ideas"]:
        o += ["## 1권에서 이미 닿은 생각", ""] + [f"- {c}" + "".join(f"\n  - {l['to']}: {l['why']} ({l['ch']}장)" for l in ls) for c, ls in h["ideas"].items()] + [""]
    o += ["## 집필할 자리", "", "- 버핏 회장의 첫마디:", "- 함께 읽을 철학자와 개념:", "- 비출 투자 장면과 출처:", "- 책이 남길 물음:", "",
          "## 주석 원문", ""]
    for who in ("정이", "주희"):
        o += [f"### {who}", ""] + [f"- **{k}** {v}" for k, v in h["notes"][who].items()] + [""]
    return "\n".join(o)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", type=Path, required=True)
    ap.add_argument("--book", type=Path, required=True)
    a = ap.parse_args()
    hexes = json.loads((DATA / "iching64.json").read_text(encoding="utf-8"))
    graph = json.loads((DATA / "graph_after.json").read_text(encoding="utf-8"))
    draft = {(int(n), p): t for n, p, t in tsv("ko_upper.tsv")}
    for r in tsv("ko_lower.tsv"):
        draft |= {(int(r[0]), p): t for p, t in zip(PLACES, r[1:])}
    mine, gist = author_ko(a.book, hexes), {int(n): (c, z) for n, c, z in tsv("gist.tsv")}
    blocks = [clean(b) for f in (65, 66) for b in re.split(r"\n\s*\n", raw(a.src, "KR1a0001", f)) if "子曰" in clean(b)]
    lines, twin, ideas, ask = {h["lines"]: h["n"] for h in hexes}, shared(hexes), book_links(graph), questions(graph)
    flip = str.maketrans("01", "10")
    for h in hexes:
        n = h["n"]
        h["notes"] = {w: {k: v for k, v in x.items() if k != "?"} for w, x in h["notes"].items()}
        h["ko_text"] = {}
        for k in h["text"]:
            m = mine.get((n, k))
            if m and (m[1] or (n, k) not in draft):
                h["ko_text"][k] = {"t": m[0], "by": "저자", **({} if m[1] else {"part": True})}
            elif (n, k) in draft:
                h["ko_text"][k] = {"t": draft[(n, k)], "by": "초벌"}
        h["gist"] = {"정이": gist[n][0], "주희": gist[n][1]}
        h["wings"] = wings(a.src, h, blocks)
        h["inv"], h["opp"] = lines[h["lines"][::-1]], lines[h["lines"].translate(flip)]
        h["shared"], h["ideas"] = twin.get(n, []), ideas.get(n, {})
        h["chapter"] = 14 + (n - 1) // 2 if n <= 30 else None
        h["ask"] = ask.get(h["chapter"], [])
    (ROOT / "reader").mkdir(exist_ok=True)
    from tuan import load
    for h in hexes:
        h["tuan"] = load()[h["n"]]
    (ROOT / "reader/iching.json").write_text("[\n" + ",\n".join(json.dumps(h, ensure_ascii=False, separators=(",", ":")) for h in hexes) + "\n]", encoding="utf-8")
    out = ROOT / "vol2"
    out.mkdir(exist_ok=True)
    for h in hexes[30:]:
        (out / f"{h['n']}_{h['ko']}괘.md").write_text(dossier(h, hexes), encoding="utf-8")
    want = [(h["n"], k) for h in hexes for k in PLACES]
    print("우리말 풀이", sum(k in hexes[n - 1]["ko_text"] for n, k in want), "/", len(want), "저자", sum(v["by"] == "저자" for h in hexes for v in h["ko_text"].values()),
          "빈 곳", [(n, k) for n, k in want if k not in hexes[n - 1]["ko_text"]])
    print("저자 번역이 일부만 있는 곳", [(h["n"], k) for h in hexes for k, v in h["ko_text"].items() if v.get("part")])
    print({w: sum(w in h["wings"] for h in hexes) for w in ("서괘전", "잡괘전", "계사전")}, "잡괘 없음", [h["n"] for h in hexes if "잡괘전" not in h["wings"]], "서괘 없음", [h["n"] for h in hexes if "서괘전" not in h["wings"]])
    print("겹치는 말", [(h["n"], x["n"], x["words"]) for h in hexes for x in h["shared"] if h["n"] < x["n"]])
    print("1권 생각이 닿은 괘", {h["n"]: list(h["ideas"]) for h in hexes if h["ideas"]})


if __name__ == "__main__":
    main()
