"""단전 한글·영문 번역(tuan.txt)을 reader/iching.json에 넣는다.

{ } 로 묶은 구절은 『버핏의 서재』 / The Wisest Investor Asks AI에 실린 저자 번역이다.
책 원고 폴더를 인자로 주면 그 구절이 원고와 글자까지 같은지 확인한다.
    python iching/tuan.py [책 원고 폴더]
"""
import glob
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load():
    rows = (ROOT / "iching/tuan.txt").read_text(encoding="utf-8").strip().split("\n")
    assert len(rows) == 64 * 3, len(rows)
    out = {}
    for i in range(0, len(rows), 3):
        n, ko, en = int(rows[i]), rows[i + 1], rows[i + 2]
        assert n == i // 3 + 1, n
        assert re.search("[가-힣]", ko) and not re.search("[가-힣一-鿿]", en), n
        assert not re.search("[一-鿿]", ko), n
        assert ko.count("‘") == ko.count("’") and en.count("“") == en.count("”"), n
        assert ko.count("{") == ko.count("}") == en.count("{") == en.count("}"), n
        out[n] = {"ko": ko, "en": en}
    return out


def check(book):
    flat = lambda s: re.sub(r"\s+", " ", s.replace("*", "").replace("’", "'"))
    bad = 0
    for lang in ("ko", "en"):
        src = flat(" ".join(Path(f).read_text(encoding="utf-8") for f in sorted(glob.glob(f"{book}/{lang}/*.md")))).lower()
        marks = [(n, m) for n, t in load().items() for m in re.findall(r"\{(.+?)\}", t[lang])]
        for n, m in marks:
            if flat(m).lower() not in src:
                bad += 1
                print("책과 다름", lang, n, m)
        print(lang, "저자 번역 구절", len(marks))
    return bad


if __name__ == "__main__":
    p = ROOT / "reader/iching.json"
    hexes, tuan = json.loads(p.read_text(encoding="utf-8")), load()
    for h in hexes:
        h["tuan"] = tuan[h["n"]]
    p.write_text("[\n" + ",\n".join(json.dumps(h, ensure_ascii=False, separators=(",", ":")) for h in hexes) + "\n]", encoding="utf-8")
    if len(sys.argv) > 1:
        sys.exit(check(sys.argv[1]))
