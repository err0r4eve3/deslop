"""去 slop 流水线：代码查，代码改能确定的，剩下的拆成逐句小任务交给小模型，再由代码验收。

    python3 deslop.py check  <文件> [--genre blog|paper|report|slides|speech|other]
        逐句命中 + 全文密度指标（对照人写基线）。退出码：有硬性命中 1，否则 0。
    python3 deslop.py fix    <文件> [--write]
        自动修正确定性的问题（删起手式、提示语、免责括注、路标句、客服收尾等）。默认只打印差异。
    python3 deslop.py card   <文件> [--genre ...] > card.txt
        把剩余命中做成逐句任务卡：编号、原句、一行指令。交给 Haiku 级模型，只要它回“编号<TAB>新句”。
    python3 deslop.py apply  <文件> <回答文件> [--write]
        合并回答。每句先过代码验收（数字、专名、限定词都在，命中已消除，长度没有暴涨），不合格的保留原句。
    python3 deslop.py --selftest

设计原则：规则能写成正则的全部由代码执行；模型只做“改写这一句”的小任务，改完由代码验收。
"""
import difflib
import importlib.util
import math
import re
import statistics as st
import sys
from pathlib import Path

HERE = Path(__file__).parent


def _load(name, fn):
    spec = importlib.util.spec_from_file_location(name, HERE / fn)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


scan = _load("scan", "scan.py")
clause = _load("clause", "clause.py")
HAN = re.compile(r"[一-鿿]")
SENT = re.compile(r"[^。！？!?\n]+[。！？!?]*[”’」）)]*")
HEDGE = re.compile(r"可能|也许|或许|大概|大约|似乎|恐怕|未必|通常|往往|一般|多半|据说|约|左右|近")

# 体裁 → 停用的规则前缀
GENRE_OFF = {
    "blog": ["D6", "D7", "P14", "R6"],
    "paper": ["P16", "W2", "T1"],
    "report": ["P16", "T1"],
    "slides": ["R2", "R3", "R10", "R11", "R17", "T1"],
    "speech": ["R2", "R3", "R4", "R5", "R6", "R7", "R8", "R10", "R11", "W1 ", "T1"],
    "other": [],
}
# 命中即改（硬性）；其余按密度或人工判断
HARD_CODES = {"D1", "D2", "D3", "D4", "D5", "D8", "D11", "D13", "R1", "R5", "R7", "R9", "W1", "W2", "W4", "W7", "P16"}
HARD_NAMES = ("R10 复述句", "R10 双层引导", "R10 冗余引导", "R10 话题壳", "R10 当")


def is_hard(name):
    """按规则编号精确判断，避免 D1 把 D10 也算进去。"""
    return name.split()[0] in HARD_CODES or name.startswith(HARD_NAMES)


class _Hard(tuple):
    pass


HARD = ()

