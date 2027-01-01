#!/usr/bin/env python3
"""论文前部（摘要加引言）的模型痕迹检查，中英文自动识别。阈值全部来自 data/paper_baselines.json。

    python3 paper.py check <文件.tex|.md|.txt> [--json]     # 退出码：0 没有越线，1 有越线，2 读不了文件，3 正文太短没有判定
    python3 paper.py --selftest

每条规则是一个谓词：正则命中数 c，在“同长度人写论文”的负二项分布下 P(X≥c) < alpha，且 c ≥ min_hits，
（设了 min_kinds 时）命中的不同句框数 ≥ min_kinds。人写基线只用 2022 年及以前的论文。
阈值由语料脚本拟合，出处与留出误报见 references/paper-corpus.md。
"""
import json
import math
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
HAN = re.compile(r"[一-鿿]")
WORD = re.compile(r"[A-Za-z][A-Za-z'’-]*")
FRONT_ZH, FRONT_EN = 2000, 1100   # 前部窗口：汉字数、英文词数，与拟合时的窗口一致

# 中文引言句框。单独出现都是正常写法，问题是一篇里堆在一起。
ZH_FRAMES = {
    "承上套语": r"(?:基于|针对|鉴于|在)(?:上述|以上|此)(?:背景|问题|现状|不足|考虑|认识|思路)?(?:下|，)|(?:(?<=[。\n])|^)\s*(?:鉴于此|有鉴于此|为此|据此|基于此)",
    "研究不足套语": r"(?:相对|较为|仍较|尚|明显|仍然?)(?:不足|缺乏|薄弱|有限|匮乏|较少|不多|不充分|不够)|(?:尚未|仍未|未能|缺乏)(?:得到|形成|充分|系统)?.{0,6}(?:系统|充分|统一|深入)",
    "既有研究归堆": r"(?:多|主要|大多)(?:集中于|集中在|侧重于?|聚焦于?)",
    "提供参考式收尾": r"提供.{0,14}(?:参考|依据|支撑|支持|借鉴|思路)",
    "意义套语": r"具有(?:重要|显著|较高|较强|一定|良好)的?(?:理论|现实|实际|实践|应用|工程|学术|临床|参考)*(?:意义|价值|作用)",
    "关键环节套语": r"(?:关键|重要|核心)(?:环节|支撑|保障|途径|手段|组成部分)",
    "句首然而": r"(?:(?<=[。\n])|^)\s*然而",
}
# 英文：句尾结果分词。动词表与词表由语料选出，见 data/paper_baselines.json 的 en.verbs、en.lexicon
EN_TAIL = r",\s+(?:thereby |thus |hence |further |often |effectively |significantly )*(?:%s)\b[^.;]{8,}?[.;](?=\s|$)"
EN_TRIAD = r"\b[a-z][\w-]*(?: [\w-]+)?, [\w-]+(?: [\w-]+)?,? (?:and|or) [\w-]+\b"

FIX = {
    "zh.frames": "逐处换成本文的具体内容：写哪几篇做了什么、缺哪一项数据、结果给谁用在哪里。只套句框的整句删掉。",
    "en.tail": "Give the consequence its own clause with a subject and a finite verb, or delete it when no result supports it.",
    "en.lexicon": "Replace each marker with the plain verb or the measured fact (enhance → raise X by Y). Keep technical uses.",
    "en.triad": "Keep only the items the paper returns to. Name one or two, or give the full list once.",
}


def baselines():
    return json.loads((HERE / "data" / "paper_baselines.json").read_text(encoding="utf-8"))


ABSTRACT = re.compile(r"\\begin\{\w*abstract\w*\*?\}|\\\w*abstract\s*\{", re.I)
START = re.compile(ABSTRACT.pattern + r"|\\(?:section|chapter)\*?\s*(?:\[[^\]]*\])?\{", re.I)


def _abstract_body(t, m):
    if m.group().startswith("\\begin"):
        return t[m.end():].split("\\end{", 1)[0]
    depth, i = 1, m.end()
    while i < len(t) and depth:
        depth += {"{": 1, "}": -1}.get(t[i], 0) if t[i - 1] != "\\" else 0
        i += 1
    return t[m.end():i - 1]


