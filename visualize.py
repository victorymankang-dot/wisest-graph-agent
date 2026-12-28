"""바꾸기 전과 후의 그래프를 같은 조건으로 그려 output/ 에 남긴다.

  python visualize.py                                  # 기본: 내재가치에서 반경 2, 노드 40개까지
  python visualize.py --center 지연 --radius 2 --max-nodes 40
"""
import argparse
import re
from collections import Counter
from pathlib import Path

import networkx as nx
from pyvis.network import Network

from graph_store import IDEA, KO, LINEAGE, GraphStore

OUT = Path(__file__).parent / "output"
NODE = {"Thinker": ("#2F5D8A", "사상가"), "Work": ("#8C6D46", "저작"), "Concept": ("#C9A227", "개념"), "Case": ("#3E7D5A", "투자 장면"),
        "Hexagram": ("#7A5C99", "괘"), "Chapter": ("#8A8F98", "장"), "Passage": ("#D9CBB0", "각주"), "Question": ("#B5533C", "책의 물음"),
        "Text": ("#B9A3CF", "경문"), "Trigram": ("#4F8FA8", "팔괘"), "Comment": ("#C2331F", "주석")}
EDGE = {"RESONATES_WITH": ("#C9A227", "공명"), "CONTRASTS_WITH": ("#B5533C", "대비"), "DEVELOPS": ("#2F5D8A", "계승과 변형"),
        "ILLUMINATES": ("#3E7D5A", "투자 장면을 비춤"), "LINEAGE": ("#7C4A2D", "사상의 계보")}
REST = "#C3C6CC"


def wrap(name, width=11):
    """긴 이름을 줄로 나눠 노드 이름끼리 덜 겹치게 한다."""
    out, row = [], ""
    for w in name.split(" "):
        if row and len(row) + len(w) >= width:
            out.append(row)
            row = w
        else:
            row = f"{row} {w}".strip()
    return "\n".join([*out, row])


def network_html(store, edges, center=(), height="560px"):
    """삼중항 목록을 끌고 확대할 수 있는 그래프로 그린다. 데모 화면도 이 함수를 쓴다."""
    net = Network(height=height, width="100%", directed=True, bgcolor="#FFFFFF", font_color="#22262B", cdn_resources="in_line")
    for n in dict.fromkeys([*center, *(x for e in edges for x in (e["h"], e["t"]))]):
        d, main = store.nodes[n], n in center
        tip = f"{NODE[d['type']][1]}: {n}" + "".join(f"\n{d[k][:160]}" for k in ("gist", "ko", "en") if d.get(k))
        net.add_node(n, label=wrap(d.get("gist", n)[:22] + "…" if d["type"] in ("Passage", "Text", "Comment") else n[:26]), title=tip,
                     color=NODE[d["type"]][0], size=26 if main else 15, borderWidth=3 if main else 1,
                     font={"size": 19 if main else 15, "face": "Noto Sans KR, Malgun Gothic, Apple SD Gothic Neo, sans-serif"})
    for e in edges:
        idea = e["r"] in IDEA
        tip = f"{e['h']} · {KO[e['r']]} · {e['t']}"
        if e.get("why"):
            tip += f"\n{e['why']}"
        if e.get("voice"):
            tip += f"\n출처: {e.get('wiki') or ('저자 후기' if e.get('chapter') == 30 else str(e.get('chapter')) + '장')} · {e['voice']}"
        net.add_edge(e["h"], e["t"], title=tip, color=EDGE.get("LINEAGE" if e["r"] in LINEAGE else e["r"], (REST,))[0], width=4 if idea else 2.5 if e["r"] in LINEAGE else 1.2)
    net.set_options("""{"layout": {"randomSeed": 7}, "interaction": {"hover": true},
      "physics": {"solver": "forceAtlas2Based", "forceAtlas2Based": {"gravitationalConstant": -90, "springLength": 120, "avoidOverlap": 0.6},
                  "stabilization": {"iterations": 400}},
      "edges": {"smooth": {"type": "continuous"}, "arrows": {"to": {"scaleFactor": 0.5}}}}""")
    html = net.generate_html(notebook=False)
    html = re.sub(r"<(link|script)[^>]*(bootstrap|cdnjs)[^>]*>(\s*</script>)?", "", html)   # 쓰지 않는 외부 파일을 뗀다
    html = html.replace("return network;", 'network.once("stabilized", () => network.fit()); return network;', 1)
    return html.replace("<center>\n<h1></h1>\n</center>", "").replace("</style>", "body{margin:0} #mynetwork{border:0!important} div.vis-tooltip{white-space:pre-line!important;font-family:sans-serif!important}</style>", 1)


def ego(store, center, radius, cap):
    """시작 노드에서 가까운 순서, 같은 거리면 연결이 많은 순서로 cap 개까지 담는다."""
    und = nx.Graph((e["h"], e["t"]) for e in store.edges)
    dist = nx.single_source_shortest_path_length(und, center, cutoff=radius)
    keep = set(sorted(dist, key=lambda n: (dist[n], -und.degree(n), n))[:cap])
    return [e for e in store.edges if e["h"] in keep and e["t"] in keep], len(dist)


