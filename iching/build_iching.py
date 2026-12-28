"""64괘 경문, 공자의 십익, 정이와 주희의 주석을 한 자리에 맞춰 data/iching64.json 을 만든다.

  python iching/build_iching.py --src ../src        # src 에는 kanripo 의 KR1a0001, KR1a0016, KR1a0032 원문
원문을 짓거나 고치지 않는다. 주석은 바로 앞에 놓인 경문의 글자를 기준 경문과 정렬해 자리를 정한다.
"""
import argparse
import difflib
import json
import re
from collections import Counter
from pathlib import Path

DATA = Path(__file__).parent.parent / "data"
HAN = r"\u3400-\u9fff\U00020000-\U0003ffff\uf900-\ufaff"
LINES = ["초효", "이효", "삼효", "사효", "오효", "상효"]
VAR = str.maketrans("無隂陰羣徳㫁恒强脩説兌逺来従歴嵗飬乗吕啇㓜冝為於説衆",
                    "无陰陰群德斷恆強修說兑遠來從歷歲養乘呂商幼宜爲于說眾")
VAR.update({ord(a): b for a, b in [("爲", "為"), ("于", "於"), ("兌", "兑"), ("説", "說"), ("即", "即"), ("旣", "既"), ("恆", "恒"), ("彊", "強"), ("强", "強"), ("祇", "祗"), ("衹", "祗"), ("袛", "祗")]})


def norm(s):
    return "".join(c for c in s.translate(VAR).translate(VAR) if re.match(f"[{HAN}]", c))


def raw(src, kr, n):
    t = (src / kr / f"{n:03d}.txt").read_text(encoding="utf-8")
    t = re.sub(r"&KR\d+;", "〓", t)          # 전산본에 글자가 없는 자리
    return "\n".join(l for l in re.sub(r"<pb:[^>]*>", "", t).replace("¶", "").split("\n") if not l.startswith(("#", "**")))


def clean(s):
    return re.sub(r"\s+", "", s)


def base(src, n):
    """기준 경문. 괘사, 효사, 단전, 대상전, 소상전, 문언전을 순서대로 돌려준다."""
    t = clean(raw(src, "KR1a0001", n))
    t = re.sub(r"^.*?[下][^上]{1,2}上", "", t, count=1)
    mark = re.compile(r"(?=(?:《彖》曰|《象》曰|《文言》曰)|(?<![曰「])(?:初[九六]|[九六][二三四五]|上[九六]|用[九六])[：、，])")
    out, line, great = [], None, False
    for part in [p for p in mark.split(t) if p]:
        m = re.match(r"(初|上|用)[九六]|[九六](二|三|四|五)", part)
        if part.startswith("《彖》"):
            out.append(["단전", part])
        elif part.startswith("《文言》") or (out and out[-1][0] == "문언전"):
            if part.startswith("《文言》"):
                out.append(["문언전", part])
            else:
                out[-1][1] += part
        elif part.startswith("《象》"):
            if not great:
                out.append(["대상전", part])
                great = True
            else:
                out.append([f"{line} 소상전", part])
        elif m:
            line = {"初": "초효", "上": "상효", "用": "용구" if part[1] == "九" else "용육"}.get(m[1]) or LINES["　二三四五".index(m[2])]
            out.append([line, part])
        else:
            out.append(["괘사", part])
    if n == 1:      # 건괘만 소상전이 한데 모여 있어 효마다 나눈다
        i = next(i for i, x in enumerate(out) if x[0] == "대상전")
        cut = re.split(r"(?=「潛龍勿用」|「見龍在田」|「終日乾乾」|「或躍在淵」|「飛龍在天」|「亢龍有悔」|「用九」)", out[i][1])
        assert len(cut) == 8, len(cut)
        out[i:i + 1] = [["대상전", cut[0]]] + [[f"{k} 소상전", c] for k, c in zip([*LINES, "용구"], cut[1:])]
    return out


