"""英文 AI 痕迹候选规则的正则定位器 + 自检 + 基线密度。

用法:
  python3 -I scan-english.py --selftest
  python3 -I scan-english.py --density file1.txt file2.txt ...   # 每千词命中数
  python3 -I scan-english.py --show N file.txt                   # 每条规则打印前 N 个命中供抽样

规则与 references/english.md 的规则（E1–E13；脚本内键名沿用蒸馏时的编号）对应。所有正则只定位字面形态，不判断语义。
改规则前先 --show 20 抽样看命中，再看频率。
"""
import re
import sys

I = re.I
RULES = {
    # 词汇层 -- 强信号 (Kobak r>=5 或 Liang/Reinhart 高倍率)
    "E1_strong_vocab": re.compile(
        r"\b(delv(?:e|es|ed|ing)|underscor(?:e|es|ed|ing)|showcas(?:ing)|intricac(?:y|ies)|intricate|"
        r"meticulous(?:ly)?|commendable|tapestry|realm|garner(?:ed|s|ing)?|surpass(?:es|ed|ing)|"
        r"comprehending|boasts?)\b", I),
    # 词汇层 -- 弱信号 (Kobak 1.5<=r<5; 单个词不构成证据)
    "E2_weak_vocab": re.compile(
        r"\b(crucial|pivotal|notably|enhanc(?:e|es|ed|ing)|fostering|leverag(?:e|es|ed|ing)|"
        r"multifaceted|nuanced|interplay|valuable|insights|highlight(?:s|ed|ing)|emphasi[sz]ing|"
        r"comprehensive|vibrant|testament|bolster(?:ed|s|ing)?|landscape)\b", I),
    # 句首连接词连用（Additionally 有 r=2.0；Moreover 在 PubMed 无超额，见测量表）
    "E3_additionally_start": re.compile(r"(?:^|[.!?]\s+)Additionally,", re.M),
    "E3b_moreover_furthermore_start": re.compile(r"(?:^|[.!?]\s+)(?:Moreover|Furthermore),", re.M),
    # 句法
    "S1_not_only_but_also": re.compile(r"\bnot only\b[^.;!?]{3,120}\bbut (?:also )?\b", I),
    "S2_not_just_its": re.compile(r"\b(?:it(?:'|’)?s|it is|this is|that(?:'|’)?s|this isn(?:'|’)t|isn(?:'|’)t) (?:not )?(?:just|merely|simply|only)\b[^.;!?]{2,80}[,;—-]\s*(?:it(?:'|’)?s|it is|but)\b", I),
    "S3_not_x_but_y": re.compile(r"\b(?:is|was|are|were) not (?!only\b)[^.;!?]{2,60}[,;]?\s+(?:but|rather)\b", I),
    "S4_worth_noting": re.compile(r"\b(?:it(?:'|’)?s|it is) (?:worth noting|important to note|crucial to|important to (?:recognize|understand|remember))\b", I),
    "S5_plays_role": re.compile(r"\bplays? (?:a|an) (?:crucial|pivotal|vital|key|significant|important|critical) role\b", I),
    "S6_trailing_participle": re.compile(
        r",\s+(?:highlighting|underscoring|emphasi[sz]ing|showcasing|reflecting|demonstrating|"
        r"ensuring|fostering|contributing to|enhancing|paving the way|setting the stage)\b", I),
    "S7_serves_as": re.compile(r"\b(?:serves|stands|functions|acts) as (?:a|an|the)\b", I),
    "S8_em_dash": re.compile(r"—|---|\s--\s|(?<=[A-Za-z,])--(?=[A-Za-z])|\s–\s"),
    "S9_triad": re.compile(r"(?<![.!?]\s)\b(?!(?:In conclusion|In summary|Overall|However|Moreover|Furthermore|Additionally|Therefore|Thus)\b)[a-z][\w-]*(?:\s[\w-]+)?,\s[\w-]+(?:\s[\w-]+)?,?\s(?:and|or)\s[\w-]+\b"),
    # 结构
    "T1_in_conclusion": re.compile(r"(?:^|[.!?]\s+|\n\s*)(?:In conclusion|In summary|Overall|To summari[sz]e|In essence),"),
    "T2_challenges_future": re.compile(r"\bDespite (?:its|these|the) [^.]{3,80}\b(?:faces?|face) (?:several |some |a number of )?challenges\b", I),
    "T3_bold_header_colon_list": re.compile(r"(?m)^\s*(?:[-*•]|\d+\.)\s+\*\*[^*\n]{2,60}\*\*\s*:"),
    "T4_markdown_bold_in_prose": re.compile(r"\*\*[^*\n]{2,80}\*\*"),
    "T5_title_case_colon_heading": re.compile(r"(?m)^#{1,4}\s+(?:[A-Z][\w-]*\s+){1,}[A-Z][\w-]*:\s+[A-Z]"),
    "E14_stage_setting": re.compile(r"(?:^|[.!?]\s+)(?:Here(?:'|’)s the thing|Honestly\?|Let(?:'|’)s dive (?:in|into)|In today(?:'|’)s [a-z-]+ (?:world|landscape|era)|At its core,|Great question)", re.M),
    "T6_chatbot_opener": re.compile(r"\b(?:Certainly!|Sure!|I(?:'|’)d be happy to\b|I hope this helps\b|Here(?:'|’)s (?:a|an|what)\b|let me know if\b|As an AI language model\b)", I),
}