# 一行指令：给小模型看的
INSTR = {
    "R1": "删掉“不是……”那一半，直接从正面说“是什么”。被否定的说法在别处真有人主张时保留原句。",
    "D10": "换成意思相同的肯定说法。否定本身是结论、或是禁令时保留原句。",
    "D1": "这句只声明“没做什么”。删掉整句，回答“删除”。",
    "D2": "删掉“仅供参考／以……为准／仅用于”这类限定，只留事实。整句只有限定时回答“删除”。",
    "D5": "把句尾“依赖……假设／受限于……”的限定删掉，句子停在结论上。",
    "D8": "删掉“仍需进一步研究／有待验证”这类收尾。整句只有它时回答“删除”。",
    "D9": "删掉“官方／合规／权威”这个修饰词，其余不动。",
    "D13": "删掉交代测量过程和口径的部分（时间、次数、数据来源、口径括注），只留结果。",
    "R2": "这句顿号并列太密。保留全部并列项，一项都不能少；把这串并列挪到句末，或拆成一个总说句加一个列举句。",
    "R4": "去掉破折号：改成逗号或句号，写成完整的句子。",
    "R5": "删掉冒号前面的提示语，直接写后面的内容。",
    "R17": "冒号前是一个短标签，后面是一句完整的话，读着像笔记。把标签写进句子：用动词、介词或“的”把它和后半句连成一句，或者删掉标签里重复上一句的部分。标签和后半句的信息都保留，不加原句没有的信息。",
    "R7": "去掉“像一位……”的拟人比喻，直接写它做了什么。",
    "R8": "把“进行了／实现了／完成了……的……”改回动词（“优化了流程”）。不要补原句没有的数字。",
    "R10 长前置定语": "名词前的修饰太长。拆成两个分句，信息不增不减。",
    "R10 当": "删掉“当”和“时”，让前半句直接作分句。",
    "R10 话题壳": "删掉“对于……来说／就……而言”的壳，把对象直接放到主语位置。",
    "R10 复述句": "删掉“这意味着／这表明／换句话说”，把后面的内容并进前一句或直接陈述。",
    "R10 双层引导": "“结果表明……，说明……”只留一层：删掉“结果表明”和“说明”，直接陈述。",
    "R10 冗余引导": "删掉“最终得到／可以看出／不难发现”，让句子以条件或对象开头。",
    "W1": "删掉这个路标词（值得注意的是、综上所述、随着……的发展等），从事实起笔。",
    "W2": "这是客服式收尾。回答“删除”。",
    "W3": "“研究表明／数据显示”没有出处。删掉这个引导语，直接陈述；不要编造出处。",
    "W4": "删掉“至关重要／发挥重要作用”这类说法，写它具体起什么作用；原句没写就只保留事实部分。",
    "W5": "把“进行／作出／加以 + 名词”改回一个动词。",
    "W6": "把行话换成普通的词（痛点→问题，赋能→帮助，闭环→流程走完）。",
    "W7": "删掉“说实话／可以说／不得不说”这类口头引导。",
    "W8": "“兜底／关口／杠杆／收口／闸门／卡点／坐标系”是比喻，读者要自己翻译一遍。换成它实际指的东西（兜底→最后一道检查，关口→要过的检查，杠杆→收益大的改动，收口→收尾），只改这一个词，其余不动。",
    "T1": "这是英文术语的直译，中文技术圈通常直接写英文原词：智能体／AI 代理／编程代理→agent，子代理→subagent，基准测试→benchmark，嵌入向量→embedding。只替换这个词，其余不动。上下文、提示词、工作流、仓库、提交、微调、推理这几个中文说法是通用的，保留。",
    "P16 数量预告": "删掉数量预告（“三件事／三点”），直接列内容。",
    "P16 说教句": "这是对听众的说教。回答“删除”。",
    "P16 流程词堆叠": "去掉“先、然后、接着、再”，改成名词短语并列，每一项都保留。",
    "S1": "这句太长。拆成两到三句，每句最多 30 个字，信息不增不减。",
    "C1": "这句以新的主语直接起头，和上一句（见“上句”）之间没有关联词。按下面的顺序判断两句的关系，只加一个字词，其余不动：①两句拿两个对象在同一点上比（A 多、B 少），在这句主语后加“则”或句首加“而”；②这句和上一句的预期相反，句首加“但”或主语后加“却”；③这句是上一句的结果或接着发生的事，句首加“于是”“结果”“最后”，或主语后加“就”；④这句是上一句的原因，句首加“因为”；⑤这句和上一句说同一类事，主语后加“也”。这句只是补充、解释、举例上一句，或关系已经看得出来时，回答“保留”。拿不准时回答“保留”。不要用“也就是说／相比之下／可见／这样一来”这类长连接语。",
    "C2": "这句里逗号后的分句（见“分句”）换了新主语，前面没有关联词。按下面的顺序判断它和逗号前那个分句的关系，只加一个字词，其余不动：①两个分句拿两个对象在同一点上比（A 多、B 少），在分句主语前加“而”或主语后加“则”；②分句和前面的预期相反，加“却”或“但”；③分句是前面的结果，加“所以”“结果”，或在主语后加“就”；④分句和前面说同一类事，主语后加“也”。分句只是补充、解释、举例前面的内容，或关系已经看得出来时，回答“保留”。拿不准时回答“保留”。不要用“也就是说／相比之下／可见／这样一来”这类长连接语。",
}


def instr(name):
    for k in sorted(INSTR, key=len, reverse=True):
        if name.startswith(k):
            return INSTR[k]
    return "按规则改写这一句，信息不增不减。"


def is_prose(line):
    s = line.strip()
    return bool(s) and not s.startswith(("#", "|", "```", ">", "!", "---", "\\")) and len(HAN.findall(s)) >= 4


LISTLINE = re.compile(r"^\s*(?:[-*•]|\d+[.、)])\s")

# 句首关系词：连词、介词短语、时间词起句（见 references/data.md“句首关系词”）
OPENER = re.compile(
    r"(?:也就是说|换句话说|与此同时|另一方面|一方面|总的来说|这样一来|如此一来|回到正题|反过来|但是|可是|不过|然而|而且|并且|另外|此外|同时|"
    r"因此|所以|于是|因为|由于|如果|要是|假如|即使|即便|哪怕|虽然|尽管|既然|只要|只有|除非|否则|总之|其实|毕竟|当然|甚至|那么|然后|接着|"
    r"随后|最后|最终|首先|其次|还有|换言之|比如|例如|好在|只是|原来|本来|可见|不然|况且|何况|但|而(?![言已后立])|"
    r"对于|关于|按照|根据|依据|为了|随着|通过|经过|除了|自从|针对|基于|沿着|等到|到了|"
    r"(?:在|从|当)(?!于|而|然|时|前|初|下|比|对象)|(?:对|把|和|跟)[^，。！？\n]{1,15}，|"
    r"今天|昨天|现在|当时|后来|之前|此前|以前|之后|目前|最近|如今|那时|这时|此时|当初|早在|起初|一开始|最初|当年|今年|去年|过去|"
    r"\d{4} ?年|\d{1,2} ?月|\d{1,2} ?[日号])")


def opener_rate(text):
    """正文句（列表行除外）里以关系词起句的句数，每千字。"""
    lines = text.split("\n")
    n = hit = 0
    for ln, _, _, s in iter_sentences(text):
        if LISTLINE.match(lines[ln - 1]):
            continue
        n += len(HAN.findall(s))
        hit += bool(OPENER.match(s.strip().lstrip("“”\"'（(「*_ ")))
    return hit * 1000 / n if n else 0


def iter_sentences(text):
    """产出 (行号, 句子起止在全文的位置, 句子)。只看正文行。"""
    pos = 0
    in_code = False
    for i, line in enumerate(text.split("\n")):
        if line.strip().startswith("```"):
            in_code = not in_code
        if not in_code and is_prose(line):
            body = re.sub(r"^\s*(?:[-*•]|\d+[.、)])\s+", "", line)
            off = len(line) - len(body)
            for m in SENT.finditer(body):
                s = m.group()
                if len(HAN.findall(s)) >= 4:
                    yield i + 1, pos + off + m.start(), pos + off + m.end(), s
        pos += len(line) + 1


