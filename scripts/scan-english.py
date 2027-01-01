"""英文 AI 痕迹候选规则的正则定位器 + 自检 + 基线密度。

用法:
  python3 -I scan-english.py --selftest
  python3 -I scan-english.py --density file1.txt file2.txt ...   # 每千词命中数
  python3 -I scan-english.py --show N file.txt                   # 每条规则打印前 N 个命中供抽样
  python3 -I scan-english.py --blog file.md ...                  # 英文博客：E14–E20（对冲、第一人称、泛泛段、三联并列、句长节奏、名词化、裸换主语）
  python3 -I scan-english.py --paper file.tex ...                # 英文论文摘要加引言：E21–E23（句尾分词、标记词密度、三联并列）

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
    "S2_not_just_its": re.compile(
        r"\b(?:(?:it(?:'|’)?s|it is|this is|that(?:'|’)?s|this isn(?:'|’)t|isn(?:'|’)t) (?:not )?(?:just|merely|simply|only)|"
        r"the (?:real |main |actual |core |bigger )?(?:goal|problem|issue|challenge|question|point|trick|secret|key|difference|bottleneck) (?:isn(?:'|’)t|is not|wasn(?:'|’)t|was not))"
        r"\b[^.;!?]{2,80}[,;—-]\s*(?:it(?:'|’)?s|it is|but)\b", I),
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
    "S2_not_just_its": ["That's not just a sourcing issue — it's a systemic bias.",
                        "The real problem isn't latency — it's tail variance."],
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


# --blog：英文博客与个人长文专属检查（论文不用）：
# 1) E14–E16 来自 Addy Osmani《Good writing, with or without an agent》（2026-12-11 校准，87 篇人写博客）：
#    E14 零对冲词（≥1000 词）：人写 4/87（1200 词块 12%），Codex 4/10，Claude 1/9。
#    E15 零第一人称（≥1000 词）：人写 4/87（块 6%），Codex 5/10，Claude 1/9。
#    E16 泛泛段 >33%（≥6 个 ≥40 词段）：人写 6/87（块 14%），Codex 7/10，Claude 2/9。
# 2) E17–E20 来自 2026-12-29 多语料语言学与统计校准（人写英文博客 88 篇 / 172 个千词块，对照 Claude 博客 9 篇、Codex 10 篇、公开对照 492 篇）：
#    E17 三联并列 >3.8/千词（且 ≥3 处）：人写整篇 3/88（块 7%），Claude 4/9（AUC 0.73），Codex 10/10（AUC 1.00），公开 AI 48%。
#    E18 邻句长差 ≥10 词比例 <34%（≥12 句）：人写整篇 7/88（块 13%），Claude 8/9（1-AUC 0.96），Codex 9/10（1-AUC 0.97），公开 AI 59%。
#    E19 派生抽象名词化 >36/千词（且 ≥15 处）：人写整篇 8/88（块 10%），Codex 8/10（AUC 0.96），公开 AI 78%（论文中位 39.6 属体裁常态，故仅限博客）。
#    E20 段内无衔接裸换主语 >36%（≥8 次句间转换；句首无连词/介词、无回指代词且前 5 词与上句无实词重叠）：人写整篇 6/88（块 14%），Claude 7/9（AUC 0.96），Codex 10/10（AUC 0.99）。
BLOG_HEDGE = re.compile(r"\b(?:probably|maybe|perhaps|might|I think|I suspect|I guess|likely|seems?|not sure)\b", I)
BLOG_I = re.compile(r"\bI\b|\bmy\b|\bme\b")
BLOG_ANCHOR = re.compile(
    r"\d|[“\"]|(?<=[a-z,;] )[A-Z][a-z]+|\b(?:I|my|me|we|our)\b|\?|!|\b(?:last|that) (?:year|week|month|day|time)\b|\byesterday\b"
    r"|\b(?:she|he) (?:\w+ed|was|had|said)\b")
BLOG_NOM_RX = re.compile(r"\b([A-Za-z]{4,}(?:tion|sion|ment|ness|ity|ance|ence)s?)\b", I)
BLOG_NOM_STOP = {
    "question", "mention", "section", "function", "version", "option", "position", "condition", "action",
    "nation", "station", "portion", "motion", "notion", "moment", "comment", "element", "document",
    "argument", "experiment", "department", "environment", "business", "witness", "illness", "darkness",
    "fitness", "city", "cities", "community", "university", "quality", "quantity", "ability", "activity",
    "security", "reality", "society", "authority", "majority", "priority", "entity", "utility",
    "instance", "distance", "chance", "balance", "finance", "advance", "glance", "dance", "difference",
    "experience", "evidence", "reference", "sequence", "sentence", "science", "presence", "absence",
    "silence", "audience", "conference", "influence", "license",
}
BLOG_ANAPH = re.compile(r"^(?:It|This|That|These|Those|They|He|She|We|I|You|Such|Here|There|One|Both|All|None|Some|Many|Most)\b", I)
BLOG_CONJ = re.compile(
    r"^(?:But|And|So|Yet|Or|Nor|For|However|Moreover|Furthermore|Additionally|Therefore|Thus|Hence|Instead|Still|"
    r"Meanwhile|Otherwise|Because|Although|Though|While|When|Whenever|Where|If|Unless|Since|After|Before|Once|Until|"
    r"As|In|On|At|By|With|Without|From|To|Under|Over|Across|Through|Despite|During|Within|Beyond|First|Second|Third|"
    r"Finally|Next|Then|Later|Soon|Today|Yesterday|Now)\b", I)
BLOG_STOP4 = {"the", "from", "with", "that", "this", "they", "them", "have", "been", "were", "what", "when", "into", "than", "only", "also"}
BLOG_WORD = re.compile(r"[A-Za-z][A-Za-z'’-]*")
BLOG_TH = {
    "E14 hedges": (1, None),
    "E15 first person": (1, None),
    "E16 generic paragraphs %": (None, 33.3),
    "E17 triads / 1000w": (None, 3.8),
    "E18 length jumps >=10w %": (34.0, None),
    "E19 nominalizations / 1000w": (None, 36.0),
    "E20 unlinked subject switches %": (None, 36.0),
}
BLOG_MIN_WORDS = 1000   # E14、E15 的最短篇幅
BLOG_MIN_PARAS = 6      # E16 的最少合格段数


def _strip_code(t):
    t = re.sub(r"```.*?```", "", t, flags=re.S)
    return re.sub(r"`[^`\n]*`", "", t)


def blog_paras(t):
    out = []
    for i, l in enumerate(_strip_code(t).split("\n"), 1):
        s = l.strip()
        if s and not s.startswith(("#", "|", "```", ">", "-", "*", "!")) and not re.match(r"\d+[.)]\s", s) and len(s.split()) >= 40:
            out.append((i, s))
    return out


def _blog_sents(t):
    sents, para_sents = [], []
    for l in _strip_code(t).split("\n"):
        s = l.strip()
        if not s or s.startswith(("#", "|", ">", "-", "*", "!")) or re.match(r"^\d+[.)]\s", s):
            continue
        ss = [x.strip() for x in re.split(r"(?<=[.!?])\s+(?=[A-Z“\"'])", s) if len(BLOG_WORD.findall(x)) >= 4]
        if ss:
            sents.extend(ss)
            para_sents.append(ss)
    return sents, para_sents


def blog_metrics(t):
    clean = _strip_code(t)
    nw = max(1, len(BLOG_WORD.findall(clean)))
    kw = nw / 1000.0
    ps = blog_paras(t)
    gen = [(i, p) for i, p in ps if not BLOG_ANCHOR.search(p)]
    sents, para_sents = _blog_sents(t)
    sl = [len(BLOG_WORD.findall(s)) for s in sents]

    triads = [m.group(0) for m in RULES["S9_triad"].finditer(clean)]
    triad_rate = (len(triads) / kw) if len(triads) >= 3 else 0.0

    jump_pct = (100.0 * sum(1 for a, b in zip(sl, sl[1:]) if abs(a - b) >= 10) / (len(sl) - 1)) if len(sl) >= 12 else 100.0
    mono_runs = [sents[i] for i in range(len(sl) - 2) if max(sl[i:i + 3]) - min(sl[i:i + 3]) <= 4]

    noms = [m.group(1).lower() for m in BLOG_NOM_RX.finditer(clean)
            if m.group(1).lower() not in BLOG_NOM_STOP and m.group(1).lower().rstrip("s") not in BLOG_NOM_STOP]
    nom_rate = (len(noms) / kw) if len(noms) >= 15 else 0.0

    bare_pairs, tot_trans = [], 0
    for ss in para_sents:
        for a, b in zip(ss, ss[1:]):
            tot_trans += 1
            if BLOG_CONJ.match(b) or BLOG_ANAPH.match(b):
                continue
            wa = {w.lower() for w in BLOG_WORD.findall(a) if len(w) >= 4 and w.lower() not in BLOG_STOP4}
            wb5 = {w.lower() for w in BLOG_WORD.findall(b)[:5] if len(w) >= 4 and w.lower() not in BLOG_STOP4}
            if wb5 and not (wa & wb5):
                bare_pairs.append((a, b))
    bare_pct = (100.0 * len(bare_pairs) / tot_trans) if tot_trans >= 8 else 0.0

    m = {
        "E14 hedges": len(BLOG_HEDGE.findall(clean)),
        "E15 first person": len(BLOG_I.findall(clean)),
        "E16 generic paragraphs %": 100 * len(gen) / len(ps) if len(ps) >= BLOG_MIN_PARAS else 0.0,
        "E17 triads / 1000w": triad_rate,
        "E18 length jumps >=10w %": jump_pct,
        "E19 nominalizations / 1000w": nom_rate,
        "E20 unlinked subject switches %": bare_pct,
    }
    details = {"gen": gen, "triads": triads, "mono": mono_runs, "noms": noms, "bare": bare_pairs}
    return m, details


def blog(f):
    t = open(f, errors="ignore").read()
    m, det = blog_metrics(t)
    short = words(t) < BLOG_MIN_WORDS
    print(f"{f}: {words(t)} words" + ("  (under 1000 words: E14/E15 not applied)" if short else ""))
    flags = 0
    notes = {
        "E14 hedges": "no hedge anywhere: where you are really unsure, say so (probably, I think); leave confident claims alone",
        "E15 first person": "no I/my/me: say what you did, measured or decided",
        "E16 generic paragraphs %": "above human blog P90 33%",
        "E17 triads / 1000w": "above human blog P90 3.8/1000w: break mechanical 'A, B, and C' three-item cadences",
        "E18 length jumps >=10w %": "below human blog P10 34%: vary uniform 14-20 word sentences by pairing a short verdict with a longer mechanism sentence",
        "E19 nominalizations / 1000w": "above human blog P90 36/1000w: rewrite abstract -tion/-ment/-ness/-ity nouns as concrete verbs",
        "E20 unlinked subject switches %": "above human blog P90 36%: connect cold subject shifts with a relation word (but, so, while), anaphora (this, that), or shared topic word",
    }
    for k, v in m.items():
        lo, hi = BLOG_TH[k]
        is_floor = k in ("E14 hedges", "E15 first person")
        bad = (lo is not None and v < lo and not (is_floor and short)) or (hi is not None and v > hi)
        flags += bad
        fmt = f"{v:.1f}" if "/" in k else f"{v:.0f}"
        print(f"  {k}: {fmt}" + (f"  <- {notes[k]}" if bad else ""))
    if m["E16 generic paragraphs %"] > BLOG_TH["E16 generic paragraphs %"][1]:
        print("  Paste test (E16): could each paragraph below go unchanged into someone else's post on the topic? Add author-specific facts/numbers/judgments from source material, or cut in your own draft:")
        for i, p in det["gen"][:8]:
            print(f"    L{i} {p[:90]}")
    if m["E17 triads / 1000w"] > BLOG_TH["E17 triads / 1000w"][1]:
        print("  Triads (E17):", "; ".join(det["triads"][:8]))
    if m["E18 length jumps >=10w %"] < BLOG_TH["E18 length jumps >=10w %"][0] and det["mono"]:
        print("  Uniform-length runs (E18):")
        for s in det["mono"][:5]:
            print(f"    {s[:90]}")
    if m["E19 nominalizations / 1000w"] > BLOG_TH["E19 nominalizations / 1000w"][1]:
        from collections import Counter
        top_noms = ", ".join(f"{w}({c})" for w, c in Counter(det["noms"]).most_common(8))
        print(f"  Top nominalizations (E19): {top_noms}")
    if m["E20 unlinked subject switches %"] > BLOG_TH["E20 unlinked subject switches %"][1]:
        print("  Unlinked subject switches (E20):")
        for a, b in det["bare"][:6]:
            print(f"    {a[:45]} ... -> {b[:60]}")
    print(f"  Summary: {flags}/7 blog checks flagged (human blog baseline: median 0, P90 1)")
    return 1 if flags else 0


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
    gen = "\n\n".join(["Good documentation helps teams understand the intent behind a system and reduces the cost of communication across groups. It should be maintained continuously, owned by someone specific, and reviewed whenever the architecture changes in a meaningful way, so that readers can trust what they find there and act on it."] * 6)
    own = "\n\n".join(["Last year I rewrote our deploy guide after a new hire spent two days on a single release that should have taken an hour. I think the main gain was not speed but fewer repeated questions, and the second hire probably shipped on day one."] * 6)
    mg, mo = blog_metrics(gen)[0], blog_metrics(own)[0]
    if not (mg["E16 generic paragraphs %"] == 100 and mo["E16 generic paragraphs %"] == 0 and mg["E14 hedges"] == 0 and mo["E14 hedges"] > 0 and mo["E15 first person"] > 0):
        print("FAIL blog metrics", mg, mo)
        bad += 1
    slop_blog = "\n\n".join([
        "Modern platform operationalization requires standardization, instrumentation, and synchronization across teams. "
        "Database migration demands preparation, validation, and coordination before deployment. "
        "Service reliability depends on observability, maintainability, and accountability in production. "
        "Network isolation enforces authorization, authentication, and encryption for traffic."
    ] * 4)
    ms = blog_metrics(slop_blog)[0]
    if not (ms["E17 triads / 1000w"] > 3.8 and ms["E18 length jumps >=10w %"] < 34.0
            and ms["E19 nominalizations / 1000w"] > 36.0 and ms["E20 unlinked subject switches %"] > 36.0):
        print("FAIL E17-E20 positive blog metrics", ms)
        bad += 1
    varied_blog = "\n\n".join([
        "We broke prod.",
        "Last Tuesday I pushed a forty-line cache patch to our billing worker without checking how connection pooling behaved when downstream TLS handshakes stalled under burst load, and within six minutes every queue backed up.",
        "That outage taught me a simple rule.",
        "Whenever you touch retry logic on a hot path, you probably want a hard timeout on the socket itself before you tune anything else in the worker pool."
    ] * 4)
    mv = blog_metrics(varied_blog)[0]
    if mv["E17 triads / 1000w"] > 3.8 or mv["E18 length jumps >=10w %"] < 34.0 or mv["E19 nominalizations / 1000w"] > 36.0 or mv["E20 unlinked subject switches %"] > 36.0:
        print("FAIL E17-E20 negative blog metrics", mv)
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
    elif a[:1] == ["--blog"]:
        return max([blog(f) for f in a[1:]] or [2])
    elif a[:1] == ["--paper"]:
        import importlib.util  # 按路径加载，python3 -I 下也能找到
        from pathlib import Path
        spec = importlib.util.spec_from_file_location("paper", Path(__file__).resolve().parent / "paper.py")
        paper = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(paper)  # 论文前部的 E21–E23，阈值在 data/paper_baselines.json
        return max([paper.report(paper.load(f)) for f in a[1:]] or [2])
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
        print("用法：python3 scan-english.py --density <文件…> | --show <条数> <文件> | --blog <文件…> | --paper <文件…>", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(_guard(_cli))
