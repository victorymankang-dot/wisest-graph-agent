"""데모 화면:  streamlit run app.py"""
import streamlit as st

from agent import CLAUDE_MODEL, STARTERS, ask, get_agent, has_key
from graph_store import KO, LINEAGE
from visualize import EDGE, NODE, network_html

st.set_page_config(page_title="서재의 길잡이", page_icon="📖", layout="wide")
st.markdown("""<style>
.block-container{padding-top:2.2rem;max-width:1320px}
.walk{font-size:1.15rem;line-height:2.3;margin:.2rem 0 1rem}
.walk span{border:1px solid #C9A227;background:#FBF6E6;color:#22262B;padding:.25rem .7rem;border-radius:4px;white-space:nowrap}
.walk em{font-style:normal;color:#6B7078;font-size:.85rem;margin:0 .35rem}
.key{font-size:.82rem;color:#5A6068}.key i{display:inline-block;width:10px;height:10px;border-radius:50%;margin:0 4px 0 12px}
.key b{display:inline-block;width:18px;height:4px;margin:0 4px 2px 12px}
</style>""", unsafe_allow_html=True)

S = st.session_state
S.setdefault("log", [])
S.setdefault("ask", None)

with st.sidebar:
    st.header("설정")
    graph = st.radio("그래프", ["full", "after", "before"], format_func={"full": "64괘 확장 (정이·주희 주석)", "after": "사유 그래프 (바꾼 뒤)", "before": "찾아보기 그래프 (바꾸기 전)"}.get)
    typed_key = None if has_key() else (st.text_input("Claude 콘솔 API 키", type="password", placeholder="sk-ant-...",
                                                      help="저장하지 않고 이 프로그램이 켜져 있는 동안만 씁니다. .env 파일에 적어 두면 묻지 않습니다.").strip() or None)
    ready = has_key() or bool(typed_key)
    use_llm = st.toggle("Claude로 답 쓰기", value=ready, disabled=not ready, key=f"llm_{ready}",
                        help=f"{CLAUDE_MODEL} 모델이 조회한 근거를 문장으로 엮습니다. 끄면 근거를 그대로 보여 줍니다.")
    if S.log:
        st.header("걸어온 길")
        for i, r in enumerate(S.log, 1):
            st.write(f"{i}. {r['question']}")
        if st.button("처음부터 다시"):
            S.log = []
            st.rerun()
    st.caption("책: David Seungman Kang, The Wisest Investor Asks AI, 2판(2026). "
               "가상 대화이며 워런 버핏, 버크셔 해서웨이와 무관합니다. 책 속 Claude 답변은 AI가 쓴 해석입니다.")

st.title("서재의 길잡이")
st.write("버핏의 한마디에서 베르그송과 스피노자, 주역과 장자의 원전까지, 책 속 생각이 이어진 길을 따라 걷습니다.")


def go(text):
    S.ask = text


with st.form("q", clear_on_submit=True, border=False):
    a, b = st.columns([6, 1], vertical_alignment="bottom")
    typed = a.text_input("무엇이 궁금한가요?", placeholder="예: 베르그송의 지연은 버핏의 어떤 투자 태도와 이어지나?")
    if b.form_submit_button("묻기", type="primary", width="stretch") and typed.strip():
        go(typed.strip())

if S.ask:
    been = [n for r in S.log for n in [*r["seeds"], *r["path"]]]
    S.log.append({**ask(S.ask, graph, use_llm, been, typed_key), "graph": graph})
    S.ask = None
    st.rerun()

if not S.log:
    st.subheader("이렇게 시작해 보세요")
    for i, x in enumerate(STARTERS):
        st.button(x, key=f"s{i}", on_click=go, args=(x,))
    st.stop()

r = S.log[-1]
store = get_agent(r["graph"]).store
st.subheader(r["question"])
if len(r["path"]) > 1 and r["intent"] != "where":
    rel = {frozenset((e["h"], e["t"])): e["r"] for e in r["triples"]}
    steps = "".join((f"<em>{EDGE.get(rel.get(frozenset((r['path'][i-1], n))), ('', KO.get(rel.get(frozenset((r['path'][i-1], n))), '')))[1]} →</em>" if i else "")
                    + f"<span>{n}</span>" for i, n in enumerate(r["path"]))
    st.markdown(f'<div class="walk">{steps}</div>', unsafe_allow_html=True)

left, right = st.columns([5, 6], gap="large")
with left:
    text = r["answer"]
    if len(r["path"]) > 1 and text.startswith(" → ".join(r["path"])):
        text = text[len(" → ".join(r["path"])):].strip()      # 길은 위에 그렸으므로 되풀이하지 않는다
    if r.get("notice"):
        st.warning(f"{r['notice']} 조회한 근거를 그대로 보여 드립니다.")
    st.markdown(text.replace("딛고 선 각주\n", "**딛고 선 각주**\n\n"))
    if r["reflect"]:
        st.info(f"**책이 남긴 물음**\n\n{r['reflect']}")
    if r["next_questions"]:
        st.markdown("**이어서 걸어 볼 길**")
        for i, x in enumerate(r["next_questions"]):
            st.button(x, key=f"n{len(S.log)}_{i}", on_click=go, args=(x,))
with right:
    if r["triples"]:
        shown = r["triples"][:40]
        st.iframe(network_html(store, shown, [n for n in r["seeds"]], "470px"), height=480)
        kinds = dict.fromkeys(store.kind(x) for e in shown for x in (e["h"], e["t"]))
        rels = dict.fromkeys("LINEAGE" if e["r"] in LINEAGE else e["r"] for e in shown if e["r"] in EDGE or e["r"] in LINEAGE)
        st.markdown('<div class="key">' + "".join(f'<i style="background:{NODE[k][0]}"></i>{NODE[k][1]}' for k in kinds)
                    + "".join(f'<b style="background:{EDGE[k][0]}"></b>{EDGE[k][1]}' for k in rels) + "</div>", unsafe_allow_html=True)
    else:
        st.write("조회한 삼중항이 없습니다.")

if r["triples"]:
    st.markdown(f"**조회한 삼중항 {len(r['triples'])}개**")
    st.dataframe([{"번호": f"T{i}", "머리": e["h"], "관계": e["r"],
                   "꼬리": store.nodes[e["t"]].get("gist") or e["t"],
                   "장": "" if e.get("chapter") is None else "후기" if e["chapter"] == 30 else str(e["chapter"]),
                   "누구의 말": e.get("voice", ""), "근거 인용(2판)": e.get("quote") or store.nodes[e["t"]].get("ko") or store.nodes[e["t"]].get("en", "")}
                  for i, e in enumerate(r["triples"], 1)], hide_index=True, width="stretch")
with st.expander("에이전트가 지나온 단계"):
    st.code("\n".join(r["trace"]), language=None)
    st.caption(f"답을 쓴 쪽: {r['writer']}")
