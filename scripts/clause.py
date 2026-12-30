#!/usr/bin/env python3
"""换主语裸接：句首、逗号后以新名词作主语起头，前 8 个字里没有任何关联词。

用法：
  clause.py <文件>             # 两项比例、重连接语密度、逐句候选
  clause.py --selftest

口径（纯标准库，2026-11-28，依据见 references/data.md“换主语裸接”）：
- 句首：段内第二句起，句子以新名词起头（开头两个字不在上一句里），
  不是连词、代词、非名词起头词，前 8 个字里也没有轻关联词（而、却、则、也、就、才、又、还、便、倒、再、仍）。
- 逗号后：逗号前的分句自带主谓（不是“在……中”“如果……”“……时”这类状语或从句），
  逗号后的分句以新名词起头，前 8 个字里没有关联词。
- “非名词起头词”表由 jieba 在 1100 多块人写和模型语料上统计导出（data/zh_nonnoun_start.txt），运行时不需要 jieba。
人写经典白话说理散文、名家短文、人写博客合并按块 P90：句首 0.20，逗号后 0.09；重连接语合并 P95 1.6/千字。
"""
import re
import sys
from pathlib import Path

HERE = Path(__file__).parent
NONNOUN = {l.strip() for l in (HERE / "data" / "zh_nonnoun_start.txt").read_text().split("\n") if l.strip() and not l.startswith("#")}

CONJ = sorted(set(
    "但 但是 可是 然而 不过 而 而且 并且 所以 因此 因为 由于 如果 要是 假如 倘若 即使 即便 哪怕 虽然 虽 尽管 于是 然后 接着 "
    "或者 还是 否则 不然 只要 只有 除非 既然 甚至 况且 何况 以及 与其 宁可 一旦 无论 不论 不管 可见 总之 那么 因而 从而 "
    "进而 以致 以便 免得 加上 再说 不但 不仅 与此同时 同时 此外 另外 另一方面 一方面 换句话说 也就是说 换言之 比如 例如 "
    "譬如 结果 其实 当然 毕竟 原来 果然 难怪 偏偏 至于 相反 反过来 反而 可".split()), key=len, reverse=True)
ANAPH = sorted(set("这 那 它 他 她 我 你 我们 你们 他们 她们 它们 咱们 大家 人家 自己 此 其 该 前者 后者 两者 对方".split()), key=len, reverse=True)
LIGHT = re.compile(r"接着|随后|后来|跟着|(?<![规原准否然])则|(?<![方顺随轻])便(?![宜利])|却|反而|而(?!言)|(?<![成造])就(?!业)|也(?!许)|才(?!能)|又|还(?![原款])|倒(?![闭入])|再|仍|同样|另")
SUB_HEAD = re.compile(r"^(?:在|当|如果|要是|假如|倘若|若|虽然|虽|尽管|因为|由于|为了|为|面对|随着|通过|对于|关于|根据|按照|除了|"
                      r"经过|等到|等|自从|即使|即便|哪怕|只要|只有|除非|一旦|无论|不论|不管|既然|凡是|像|正如|如同|比起|相比|对|从|到|"
                      r"比如|例如|譬如|至于|一方面|另一方面|首先|其次|最后|第[一二三四五六七八九十])")
SUB_TAIL = re.compile(r"(?:时|时候|之后|以后|后|之前|以前|前|中|里|上|下|来说|而言|的话|看来|为例|之际|期间|以来|起|开始|为止|似的|一样|般)$")
# 重连接语：11-27 补衔接时堆出来的那一类，人写合并 P95 1.6/千字
HEAVY = re.compile(r"也就是说|换句话说|换言之|这样一来|如此一来|相比之下|与此同时|由此可见|可见|原因在于|问题在于|关键在于|总的来说|总之|综上|"
                   r"事实上|实际上|本质上|归根结底|不仅如此|更重要的是|值得一提的是|需要注意的是|反过来说|反过来看|换个角度|从这个意义上")
HZ = re.compile(r"[一-鿿]")
STRIP = "“”\"‘’（(「《*_ 　，,、；：:"
SENT_END = re.compile(r"(?<=[。！？!?；;…])")
CL_SPLIT = re.compile(r"(?<=[，,])")
TH_SENT, TH_COMMA, TH_HEAVY = 0.20, 0.09, 1.6
MIN_PREV = 6  # 逗号前分句最少汉字数：更短的多是“其余 8 个仓库”这类话题短语


def opener(cl, prev):
    """分句起头的类别：conj anaph nonnoun np_rep np_new；以及前 8 个字里有没有轻关联词"""
    s = cl.strip().lstrip(STRIP)
    lead = re.match(r"[A-Za-z0-9][\w.\- ]*", s)
    marked = bool(LIGHT.search(s[(lead.end() if lead else 0):][:8]))
    if not s:
        return "empty", marked
    for w in CONJ:
        if s.startswith(w):
            return "conj", True
    for w in ANAPH:
        if s.startswith(w):
            return "anaph", marked
    if re.match(r"[0-9０-９]", s):
        return "nonnoun", marked
    m = re.match(r"[A-Za-z][\w.\-]*", s)
    if m:
        return ("np_rep" if m.group(0) in prev else "np_new"), marked
    for n in (4, 3, 2, 1):
        if s[:n] in NONNOUN and HZ.match(s[:n]):
            return "nonnoun", marked
    return ("np_rep" if s[:2] in prev else "np_new"), marked


