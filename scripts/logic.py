"""逻辑检查：把一篇稿子的衔接、关系、论证、主线量出来，并列出要读的句子。规则和出处见 references/logic.md。

    python3 logic.py <文件.md|.txt> [--genre blog|essay|paper|report]
    python3 logic.py <文件> --skeleton      # 每段首句 + 它与上一段的连接方式
    python3 logic.py <文件> --json          # 只出指标（校准用）
    python3 logic.py --selftest

只报告，不改稿。脚本量的是表层信号：句与句有没有共同的词、关系有没有标出、论断旁边有没有证据。
推理本身对不对由人按 logic.md 的五问来读。退出码：有硬提示 1，否则 0。
"""
import json
import re
import sys
from collections import Counter
from pathlib import Path

HAN = re.compile(r"[一-鿿]")
STOP = set("的了是在和与也就都而及或一个这那我你他她它们有不为以于上下中对把被着过吗呢吧啊么之其此所可能会要到说得地很还又才只更最将让给从向但如果因那些什怎没里后前时来去做用等并且则即若些样种每各已经再却虽然而已")
EN_STOP = set("this that with from have been were they their there which would could should about into than then them these those what when where while your will also more most some such only very just over much many each other because however therefore".split())

# 关系标记，按 PDTB 四大类加两类细分；中文按邢福义因果、并列、转折三分归并
REL = {
    "因果": r"因为|由于|所以|因此|因而|以致|从而|于是|既然|可见|故而|之所以|是因为|原因是|结果是|导致|使得|\bbecause\b|\btherefore\b|\bthus\b|\bhence\b|\bso that\b",
    "条件": r"如果|假如|假设|要是|倘若|若是|只要|只有|除非|一旦|否则|不然|的话|\bif\b|\bunless\b|\botherwise\b",
    "转折": r"但是|但|然而|可是|(?<![传跑比敌说气熬忍打信通绕躲逃看抵争斗赶追拗])不过(?![去来])|却|虽然|尽管|固然|即使|哪怕|反而|反倒|相反|\bbut\b|\bhowever\b|\balthough\b|\bthough\b|\byet\b",
    "并列": r"并且|而且|此外|另外|同时|以及|不仅|不但|再者|况且|其次|\bmoreover\b|\bfurthermore\b|\bin addition\b|\balso\b",
    "时间": r"然后|接着|随后|后来|之后|最后|首先|起初|此前|与此同时|\bthen\b|\bafterwards?\b|\bfinally\b|\bfirst\b",
    "解释": r"例如|比如|譬如|举个例子|也就是说|换句话说|换言之|具体来说|\bfor example\b|\bfor instance\b|\bthat is\b|\bi\.e\.",
}
REL_RE = {k: re.compile(v, re.I) for k, v in REL.items()}
REASON = ("因果", "条件", "转折")
LINK_HEAD = re.compile(r"^(?:设|假定|先看|再看|来看|看一个|举个|拿)|^.{0,10}?(这|那|此|其|它|他|她|该|上述|前者|后者|同样|也|还|又|另|再|更|\b(this|that|these|those|it|they|such|he|she)\b)", re.I)
ALL_REL = re.compile("|".join(REL.values()), re.I)
THEREFORE = re.compile(r"^[\s“\"（(]*(因此|所以|因而|由此可见|可见|故而|于是|这说明|这表明|这意味着|总之|综上|therefore|thus|hence|so,)", re.I)
BUT = re.compile(r"^[\s“\"（(]*(但是|但|然而|可是|不过|but\b|however\b|yet\b)", re.I)
CLAIM = re.compile(r"应该|应当|必须|说明|表明|证明|意味着|关键(在于|是)|本质|根本|优于|显著|导致|决定了|取决于|原因(是|在于)|可见|因此|所以|必然|一定(是|会|要)|才是|才能|远比|更(好|重要|有效|可靠|容易|难)|\bshould\b|\bmust\b|\bshows? that\b|\bproves?\b|\bbetter\b", re.I)
EVID = re.compile(r"\d|[一二三四五六七八九十百千万两半]+(?:台|个|次|倍|页|块|份|步|秒|分钟|小时|天|年|元|成|条|种|位|人|杯|本|度|格|单|张|篇)|百分之|假设|假如|设想|《|“[^”]{2,}”|例如|比如|譬如|举个例子|以.{1,12}为例|图\s*\d|表\s*\d|\[\d+\]|https?://|\\cite|[A-Z][a-z]{2,}|我们?(试|做|用|看|发现|遇到|花|写|测|问|去|在)|去年|上周|当时|那次|有一次|那天|后来", re.S)
EXAMPLE = re.compile(r"例如|比如|譬如|举个例子|以.{1,12}为例|\bfor example\b|\bfor instance\b", re.I)
AUTH = re.compile(r"研究(表明|发现|显示|证明|指出)|数据(显示|表明)|调查(显示|表明|发现)|专家(认为|指出|表示)|众所周知|据(统计|报道|了解|说)|科学(证明|研究表明)|事实证明|实践证明|经验表明|studies show|research shows|experts say", re.I)
AUTH_ALWAYS = re.compile(r"众所周知|事实证明|实践证明")
SOURCE = re.compile(r"\d{4}|《|\[\d|https?://|\\cite|[A-Z][a-z]{2,}|（[^）]{2,30}）")
ABS = re.compile(r"所有|一切|任何|完全|绝对|必然|永远|从不|从未|毫无|唯一|无一|总是|每一个|全都|彻底|根本不|不可能|\b(always|never|every|all|none|completely|absolutely)\b", re.I)
CONCEDE = re.compile(r"虽然|尽管|固然|诚然|当然[，,]|不可否认|有人会(说|问|反驳)|反对者|反过来(说|看)|例外|局限|代价是|缺点是|\balthough\b|\badmittedly\b|\bgranted\b", re.I)
STRONG_COND = re.compile(r"只有.{1,30}才|要么.{1,30}要么|不是.{1,20}就是|除非.{1,30}否则")


