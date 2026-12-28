"""확인 문항을 바꾸기 전과 후의 에이전트에 넣고 결과를 남긴다.

  python run_checks.py            # LLM 없이: output/checks_result.csv
  python run_checks.py --llm      # Claude 가 답을 쓴다: output/checks_result_claude.csv
"""
import csv
import sys
from pathlib import Path

from agent import NO_EVIDENCE, ask, check_key, has_key

ROOT = Path(__file__).parent


def reached(r, want):
    """기대 노드 가운데 답이 실제로 닿은 것의 수. 판정이 아니라 읽을 때 참고할 숫자다."""
    if not want:
        return "답하지 않음" if r["answer"].startswith(NO_EVIDENCE) else "답함"
    got = set(r["path"]) if r["intent"] == "where" else {x for e in r["triples"] for x in (e["h"], e["t"])}
    extra = f", 기대 밖 {len(got - set(want))}개" if r["intent"] == "where" and got - set(want) else ""
    return f"{sum(w in got for w in want)}/{len(want)}{extra}"


LLM = "--llm" in sys.argv
if LLM:
    print(check_key())
    if not has_key():
        raise SystemExit(1)
rows, wrote = [], 0
for c in csv.DictReader((ROOT / "data/checks.csv").open(encoding="utf-8")):
    want = [x for x in c["기대 노드(;)"].split(";") if x]
    out = {"id": c["id"], "문항": c["문항"], "기대 결과": c["기대 결과"]}
    for name, ko in (("before", "전"), ("after", "후")):
        r = ask(c["문항"], name, LLM)
        wrote += r["writer"] == "LLM"
        if r["notice"]:
            print("  알림:", r["notice"])
        out |= {f"{ko} 답": r["answer"], f"{ko} 닿은 기대 노드": reached(r, want), f"{ko} 답을 쓴 쪽": r["writer"], f"{ko} 경로": " / ".join(r["trace"])}
    rows.append(out)
    print(f"\n[{c['id']}] {c['문항']}\n  기대: {c['기대 결과']}")
    for ko in ("전", "후"):
        print(f"  {ko} ({out[f'{ko} 닿은 기대 노드']}): {out[f'{ko} 답']}")
with (ROOT / f"output/checks_result{'_claude' if LLM else ''}.csv").open("w", encoding="utf-8-sig", newline="") as f:
    w = csv.DictWriter(f, rows[0].keys())
    w.writeheader()
    w.writerows(rows)
if LLM:
    print(f"\nClaude가 쓴 답 {wrote}건, 나머지는 근거가 없어 부르지 않았거나 근거를 그대로 옮긴 답입니다.")