def flag(sent, prev_sent):
    """一句话里的命中：返回 [('句首'|'逗号后', 分句文本)]。prev_sent 为同段上一句（段首传空串）。"""
    out = []
    parts = [p for p in CL_SPLIT.split(sent) if p.strip()]
    if not parts or len(HZ.findall(sent)) < 6 or sent.count("”") > sent.count("“") or sent.lstrip().startswith(("……", "...")):
        return out
    if prev_sent:
        k, m = opener(parts[0], prev_sent)
        if k == "np_new" and not m:
            out.append(("句首", parts[0]))
    for i in range(1, len(parts)):
        cur = parts[i]
        if len(HZ.findall(cur)) < 3:
            continue
        pb = parts[i - 1].rstrip("，,").strip().lstrip(STRIP)
        if len(HZ.findall(pb)) < MIN_PREV or SUB_HEAD.match(pb) or SUB_TAIL.search(pb) or SUB_HEAD.match(parts[0].lstrip(STRIP)):
            continue
        k, m = opener(cur, "".join(parts[:i]))
        if k == "np_new" and not m:
            out.append(("逗号后", cur))
    return out


def sentences(text):
    """(段内上一句, 句子)。跳过代码块、标题、表格、引用、列表。"""
    in_code = False
    for line in text.split("\n"):
        s = line.strip()
        if s.startswith("```"):
            in_code = not in_code
            continue
        if in_code or not s or s.startswith(("#", "|", ">", "!", "<", "---")) or re.match(r"^(?:[-*•+]|\d+[.、)])\s", s):
            continue
        s = re.sub(r"`([^`]*)`", r"\1", s).replace("**", "")
        prev = ""
        for x in SENT_END.split(s):
            x = x.strip()
            if len(HZ.findall(x)) < 6:
                continue
            yield prev, x
            prev = x


def counts(text):
    """返回 ((句首裸接数, 句首总转换数), (逗号后裸接数, 逗号后总分句数), hits)。供 Beta-Binomial 检验使用。"""
    n_s = n_c = b_s = b_c = 0
    hits = []
    for prev, s in sentences(text):
        parts = [p for p in CL_SPLIT.split(s) if p.strip()]
        n_s += bool(prev)
        n_c += sum(1 for p in parts[1:] if len(HZ.findall(p)) >= 3)
        f = flag(s, prev)
        b_s += sum(1 for k, _ in f if k == "句首")
        b_c += sum(1 for k, _ in f if k == "逗号后")
        if f:
            hits.append((s, f))
    return (b_s, n_s), (b_c, n_c), hits


def measure(text):
    (b_s, n_s), (b_c, n_c), hits = counts(text)
    hz = len(HZ.findall(text)) or 1
    return {"句首裸换主语": b_s / n_s if n_s else 0.0, "逗号后裸换主语": b_c / n_c if n_c else 0.0,
            "重连接语": len(HEAVY.findall(text)) * 1000 / hz}, hits


def selftest():
    bad = 0
    pos = ["它两次运行有将近一半的发现重合，公理设计两次只重合了 4 个，各自命中的环也错开了。",
           "我的全局配置里没有编译器和类型系统，poteto 的四层落到这里变成三层。",
           "hook 只能看到 Write 和 Edit 这类工具的参数，Bash 里的重定向和 cp 它看不到。"]
    neg = ["研究者在学术领域造出基模友好的评测题，而我在日常coding时把模糊的架构审查改成了可量化的题目。",
           "单点审查看到的是一个个孤立的点，矩阵则把这些散落的点连成了环。",
           "8 天前的一次安全审计已经碰到了这个问题，却把它当成了竞态问题。",
           "在目标设计里，合伙人改为只允许停用。"]
    for s in pos:
        if not flag(s, ""):
            print("漏报", s); bad += 1
    for s in neg:
        if flag(s, ""):
            print("误报", s, flag(s, "")); bad += 1
    print("selftest OK" if not bad else f"selftest FAILED {bad}")
    return 2 if bad else 0



def _cli():
    a = sys.argv[1:]
    if not a or a[0] in ("-h", "--help"):
        print(__doc__); sys.exit(0)
    if a[0] == "--selftest":
        sys.exit(selftest())
    m, hits = measure(Path(a[0]).read_text(errors="replace"))
    print(f"句首裸换主语 {m['句首裸换主语']:.3f}（人写 P90 {TH_SENT}）  逗号后裸换主语 {m['逗号后裸换主语']:.3f}（P90 {TH_COMMA}）  "
          f"重连接语 {m['重连接语']:.2f}/千字（P95 {TH_HEAVY}）")
    for s, f in hits:
        print(f"[{'、'.join(k for k, _ in f)}] {s[:90]}")


def _guard(fn):
    """缺参数、文件不存在或读不了时给一行可操作的报错（退出码 2），不抛 Traceback。"""
    try:
        return fn()
    except (IndexError, FileNotFoundError, IsADirectoryError, PermissionError) as e:
        name = getattr(e, "filename", None)
        print(("找不到或读不了文件：" + str(name)) if name else "缺少参数", file=sys.stderr)
        print("用法：python3 clause.py <文件>", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(_guard(_cli))