def hits_of(sent, off=(), in_list=False):
    out = []
    if not in_list and not any("R17".startswith(p) or p.startswith("R17") for p in off) and scan.label_colon(sent):
        out.append("R17 标签冒号")
    for name, rx in scan.RULES.items():
        if any(name.startswith(p) for p in off):
            continue
        if name.startswith(("D6", "D7", "D12", "R5 空转句", "P16 判断句副标题")):
            continue
        if rx.search(sent):
            if name in scan.NEED_NO_NUM and re.search(r"\d", sent):
                continue
            if name.startswith("R2") and sent.lstrip().startswith(("-", "*")):
                continue
            out.append(name)
    return out


# R20 泛泛段（Addy Osmani 的粘贴测试：这段能原样粘进别人写同一主题的文章吗）。≥50 字的正文段里找不到任何锚点就算泛泛：
# 数字、拉丁词、引号书名号、第一人称、亲历时间词、口吻词。至少 4 个合格段才计算。
# 校准（2026-12-11，MISC/deslop-goodwriting-20261211）：人写博客整篇 P90 25.6%；越线率 800 字块 人写博客 11%、名家短文 6%、Codex 34%，
# 1500 字块 10%、11%、40%（chunkcheck.py，走本函数）。Claude 技术分享稿 0/12 越线：稿里数字和英文词多，这项抓不到它，只抓通用说明文。
GENERIC_ANCHOR = re.compile(
    r"\d|[A-Za-z]{2,}|[“「《]|我们?(?:[^，。]{0,6})(?:试|做|用|看|发现|遇到|花|写|测|问|去|改|跑|读|记得|当时)|去年|今年|上周|上个月|当时|那天|那次|有一次|后来|昨天|小时候|那年"
    r"|我|咱|对吧|是吧|(?<![吗])吗(?!啡)|呢(?![子绒])|吧[，。！？]|啊|呀|嘛|？|！")
GENERIC_MIN_PARAS = 4


def generic_paras(text):
    """返回 (泛泛段比例%, [(行号, 段落)], 合格段数)。合格段少于 GENERIC_MIN_PARAS 时比例记 0。"""
    long, bad = 0, []
    for i, l in enumerate(text.split("\n"), 1):
        if not is_prose(l) or LISTLINE.match(l) or l.lstrip().startswith((">", "|")) or len(HAN.findall(l)) < 50:
            continue
        long += 1
        if not GENERIC_ANCHOR.search(l):
            bad.append((i, l.strip()))
    return (100 * len(bad) / long if long >= GENERIC_MIN_PARAS else 0.0), bad, long


def density(text):
    n = max(len(HAN.findall(text)), 1)
    k = n / 1000
    sl = [len(HAN.findall(s)) for _, _, _, s in iter_sentences(text)]
    cv = (st.pstdev(sl) / st.mean(sl)) if len(sl) > 3 else 0
    paras = [len(HAN.findall(l)) for l in text.split("\n") if is_prose(l)]
    c = lambda pat: len(re.findall(pat, text)) / k
    lines = text.split("\n")
    return {
        "翻案腔": c(scan.LINE_RULES["R1 翻案腔"]), "否定陈述": c(scan.LINE_RULES["D10 否定陈述"]),
        "顿号罗列": c(scan.LINE_RULES["R2 顿号罗列"]), "分号": c("；"),
        "模糊限制语": c(r"可能|也许|或许|大概|大约|似乎|好像|恐怕|未必|通常|往往|一般|多半|据说|在一定程度上"),
        "句首然而等": c(r"(?:^|[。！？\n」”])\s*(?:然而|因此|此外|与此同时|换言之|总而言之)"),
        "了": c("了"), "就": c("就"), "这/那": c("这|那"), "句首关系词": opener_rate(text),
        "句首因此所以": c(r"(?:^|[。！？\n])[ \t“]*(?:因此|所以)"),
        "句长中位": st.median(sl) if sl else 0, "句长CV": cv, "段长中位": st.median(paras) if paras else 0,
        **clause.measure(text)[0],
        "标签冒号": sum(scan.label_colon(s) for ln, _, _, s in iter_sentences(text) if not LISTLINE.match(lines[ln - 1])) / k,
        "加粗": c(r"\*\*[^*\n]+\*\*"), "小标题/千字": len(re.findall(r"(?m)^#{1,6}\s", text)) / k,
        "泛泛段%": generic_paras(text)[0],
    }


# 人写基线：中文博客 100 篇与公版书 71 本的 P10/P90（见 references/data.md）。(下限, 上限)，None 表示不设。
BASE = {
    "翻案腔": (None, 0.64), "否定陈述": (None, 1.23), "顿号罗列": (None, 3.53), "分号": (None, 2.41),
    "模糊限制语": (None, 4.97), "句首然而等": (None, 0.71), "了": (5.2, None), "就": (1.7, None), "这/那": (6.7, None),
    "句长CV": (0.45, None), "标签冒号": (None, 1.2), "段长中位": (None, 130), "小标题/千字": (None, 5.0), "加粗": (None, 6.0),
}
# 只对某个体裁生效的阈值。句首关系词：人写博客 100 篇 P10 5.7/千字；名家短文 P10 只有 1.5，所以只管博客和分享文。
# 句首／逗号后裸换主语（比例）：经典白话说理散文、名家短文、人写博客按块 P90；重连接语：同一批语料合并 P95（见 data.md“换主语裸接”）。
# 模糊限制语没有下限：2026-12-11 实测按负二项校正后，人写博客 1500 字块 14% 越线、名家短文 25%，模型稿 0–30%，区分不出（见 data.md）。
GENRE_BASE = {"blog": {"句首关系词": (5.7, None), "句首因此所以": (None, 2.0),  # 后者：人写博客 P90 1.97
                       "泛泛段%": (None, 25.6),
                       "句首裸换主语": (None, clause.TH_SENT), "逗号后裸换主语": (None, clause.TH_COMMA), "重连接语": (None, clause.TH_HEAVY)}}