HEAD = re.compile(r"\((..?)下/?(..?)上\)")


def commentary(src, kr):
    """주석서를 (경문 조각 | 주석 조각)의 흐름으로 바꾸고 괘마다 나눈다."""
    flow = []
    for j in (1, 2, 3, 4):
        t = raw(src, kr, j)
        if kr == "KR1a0016":        # 정이: 들여 쓴 줄이 주석
            for l in t.split("\n"):
                h = HEAD.search(l)
                if h:
                    flow.append(("head", h[1] + h[2]))
                    l = l[h.end():]
                if l.strip("　 "):
                    flow.append(("note" if l.startswith("　") else "text", l.strip("　 ")))
        else:                       # 주희: 괄호 안이 주석
            for m in re.finditer(r"\(([^)]*)\)|([^()]+)", t):
                if m[1] is not None:
                    h = HEAD.fullmatch(m[0].replace("\n", ""))
                    flow.append(("head", h[1] + h[2]) if h else ("note", m[1].replace("/", "")))
                elif clean(m[2]).strip("○　"):
                    flow.append(("text", clean(m[2]).replace("○", "")))
    hexes, cur = [], None
    for kind, s in flow:
        if kind == "head":
            cur = [s]
            hexes.append(cur)
        elif cur is not None:
            cur.append((kind, s))
    return hexes


def attach(passages, items):
    """주석마다 바로 앞 경문이 기준 경문의 어느 자리인지 글자 정렬로 찾는다."""
    ref, owner = "", []
    for i, (_, t) in enumerate(passages):
        k = norm(t)
        ref += k
        owner += [i] * len(k)
    text, ends = "", []
    for kind, s in items:
        if kind == "text":
            text += norm(s)
        else:
            ends.append((len(text), s))
    where = {}
    for a, b, size in difflib.SequenceMatcher(None, text, ref, autojunk=False).get_matching_blocks():
        for k in range(size):
            where[a + k] = owner[b + k]
    notes, matched = {}, len(where)
    for end, s in ends:
        at = next((where[k] for k in range(end - 1, max(-1, end - 8), -1) if k in where), None)
        key = "총론" if end == 0 or at is None and end < 3 else passages[at][0] if at is not None else "?"
        notes[key] = notes.get(key, "") + clean(s)
    return notes, matched / max(1, len(ref))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", type=Path, required=True)
    src = ap.parse_args().src
    info = {h["n"]: h for h in json.loads((DATA / "hexagrams.json").read_text(encoding="utf-8"))}
    books = {"정이": commentary(src, "KR1a0016"), "주희": commentary(src, "KR1a0032")}
    out, report = [], {}
    for who, hs in books.items():
        report[who] = {"괘 머리": len(hs)}
    for n in range(1, 65):
        p = base(src, n)
        h = {"n": n, "ko": info[n]["ko"], "hanja": info[n]["hanja"], "pinyin": info[n]["pinyin"], "lines": info[n]["lines"],
             "upper": info[n]["upper"], "lower": info[n]["lower"], "text": {k: re.sub(r"[《》]", "", t) for k, t in p}, "notes": {}}
        for who, hs in books.items():
            if len(hs) == 64:
                h["notes"][who], cover = attach(p, hs[n - 1][1:])
                report[who].setdefault("경문 일치율이 낮은 괘", {})
                if cover < 0.93:
                    report[who]["경문 일치율이 낮은 괘"][n] = round(cover, 2)
        out.append(h)
    (DATA / "iching64.json").write_text(json.dumps(out, ensure_ascii=False, indent=0), encoding="utf-8")
    want = Counter(k for h in out for k in h["text"])
    report["경문 자리"] = dict(want)
    for who in books:
        report[who]["자리별 주석"] = dict(Counter(k for h in out for k in h["notes"].get(who, {})))
        report[who]["글자"] = sum(len(v) for h in out for v in h["notes"].get(who, {}).values())
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return out


if __name__ == "__main__":
    main()