def strip_tex(t):
    """LaTeX 转纯文字：只为计数，行号不保留。"""
    t = re.sub(r"(?<!\\)%.*", "", t).replace("\\$", " ")
    head, sep, body = t.partition("\\begin{document}")
    t = body if sep else t
    m = START.search(t)
    t = t[m.start():] if m else t
    if sep and (m := ABSTRACT.search(head)):   # 有些模板把摘要写在 \\begin{document} 之前
        t = _abstract_body(head, m) + "\n\n" + t
    t = re.sub(r"\\begin\{(figure|table|equation|align|algorithm|tabular|lstlisting|verbatim)(\*?)\}.*?\\end\{\1\2\}", " ", t, flags=re.S)
    t = re.sub(r"\$[^$]*\$|\\\[.*?\\\]", " X ", t, flags=re.S)
    t = re.sub(r"\\(?:cite\w*|ref|eqref|[cC]ref|autoref|label|url|begin|end|input|include\w*)\*?(?:\[[^\]]*\])*\{[^}]*\}", "", t)
    t = re.sub(r"\\(?:sub)*section\*?\{[^}]*\}|\\chapter\*?\{[^}]*\}", "\n\n", t)
    t = re.sub(r"\\item(?:\[[^\]]*\])?", "\n", t)
    t = re.sub(r"\\[A-Za-z@]+\*?(?:\[[^\]]*\])?", "", t)
    return re.sub(r"[{}~]", " ", t)


def strip_md(t):
    t = re.sub(r"(?ms)^```.*?^```", "", t)
    t = re.sub(r"(?m)^\s*(?:#{1,6}\s.*|\|.*|>.*|!\[.*)$", "", t)
    return t.replace("**", "").replace("`", "")


def lang_of(t):
    return "zh" if len(HAN.findall(t)) > 0.2 * max(len(re.sub(r"\s", "", t)), 1) else "en"


# ---- 半角标点归一（deslop.py 也用这一份）----
_CJK = "\u4e00-\u9fff"
_PROTECT = re.compile(r"`[^`\n]*`|https?://[A-Za-z0-9._~:/?#@$&'*+=%-]+|\]\([^)\s]*\)")
_HALF = [
    (re.compile(r"(?<=[" + _CJK + r"”）)」])\.(?=\s|$|[" + _CJK + r"“（(「*])"), "。"),
    (re.compile(r"(?<=[A-Za-z0-9_])\.(?=[" + _CJK + r"])"), "。"),
    (re.compile(r"(?<=[" + _CJK + r"”）)」]),|,(?=[" + _CJK + r"“])"), "，"),
]
for _a, _b in ((";", "；"), ("?", "？"), ("!", "！")):
    _HALF.append((re.compile(r"(?<=[" + _CJK + r"”）)」])" + re.escape(_a) + r"|" + re.escape(_a) + r"(?=[" + _CJK + r"])"), _b))


def normalize_punct(text):
    half = len(re.findall(r"(?<=[" + _CJK + r"]),|,(?=[" + _CJK + r"])", text))
    if half <= text.count("，"):
        return text
    out, last = [], 0
    for m in _PROTECT.finditer(text):
        out.append(_norm_seg(text[last:m.start()])); out.append(m.group()); last = m.end()
    out.append(_norm_seg(text[last:]))
    return "".join(out)


def _norm_seg(seg):
    for pat, rep in _HALF:
        seg = pat.sub(rep, seg)
    return seg


def front(t, lang):
    if lang == "zh":
        t = normalize_punct(t)
    rx, cap = (HAN, FRONT_ZH) if lang == "zh" else (WORD, FRONT_EN)
    n = 0
    for m in rx.finditer(t):
        n += 1
        if n == cap:
            return t[:m.end()], n
    return t, n


def nb_sf(c, mu, r):
    """负二项 P(X>=c)，均值 mu，方差 mu + mu²/r。"""
    if c <= 0:
        return 1.0
    p = r / (r + mu)
    lp, s = r * math.log(max(p, 1e-15)), 0.0
    for i in range(int(c)):
        s += math.exp(lp)
        lp += math.log((i + r) / (i + 1)) + math.log(max(1 - p, 1e-15))
    return max(0.0, 1.0 - s)


UNJUDGED = 3   # 正文太短、没有判定时的退出码，与“没有问题”的 0 分开
_CACHE = {}


