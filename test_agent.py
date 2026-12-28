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


def test_every_place_of_the_64_hexagrams_has_commentary():
    app = build_agent("full")
    hexes = [n for n, d in app.store.nodes.items() if d["type"] == "Hexagram"]
    assert len(hexes) == 64
    for h in hexes:
        for place in ("괘사", "대상전", "초효", "이효", "삼효", "사효", "오효", "상효"):
            r = app.invoke({"question": f"{h} {place}에 대한 정이의 주석은?"})
            assert r["intent"] == "comment" and r["triples"][0]["t"] == f"{h} {place}", (h, place, r["trace"])


def test_line_names_are_understood():
    r = run("항괘(恒) 구삼을 정이와 주희는 어떻게 풀이했나?", "full")
    assert r["triples"][0]["t"].endswith("삼효") and len(r["triples"]) == 3


def test_reply_text_reads_blocks():
    from agent import reply_text
    blocks = [{"type": "thinking", "thinking": "..."}, {"type": "text", "text": "지연은 틈이다 [T1]."}]
    assert reply_text(SimpleNamespace(content=blocks)) == "지연은 틈이다 [T1]."


def test_bad_key_is_explained_without_leaking_the_error():
    class Unauthorized(Exception):
        status_code = 401
    r = run(Q, llm=FakeLLM(error=Unauthorized("sk-ant-secret")))
    assert "API 키가 올바르지 않습니다" in r["notice"] and "secret" not in str(r)