# 衔接：logic.py 的 6 项指标里劣于人写博客中位的项数。≥5 项时提醒逐段连读。
# 校准（2026-11-27，skill-distill-2026-11-13 语料）：人写博客 98 篇 20%、名家说理 32%、Claude 带规则稿 72%、GPT 稿 45%。
# 来由：用户说“连词都被省略了，句子之间不连贯”的那版稿件 6/6，单看各项 P10 一项都没越线。
COHESION_LOW = ("线性推进%", "段间承接率%", "关系标记/千字", "因果/千字", "转折/千字")
COHESION_HIGH = ("断链率%",)


# 长度校正（2026-11-28，见 data.md“阈值的统计口径”）。固定 P90 对短稿误报高：800 字的人写博客块，翻案腔超线 16%，
# 句首然而等 15%。计数型指标按负二项（篇间率服从 gamma）算尾概率：越线还要满足“同样长度的人写稿里只有不到 10% 会这么多（或这么少）”，
# 上限另要求至少 2 处。参数：人写博客 103 篇，600/1500/4000 字块矩估计。(每千字率, gamma 形状 r)。r 越小，篇间差异越大。
NB2 = {"翻案腔": (0.227, 2.48), "否定陈述": (0.501, 1.51), "顿号罗列": (1.605, 0.64), "分号": (1.118, 0.67),
       "模糊限制语": (2.671, 2.41), "句首然而等": (0.264, 0.49), "标签冒号": (0.378, 0.67),
       "了": (10.84, 5.31), "就": (6.31, 3.37), "这/那": (12.05, 6.58)}
NB2_ALPHA = 0.10


def nb2_cdf(x, mu, r):
    """负二项 P(X<=x)，均值 mu，方差 mu + mu²/r。"""
    if x < 0:
        return 0.0
    p = r / (r + mu)
    lp, s = r * math.log(p), 0.0
    for i in range(int(x) + 1):
        s += math.exp(lp)
        lp += math.log((i + r) / (i + 1)) + math.log(1 - p)
    return min(s, 1.0)


def length_tail(k, v, n, upper):
    """返回 (是否仍越线, 说明)。v 是每千字密度，n 是汉字数。"""
    if k not in NB2:
        return True, ""
    rate, r = NB2[k]
    mu, x = rate * n / 1000, round(v * n / 1000)
    if upper:
        p = 1 - nb2_cdf(x - 1, mu, r)
        if x < 2:
            return False, f"只有 {x} 处，上限至少 2 处才算"
        return p < NB2_ALPHA, f"{x} 处，同长度人写期望 {mu:.1f}，P(≥{x})={p:.2f}"
    p = nb2_cdf(x, mu, r)
    return p < NB2_ALPHA, f"{x} 处，同长度人写期望 {mu:.1f}，P(≤{x})={p:.2f}"


# R19 正文序数枚举：正文句以“第一，”“第二，”起头。2 处以上的篇目：人写博客 1/103，Claude 同题博客 8/28（5 篇来自 haiku），Codex 博客 1/20。
# 名家短文 5/38，论文、报告、讲稿常用，所以只管 blog。
ORD_PROSE = re.compile(r"(?:^|[。！？：\n])[ \t*“]*第[一二三四五六七八九十][，,]")


def ordinal_prose(text):
    lines = text.split("\n")
    out = []
    for i, l in enumerate(lines):
        if is_prose(l) and not LISTLINE.match(l):
            t = "\n" + l.strip()
            out += [(i + 1, t[m.end() - 3:m.end() + 27].strip()) for m in ORD_PROSE.finditer(t)]
    return out


def deviations(text, genre):
    """全文密度与人写基线比较。返回 [(指标, 值, 标记, 说明)]；标记非空算一项偏离。"""
    d, n, out = density(text), len(HAN.findall(text)), []
    for k, v in d.items():
        lo, hi = GENRE_BASE.get(genre, {}).get(k, BASE.get(k, (None, None)))
        flag, note = "", ""
        if hi is not None and v > hi:
            ok, note = length_tail(k, v, n, True)
            flag = f"← 高于人写 P90 {hi}" if ok else ""
            note = note if ok else f"（超 P90，按长度未越线：{note}）"
        if lo is not None and v < lo and n >= 800:
            ok, note = length_tail(k, v, n, False)
            flag = f"← 低于人写 P10 {lo}" if ok else ""
            note = note if ok else f"（低于 P10，按长度未越线：{note}）"
        out.append((k, v, flag, note if flag or note.startswith("（") else ""))
    if genre == "blog":
        o = ordinal_prose(text)
        out.append(("正文序数枚举", len(o), "← 人写博客 99% 的篇目少于 2 处（R19）" if len(o) >= 2 else "", ""))
    return out