POS = {
    "E1_strong_vocab": ["This study delves into the intricacies of gene regulation."],
    "E3_additionally_start": ["We trained it. Additionally, we tested it."],
    "S1_not_only_but_also": ["This is not only dismissive but also unnecessarily harsh."],
    "S2_not_just_its": ["That's not just a sourcing issue — it's a systemic bias."],
    "S3_not_x_but_y": ["The viewer is presented with an image that is not grounded in mastery, but in performance."],
    "S4_worth_noting": ["It is worth noting that the sample is small."],
    "S5_plays_role": ["Water plays a crucial role in cell signalling."],
    "S6_trailing_participle": ["The law passed in 2020, highlighting the importance of reform."],
    "S8_em_dash": ["The answer is simple—focus.", "He paused--then spoke.", "The plan – a poor one – failed."],
    "T1_in_conclusion": ["Text.\nIn conclusion, we agree.", "It works. In conclusion, we agree."],
    "T3_bold_header_colon_list": ["- **Speed**: faster builds"],
    "T6_chatbot_opener": ["Certainly! Here's a summary", "Certainly! We agree.", "I hope this helps."],
}
NEG = {
    "E1_strong_vocab": ["We report the results of a pilot study."],
    "E3_additionally_start": ["Additionally we tested it."],  # 无逗号不命中，防止误扩
    "S1_not_only_but_also": ["The model works well on both CPU and GPU."],
    "S5_plays_role": ["He plays a role in the film."],
    "S6_trailing_participle": ["We stopped, because the test failed."],
    "S8_em_dash": ["The range is 3-5 units.", "pages 3–5", "run with --density on"],
    "T1_in_conclusion": ["The overall cost is low."],
}


def selftest():
    bad = 0
    for k, xs in POS.items():
        for s in xs:
            if not RULES[k].search(s):
                print("FAIL pos", k, s)
                bad += 1
    for k, xs in NEG.items():
        for s in xs:
            if RULES[k].search(s):
                print("FAIL neg", k, s)
                bad += 1
    print("selftest", "OK" if not bad else f"{bad} failures")
    return bad


def words(t):
    return max(1, len(re.findall(r"[A-Za-z][A-Za-z'-]*", t)))


def density(files):
    tot = 0
    cnt = {k: 0 for k in RULES}
    for f in files:
        t = open(f, errors="ignore").read()
        tot += words(t)
        for k, rx in RULES.items():
            cnt[k] += len(rx.findall(t))
    print(f"files={len(files)} words={tot}")
    for k, v in cnt.items():
        print(f"{k:32s} n={v:5d}  per1000w={1000*v/tot:7.3f}")
    # 规则 E2：同一段里 3 个以上不同的弱信号词才处理
    for f in files:
        t = open(f, errors="ignore").read()
        for i, para in enumerate(re.split(r"\n\s*\n", t), 1):
            found = sorted({m.group(0).lower() for m in RULES["E2_weak_vocab"].finditer(para)})
            if len(found) >= 3:
                print(f"E2 cluster: {f} paragraph {i}: {', '.join(found)}")


def show(n, f):
    t = open(f, errors="ignore").read()
    for k, rx in RULES.items():
        ms = [m for m in rx.finditer(t)][:n]
        print(f"== {k} ({len(list(rx.finditer(t)))} hits)")
        for m in ms:
            a, b = max(0, m.start() - 40), min(len(t), m.end() + 40)
            print("   ...", t[a:b].replace("\n", " "), "...")



def _cli():
    a = sys.argv[1:]
    if a[:1] == ["--selftest"]:
        sys.exit(selftest())
    if a[:1] == ["--density"]:
        density(a[1:])
    elif a[:1] == ["--show"]:
        show(int(a[1]), a[2])
    else:
        print(__doc__)


def _guard(fn):
    """缺参数、文件不存在或读不了时给一行可操作的报错（退出码 2），不抛 Traceback。"""
    try:
        return fn()
    except (IndexError, FileNotFoundError, IsADirectoryError, PermissionError) as e:
        name = getattr(e, "filename", None)
        print(("找不到或读不了文件：" + str(name)) if name else "缺少参数", file=sys.stderr)
        print("用法：python3 scan-english.py --density <文件…> | --show <规则号> <文件>", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(_guard(_cli))
