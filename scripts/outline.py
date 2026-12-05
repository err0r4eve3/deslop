"""大纲与篇章检查：把稿件的结构量出来，对照成品的常见范围。规则和出处见 references/outline.md。

    python3 outline.py <文件.md|.tex> --genre blog|essay|paper|report
    python3 outline.py --selftest

只报告，不改稿。超出范围的项标 ←。退出码：有硬提示 1，否则 0。
"""
import re
import statistics as st
import sys
from pathlib import Path

HAN = re.compile(r"[一-鿿]")
ROLE = [
    ("结论", r"结论|结束语|总结|展望|conclu|summary|future work"),
    ("讨论", r"讨论|局限|不足|评价|discussion|limitation"),
    ("相关工作", r"相关工作|研究现状|文献综述|related|prior work"),
    ("引言", r"引言|绪论|前言|背景|问题重述|introduction|motivation"),
    ("实验", r"实验|结果|仿真|验证|评估|experiment|evaluation|result"),
    ("方法", r"方法|模型|算法|框架|设计|求解|method|approach|model"),
]


def size(t):
    return len(HAN.findall(t)) + len(re.findall(r"[A-Za-z]{2,}", t))


def parse(text):
    """返回 [(层级, 标题, 正文)]，层级 0 是标题前的导语。"""
    if "\\section" in text:
        text = re.sub(r"\\begin\{abstract\}(.*?)\\end\{abstract\}", r"\n# 摘要\n\1\n", text, flags=re.S)
        text = re.sub(r"\\section\*?\{(.+?)\}", r"\n# \1\n", text)
        text = re.sub(r"\\subsection\*?\{(.+?)\}", r"\n## \1\n", text)
        text = re.sub(r"\\subsubsection\*?\{(.+?)\}", r"\n### \1\n", text)
        text = re.sub(r"(?m)(?<!\\)%.*$", "", text)
    secs, cur = [], [0, "", []]
    lines = text.split("\n")
    title_seen = False
    for line in lines:
        m = re.match(r"^(#{1,6})\s+(.+?)\s*#*$", line)
        if m:
            lvl = len(m.group(1))
            if lvl == 1 and not title_seen and "\\section" not in text and sum(1 for l in lines if l.startswith("# ")) == 1:
                title_seen = True
                cur[1] = m.group(2)
                continue
            secs.append(tuple(cur[:2]) + ("\n".join(cur[2]),))
            cur = [lvl, m.group(2), []]
        else:
            cur[2].append(line)
    secs.append(tuple(cur[:2]) + ("\n".join(cur[2]),))
    return secs


def role(title):
    for name, pat in ROLE:
        if re.search(pat, title, re.I):
            return name
    return "其他"


def paras(body):
    return [p.strip() for p in re.split(r"\n\s*\n|\n", body) if size(p) >= 8 and not p.strip().startswith(("|", "```", "!", "-", "*", "$"))]


def sents(p):
    return [s for s in re.findall(r"[^。！？!?.]+[。！？!?.]?", p) if size(s) >= 4]


def report(rows):
    hard = 0
    for name, val, lo, hi, is_hard, note in rows:
        flag = ""
        if (lo is not None and val < lo) or (hi is not None and val > hi):
            flag = "←" + (" 硬提示" if is_hard else "")
            hard += is_hard
        rng = f"{'' if lo is None else lo}–{'' if hi is None else hi}"
        v = f"{val:.1f}" if isinstance(val, float) else str(val)
        print(f"  {name}: {v}（常见范围 {rng}）{flag} {note if flag else ''}")
    return hard