# 人写博客按长度切块，跑完整 cmd_check 口径（--genre blog）得到的偏离项数分布：(中位, P90)。见 data.md。
# 约 20 项各按 P10/P90 报，人写稿凭机会也会偏离两项左右，所以结论行附上这个参照。
DEV_REF = {800: (2, 4), 1500: (2, 5), 3000: (2, 5)}   # 2026-12-11 加 R20 泛泛段后重测


def dev_ref(n):
    return DEV_REF[min(DEV_REF, key=lambda s: abs(s - n))]


def cohesion(text):
    L = _load("logic", "logic.py")
    m = L.measure(text)[0]
    worse = [n for n in COHESION_LOW if m.get(n, 0) < L.MEDIAN[n]] + [n for n in COHESION_HIGH if m.get(n, 0) > L.MEDIAN[n]]
    return worse, m


def cmd_check(text, genre):
    off = GENRE_OFF.get(genre, [])
    rows, hard = [], 0
    lines = text.split("\n")
    for ln, a, b, s in iter_sentences(text):
        hs = hits_of(s, off, bool(LISTLINE.match(lines[ln - 1])))
        if hs:
            h = [x for x in hs if is_hard(x)]
            hard += bool(h)
            rows.append((ln, s, hs, bool(h)))
    d = density(text)
    print(f"## 逐句命中：{len(rows)} 句（硬性 {hard} 句）")
    for ln, s, hs, h in rows[:60]:
        print(f"{'!' if h else ' '} L{ln} [{'; '.join(x.split()[0] for x in hs)}] {s.strip()[:70]}")
    if len(rows) > 60:
        print(f"…… 另有 {len(rows) - 60} 句")
    print("\n## 全文密度（每千字；超出人写基线的标 ←）")
    dev = 0
    for k, v, flag, note in deviations(text, genre):
        dev += bool(flag)
        print(f"  {k}: {v:.2f} {flag} {note}".rstrip())
    if genre == "blog":
        for ln, s in ordinal_prose(text)[:8] if len(ordinal_prose(text)) >= 2 else []:
            print(f"    L{ln} {s}  → 把枚举写进句子，或改成列表")
    if genre == "blog" and d["泛泛段%"] > GENRE_BASE["blog"]["泛泛段%"][1]:
        print("    粘贴测试（R20）：下面的段落能原样粘进别人写同一主题的文章吗？能就补上作者独有的内容（测过的数字、做过的事、出处、判断），只取自对话、素材或用户，模型不编；找不到就列给用户问，或在自己写的稿里删段。清理别人的稿子时只报告：")
        for ln, para in generic_paras(text)[1][:8]:
            print(f"      L{ln} {para[:60]}")
    if genre == "blog" and len(HAN.findall(text)) >= 800 and (d["句首裸换主语"] > clause.TH_SENT or d["逗号后裸换主语"] > clause.TH_COMMA):
        hits = clause.measure(text)[1]
        print(f"    换主语裸接候选 {len(hits)} 句（逐句查和上一句、上一分句的关系；`card` 会出任务卡）：")
        for s, f in hits[:15]:
            print(f"      [{'、'.join(k for k, _ in f)}] {s[:70]}")
    if genre == "blog" and len(HAN.findall(text)) >= 800:
        worse, m = cohesion(text)
        flag = "← 衔接偏弱：逐段连读，补出省掉的因果、转折和承接（logic.py 看断链句）" if len(worse) >= 5 else ""
        dev += bool(flag)
        print(f"  衔接劣于人写中位: {len(worse)}/6 {flag}")
        if flag:
            print("    " + "、".join(f"{n} {m.get(n, 0):.1f}" for n in worse))
    ref = ""
    if genre == "blog":
        md, p90 = dev_ref(len(HAN.findall(text)))
        ref = f"（同长度人写博客：中位 {md}，P90 {p90}）"
    print(f"\n结论：硬性命中 {hard} 句，密度偏离 {dev} 项{ref}。")
    return 1 if hard else 0


# 软规则 → 它对应的密度指标
SOFT = {"R17": "标签冒号", "R2": "顿号罗列", "D10": "否定陈述", "R4": None, "R8": None, "R10": None, "D9": None, "W3": None, "W5": None, "W6": None}
for _k in ("R4", "R8", "R10", "D9", "W3", "W5", "W6", "W8", "T1"):
    SOFT[_k] = "__always__"

# ---- 确定性修正 ----
FIXES = [
    ("R9 起手式", r"(?:说白了|说穿了|先说结论)[，：:,]?\s*", ""),
    ("R5 提示语", r"(?:一句话(?:总结|说|概括)|简单(?:来)?说|总结一下|核心(?:是|在于)|关键(?:是|在于)|本质上|换句话说|也就是说)[：:]\s*", ""),
    ("D3 免责括注", scan.LINE_RULES["D3 免责括注"], ""),
    ("W1 路标句", r"(?:值得注意的是|需要指出的是|需要注意的是|不难看出|不难发现|毋庸置疑|众所周知|综上所述|总而言之|总的来说|归根结底)[，,：:]?\s*", ""),
    ("W7 口头引导", r"(?:说实话|坦率地说|不得不说|可以说)[，,]\s*", ""),
    ("R10 冗余引导", r"(?:最终得到|可以看出，|不难发现，?)", ""),
    ("W2 客服收尾", r"[^。！？\n]*(?:希望(?:这|以上|本文)?[^，。\n]{0,8}对(?:你|您|大家)有(?:所)?帮助|如果(?:你|您)(?:愿意|需要|想)[^。\n]{0,24}(?:我可以|可以继续|随时)|要不要我)[^。！？\n]*[。！？]?", ""),
    ("E10 聊天残留", r"(?m)^(?:Certainly!|Sure!|好的[，！,!]|当然[，！,!])[^\n]{0,40}(?:以下是|下面是|here(?:'s| is))[^\n]*\n", ""),
]


