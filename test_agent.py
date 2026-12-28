"""python -m pytest -q  (키 없이 돌아간다)"""
from types import SimpleNamespace

from agent import NO_EVIDENCE, build_agent


class FakeLLM:
    def __init__(self, text=None, error=None):
        self.text, self.error, self.calls = text, error, []

    def invoke(self, prompt):
        self.calls.append(prompt)
        if self.error:
            raise self.error
        return SimpleNamespace(content=self.text)


Q = "베르그송의 지연은 버핏의 어떤 투자 태도와 이어지나?"


def run(question, graph="after", llm=None):
    return build_agent(graph, llm).invoke({"question": question})


def test_llm_answer_with_valid_tags_is_used():
    llm = FakeLLM("지연은 판단의 자유가 머무는 틈으로 읽힌다 [T1].")
    r = run(Q, llm=llm)
    assert r["writer"] == "LLM" and "아무것도 하지 않기" in llm.calls[0]


def test_llm_answer_with_unknown_or_missing_tags_falls_back():
    for text in ("니체가 이 말을 했다 [T99].", "근거 번호 없이 쓴 답"):
        assert run(Q, llm=FakeLLM(text))["writer"] == "틀"


def test_llm_error_falls_back():
    r = run(Q, llm=FakeLLM(error=TimeoutError()))
    assert r["writer"] == "틀" and "호출 실패" in " ".join(r["trace"])


def test_no_evidence_never_calls_llm():
    llm = FakeLLM("아무 말 [T1]")
    r = run("비트겐슈타인의 언어 놀이는 이 책에서 어떻게 쓰이나?", llm=llm)
    assert r["answer"].startswith(NO_EVIDENCE) and not llm.calls and not r["triples"]


def test_radius_grows_until_a_chapter_is_reached():
    r = run("『에티카』를 인용하는 장은 어디인가?")
    assert r["radius"] == 2 and len(r["path"]) == 16


def test_wikipedia_is_kept_apart_from_the_book():
    r = run("스피노자에게 영향을 준 사람은?")
    assert [e["h"] for e in r["triples"]] == ["데카르트"] and "위키백과" in r["answer"]


def test_every_suggested_question_has_an_answer():
    app = build_agent("after")
    todo = [f"‘{n}’" for n, d in app.store.nodes.items() if d["type"] in ("Concept", "Case", "Thinker")]
    asked = set()
    for x in todo:
        for nxt in app.invoke({"question": x})["next_questions"]:
            if nxt not in asked:
                asked.add(nxt)
                assert app.invoke({"question": nxt})["triples"], nxt
    assert len(asked) > 100


def test_reply_text_reads_blocks():
    from agent import reply_text
    blocks = [{"type": "thinking", "thinking": "..."}, {"type": "text", "text": "지연은 틈이다 [T1]."}]
    assert reply_text(SimpleNamespace(content=blocks)) == "지연은 틈이다 [T1]."


def test_bad_key_is_explained_without_leaking_the_error():
    class Unauthorized(Exception):
        status_code = 401
    r = run(Q, llm=FakeLLM(error=Unauthorized("sk-ant-secret")))
    assert "API 키가 올바르지 않습니다" in r["notice"] and "secret" not in str(r)


# ── 이슈 #1 에서 찾은 오류가 되살아나지 않는지 ──

def core(r):
    return [e for e in r["triples"] if e["r"] != "GROUNDED_IN"]


def test_evidence_always_touches_the_concept_asked_about():
    app = build_agent("after")
    for n, d in app.store.nodes.items():
        if d["type"] == "Concept":
            for ask_for in ("무엇과 다른가?", "더 깊이 파고들려면?", "어떤 투자 장면과 이어지나?"):
                r = app.invoke({"question": f"‘{n}’ {ask_for}"})
                assert all({e["h"], e["t"]} & set(r["seeds"]) for e in core(r)), (n, ask_for)


def test_missing_relation_is_said_before_showing_neighbours():
    assert run("지연은 무엇과 다른가?")["answer"].startswith("무엇과 갈라지는지는 이 그래프에 없습니다")


def test_unknown_name_in_a_pair_is_reported():
    assert "‘비트겐슈타인’은 이 그래프에 없어" in run("비트겐슈타인과 스피노자의 차이는?")["answer"]
    assert not run("나비의 꿈과 생명의 약동은 어떤 길로 이어지나?")["unknown"]


def test_llm_answer_is_checked_sentence_by_sentence():
    for text in ("지연은 틈이다. 그래서 기다린다 [T1].", "니체가 그렇게 말했다 [T1].", "1999년에 나온 말이다 [T1]."):
        assert run(Q, llm=FakeLLM(text))["writer"] == "틀", text
    assert "부족하다고" in run(Q, llm=FakeLLM("근거가 부족합니다"))["notice"]


def test_llm_is_told_when_the_asked_relation_is_missing():
    llm = FakeLLM("지연은 틈이다 [T1].")
    run("지연은 무엇과 다른가?", llm=llm)
    assert "무엇과 갈라지는지" in llm.calls[0]


def test_each_name_gets_its_own_chapters():
    kant = next(x for x in run("니체와 칸트는 몇 장에 나오나?")["answer"].splitlines() if x.startswith("‘칸트’"))
    assert "8장" in kant and "26장" not in kant


def test_influence_picks_the_thinker_and_the_direction():
    assert [e["t"] for e in run("멍거는 누구에게 영향을 주었나?")["triples"]] == ["버핏"]
    assert all(e["h"] == "스피노자" for e in run("스피노자가 영향을 준 사람은?")["triples"])
    assert [e["h"] for e in run("스피노자는 누구에게서 영향을 받았나?")["triples"]] == ["데카르트"]


def test_a_request_is_not_a_contrast():
    assert run("지연을 설명해 달라")["intent"] == "explore" and run("니체랑 들뢰즈는 어떻게 달라?")["intent"] == "contrast"
