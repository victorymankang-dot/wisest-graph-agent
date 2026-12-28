"""과제판 그래프(graph_after)에 64괘 경문 전체와 공자, 정이, 주희의 주석을 더해 graph_full.json 을 만든다."""
import json
from pathlib import Path

ROOT = Path(__file__).parent.parent
g = json.loads((ROOT / "data/graph_after.json").read_text(encoding="utf-8"))
N, E = g["nodes"], g["edges"]
seen = {(e["h"], e["r"], e["t"]) for e in E}


def edge(h, r, t, **kw):
    if (h, r, t) not in seen:
        seen.add((h, r, t))
        E.append({"h": h, "r": r, "t": t, **kw})


names = {d["number"]: n for n, d in N.items() if d["type"] == "Hexagram"}
for who, al in (("정이", ["程頤", "정자", "이천"]), ("주희", ["朱熹", "주자"])):
    N[who] = {"type": "Thinker", "aliases": al}
for name, who, al in (("『이천역전』", "정이", ["伊川易傳"]), ("『주역본의』", "주희", ["周易本義"])):
    N[name] = {"type": "Work", "aliases": al, "author": who}
    edge(who, "WROTE", name)
for h in json.loads((ROOT / "reader/iching.json").read_text(encoding="utf-8")):
    hx = names[h["n"]]
    for place in ("괘사", "대상전", "초효", "이효", "삼효", "사효", "오효", "상효", "용구", "용육"):
        if place not in h["text"]:
            continue
        t, ko = f"{hx} {place}", h["ko_text"].get(place, {})
        N.setdefault(t, {"type": "Text", "aliases": [], "place": place}).update(
            gist=h["text"][place], ko=ko.get("t", ""), by={"저자": "저자 번역", "초벌": "초벌 풀이"}.get(ko.get("by"), ""))
        edge(hx, "HAS_TEXT", t)
        keys = {"괘사": ["총론", "괘사", "단전"], "대상전": ["대상전"]}.get(place, [place, f"{place} 소상전"])
        kong = h["text"].get({"괘사": "단전", "대상전": "대상전"}.get(place, f"{place} 소상전"))
        for who, text in [("공자", kong)] + [(w, " ".join(h["notes"][w][k] for k in keys if k in h["notes"][w])) for w in ("정이", "주희")]:
            if text:
                c = f"{who} · {t}"
                N[c] = {"type": "Comment", "aliases": [], "by": who, "gist": text, **({"say": h["gist"][who]} if place == "괘사" and who != "공자" else {})}
                edge(t, "EXPLAINED_BY", c, voice={"공자": "십익(전통적으로 공자)", "정이": "이천역전", "주희": "주역본의"}[who])
    for x in h["shared"]:
        if x["n"] > h["n"]:
            edge(f"{hx} {x['mine']}", "SHARES_WORDS", f"{names[x['n']]} {x['place']}", why=f"‘{x['words']}’라는 말을 함께 쓴다", voice="경문 대조")
(ROOT / "data/graph_full.json").write_text(json.dumps(g, ensure_ascii=False, indent=0), encoding="utf-8")
print("노드", len(N), "엣지", len(E), "경문", sum(d["type"] == "Text" for d in N.values()), "주석", sum(d["type"] == "Comment" for d in N.values()))