def cmd_fix(text):
    log = []
    out_lines = []
    in_code = False
    for line in text.split("\n"):
        if line.strip().startswith("```"):
            in_code = not in_code
        new = line
        if not in_code and not line.strip().startswith(("|", ">", "```")):
            for name, pat, rep in FIXES:
                n2 = re.sub(pat, rep, new)
                if n2 != new:
                    log.append((name, new.strip()[:60]))
                    new = n2
        out_lines.append(new)
    out = "\n".join(out_lines)
    out = re.sub(r"\n{3,}", "\n\n", out)
    return out, log


def cmd_card(text, genre, limit=80):
    off = GENRE_OFF.get(genre, [])
    d = density(text)
    over = {k for k, v in d.items() if BASE.get(k, (None, None))[1] is not None and v > BASE[k][1] * 1.5} | {"__always__"}
    items = []
    lines = text.split("\n")
    bare = genre == "blog" and len(HAN.findall(text)) >= 800 and (d["句首裸换主语"] > clause.TH_SENT or d["逗号后裸换主语"] > clause.TH_COMMA)
    prev_ln, prev_s, ctx = 0, "", {}
    for ln, a, b, s in iter_sentences(text):
        hs = [h for h in hits_of(s, off, bool(LISTLINE.match(lines[ln - 1]))) if not h.startswith(("R3", "D12"))]
        if bare and not LISTLINE.match(lines[ln - 1]):
            body = re.sub(r"`([^`]*)`", r"\1", s.strip()).replace("**", "")
            f = clause.flag(body, prev_s if prev_ln == ln else "")
            if any(k == "句首" for k, _ in f):
                hs.append("C1 句首裸换主语"); ctx[a] = f"上句：{prev_s}"
            elif f:
                hs.append("C2 逗号后裸换主语"); ctx[a] = "分句：" + next(c for k, c in f if k == "逗号后").strip()
            prev_ln, prev_s = ln, body
        # 软规则只在全文密度超过人写基线时才进任务卡
        hs = [h for h in hs if is_hard(h) or SOFT.get(h.split()[0]) in over or h.startswith(("C1", "C2"))]
        if len(HAN.findall(s)) > 60 and genre in ("paper", "report"):
            hs.append("S1 长句")
        if hs:
            items.append((a, b, s, hs))
    lines = ["任务：逐条改写下面的句子。每条只按“指令”改，其余的字一个都不动。",
             "硬性要求：原句里的数字、英文、专有名词、“可能／通常／约”这类限定词必须原样保留；不添加原句没有的信息；不解释。",
             "回答格式：每条一行，“编号<TAB>改写后的句子”。按指令应整句删除时写“编号<TAB>删除”。认为不该改时写“编号<TAB>保留”。", ""]
    for i, (a, b, s, hs) in enumerate(items[:limit], 1):
        ins = "；".join(dict.fromkeys(instr(h) for h in hs[:2]))
        extra = f"\n\t{ctx[a]}" if a in ctx and any(h.startswith(("C1", "C2")) for h in hs) else ""
        lines.append(f"{i}\t原句：{s.strip()}{extra}\n\t指令：{ins}")
    return "\n".join(lines) + "\n", items[:limit]


def verify(old, new, hs):
    """代码验收一处改写。返回 (是否通过, 原因)。"""
    if new in ("保留", old.strip()):
        return False, "保留"
    if new == "删除":
        ok = any(h.startswith(("D1", "D2", "D8", "W2", "P16 说教句")) for h in hs) and not re.search(r"\d", old)
        return ok, "删除" if ok else "不允许删除"
    # 翻案句里被否定的那一半允许整体删掉，其中的词不要求保留
    neg = "".join(m.group() for m in re.finditer(r"(?:不是|并非|不在于)[^，。；]{1,24}(?=[，,]?\s*(?:而是|而在于|是))", old)) if any(h.startswith("R1") for h in hs) else ""
    for tok in set(re.findall(r"\d+(?:\.\d+)?%?|[A-Za-z][A-Za-z0-9_.+-]{1,}", old)):
        if tok not in new and tok not in neg:
            return False, f"丢了 {tok}"
    # 语法残片
    if re.search(r"[，；：]的|^的|，，|。。|[，；：]$|^[，。；：]", new):
        return False, "语法残片"
    # 顿号并列的每一项都要在
    if any(h.startswith("R2") for h in hs):
        for run in re.findall(r"[^，。；：！？\s]+(?:、[^，。；：！？\s]+){2,}", old):
            parts = run.split("、")
            for j, item in enumerate(parts):
                # 首项前面、末项后面常连着别的成分，只取靠近顿号的两三个字
                core = item[-2:] if j == 0 else (re.split(r"和|与|及|或|以及|等|的|是|都|也", item)[0][:3] if j == len(parts) - 1 else item)
                if len(core) >= 2 and core not in new:
                    return False, f"丢了并列项 {core}"
    # 内容保留：原句的二字组至少保留一定比例
    grams = lambda s: {s[i:i + 2] for i in range(len(s) - 1) if HAN.match(s[i]) and HAN.match(s[i + 1])}
    go, gn = grams(re.sub(re.escape(neg), "", old) if neg else old), grams(new)
    if go and len(go & gn) / len(go) < 0.6:
        return False, "改动太大"
    for q in re.findall(r"[“「]([^”」]{2,20})[”」]", old):
        if q not in new and q not in neg:
            return False, f"丢了引号内容 {q[:8]}"
    for tok in set(re.findall(r"\d+(?:\.\d+)?", new)):
        if tok not in old:
            return False, f"新增数字 {tok}"
    for w in set(HEDGE.findall(old)):
        if w not in new and not any(h.startswith(("D2", "D5", "D8")) for h in hs):
            return False, f"丢了限定词 {w}"
    if any(h.startswith(("C1", "C2")) for h in hs):
        added = [w for w in re.findall(r"而|却|则|但|所以|因为|结果|最后|接着|就|也|还|于是|才|便|可是|不过", new) if new.count(w) > old.count(w)]
        if not added:
            return False, "没补关联词"
        if len(clause.HEAVY.findall(new)) > len(clause.HEAVY.findall(old)):
            return False, "补了长连接语"
        if len(HAN.findall(new)) > len(HAN.findall(old)) + 4 and not hs[0].startswith(("R", "D", "W", "P", "S")):
            return False, "补得太多"
    lo, ln = len(HAN.findall(old)), len(HAN.findall(new))
    if ln > lo * 1.25 + 6:
        return False, "变长太多"
    if ln < lo * 0.35:
        return False, "删得太多"
    still = [h for h in hits_of(new) if h in hs and is_hard(h)]
    if still:
        return False, f"仍命中 {still[0].split()[0]}"
    new_hard = [h for h in hits_of(new) if h not in hs and h.split()[0] in ("R1", "D1", "W1", "W2", "W4")]
    if new_hard:
        return False, f"新命中 {new_hard[0].split()[0]}"
    return True, "通过"