def counts(before, after):
    rows = ["| 항목 | 바꾸기 전 | 바꾼 뒤 | 변화 |", "| --- | ---: | ---: | ---: |"]
    add = lambda n, a, b: rows.append(f"| {n} | {a:,} | {b:,} | {b - a:+,} |")
    add("**노드 전체**", len(before.nodes), len(after.nodes))
    kb, ka = (Counter(d["type"] for d in g.nodes.values()) for g in (before, after))
    for t in NODE:
        add(f"{NODE[t][1]} `{t}`", kb[t], ka[t])
    add("**엣지 전체**", len(before.edges), len(after.edges))
    rb, ra = (Counter(e["r"] for e in g.edges) for g in (before, after))
    for r in [*rb, *(x for x in ra if x not in rb)]:
        add(f"`{r}`", rb[r], ra[r])
    return "\n".join(rows)


def hubs(store, rels=None, top=6):
    c = Counter(x for e in store.edges if rels is None or e["r"] in rels for x in (e["h"], e["t"]))
    return ", ".join(f"{n} {k}" for n, k in c.most_common(top))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--center", default="내재가치")
    ap.add_argument("--radius", type=int, default=2)
    ap.add_argument("--max-nodes", type=int, default=40)
    a = ap.parse_args()
    OUT.mkdir(exist_ok=True)
    before, after = GraphStore("before"), GraphStore("after")
    info = {}
    for g in (before, after):
        edges, total = ego(g, a.center, a.radius, a.max_nodes)
        info[g.name] = (len({x for e in edges for x in (e["h"], e["t"])}), len(edges), sum(e["r"] in IDEA for e in edges), total)
        (OUT / f"{g.name}.html").write_text(network_html(g, edges, [a.center], "calc(100vh - 4px)"), encoding="utf-8")

    chips = "".join(f'<span><i style="background:{c}"></i>{n}</span>' for c, n in NODE.values())
    lines = "".join(f'<span><b style="background:{c}"></b>{n}</span>' for c, n in [*list(EDGE.values())[:4], (REST, "그 밖의 관계")])
    cap = lambda k: f"노드 {info[k][0]}개, 엣지 {info[k][1]}개, 그중 이유가 적힌 관계 {info[k][2]}개 (반경 안 전체 노드 {info[k][3]}개)"
    (OUT / "compare.html").write_text(f"""<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>스키마를 바꾸기 전과 후</title><style>
body{{margin:0;padding:20px 24px;font-family:"Noto Sans KR","Malgun Gothic",sans-serif;color:#22262B;background:#F6F4EF}}
h1{{font-size:22px;margin:0 0 4px}} p{{margin:0 0 10px;line-height:1.6}} h2{{font-size:17px;margin:0 0 2px}}
.g{{display:grid;grid-template-columns:1fr 1fr;gap:16px}} section{{background:#fff;border:1px solid #DDD8CC;padding:14px}}
iframe{{width:100%;height:620px;border:0}} small{{color:#5A6068;font-size:13px}} .k{{font-size:13px;margin-bottom:12px}}
.k span{{margin-right:14px;white-space:nowrap}} i{{display:inline-block;width:11px;height:11px;border-radius:50%;margin-right:5px}}
b{{display:inline-block;width:20px;height:4px;margin:0 5px 3px 0}} @media(max-width:900px){{.g{{grid-template-columns:1fr}}}}</style>
<h1>‘{a.center}’에서 바라본 같은 책, 두 그래프</h1>
<p>시작 노드 ‘{a.center}’, 반경 {a.radius}, 노드 상한 {a.max_nodes}개, 배치 시드까지 같습니다. 끌고 확대할 수 있고, 선에 마우스를 올리면 이유와 출처가 보입니다.</p>
<div class="k">{chips}</div><div class="k">{lines}</div>
<div class="g"><section><h2>바꾸기 전: 찾아보기 그래프</h2><small>{cap("before")}</small><iframe src="before.html" title="바꾸기 전"></iframe></section>
<section><h2>바꾼 뒤: 사유 그래프</h2><small>{cap("after")}</small><iframe src="after.html" title="바꾼 뒤"></iframe></section></div></html>""", encoding="utf-8")

    lineage = [e for e in after.edges if e["r"] in LINEAGE]
    (OUT / "lineage.html").write_text(network_html(after, lineage, [], "calc(100vh - 4px)"), encoding="utf-8")
    upper = [e for e in after.edges if e["r"] == "HAS_TEXT" and after.nodes[e["h"]]["canon"] == "상경"]
    texts = {e["t"] for e in upper}
    upper += [e for e in after.edges if e["r"] == "EXPRESSED_IN" and (e["t"] in texts or after.nodes[e["t"]].get("canon") == "상경")]
    upper += [e for e in after.edges if e["r"] == "NEXT" and all(after.nodes[e[x]]["canon"] == "상경" for x in "ht")]
    (OUT / "iching.html").write_text(network_html(after, upper, [], "calc(100vh - 4px)"), encoding="utf-8")

    idea = nx.Graph((e["h"], e["t"]) for e in after.edges if e["r"] in IDEA)
    comps = sorted(nx.connected_components(idea), key=len, reverse=True)
    md = "\n\n".join([
        counts(before, after),
        f"- 연결이 많은 노드(전): {hubs(before)}", f"- 연결이 많은 노드(후): {hubs(after)}",
        f"- 이유가 적힌 관계가 몰린 노드(후): {hubs(after, IDEA, 8)}",
        f"- 이유가 적힌 관계만으로 이어진 덩어리: {len(comps)}개, 가장 큰 덩어리 {len(comps[0])}개 노드(개념과 장면 {idea.number_of_nodes()}개 가운데)",
        f"- 그림 조건: 시작 {a.center}, 반경 {a.radius}, 상한 {a.max_nodes}. 전 {cap('before')} / 후 {cap('after')}"])
    (OUT / "counts.md").write_text(md, encoding="utf-8")
    print(md)


if __name__ == "__main__":
    main()