DEFINE = re.compile(r"(?:所谓|叫做|称为|称作|这叫|设)[“\"]?([一-鿿]{3,8})[”\"]?[：:]|(?:^|[，。；：,;:\s])[“\"]?([一-鿿]{3,8})[”\"]?(?:是这样一个|是指|指的是|的意思是)")


def size(t):
    return len(HAN.findall(t)) + len(re.findall(r"[A-Za-z]{2,}", t))


def grams(t):
    g = set()
    for run in re.findall(r"[一-鿿]+", t):
        for i in range(len(run) - 1):
            a, b = run[i], run[i + 1]
            if a not in STOP and b not in STOP:
                g.add(a + b)
        g.update(c for c in run if c not in STOP)
    for w in re.findall(r"[A-Za-z]{4,}", t):
        w = w.lower()
        if w not in EN_STOP:
            g.add(w[:6])
    return g


CHAR_K = int(__import__("os").environ.get("LOGIC_K", "2"))


def ov(a, b):
    """两句有共同内容：一个共同二字组，或 CHAR_K 个共同实字。"""
    c = a & b
    return any(len(x) > 1 for x in c) or len(c) >= CHAR_K


def big(g):
    return {x for x in g if len(x) > 1}


def clean(text):
    text = re.sub(r"\A(?:[A-Z]+: [^\n]*\n)+", "", text)          # 语料文件头
    text = re.sub(r"(?s)```.*?```", "\n", text)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"[*_`]{1,3}", "", text)
    return text


def split_sents(p):
    out = [s.strip() for s in re.findall(r"[^。！？!?；;]+(?:[。！？!?；;]+[”’」）)]*)?", re.sub(r"(?<=[a-z0-9])\.\s+(?=[A-Z])", "。", p))]
    return [s for s in out if size(s) >= 5]