def cmd_apply(text, answer, genre):
    _, items = cmd_card(text, genre)
    ans = {}
    for line in answer.split("\n"):
        m = re.match(r"\s*(\d+)[\t ．.、:：]+\s*(.+)", line)
        if m:
            ans[int(m.group(1))] = m.group(2).strip()
    out, last, log = [], 0, []
    for i, (a, b, s, hs) in enumerate(items, 1):
        out.append(text[last:a])
        new = ans.get(i)
        if new is None:
            out.append(s); log.append((i, "无回答", s.strip()[:40]))
        else:
            ok, why = verify(s.strip(), new, hs)
            if not ok:
                out.append(s); log.append((i, why, s.strip()[:40]))
            elif new == "删除":
                log.append((i, "已删除", s.strip()[:40]))
            else:
                lead = s[: len(s) - len(s.lstrip())]
                out.append(lead + new); log.append((i, "已改", new[:40]))
        last = b
    out.append(text[last:])
    return re.sub(r"\n{3,}", "\n\n", "".join(out)), log


def selftest():
    bad = 0
    t = "# 标题\n\n说白了，真正的壁垒不是技术，而是认知。值得注意的是，团队对流程进行了优化，处理时间约 40 分钟。\n\n希望这篇文章对你有帮助。\n"
    fixed, log = cmd_fix(t)
    if "说白了" in fixed or "值得注意的是" in fixed or "希望这篇" in fixed:
        print("fix 失败", fixed); bad += 1
    card, items = cmd_card(fixed, "blog")
    if len(items) != 2:
        print("card 条数", len(items), card); bad += 1
    out, log = cmd_apply(fixed, "1\t真正的壁垒是认知。\n2\t团队优化了流程，处理时间 40 分钟。", "blog")
    if "真正的壁垒是认知。" not in out:
        print("apply 未采纳合格改写", log); bad += 1
    if "处理时间约 40 分钟" not in out:
        print("apply 采纳了丢限定词的改写", log); bad += 1
    ok, why = verify("准确率提升到 92.3%。", "准确率大幅提升。", ["R8 概括与名词化"])
    if ok:
        print("verify 放过了丢数字"); bad += 1
    cases = [
        ("先把流程做好，再去追求性能，最终得到的不是更炫的设备，而是更安心的体验。", "先把流程做好，再去追求性能，的是更安心的体验。", ["R1 翻案腔"], False),
        ("AI 消灭的是低价值、低责任、低理解门槛的工作切片。", "AI 消灭的是易替代的工作切片。", ["R2 顿号罗列"], False),
        ("我后来最满意的选择不是 CPU，而是机箱和电源。", "我后来最满意的选择是机箱和电源。", ["R1 翻案腔"], True),
        ("值得焦虑的不是工具变强，而是学习方式停在原地。", "值得焦虑的是学习方式停在原地。", ["R1 翻案腔"], True),
        ("真正的高效，并非把每一分钟塞满，而是知道哪些事根本不必开始。", "真正的高效，是知道哪些事根本不必开始。", ["D10 否定陈述", "R1 翻案腔"], True),
    ]
    for old, new, hs, want in cases:
        ok, why = verify(old, new, hs)
        if ok != want:
            print("verify 用例不符", old[:16], why); bad += 1
    td = HERE / "testdata"
    if (td / "cohesion-choppy-20261127.md").exists():
        if len(cohesion((td / "cohesion-choppy-20261127.md").read_text())[0]) < 5:
            print("衔接检查放过了用户指出不连贯的那版稿件"); bad += 1
        if len(cohesion((td / "cohesion-fixed-20261127.md").read_text())[0]) >= 5:
            print("衔接检查误报了改好的稿件"); bad += 1
    if (td / "clause-choppy-20261127.md").exists():
        m1 = clause.measure((td / "clause-choppy-20261127.md").read_text())[0]
        m2 = clause.measure((td / "clause-user-20261127.md").read_text())[0]
        if not (m1["句首裸换主语"] > clause.TH_SENT and m1["逗号后裸换主语"] > clause.TH_COMMA):
            print("换主语裸接放过了用户指出不连贯的那版稿件", m1); bad += 1
        if m2["句首裸换主语"] > clause.TH_SENT or m2["逗号后裸换主语"] > clause.TH_COMMA:
            print("换主语裸接误报了用户自己写的那一节", m2); bad += 1
    for old, new, want in [("它两次运行有将近一半的发现重合，公理设计两次只重合了 4 个。", "它两次运行有将近一半的发现重合，而公理设计两次只重合了 4 个。", True),
                           ("它两次运行有将近一半的发现重合，公理设计两次只重合了 4 个。", "它两次运行有将近一半的发现重合，相比之下，公理设计两次只重合了 4 个。", False),
                           ("它两次运行有将近一半的发现重合，公理设计两次只重合了 4 个。", "它两次运行有将近一半的发现重合，公理设计两次只有 4 个重合。", False)]:
        if verify(old, new, ["C2 逗号后裸换主语"])[0] != want:
            print("C2 验收不符", new[:30]); bad += 1
    # 长度校正：900 字里 1 处翻案腔按固定 P90 会越线，按负二项不越线；20 处顿号罗列两种口径都越线
    short = "这件事" * 290 + "不是技术，而是认知。"
    if any(k == "翻案腔" and f for k, _, f, _ in deviations(short, "other")):
        print("长度校正：短稿单处翻案腔仍被报为偏离"); bad += 1
    if length_tail("顿号罗列", 20.0, 1000, True)[0] is not True:
        print("长度校正：放过了顿号罗列 20 处/千字"); bad += 1
    o = "原因有三个。第一，规则太多。第二，规则冲突。第三，无法验收。"
    if len(ordinal_prose(o)) != 3 or ordinal_prose("首先，规则太多。其次，规则冲突。"):
        print("R19 正文序数枚举计数不符", ordinal_prose(o)); bad += 1
    generic = "\n\n".join(["良好的文档能够帮助团队成员理解系统的设计意图，减少沟通成本，并让新成员更快上手。维护文档需要持续投入，也需要明确负责人，否则内容很快就会过时。"] * 5)
    anchored = "\n\n".join(["上周我把部署文档重写了一遍，新人第一次上线从两天缩短到半天，团队里问同一个问题的次数也少了很多，这件事让我改变了对文档的看法。"] * 5)
    if generic_paras(generic)[0] != 100 or generic_paras(anchored)[0] != 0 or generic_paras(generic.split("\n\n")[0])[0] != 0:
        print("R20 泛泛段判定不符", generic_paras(generic)[0], generic_paras(anchored)[0]); bad += 1
    if clause.selftest():
        bad += 1
    if cmd_check.__call__ is None:
        bad += 1
    print("selftest OK" if not bad else f"selftest FAILED {bad}")
    return 2 if bad else 0