def patterns(lang, base=None):
    if lang not in _CACHE:
        if lang == "zh":
            _CACHE[lang] = {"zh.frames": {k: re.compile(v) for k, v in ZH_FRAMES.items()}}
        else:
            b = (base or baselines())["en"]
            _CACHE[lang] = {"en.tail": {"tail": re.compile(EN_TAIL % "|".join(b["verbs"]), re.I)},
                            "en.lexicon": {"marker": re.compile(r"\b(?:%s)\b" % "|".join(b["lexicon"]), re.I)},
                            "en.triad": {"triad": re.compile(EN_TRIAD)}}
    return _CACHE[lang]


def hits(text, lang, base=None):
    """{规则: [(句框名, 命中文字, 位置)]}"""
    if lang == "en":
        text = re.sub(r"\s+", " ", text)
    return {rule: sorted(((k, m.group().strip(), m.start()) for k, rx in rxs.items() for m in rx.finditer(text)), key=lambda x: x[2])
            for rule, rxs in patterns(lang, base).items()}


def check_text(text, base=None):
    base = base or baselines()
    lang = lang_of(text)
    win, n = front(text, lang)
    out = []
    for rule, hs in hits(win, lang, base).items():
        f = base["rules"][rule]
        mu = f["mu_per_1000"] * n / 1000
        p, kinds = nb_sf(len(hs), mu, f["r"]), len({k for k, _, _ in hs})
        bad = n >= f["min_len"] and len(hs) >= f["min_hits"] and kinds >= f.get("min_kinds", 1) and p < f["alpha"]
        out.append(dict(rule=rule, over=bad, count=len(hs), kinds=kinds, expected=round(mu, 1), p=round(p, 3), hits=hs))
    return lang, n, out


def report(text, as_json=False):
    lang, n, rows = check_text(text)
    need = baselines()["rules"][rows[0]["rule"]]["min_len"]
    judged = n >= need
    status = int(any(r["over"] for r in rows)) if judged else UNJUDGED
    if as_json:
        print(json.dumps(dict(lang=lang, units=n, judged=judged, rules=rows), ensure_ascii=False, indent=1))
        return status
    print(f"论文前部 {n} {'字' if lang == 'zh' else '词'}（摘要加引言），对照 2022 年及以前的人写论文")
    if not judged:
        print(f"  正文少于 {need} {'字' if lang == 'zh' else '词'}，各项都不判定。检查是否传入了主文件，或摘要、引言是否放在没找到的子文件里。")
    for r in rows:
        print(f"{'!' if r['over'] else ' '} {r['rule']}: {r['count']} 处，同长度人写期望 {r['expected']}，P(≥{r['count']})={r['p']:.3f}{'  ← 越线' if r['over'] else ''}")
        if r["over"]:
            print("    改法：" + FIX[r["rule"]])
            for k, s, _ in r["hits"][:12]:
                print(f"    [{k}] {s[:70]}")
    return status