def parse(text):
    """返回 (标题, [段])；段 = dict(line, sec, sents=[(句, grams)])。"""
    m = re.search(r"(?m)^TITLE: (.+?)(?: [-|] .*)?$", text[:600])
    title, paras, sec = (m.group(1) if m else ""), [], 0
    for n, line in enumerate(clean(text).split("\n"), 1):
        s = line.strip()
        m = re.match(r"^(#{1,6})\s+(.+?)\s*#*$", s)
        if m:
            if not title and len(m.group(1)) == 1:
                title = m.group(2)
            sec += 1
            continue
        if not s or s.startswith(("|", ">", "$", "---")) or re.match(r"^(作者|日期)[:：]", s):
            continue
        if re.match(r"^([-*+]|\d+[.、)])\s+", s):      # 列表项靠导语和位置连接，不按段落算
            continue
        if size(s) < 15:
            continue
        ss = split_sents(s)
        if ss:
            paras.append({"line": n, "sec": sec, "sents": [(x, grams(x)) for x in ss]})
    return title, paras


def head_tail(sent):
    """主位 = 第一个分句（最多 14 字）；述位 = 其余。"""
    m = re.match(r"^[^，,：:]{1,14}", sent)
    h = m.group(0) if m else sent[:14]
    return grams(h), grams(sent[len(h):])


def has_link(sent):
    head = sent[:12]
    return bool(LINK_HEAD.match(sent) or ALL_REL.search(head))