def main():
    a = sys.argv[1:]
    if not a or a[0] in ("-h", "--help"):
        print(__doc__); return 0
    if a[0] == "--selftest":
        return selftest()
    cmd, a = a[0], a[1:]
    genre, write = "other", False
    if "--genre" in a:
        i = a.index("--genre"); genre = a[i + 1]; a = a[:i] + a[i + 2:]
        if genre not in GENRE_OFF:
            print(f"未知体裁 {genre}。可选：{'|'.join(GENRE_OFF)}", file=sys.stderr); return 2
    if "--write" in a:
        write = True; a.remove("--write")
    path = Path(a[0]); text = path.read_text(errors="replace")
    if cmd == "check":
        return cmd_check(text, genre)
    if cmd == "fix":
        out, log = cmd_fix(text)
        for name, ctx in log:
            print(f"[{name}] {ctx}", file=sys.stderr)
        if write:
            path.write_text(out); print(f"已写回，{len(log)} 处", file=sys.stderr)
        else:
            sys.stdout.writelines(difflib.unified_diff(text.splitlines(True), out.splitlines(True), "原稿", "修正后", n=0))
        return 0
    if cmd == "card":
        card, items = cmd_card(text, genre)
        print(card, end=""); print(f"{len(items)} 条", file=sys.stderr); return 0
    if cmd == "apply":
        out, log = cmd_apply(text, Path(a[1]).read_text(errors="replace"), genre)
        n_ok = sum(1 for _, w, _ in log if w in ("已改", "已删除"))
        for i, why, ctx in log:
            print(f"{i}\t{why}\t{ctx}", file=sys.stderr)
        print(f"采纳 {n_ok}/{len(log)}", file=sys.stderr)
        if write:
            path.write_text(out)
        else:
            print(out, end="")
        return 0
    print("未知命令", cmd); return 2



def _cli():
    sys.exit(main())


def _guard(fn):
    """缺参数、文件不存在或读不了时给一行可操作的报错（退出码 2），不抛 Traceback。"""
    try:
        return fn()
    except (IndexError, FileNotFoundError, IsADirectoryError, PermissionError) as e:
        name = getattr(e, "filename", None)
        print(("找不到或读不了文件：" + str(name)) if name else "缺少参数", file=sys.stderr)
        print("用法：python3 deslop.py check|fix|card|apply <文件> [--genre blog|paper|report|slides|speech]", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(_guard(_cli))