def selftest():
    bad = 0
    slop_zh = ("钢筋锈蚀具有重要的工程意义。现有研究多集中于单一环境，对耦合作用的研究相对不足。然而，长期数据仍较缺乏。"
               "鉴于此，本文开展试验。基于上述背景，本文建立模型，可为工程维护提供参考。保护层是结构耐久性的关键环节。") + "试件在盐雾箱内养护九十天，每十天取样称重一次。" * 25
    plain_zh = "我们在三个数据集上比较两种切分方法。第一种按字切分，第二种按词切分。测试集包含两千句新闻。" * 16
    slop_en = ("We propose a framework that leverages diverse signals, enabling robust transfer across tasks. It enhances recall, highlighting the crucial role of context. "
               "These findings reveal a promising direction, offering comprehensive insights, scalable training, and superior accuracy. ") * 9
    plain_en = ("We train a tagger on newswire and test it on email. The tagger reads one sentence at a time. Errors fall when we add a small list of names. "
                "Because the list is short, we wrote it by hand in one afternoon. ") * 9
    for name, t, want in (("zh+", slop_zh, True), ("zh-", plain_zh, False), ("en+", slop_en, True), ("en-", plain_en, False)):
        got = any(r["over"] for r in check_text(t)[2])
        if got != want:
            print("FAIL", name, [(r["rule"], r["count"], r["p"]) for r in check_text(t)[2]])
            bad += 1
    if abs(nb_sf(1, 1.0, 1.0) - 0.5) > 1e-9 or nb_sf(0, 3, 1) != 1.0:
        print("FAIL nb_sf"); bad += 1
    if "cite" in strip_tex(r"\begin{document}\section{A}Text \cite{x} here. % note") or lang_of("本文提出方法") != "zh":
        print("FAIL strip/lang"); bad += 1
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / "sec").mkdir()
        (Path(d) / "sec" / "intro.tex").write_text(slop_en, encoding="utf-8")
        (Path(d) / "main.tex").write_text(r"\begin{document}\section{Introduction}\input{sec/intro}\end{document}", encoding="utf-8")
        if not any(r["over"] for r in check_text(load(Path(d) / "main.tex"))[2]):
            print("FAIL input 展开"); bad += 1
        doc = r"\documentclass{article}\begin{document}%s\end{document}"
        two = plain_en + r" It costs \$5. " + slop_en + r" It costs \$6."
        (Path(d) / "loop.tex").write_text(doc % r"\input sec/intro \input{loop}\import{sec/}{intro}", encoding="utf-8")
        cases = {"美元号": (doc % (r"\section{A}" + two), len(WORD.findall(two))),
                 "abstract 命令": (doc % (r"\abstract{" + slop_en + r"}\section{A}" + plain_en), len(WORD.findall(slop_en + plain_en))),
                 "导言区摘要": (r"\abstract{" + slop_en + "}" + doc % (r"\section{A}" + plain_en), len(WORD.findall(slop_en + plain_en)))}
        for name, (t, want) in cases.items():
            if len(WORD.findall(strip_tex(t))) != want:
                print("FAIL", name, len(WORD.findall(strip_tex(t))), want); bad += 1
        if len(WORD.findall(load(Path(d) / "loop.tex"))) != len(WORD.findall(slop_en)):
            print("FAIL 无花括号 input、import 或循环引用"); bad += 1
        for enc in ("gb18030", "utf-16"):
            (Path(d) / "z.md").write_bytes(slop_zh.encode(enc))
            if load(Path(d) / "z.md") != slop_zh:
                print("FAIL 编码", enc); bad += 1
    half = slop_zh.replace("，", ",").replace("。", ".")
    if [r["count"] for r in check_text(half)[2]] != [r["count"] for r in check_text(slop_zh)[2]]:
        print("FAIL 半角标点"); bad += 1
    print("selftest OK" if not bad else f"selftest FAILED {bad}")
    return 2 if bad else 0


INPUT = re.compile(r"\\(?:sub)?import\*?\s*\{([^}]*)\}\s*\{([^}]*)\}|\\(?:input|include|subfile)(?![A-Za-z])\s*(?:\{([^}]*)\}|([^\s{}\\]+))")


def expand_inputs(t, root, seen=None, missing=None):
    r"""把 \input、\include、\subfile、\import 换成子文件内容，相对主文件目录查找。每个文件只展开一次，找不到的记进 missing。"""
    seen, missing = set() if seen is None else seen, [] if missing is None else missing

    def sub(m):
        name = ((m[1] + "/" + m[2]) if m[1] is not None else (m[3] or m[4] or "")).strip()
        f = next((c for c in (root / (name + ".tex"), root / name) if c.is_file()), None)
        if f is None:
            missing.append(name)
            return " "
        if f.resolve() in seen:
            return " "
        seen.add(f.resolve())
        return expand_inputs(read_text(f), root, seen, missing)

    return INPUT.sub(sub, re.sub(r"(?<!\\)%.*", "", t))


def read_text(path):
    """依次按 BOM、UTF-8、GB18030 解码；都不成立就报错，不让乱码稿显示为没有问题。"""
    raw = Path(path).read_bytes()
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16")
    for enc in ("utf-8-sig", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            pass
    raise OSError(0, "编码无法识别，请转成 UTF-8", str(path))


def load(path):
    path = Path(path)
    t = read_text(path)
    if path.suffix != ".tex":
        return strip_md(t)
    missing = []
    t = expand_inputs(t, path.resolve().parent, {path.resolve()}, missing)
    if missing:
        print(f"提示：没找到子文件 {'、'.join(missing[:5])}，这部分没有检查。", file=sys.stderr)
    return strip_tex(t)


def main():
    a = sys.argv[1:]
    if a[:1] == ["--selftest"]:
        return selftest()
    if len(a) >= 2 and a[0] == "check":
        try:
            return report(load(a[1]), "--json" in a)
        except OSError as e:
            print(f"读不了文件：{e.filename}（{e.strerror}）", file=sys.stderr)
            return 2
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