def measure(text):
    title, paras = parse(text)
    flat = [(pi, si, s, g) for pi, p in enumerate(paras) for si, (s, g) in enumerate(p["sents"])]
    total = max(sum(size(s) for _, _, s, _ in flat), 1)
    k = total / 1000
    M, H = {}, {n: [] for n in ("断链句", "无前提结论", "悬空转折", "无出处权威", "无证据论断", "强条件句", "先用后定义")}

    def loc(i):
        pi, si, s, _ = flat[i]
        return f"L{paras[pi]['line']}"

    # 一、衔接
    pairs = gaps = ov_sum = 0
    const = lin = 0
    for i in range(1, len(flat)):
        pi, si, s, g = flat[i]
        if si == 0:
            continue
        pairs += 1
        prev = flat[i - 1][3]
        o = ov(g, prev)
        ov_sum += len(big(g) & big(prev)) / max(min(len(big(g)), len(big(prev))), 1)
        prev2 = flat[i - 2][3] if si >= 2 else set()
        if not o and not ov(g, prev2) and not has_link(s):
            gaps += 1
            H["断链句"].append((loc(i), s))
        h, _ = head_tail(s)
        ph, pt = head_tail(flat[i - 1][2])
        if ov(h, ph):
            const += 1
        elif ov(h, pt):
            lin += 1
    M["断链率%"] = gaps * 100 / max(pairs, 1)
    M["相邻句重叠"] = ov_sum / max(pairs, 1)
    M["线性推进%"] = lin * 100 / max(pairs, 1)
    M["连续推进%"] = const * 100 / max(pairs, 1)
    plink = pexp = 0
    for pi in range(1, len(paras)):
        s, g = paras[pi]["sents"][0]
        tail = set().union(*[x[1] for x in paras[pi - 1]["sents"][-2:]])
        e = has_link(s)
        pexp += e
        plink += bool(e or ov(g, tail))
    M["段间承接率%"] = plink * 100 / (len(paras) - 1) if len(paras) > 1 else 100.0
    M["段首显式承接%"] = pexp * 100 / max(len(paras) - 1, 1)

    # 二、关系
    cnt = Counter()
    for _, _, s, _ in flat:
        for name, rx in REL_RE.items():
            cnt[name] += len(rx.findall(s))
    allrel = sum(cnt.values())
    M["关系标记/千字"] = allrel / k
    M["推理关系占比%"] = sum(cnt[r] for r in REASON) * 100 / max(allrel, 1)
    for r in REL:
        M[f"{r}/千字"] = cnt[r] / k
    M["关系种类"] = sum(1 for r in REL if cnt[r])

    # 三、论证
    claims = sup = 0
    for i, (pi, si, s, g) in enumerate(flat):
        if CLAIM.search(s):
            claims += 1
            win = " ".join(x[2] for x in flat if x[0] == pi)      # 整段：依据可以在段内任何位置
            if EVID.search(win):
                sup += 1
            else:
                H["无证据论断"].append((loc(i), s))
        if AUTH.search(s) and (AUTH_ALWAYS.search(s) or not SOURCE.search(s)):
            H["无出处权威"].append((loc(i), s))
        if STRONG_COND.search(s):
            H["强条件句"].append((loc(i), s))
        if i and THEREFORE.match(s):
            pre = flat[i - 1][3] | (flat[i - 2][3] if i >= 2 else set())
            if not ov(g, pre):
                H["无前提结论"].append((loc(i), s))
        if i and BUT.match(s):
            pre = flat[i - 1][3] | (flat[i - 2][3] if i >= 2 else set())
            if not ov(g, pre):
                H["悬空转折"].append((loc(i), s))
    # 先用后定义：定义句里的术语，在更早的段落里已经用过
    for pi, p in enumerate(paras):
        for s, _ in p["sents"]:
            for m in DEFINE.finditer(s):
                t = m.group(1) or m.group(2)
                if t and len(t) >= 3 and any(t in x for q in paras[:pi] for x, _ in q["sents"]):
                    H["先用后定义"].append((f"L{p['line']}", f"“{t}”在这里才解释，前面已经用过：{s[:50]}"))
    n_there = sum(1 for x in flat if THEREFORE.match(x[2]))
    n_but = sum(1 for x in flat if BUT.match(x[2]))
    M["论断句占比%"] = claims * 100 / max(len(flat), 1)
    M["论断带证据率%"] = sup * 100 / claims if claims else 100.0
    M["无前提结论率%"] = len(H["无前提结论"]) * 100 / n_there if n_there else 0.0
    M["悬空转折率%"] = len(H["悬空转折"]) * 100 / n_but if n_but else 0.0
    M["无出处权威/千字"] = len(H["无出处权威"]) / k
    M["绝对化词/千字"] = sum(len(ABS.findall(s)) for _, _, s, _ in flat) / k
    M["举例/论断"] = sum(len(EXAMPLE.findall(s)) for _, _, s, _ in flat) / max(claims, 1)
    conc = [i for i, x in enumerate(flat) if CONCEDE.search(x[2])]
    M["让步/千字"] = len(conc) / k

    # 四、主线
    freq = Counter(g for _, _, _, gs in flat for g in big(gs))
    tkeys = big(grams(title))
    keys = tkeys | {g for g, c in freq.most_common(8) if c >= 3}
    on = sum(1 for p in paras if keys & set().union(*[g for _, g in p["sents"]]))
    M["主线覆盖率%"] = on * 100 / max(len(paras), 1)
    if tkeys:
        M["题目词覆盖率%"] = sum(1 for p in paras if tkeys & set().union(*[g for _, g in p["sents"]])) * 100 / max(len(paras), 1)
    if len(paras) >= 3:
        first = set().union(*[g for _, g in paras[0]["sents"]]) | tkeys
        last = set().union(*[g for _, g in paras[-1]["sents"]])
        M["首尾共同词"] = len(big(first) & big(last))
    M["_字数"] = total
    M["_句数"] = len(flat)
    M["_段数"] = len(paras)
    return M, H, (title, paras)