def check(text, genre):
    secs = parse(text)
    total = max(sum(size(b) for _, _, b in secs), 1)
    k = total / 1000
    top_lvl = min([l for l, _, _ in secs if l > 0], default=1)
    tops = [(t, b) for l, t, b in secs if l == top_lvl]
    heads = [t for l, t, _ in secs if l > 0]
    allp = [p for _, _, b in secs for p in paras(b)]
    plen = [size(p) for p in allp]
    title = secs[0][1] if secs else ""
    rows = []
    if genre in ("blog", "essay"):
        sec_len = []
        cur = 0
        for l, t, b in secs:
            if l > 0:
                sec_len.append(size(b))
        first3 = "".join(sents(allp[0])[:3]) if allp else ""
        first_person = bool(re.search(r"我|我们|\bI\b|\bwe\b|\bmy\b", first3, re.I))
        trans = sum(1 for p in allp if re.match(r"但是?|可是|不过|所以|于是|那么|然而|后来|这时|But\b|So\b|Then\b|However", p))
        personal = sum(1 for p in allp for s in sents(p) if re.search(r"我|我们|\bI\b|\bwe\b", s) and re.search(r"\d|去年|今年|上周|当时|后来|那天|昨天|之前|试了|发现|花了", s))
        rows += [
            ("小标题/千字", len(heads) / k, None, 5.0, True, "小标题太密，像模板文；合并小节"),
            ("每节长度中位", float(st.median(sec_len)) if sec_len else float(total), 290, None, bool(sec_len), "每节太短；一节至少写够 450 字"),
            ("前三句有第一人称或亲历", int(first_person), 1, None, False, "开头三句里写一件自己做过或看到的事"),
            ("“你”/千字", len(re.findall(r"你|\byou\b", text, re.I)) / k, None, 3.9 if HAN.search(text) else 16.8, False, "对读者说话太多；改成陈述自己的事"),
            ("亲身经历句/千字", personal / k, 2.5, None, False, "观点后面补上得出它的经历"),
            ("段首承接比例%", trans * 100 / max(len(allp), 1), 5.0, None, False, "段与段之间缺承接；用“但是／所以／后来”接上一段"),
            ("首段长度", size(allp[0]) if allp else 0, None, 112, False, "首段太长"),
            ("末段长度", size(allp[-1]) if allp else 0, None, 125, False, "末段太长；收在最后一个事实或下一步上"),
            ("标题含“N 个/N 条”", int(bool(re.search(r"\d+\s*(?:个|条|种|招|点)|[一二三四五六七八九十]+(?:个|条|种|招)", title))), None, 0, True, "清单式标题是模板文标志"),
            ("段长中位", float(st.median(plen)) if plen else 0.0, 25, 132, False, "段落过短或过长"),
        ]
    else:
        share = {}
        for t, b in tops:
            # 一级节的字数含其下属小节
            pass
        cur_role, acc = None, {}
        for l, t, b in secs:
            if l == top_lvl:
                cur_role = role(t)
            if l >= top_lvl and cur_role:
                acc[cur_role] = acc.get(cur_role, 0) + size(b)
        body_total = max(sum(acc.values()), 1)
        share = {r: v * 100 / body_total for r, v in acc.items()}
        top_sizes = {}
        cur = None
        for l, t, b in secs:
            if l == top_lvl:
                cur = t
            if cur:
                top_sizes[cur] = top_sizes.get(cur, 0) + size(b)
        abstract = next((b for l, t, b in secs if re.search(r"摘\s*要|abstract", t, re.I)), "")
        n_top = len([t for t, _ in tops if not re.search(r"摘\s*要|abstract|参考文献|references|附录|appendix", t, re.I)])
        first_num = re.search(r"\d+(?:\.\d+)?\s*(?:%|倍|×|ms|s\b)", re.sub(r"(?s)^.*?(?=\n#)", "", text, count=1))
        claims = [s for p in allp for s in sents(p) if re.search(r"表明|说明|优于|提升|降低|显著|证明|outperform|improv|show", s)]
        ev = sum(1 for s in claims if re.search(r"\d|图\s*\d|表\s*\d|\[\d+\]|Fig|Table|\\cite|\\ref", s))
        where = sum(1 for p in allp if re.match(r"其中|式中|where\b", p))
        rows += [
            ("一级章节数", n_top, 3, 11, False, "章节过少或过多"),
            ("标题最大层级", max([l for l, _, _ in secs] + [1]) - top_lvl + 1, None, 3, False, "标题层级过深"),
            ("引言占比%", share.get("引言", 0.0), 5.0, 25.0, True, "引言常见 9–22%"),
            ("结论占比%", share.get("结论", 0.0), 1.0, 9.0, False, "结论常见 1–9%"),
            ("最长一节占比%", max(top_sizes.values(), default=0) * 100 / body_total, None, 60.0, True, "一节超过正文六成；拆开"),
            ("摘要句数", len(sents(abstract)), 3 if abstract else None, 9 if genre == "paper" and abstract else None, False, "摘要常见 4–9 句（国赛另算）"),
            ("摘要含结果数字", int(bool(re.search(r"\d", abstract))) if abstract else 1, 1, None, False, "摘要里写出一个结果数字"),
            ("首个结果数字位置%", (first_num.start() * 100 / max(len(text), 1)) if first_num else 100.0, None, 50.0, True, "结果出现得太晚"),
            ("论断带证据比例%", ev * 100 / max(len(claims), 1) if claims else 100.0, 30.0, None, True, "论断后面缺数字、引用或图表"),
            ("“其中……”独立成段%", where * 100 / max(len(allp), 1), None, 15.0, False, "公式后的“其中……”并入公式所在段"),
            ("超长段比例%", sum(1 for x in plen if x > 450) * 100 / max(len(plen), 1), None, 10.0, False, "超过 450 字的段太多"),
            ("段长中位", float(st.median(plen)) if plen else 0.0, 50, 204, False, "段落过短或过长"),
        ]
        if genre == "report":
            lead = "".join(allp[:3])
            rows.append(("开篇三段内有结论", int(bool(re.search(r"结论|发现|建议|主要|总体|核心|we found|key finding|in short", lead, re.I))), 1, None, False, "报告结论先行：把主要结论放到开头"))
        syn = [0 if re.search(r"[。？?！!]$|是|了|吗", t) and len(t) > 12 else 1 for t in heads]
        rows.append(("标题为名词短语的比例%", sum(syn) * 100 / max(len(syn), 1), 67.0 if genre == "paper" else None, None, False, "论文标题用名词短语"))
    print(f"体裁 {genre}，正文约 {total} 字，标题 {len(heads)} 个，段落 {len(allp)} 段")
    hard = report(rows)
    print(f"硬提示 {hard} 项")
    return 1 if hard else 0