# 常见范围：人写博客 98 篇的 P10 或 P90（references/logic.md 的校准表）。第三项 True = 硬提示。
# 只给打乱测试里有效、且模板文或模型稿明显偏离的指标设范围；其余只显示数值和人写中位。
RANGE = {
    "段间承接率%": (66.0, None, True, "段与段接不上；段首句带一个上一段出现过的词，或写出关系"),
    "断链率%": (None, 30.0, False, "相邻句没有共同的词，也没有回指或连接词；补上省掉的那一步，或调整句序"),
    "论断带证据率%": (60.0, None, False, "论断所在的段里找不到数字、例子、出处或亲历；推理充分时可以保留"),
    "无出处权威/千字": (None, 0.3, True, "“研究表明”“众所周知”要写出是谁、哪一年、哪份材料"),
    "因果/千字": (0.9, None, False, "几乎没有写出因果；检查是否只在罗列事实和判断"),
    "关系标记/千字": (8.5, None, False, "句间关系很少标出；看断链句清单，补上“因为／所以／但／如果”"),
    "绝对化词/千字": (None, 5.0, False, "“所有／任何／完全”逐个核对：反例存在就改成有范围的说法"),
    "题目词覆盖率%": (15.0, None, False, "多数段落没有出现题目里的词；查是否离题"),
    "主线覆盖率%": (73.0, None, False, "有的段没有出现全文的核心词；查它是否离题"),
    "让步/千字": (0.01, None, False, "说理文在中段写一处反方或让步"),
}
MEDIAN = {"断链率%": 11.6, "线性推进%": 17.4, "连续推进%": 11.9, "段间承接率%": 85.7, "关系标记/千字": 17.0, "因果/千字": 3.6,
          "条件/千字": 3.0, "转折/千字": 4.3, "并列/千字": 1.9, "论断带证据率%": 87.7, "绝对化词/千字": 2.4, "让步/千字": 0.4}
# 体裁 → 停用的范围。名家说理文靠推理和引述立论，数字少；让步只对说理文要求。
GENRE_OFF = {"essay": ("题目词覆盖率%",), "blog": ("让步/千字",), "paper": ("让步/千字", "题目词覆盖率%"),
             "report": ("让步/千字", "题目词覆盖率%")}
# 论文：2022 年及以前中文论文 244 篇拟合、62 篇留出，P10 5.2；博客的 8.5 会误报 40%，换成 5.2 后 6%。
# 其余各项沿用上表，留出误报 0–11%（references/paper-corpus.md）。
GENRE_RANGE = {"paper": {"关系标记/千字": (5.2, None, False, RANGE["关系标记/千字"][3])}}
READ_ONLY = ("断链句", "无前提结论", "悬空转折", "强条件句", "先用后定义")   # 只列出来供人读，不计分。埋错实测里断链句清单多为误报


def report(M, H, genre, limit=12):
    hard = 0
    print(f"体裁 {genre}，约 {M['_字数']} 字，{M['_段数']} 段，{M['_句数']} 句")
    if M["_句数"] < 20:
        print("正文少于 20 句（列表、表格、代码不计）。指标仅供参考，硬提示已降为软提示。")
    groups = [("衔接", ["断链率%", "相邻句重叠", "线性推进%", "连续推进%", "段间承接率%", "段首显式承接%"]),
              ("关系", ["关系标记/千字", "因果/千字", "条件/千字", "转折/千字", "并列/千字", "推理关系占比%"]),
              ("论证", ["论断句占比%", "论断带证据率%", "无出处权威/千字", "绝对化词/千字", "让步/千字"]),
              ("主线", ["主线覆盖率%", "题目词覆盖率%"])]
    for gname, names in groups:
        print(f"[{gname}]")
        for n in names:
            if n not in M:
                continue
            v = M[n]
            flag = ""
            if n in RANGE and n not in GENRE_OFF.get(genre, ()):
                lo, hi, is_hard, note = GENRE_RANGE.get(genre, {}).get(n, RANGE[n])
                small = M["_句数"] < 20
                if (lo is not None and v < lo) or (hi is not None and v > hi):
                    is_hard = is_hard and not small
                    flag = f" ←{' 硬提示' if is_hard else ''} {note}"
                    hard += is_hard
                rng = f"（常见范围 {'' if lo is None else lo}–{'' if hi is None else hi}）"
            else:
                rng = ""
            if n in MEDIAN:
                rng += f"［人写中位 {MEDIAN[n]}］"
            print(f"  {n}: {v:.1f}{rng}{flag}" if isinstance(v, float) else f"  {n}: {v}{rng}{flag}")
    for name, hits in H.items():
        if not hits:
            continue
        print(f"\n{name}{'（候选，读后判断）' if name in READ_ONLY else ''} {len(hits)} 处" + (f"（列前 {limit}）" if len(hits) > limit else ""))
        for where, s in hits[:limit]:
            print(f"  {where} {s[:70]}")
    print(f"\n硬提示 {hard} 项。没有硬提示不代表逻辑成立：埋错实测里脚本只能列出 24 处缺陷中的 6 处。")
    print("脚本看不见的类型：离题段、相关当因果、偷换概念、充分必要混淆、数字不自洽、结论超出证据。这些按 references/logic.md 的每段五问和全篇两查读。")
    return 1 if hard else 0


def skeleton(title, paras):
    print(f"# {title}" if title else "(无标题)")
    for pi, p in enumerate(paras):
        s, g = p["sents"][0]
        if pi == 0:
            tag = "起"
        else:
            tail = set().union(*[x[1] for x in paras[pi - 1]["sents"][-2:]])
            m = ALL_REL.match(s) or LINK_HEAD.match(s) or ALL_REL.search(s[:12])
            shared = sorted(big(g) & big(tail))[:2]
            word = ((m.group(1) or m.group(0)) if m and m.re is LINK_HEAD else m.group(0)) if m else ""
            tag = word + ("｜" + "、".join(shared) if shared else "")
            tag = tag or "无连接"
        print(f"L{p['line']:<4} [{tag}] {s[:60]}")


def selftest():
    good = "# 连接池泄漏排查\n\n上周三服务内存每小时涨 200MB。内存上涨的来源是连接对象，堆快照里连接对象从 300 个涨到 4000 个。因此我先查连接池的回收逻辑。\n\n回收逻辑本身没有问题，但是有一个游标没有关闭。这个游标每次查询都会占住一个连接，所以连接对象只增不减。\n\n关闭游标之后，连接对象稳定在 300 个，内存一周没有再涨。\n"
    bad = "# 提升效率\n\n众所周知，专注必然带来成功。天气影响所有人的心情。因此企业应该重视文化建设。\n\n然而市场瞬息万变。研究表明早起更好。任何团队都必须拥抱变化。\n\n总之，未来属于每一个努力的人。\n"
    mg, hg, _ = measure(good)
    mb, hb, _ = measure(bad)
    ok = (not hg["无前提结论"] and not hg["无出处权威"] and mg["段间承接率%"] == 100.0
          and len(hb["无前提结论"]) >= 1 and len(hb["无出处权威"]) == 2 and len(hb["悬空转折"]) == 1
          and mb["断链率%"] > mg["断链率%"] and mb["论断带证据率%"] < mg["论断带证据率%"])
    print("selftest OK" if ok else f"selftest FAILED\n{mg}\n{hg}\n{mb}\n{hb}")
    return 0 if ok else 2



def _cli():
    a = sys.argv[1:]
    if not a or a[0] in ("-h", "--help"):
        print(__doc__); sys.exit(0)
    if a[0] == "--selftest":
        sys.exit(selftest())
    text = Path(a[0]).read_text(errors="replace")
    M, H, (title, paras) = measure(text)
    if "--json" in a:
        print(json.dumps(M, ensure_ascii=False)); sys.exit(0)
    if "--skeleton" in a:
        skeleton(title, paras); sys.exit(0)
    g = a[a.index("--genre") + 1] if "--genre" in a else "blog"
    sys.exit(report(M, H, g))


def _guard(fn):
    """缺参数、文件不存在或读不了时给一行可操作的报错（退出码 2），不抛 Traceback。"""
    try:
        return fn()
    except (IndexError, FileNotFoundError, IsADirectoryError, PermissionError) as e:
        name = getattr(e, "filename", None)
        print(("找不到或读不了文件：" + str(name)) if name else "缺少参数", file=sys.stderr)
        print("用法：python3 logic.py <文件> [--genre blog] [--skeleton]", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(_guard(_cli))