def selftest():
    good = "# 排查一次内存泄漏\n\n上周三我在看监控，发现服务内存每小时涨 200MB。" + "我先看了堆快照，对比了两次的差异，发现连接对象一直在涨。" * 12 + "\n\n但是重启之后问题又出现了。" + "后来我在连接池里加了日志，花了两天定位到一个没有关闭的游标。" * 12 + "\n"
    bad = "# 提升效率的 7 个方法\n\n你是否也常常觉得时间不够用？\n\n" + "".join(f"## 方法{i}\n\n你需要学会专注，这很重要。\n\n" for i in range(1, 8))
    import io, contextlib
    out = []
    for t in (good, bad):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            out.append(check(t, "blog"))
    paper = "# 摘要\n\n本文提出一种方法。实验表明准确率提升 3.2%。方法简单。结果稳定。\n\n# 引言\n\n" + "长序列建模的计算量随长度平方增长。" * 30 + "\n\n# 方法\n\n" + "我们把注意力限制在固定窗口内，复杂度降到线性，速度提升 2.1 倍，见表 1。" * 60 + "\n\n# 实验\n\n" + "在三个数据集上，速度提升 2.1 倍，见图 2。" * 60 + "\n\n# 结论\n\n" + "本文方法在保持精度的同时降低了计算量。" * 6 + "\n"
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        out.append(check(paper, "paper"))
    ok = out == [0, 1, 0]
    print("selftest OK" if ok else f"selftest FAILED {out}\n{buf.getvalue()}")
    return 0 if ok else 2



def _cli():
    a = sys.argv[1:]
    if not a or a[0] in ("-h", "--help"):
        print(__doc__); sys.exit(0)
    if a[0] == "--selftest":
        sys.exit(selftest())
    g = a[a.index("--genre") + 1] if "--genre" in a else "blog"
    sys.exit(check(Path(a[0]).read_text(errors="replace"), g))


def _guard(fn):
    """缺参数、文件不存在或读不了时给一行可操作的报错（退出码 2），不抛 Traceback。"""
    try:
        return fn()
    except (IndexError, FileNotFoundError, IsADirectoryError, PermissionError) as e:
        name = getattr(e, "filename", None)
        print(("找不到或读不了文件：" + str(name)) if name else "缺少参数", file=sys.stderr)
        print("用法：python3 outline.py <文件> [--genre blog]", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(_guard(_cli))
