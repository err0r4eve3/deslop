"""去 slop 流水线：代码查，代码改能确定的，剩下的拆成逐句小任务交给小模型，再由代码验收。

    python3 deslop.py check  <文件> [--genre blog|paper|report|slides|speech|other]
        逐句命中 + 全文密度指标（对照人写基线）。退出码：有硬性命中 1，否则 0。
    python3 deslop.py fix    <文件> [--write]
        自动修正确定性的问题（删起手式、提示语、免责括注、路标句、客服收尾等）。默认只打印差异。
    python3 deslop.py card   <文件> [--genre ...] > card.txt
        把剩余命中做成逐句任务卡：编号、原句、一行指令。交给 Haiku 级模型，只要它回“编号<TAB>新句”。
    python3 deslop.py apply  <文件> <回答文件> [--accept 3,7|none] [--write]
        合并回答。改写只用了规则声明的编辑才自动采纳（contract.py）；动了数字、否定、情态、数量范围、因果的拒绝；
        代码证明不了的列为“待复核”并保留原句。主模型对照原句读过、确认原意没变，再用 --accept 编号 采纳。
        有待复核而没给 --accept 时不写回（退出码 3），因为写回后编号会变。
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
contract = _load("contract", "contract.py")
paper = _load("paper", "paper.py")
HAN = re.compile(r"[一-鿿]")
SENT = re.compile(r"[^。！？!?\n]+[。！？!?]*[”’」）)]*")
HEDGE = re.compile(r"可能|也许|或许|大概|大约|似乎|恐怕|未必|通常|往往|一般|多半|据说|约|左右|近")

# 体裁 → 停用的规则前缀
GENRE_OFF = {
    "blog": ["D6", "D7", "P14", "R6"],
    "paper": ["P16", "W2", "W10", "T1", "R23", "R24", "R25"],
    "report": ["P16", "W10", "T1", "R23", "R24"],
    "slides": ["R2", "R3", "R10", "R11", "R17", "R23", "R24", "R25", "W10", "T1"],
    "speech": ["R2", "R3", "R4", "R5", "R6", "R7", "R8", "R10", "R11", "R22", "R23", "R24", "R25", "W1 ", "W10", "T1"],
    "other": [],
}
# 命中即改（硬性）；其余按密度或人工判断
HARD_CODES = {"D1", "D2", "D3", "D4", "D5", "D8", "D11", "D13", "R1", "R5", "R7", "R9", "R22", "R23", "R25", "W1", "W2", "W4", "W7", "W9", "W10", "W11", "P16"}
HARD_NAMES = ("R10 复述句", "R10 双层引导", "R10 冗余引导", "R10 话题壳", "R10 当")


# 论文体裁降为提示的硬性规则：2022 年及以前的人写中文论文里，全文触发率超过 10%（references/paper-corpus.md）。
# 命中照样列出、照样进任务卡，只是不算硬性。R1、R22 同样超过 10%，按用户的写作约定保留硬性。
PAPER_SOFT = {"W1", "W4", "R5", "R10"}


def is_hard(name, genre=None):
    """按规则编号精确判断，避免 D1 把 D10 也算进去。"""
    if genre == "paper" and name.split()[0] in PAPER_SOFT:
        return False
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
    "R22": "引号里包着完整分句或并列口号，读着像汇报标语。摘掉引号，把具体动作或条件直接写实进句子，信息不增不减。不要删掉目标改成“这块我们定了两条规则”这类空转起段。如果是别人的原话、prompt 原文或界面报错，回答“保留”。",
    "R23": "小标题用了逗号拼两个分句。改成简短直白的名词短语标题（如“### 评测漏洞与模型作弊”），保留开头的 `#` 层级号和核心术语，不写逗号。",
    "R24": "正文里用冒号直接挂一串顿号列举，读着像表格字段。把冒号改写成“如／包括”或补一个动词连成自然的句子，保留全部并列项，一项都不能少。",
    "R25": "去掉列表编号的“第 X 步（…）”双重套壳（直接写“1: 标题：”），或给同篇疑问句小标题补齐一致的问号“?”。",
    "W11": "去掉刻意装熟的假口语或直译被动病句（如“管得很死→限制得很死”“在碰 GPU 前→在调用 GPU 前”“吐不出工具调用→丢掉 tool call”“被超时强杀→被框架因 timeout 强杀”）。",
    "R7": "去掉“像一位……”的拟人比喻，直接写它做了什么。",
    "R8": "把“进行了／实现了／完成了……的……”改回动词（“优化了流程”）。不要补原句没有的数字。",
    "R10 长前置定语": "名词前的修饰太长。拆成两个分句，信息不增不减。",
    "R10 当": "删掉“当”和“时”，让前半句直接作分句。",
    "R10 话题壳": "删掉“对于……来说／就……而言”的壳，把对象直接放到主语位置。",
    "R10 复述句": "删掉“这意味着／这表明／换句话说”，把后面的内容并进前一句或直接陈述。",
    "R10 双层引导": "“结果表明……，说明……”只留一层：删掉“结果表明”和“说明”，直接陈述。",
    "R10 冗余引导": "删掉“最终得到／可以看出／不难发现”，让句子以条件或对象开头。",
    "W1": "删掉这个路标词（值得注意的是、综上所述、随着……的发展等），从事实起笔。",
    "W10": "博客里不要写宣布文章用途或预告下文结构的路线图句。整句只做预告时回答“删除”；夹带了具体背景或数字时，删掉“这篇文章记录／下面先讲……再介绍……”的预告壳，只留事实。",
    "W2": "这是客服式收尾。回答“删除”。",
    "W3": "“研究表明／数据显示”没有出处。删掉这个引导语，直接陈述；不要编造出处。",
    "W4": "删掉“至关重要／发挥重要作用”这类说法，写它具体起什么作用；原句没写就只保留事实部分。",
    "W5": "把“进行／作出／加以 + 名词”改回一个动词。",
    "W6": "把行话换成普通的词（痛点→问题，赋能→帮助，闭环→流程走完）。",
    "W7": "删掉“说实话／可以说／不得不说”这类口头引导。",
    "W8": "“兜底／关口／杠杆／收口／闸门／卡点／坐标系”是比喻，读者要自己翻译一遍。换成它实际指的东西（兜底→最后一道检查，关口→要过的检查，杠杆→收益大的改动，收口→收尾），只改这一个词，其余不动。",
    "W9": "这句里有仓库或技能内部的自造词、缩略词或生造比喻，没有项目背景的读者看不懂。换成普通程序员日常说的动作和词（例如静态门禁→静态检查，机械真值→阅读代码，任务卡→标出来的单个句子，防串台→不同场景分开存，旧拐杖→过时的老规矩，理论透镜／逐步仪式→规则），必要时拆成带动词的小句，信息不增不减。",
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
    return bool(s) and not s.startswith(("#", "|", "```", ">", "!", "<!--", "---", "\\")) and len(HAN.findall(s)) >= 4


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


QUOTE = re.compile(r"“[^”\n]{0,80}”|「[^」\n]{0,80}」|`[^`\n]*`")


def hits_of(sent, off=(), in_list=False):
    out = []
    # 引号和行内代码里的字是引文或举例，换成等长占位符再查（slop-guard 同口径）；R17、R22、R24 看原句
    shown = QUOTE.sub(lambda m: m.group()[0] + "▢" * (len(m.group()) - 2) + m.group()[-1], sent)
    has_r24 = not in_list and not any("R24".startswith(p) or p.startswith("R24") for p in off) and scan.colon_enum(sent)
    if has_r24:
        out.append("R24 正文冒号列举")
    elif not in_list and not any("R17".startswith(p) or p.startswith("R17") for p in off) and scan.label_colon(sent):
        out.append("R17 标签冒号")
    if not any("R22".startswith(p) or p.startswith("R22") for p in off) and scan.quoted_clause(sent):
        out.append("R22 引号包分句")
    for name, rx in scan.RULES.items():
        if any(name.startswith(p) for p in off):
            continue
        if name.startswith(("D6", "D7", "D12", "R5 空转句", "P16 判断句副标题")):
            continue
        # 自造词、行话、直译词加了引号照样要查；其余规则不查引文
        if rx.search(sent if name.startswith(("W6", "W8", "W9", "T1")) else shown):
            if name in scan.NEED_NO_NUM and re.search(r"\d", sent):
                continue
            if name.startswith("R2") and sent.lstrip().startswith(("-", "*")):
                continue
            out.append(name)
    return out


def comma_headings(text, off=()):
    """返回 [(行号, 起, 止, 标题行)]。全文至少 2 处逗号分句小标题才触发 R23。"""
    if any("R23".startswith(p) or p.startswith("R23") for p in off):
        return []
    pos, in_code, found = 0, False, []
    for i, line in enumerate(text.split("\n"), 1):
        if line.strip().startswith("```"):
            in_code = not in_code
        elif not in_code and scan.comma_heading(line):
            found.append((i, pos, pos + len(line), line))
        pos += len(line) + 1
    return found if len(found) >= 2 else []


def heading_hits(text, off=()):
    """检查 Markdown 标题行上的内部黑话（W9）、假口语（W11）、术语直译（T1）与疑问标题漏问号（R25）。"""
    out, in_code = [], False
    qmark_heads, noq_qheads = [], []
    r25_on = not any("R25".startswith(p) or p.startswith("R25") for p in off)
    head_rules = [
        (name, rx) for name, rx in scan.RULES.items()
        if name.startswith(("W9", "W11", "T1")) and not any(name.startswith(p) for p in off)
    ]
    for i, line in enumerate(text.split("\n"), 1):
        s = line.strip()
        if s.startswith("```"):
            in_code = not in_code
            continue
        if in_code or not s.startswith("#"):
            continue
        hs = [name for name, rx in head_rules if rx.search(s)]
        hm = scan._ANY_HEAD.match(s)
        if r25_on and hm:
            hbody = scan._QUOTED_SPAN.sub("", hm.group(1)).strip()
            if s.endswith(("?", "？")):
                qmark_heads.append((i, line))
            elif scan._Q_STRICT.match(hbody):
                hs.append("R25 疑问标题漏问号")
            elif scan._Q_BROAD.match(hbody):
                noq_qheads.append((i, line))
        if hs:
            out.append((i, line, hs))
    if r25_on and qmark_heads and noq_qheads:
        for i, line in noq_qheads:
            out.append((i, line, ["R25 疑问标题漏问号"]))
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


# R21 工作细节（自明性：读者没有作者的上下文，深路径、行号、提交号、验证清单对他没有用）。同一个名字只算一次；
# 裸文件名（CLAUDE.md）、斜杠命令、链接不计；第一个函数名算举例，不计。只管 blog。
# 校准（2026-12-11，MISC/deslop-selfevident-20261211）：整篇 人写博客 P90 1.41、名家短文 0；按块越线（>2）800 字 人写博客 4%、
# 1500 字 2%。用户自己定稿的分享文 0；rsi social-post-drop-details 历次输出里带这类细节的全部 ≥2.5。
DETAIL_DOMAIN = re.compile(r"(?:https?://)?(?:[\w-]+\.)+(?:com|org|net|cn|io|dev|moe|me|xyz|edu|gov|info|co|jp|uk|ai|app|site|top)(?:/\S*)?")
DETAIL = {
    "深路径": r"(?<![\w./-])(?:~/[\w.-]+(?:/[\w.-]+)*|\.{1,2}/[\w.-]+(?:/[\w.-]+)*|/?(?:[a-z0-9_.-]{2,}/)+[\w.-]*[a-z0-9_-]\.[a-z]{1,5}|/(?:[a-z0-9_.-]{2,}/)+[a-z0-9_.-]{2,})(?![\w/])",
    "文件行号": r"\b[\w./-]+\.[a-z]{1,4}:\d+\b",
    "提交号": r"(?<![\w])(?=[0-9a-f]*[a-f])(?=[0-9a-f]*\d)[0-9a-f]{7,40}(?![\w])",
    "标识符": r"(?<![\w./-])[a-z]+(?:_[a-z0-9]+)+(?![\w])|(?<![\w./-])(?!(?:i|mac|e|ar|web|java|type|post|my|you|git|open|deep|chat|wi|we|fa)[A-Z])[a-z]{2,}[A-Z][a-zA-Z0-9]*(?![\w])",
    "验证清单": r"\d+\s*(?:项|个|条|步)[^，。\n]{0,6}?(?:测试|用例|单测|冒烟)[^，。\n]{0,4}(?:通过|全过)|exit\s*=\s*0|退出码\s*0|逐字节一致|healthz|\b20\d{6}T\d{6}Z\S*",
}


def work_details(text):
    """返回 (去重后每千字, {类: [命中]})。代码块、表格、链接不计。"""
    c = re.sub(r"```.*?```", "", text, flags=re.S)
    c = re.sub(r"(?m)^\s*\|.*$", "", c)
    c = DETAIL_DOMAIN.sub("", re.sub(r"!?\[\[[^\]]*\]\]|\[[^\]]*\]\([^)]*\)|https?://\S+", "", c))
    k, hits = max(len(HAN.findall(c)), 1) / 1000, {}
    for n, p in DETAIL.items():
        u = list(dict.fromkeys(re.findall(p, c)))[1 if n == "标识符" else 0:]
        if u:
            hits[n] = u
    return sum(map(len, hits.values())) / k, hits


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
        "正文冒号列举": sum(scan.colon_enum(s) for ln, _, _, s in iter_sentences(text) if not LISTLINE.match(lines[ln - 1])) / k,
        "加粗": c(r"\*\*[^*\n]+\*\*"), "小标题/千字": len(re.findall(r"(?m)^#{1,6}\s", text)) / k,
        "泛泛段%": generic_paras(text)[0], "工作细节": work_details(text)[0],
    }


# 人写基线：中文博客 100 篇与公版书 71 本的 P10/P90（见 references/data.md）。(下限, 上限)，None 表示不设。
BASE = {
    "翻案腔": (None, 0.64), "否定陈述": (None, 1.23), "顿号罗列": (None, 3.53), "分号": (None, 2.41),
    "模糊限制语": (None, 4.97), "句首然而等": (None, 0.71), "了": (5.2, None), "就": (1.7, None), "这/那": (6.7, None),
    "句长CV": (0.45, None), "标签冒号": (None, 1.2), "段长中位": (None, 130), "小标题/千字": (None, 5.0), "加粗": (None, 6.0),
}
# 只对某个体裁生效的阈值。句首关系词：人写博客 100 篇 P10 5.7/千字；名家短文 P10 只有 1.5，所以只管博客和分享文。
# 句首／逗号后裸换主语（比例）：经典白话说理散文、名家短文、人写博客按块 P90；重连接语：同一批语料合并 P95（见 data.md“换主语裸接”）。
# 正文冒号列举：人写博客 103 篇 P90 0.56/千字，取 0.60（2026-12-29，见 data.md）。
# 模糊限制语没有下限：2026-12-11 实测按负二项校正后，人写博客 1500 字块 14% 越线、名家短文 25%，模型稿 0–30%，区分不出（见 data.md）。
GENRE_BASE = {"blog": {"句首关系词": (5.7, None), "句首因此所以": (None, 2.0),  # 后者：人写博客 P90 1.97
                       "正文冒号列举": (None, 0.60), "泛泛段%": (None, 25.6), "工作细节": (None, 2.0),
                       "句首裸换主语": (None, clause.TH_SENT), "逗号后裸换主语": (None, clause.TH_COMMA), "重连接语": (None, clause.TH_HEAVY)}}


# 论文体裁：上限、句长起伏下限和负二项参数取自 data/paper_baselines.json（2022 年及以前的中文论文，见 references/paper-corpus.md）。
# “了、就、这/那”的下限和段长上限是博客口径：套到人写论文上，误报分别为 49%、93%、91%、80%，对论文停用。
def _paper_tables():
    b = paper.baselines()
    use = ("顿号罗列", "分号", "模糊限制语", "句首然而等", "标签冒号")
    ranges = {k: (None, b["zh_density"][k]["hi"]) for k in use}
    ranges.update({k: (None, None) for k in ("了", "就", "这/那", "段长中位")})
    ranges["句长CV"] = (b["zh_sent_cv_lo"], None)
    return ranges, {k: (b["zh_density"][k]["mu"], b["zh_density"][k]["r"]) for k in use}


GENRE_BASE["paper"], _PAPER_NB2 = _paper_tables()


# 衔接：logic.py 的 6 项指标里劣于人写博客中位的项数。≥5 项时提醒逐段连读。
# 校准（2026-11-27，skill-distill-2026-11-13 语料）：人写博客 98 篇 20%、名家说理 32%、Claude 带规则稿 72%、GPT 稿 45%。
# 来由：用户说“连词都被省略了，句子之间不连贯”的那版稿件 6/6，单看各项 P10 一项都没越线。
COHESION_LOW = ("线性推进%", "段间承接率%", "关系标记/千字", "因果/千字", "转折/千字")
COHESION_HIGH = ("断链率%",)


# 长度校正（2026-11-28 初版，2026-12-29 扩展至全部计数型指标 + 离散比例型 Beta-Binomial 检验；见 data.md“阈值的统计口径”）。
# 计数型指标按负二项（篇间率服从 gamma）算尾概率：越线还要满足“同长度人写稿里不到 10% 会这么多（或这么少）”，上限另要求至少 2 处。
# 离散分母比例型指标（裸换主语、泛泛段%）按 Beta-Binomial（篇间概率服从 Beta(α, β)）算精确尾概率，上限同样要求分子 ≥2 且 P(X≥x)<0.10。
NB2 = {"翻案腔": (0.227, 2.48), "否定陈述": (0.501, 1.51), "顿号罗列": (1.605, 0.64), "分号": (1.118, 0.67),
       "模糊限制语": (2.671, 2.41), "句首然而等": (0.264, 0.49), "标签冒号": (0.378, 0.67),
       "了": (10.84, 5.31), "就": (6.31, 3.37), "这/那": (12.05, 6.58),
       "句首因此所以": (0.686, 2.86), "重连接语": (0.529, 2.49), "工作细节": (0.258, 0.19),
       "小标题/千字": (1.928, 1.78), "加粗": (2.293, 0.56), "句首关系词": (9.012, 6.98), "正文冒号列举": (0.217, 1.30)}
# 裸换主语两项在三组合并（经典白话说理 + 名家短文 + 人写博客，与 TH_SENT/TH_COMMA 同源）上矩估计；泛泛段%在人写博客上矩估计。
BB = {"句首裸换主语": (2.935, 24.086), "逗号后裸换主语": (4.393, 94.607), "泛泛段%": (0.455, 4.172)}
NB2_ALPHA = 0.10


def nb2_cdf(x, mu, r):
    """负二项 P(X<=x)，均值 mu，方差 mu + mu²/r。"""
    if x < 0:
        return 0.0
    p = r / (r + mu)
    lp, s = r * math.log(max(p, 1e-15)), 0.0
    for i in range(int(x) + 1):
        s += math.exp(lp)
        lp += math.log((i + r) / (i + 1)) + math.log(max(1 - p, 1e-15))
    return min(s, 1.0)


def betabinom_cdf(x, n_trials, alpha, beta):
    """精确对数递推 Beta-Binomial P(X<=x | N, alpha, beta)。"""
    x, n_trials = int(x), int(n_trials)
    if x < 0:
        return 0.0
    if x >= n_trials or n_trials <= 0:
        return 1.0
    lp = sum(math.log((beta + j) / (alpha + beta + j)) for j in range(n_trials))
    s = math.exp(lp)
    for k in range(x):
        lp += math.log((n_trials - k) * (alpha + k)) - math.log((k + 1) * (beta + n_trials - 1 - k))
        s += math.exp(lp)
    return min(s, 1.0)


def prop_tail(k, numer, denom):
    """离散比例指标的 Beta-Binomial 上尾检验。返回 (是否越线, 说明)。"""
    if k not in BB or denom <= 0:
        return True, ""
    alpha, beta = BB[k]
    mu = denom * alpha / (alpha + beta)
    if numer < 2:
        return False, f"只有 {numer}/{denom} 处，上限至少 2 处才算"
    p = 1.0 - betabinom_cdf(numer - 1, denom, alpha, beta)
    return p < NB2_ALPHA, f"{numer}/{denom} 处，同规模人写期望 {mu:.1f}，P(≥{numer})={p:.2f}"


def length_tail(k, v, n, upper, genre=None):
    """返回 (是否仍越线, 说明)。v 是每千字密度，n 是汉字数。"""
    if k not in NB2:
        return True, ""
    rate, r = _PAPER_NB2.get(k, NB2[k]) if genre == "paper" else NB2[k]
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
    (b_s, n_s), (b_c, n_c), _ = clause.counts(text)
    _, gp_bad, gp_long = generic_paras(text)
    prop_counts = {"句首裸换主语": (b_s, n_s), "逗号后裸换主语": (b_c, n_c), "泛泛段%": (len(gp_bad), gp_long)}
    for k, v in d.items():
        lo, hi = GENRE_BASE.get(genre, {}).get(k, BASE.get(k, (None, None)))
        flag, note = "", ""
        if hi is not None and v > hi:
            ok, note = prop_tail(k, *prop_counts[k]) if k in prop_counts else length_tail(k, v, n, True, genre)
            flag = f"← 高于人写 P90 {hi}" if ok else ""
            note = note if ok else f"（超 P90，按长度未越线：{note}）"
        if lo is not None and v < lo and n >= 800:
            ok, note = length_tail(k, v, n, False, genre)
            flag = f"← 低于人写 P10 {lo}" if ok else ""
            note = note if ok else f"（低于 P10，按长度未越线：{note}）"
        out.append((k, v, flag, note if flag or note.startswith("（") else ""))
    if genre == "blog":
        o = ordinal_prose(text)
        out.append(("正文序数枚举", len(o), "← 人写博客 99% 的篇目少于 2 处（R19）" if len(o) >= 2 else "", ""))
    return out


# 人写博客按长度切块，跑完整 cmd_check 口径（--genre blog）得到的偏离项数分布：(中位, P90)。见 data.md。
# 约 20 项各按 P10/P90 报，人写稿凭机会也会偏离两项左右，所以结论行附上这个参照。
DEV_REF = {800: (1, 4), 1500: (2, 4), 3000: (2, 5)}   # 2026-12-29 扩展 17 项 NB2 + 3 项 Beta-Binomial + R24 后重测


def dev_ref(n):
    return DEV_REF[min(DEV_REF, key=lambda s: abs(s - n))]


def cohesion(text):
    L = _load("logic", "logic.py")
    m = L.measure(text)[0]
    worse = [n for n in COHESION_LOW if m.get(n, 0) < L.MEDIAN[n]] + [n for n in COHESION_HIGH if m.get(n, 0) > L.MEDIAN[n]]
    return worse, m


# 半角标点归一：用户手写稿常用半角 , . ; ? 连接中文，不归一时整段被当成一句，句首关系词和裸换主语都测不准。
# 只处理“半角稿”：中文旁的半角逗号多于全角逗号时才动，全角稿原样返回。
# 行内代码、网址、文件名、缩写、小数不动：点号左边是中文或右括号引号时才算句号；左边是英文数字时，右边必须是中文。
# 替换一对一，字符位置不变。
# 半角标点归一与 paper.py 共用一份
normalize_punct = paper.normalize_punct


# 衔接判定：三项里有两项越线就判失败（check 返回 1，slop-guard 拦截）。
# 校准（2026-12-15）：用户 12-15 指出“句子特别短、缺少连词”的年度总结补写稿 3/3；11-27 两份不连贯稿 3/3、2/3；
# 用户亲手写的长文和段落 0/3、1/3；11-27 改好的稿 0/3。
def cohesion_verdict(text):
    text = normalize_punct(text)
    if len(HAN.findall(text)) < 800:
        return []
    d = density(text)
    worse, _ = cohesion(text)
    why = []
    if d["句首关系词"] < GENRE_BASE["blog"]["句首关系词"][0]:
        why.append(f"句首关系词 {d['句首关系词']:.1f}/千字，低于人写 P10 5.7：让步、转折、因果、换场景的句子，句首写出即使、但、不过、所以、在……时")
    if d["句首裸换主语"] > clause.TH_SENT or d["逗号后裸换主语"] > clause.TH_COMMA:
        why.append(f"裸换主语 句首 {d['句首裸换主语']:.2f}、逗号后 {d['逗号后裸换主语']:.2f}，高于人写 P90：换主语时加而、却、则、也、就、所以")
    if len(worse) >= 5:
        why.append(f"衔接 {len(worse)}/6 项劣于人写中位：逐段连读，把相邻短句合成带关系词的长句")
    return why if len(why) >= 2 else []


def cmd_check(text, genre, path=None):
    text = normalize_punct(text)
    off = GENRE_OFF.get(genre, [])
    rows, hard = [], 0
    lines = text.split("\n")
    for ln, a, b, s in iter_sentences(text):
        hs = hits_of(s, off, bool(LISTLINE.match(lines[ln - 1])))
        if hs:
            h = [x for x in hs if is_hard(x, genre)]
            hard += bool(h)
            rows.append((ln, s, hs, bool(h)))
    for ln, _, _, hline in comma_headings(text, off):
        hard += 1
        rows.append((ln, hline, ["R23 逗号分句小标题"], True))
    for ln, hline, hs in heading_hits(text, off):
        h = [x for x in hs if is_hard(x, genre)]
        hard += bool(h)
        rows.append((ln, hline, hs, bool(h)))
    rows.sort(key=lambda r: r[0])
    if genre == "slides":  # 口号、标注、生造词的词表和句式在 PPT 技能里维护，两边用同一份
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "open-kimi-ppt" / "scripts"))
        try:
            import deck_wording
        except ImportError:  # 单独安装 deslop 时没有 PPT 技能，只跳过这份词表
            deck_wording = None
            print("提示：没有安装 open-kimi-ppt 技能，跳过幻灯片专用词表检查。")
        for ln, s in enumerate(lines if deck_wording else [], 1):
            for cell in s.split("|"):
                found = deck_wording.check(cell)
                hard += bool(found)
                rows += [(ln, f"{cell.strip()}  {msg}", [kind], True) for kind, msg in found]
        rows.sort(key=lambda r: r[0])
    d = density(text)
    print(f"## 逐句命中：{len(rows)} 句（硬性 {hard} 句）")
    for ln, s, hs, h in rows[:60]:
        print(f"{'!' if h else ' '} L{ln} [{'; '.join(x.split()[0] for x in hs)}] {s.strip()[:140 if genre == "slides" else 70]}")
    if len(rows) > 60:
        print(f"…… 另有 {len(rows) - 60} 句")
    print("\n## 全文密度（每千字；超出人写基线的标 ←）")
    dev = 0
    flagged_keys = set()
    for k, v, flag, note in deviations(text, genre):
        dev += bool(flag)
        if flag:
            flagged_keys.add(k)
        print(f"  {k}: {v:.2f} {flag} {note}".rstrip())
    if genre == "paper":
        print("\n## 论文前部套句（R26）")
        front_over = paper.report(paper.load(path) if path else paper.strip_md(text))
        dev += front_over == 1   # 3 是正文太短、没有判定
    if genre == "blog":
        for ln, s in ordinal_prose(text)[:8] if len(ordinal_prose(text)) >= 2 else []:
            print(f"    L{ln} {s}  → 把枚举写进句子，或改成列表")
    if genre == "blog" and "泛泛段%" in flagged_keys:
        print("    粘贴测试（R20）：下面的段落能原样粘进别人写同一主题的文章吗？能就补上作者独有的内容（测过的数字、做过的事、出处、判断），只取自对话、素材或用户，模型不编；找不到就列给用户问，或在自己写的稿里删段。清理别人的稿子时只报告：")
        for ln, para in generic_paras(text)[1][:8]:
            print(f"      L{ln} {para[:60]}")
    if genre == "blog" and "工作细节" in flagged_keys:
        print("    工作细节（R21）：读者没有你的上下文，下面这些对他没有用。删掉，验证过程写成一句它带来的结果（“改完对外行为没变”）；函数名最多留一处作例子：")
        for n, u in work_details(text)[1].items():
            print(f"      {n}：{'、'.join(u[:8])}")
    if genre == "blog" and len(HAN.findall(text)) >= 800 and ("句首裸换主语" in flagged_keys or "逗号后裸换主语" in flagged_keys):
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
    cv = cohesion_verdict(text) if genre == "blog" else []
    if cv:
        print("\n## 衔接 FAIL（三项里两项越线，句子短、缺连词；改到这一节消失再交付）")
        for w in cv:
            print("  - " + w)
    print(f"\n结论：硬性命中 {hard} 句，密度偏离 {dev} 项{ref}{'，衔接 FAIL' if cv else ''}。")
    return 1 if hard or cv else 0


# 软规则 → 它对应的密度指标
SOFT = {"R17": "标签冒号", "R24": "正文冒号列举", "R2": "顿号罗列", "D10": "否定陈述", "R4": None, "R8": None, "R10": None, "D9": None, "W3": None, "W5": None, "W6": None}
for _k in ("R4", "R8", "R10", "D9", "W3", "W5", "W6", "W8", "T1"):
    SOFT[_k] = "__always__"

# ---- 确定性修正 ----
W2_HOPE = r"(?:我)?希望(?:[^，。！？：；\n\d]{0,10}?)(?:对|能对|够对)(?:你|您|大家)(?:能)?有(?:所)?帮助"
FIXES = [
    ("R9 起手式", contract.AT + contract.PREFIX["R9"] + r"\s*", ""),
    ("R5 提示语", contract.AT + contract.PREFIX["R5"] + r"\s*", ""),
    ("D3 免责括注", scan.LINE_RULES["D3 免责括注"], ""),
    ("W1 路标句", contract.AT + contract.PREFIX["W1"] + r"\s*", ""),
    ("W7 口头引导", contract.AT + contract.PREFIX["W7"] + r"\s*", ""),
    ("R10 冗余引导", contract.AT + contract.PREFIX["R10 冗余引导"] + r"\s*", ""),
    # 只删“希望……有帮助”这一个分句；同句前面的内容保留。其余客服式收尾交给任务卡
    ("W2 客服收尾", r"(?:(?<=^)|(?<=[。！？\n]))\s*" + W2_HOPE + r"[。！!~～]*(?=\s*(?:$|[^\s，。！？：；、,:;]))", ""),
    ("W2 客服收尾", r"[，,]\s*" + W2_HOPE + r"(?=[。！？!?]|$)", ""),
    ("E10 聊天残留", r"(?m)^(?:Certainly!|Sure!|好的[，！,!]|当然[，！,!])[^\n]{0,40}(?:以下是|下面是|here(?:'s| is))[^\n]*\n", ""),
]


def cmd_fix(text):
    """确定性修正。代码块、表格、引用、引号和行内代码不动；整行被删空时连同一个相邻空行去掉，其余空行保持原样。"""
    log, out, in_code = [], [], False
    for line in text.split("\n"):
        fence = line.strip().startswith("```")
        if fence:
            in_code = not in_code
        new = line
        if not fence and not in_code and not line.strip().startswith(("|", ">", "#")):
            while True:  # 删掉一层引导语后可能露出下一层；每轮严格变短，必停机
                nxt, names = contract.apply_fixes(new, FIXES)
                if not names:
                    break
                log += [(n, line.strip()[:60]) for n in names]
                new = nxt
        if new != line and not new.strip():
            if out and not out[-1].strip():
                out.pop()
            continue
        out.append(new)
    return "\n".join(out), log


def cmd_card(text, genre, limit=None):
    off = GENRE_OFF.get(genre, [])
    d = density(text)
    hi_of = lambda k: GENRE_BASE.get(genre, {}).get(k, BASE.get(k, (None, None)))[1]
    over = {k for k, v in d.items() if hi_of(k) is not None and v > hi_of(k) * 1.5} | {"__always__"}
    items = []
    lines = text.split("\n")
    flagged = {k for k, _, flag, _ in deviations(text, genre) if flag}
    bare = genre == "blog" and len(HAN.findall(text)) >= 800 and ("句首裸换主语" in flagged or "逗号后裸换主语" in flagged)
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
    for _, a, b, hline in comma_headings(text, off):
        items.append((a, b, hline, ["R23 逗号分句小标题"]))
    items.sort(key=lambda x: x[0])
    lines = ["任务：逐条改写下面的句子。每条只按“指令”改，其余的字一个都不动。",
             "硬性要求：原句里的数字、英文、专有名词、“可能／通常／约”这类限定词必须原样保留；不添加原句没有的信息；不解释。",
             "回答格式：每条一行，“编号<TAB>改写后的句子”。按指令应整句删除时写“编号<TAB>删除”。认为不该改时写“编号<TAB>保留”。", ""]
    for i, (a, b, s, hs) in enumerate(items[:limit], 1):
        ins = "；".join(dict.fromkeys(instr(h) for h in hs[:2]))
        extra = f"\n\t{ctx[a]}" if a in ctx and any(h.startswith(("C1", "C2")) for h in hs) else ""
        lines.append(f"{i}\t原句：{s.strip()}{extra}\n\t指令：{ins}")
    return "\n".join(lines) + "\n", items[:limit]


DELETABLE = ("D1 ", "D2", "D8", "W2", "W10", "P16 说教句")


def hit_spans(sent, hs):
    """可整句删除的规则（声明、限定、收尾、预告、说教）在句中的命中位置。其他规则的命中不能作为删除依据。"""
    return [m.span() for name, rx in scan.RULES.items() if name in hs and name.startswith(DELETABLE) for m in rx.finditer(sent)]


def verify(old, new, hs):
    """代码验收一处改写。返回 (是否通过, 原因)。原因以“待复核”开头表示代码证明不了，主模型读过才能采纳。"""
    ok, why = screen(old, new, hs)
    if not ok or new == "删除":
        return ok, why
    flagged = [c for k, c in clause.flag(old, "") if k == "逗号后"] if any(h.startswith("C2") for h in hs) else []
    verdict, why = contract.judge(old, new, hs, flagged)
    return verdict == "通过", why


def screen(old, new, hs):
    """初筛：明显不合格的改写直接拒绝。返回 (是否放行, 原因)。"""
    if new in ("保留", old.strip()):
        return False, "保留"
    if new == "删除":
        ok = any((h + " ").startswith(DELETABLE) for h in hs) 
        if not ok:
            return False, "不允许删除"
        ok = contract.removable(old, hit_spans(old, hs))
        return ok, "删除" if ok else "待复核：句子里还有命中规则以外的内容"
    is_head = any(h.startswith("R23") for h in hs)
    if is_head:
        m_old, m_new = re.match(r"^(#{2,4}\s+)", old.strip()), re.match(r"^(#{2,4}\s+)", new.strip())
        if not m_new or (m_old and m_old.group(1) != m_new.group(1)):
            return False, "标题层级变了"
        if scan.comma_heading(new):
            return False, "仍命中 R23"
    # 翻案句里被否定的那一半允许整体删掉，其中的词不要求保留
    neg = "".join(m.group() for m in re.finditer(r"(?:不是|并非|不在于)[^，。；]{1,24}(?=[，,]?\s*(?:而是|而在于|是))", old)) if any(h.startswith("R1") for h in hs) else ""
    for tok in set(re.findall(r"\d+(?:\.\d+)?%?|[A-Za-z][A-Za-z0-9_.+-]{1,}", old)):
        if tok not in new and tok not in neg:
            return False, f"丢了 {tok}"
    # 语法残片
    if re.search(r"[，；：]的|^的|，，|。。|[，；：]$|^[，。；：]", new):
        return False, "语法残片"
    # 顿号并列（R2 / R24）的每一项都要在
    if any(h.startswith(("R2 ", "R24")) or h == "R2" for h in hs):
        for run in re.findall(r"[^，。；：！？\s]+(?:、[^，。；：！？\s]+){1,}", old):
            if not any(h.startswith("R24") for h in hs) and run.count("、") < 2:
                continue
            parts = run.split("、")
            for j, item in enumerate(parts):
                # 首项前面、末项后面常连着别的成分，只取靠近顿号的两三个字
                core = item[-2:] if j == 0 else (re.split(r"和|与|及|或|以及|等|的|是|都|也", item)[0][:3] if j == len(parts) - 1 else item)
                if len(core) >= 2 and core not in new:
                    return False, f"丢了并列项 {core}"
    # 内容保留：原句的二字组至少保留一定比例（标题压缩分句虚词时放宽到 0.35，引号摘除不拒）
    grams = lambda s: {s[i:i + 2] for i in range(len(s) - 1) if HAN.match(s[i]) and HAN.match(s[i + 1])}
    go, gn = grams(re.sub(re.escape(neg), "", old) if neg else old), grams(new)
    # 只挡答非所问；改动大但沾边的由 contract.judge 判，证明不了就进待复核
    if go and len(go & gn) / len(go) < 0.25:
        return False, "改动太大"
    if not any(h.startswith(("R22", "R23")) for h in hs):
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
    still = [h for h in hits_of(new) if h in hs and (is_hard(h) or h.startswith("R24"))]
    if still:
        return False, f"仍命中 {still[0].split()[0]}"
    new_hard = [h for h in hits_of(new) if h not in hs and h.split()[0] in ("R1", "D1", "W1", "W2", "W4")]
    if new_hard:
        return False, f"新命中 {new_hard[0].split()[0]}"
    return True, "通过"


def cmd_apply(text, answer, genre, accept=()):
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
            if not ok and why.startswith("待复核") and i in accept:
                ok = True
            if not ok:
                out.append(s)
                log.append((i, why, f"{s.strip()}\n\t→ {new}" if why.startswith("待复核") else s.strip()[:40]))
            elif new == "删除":
                log.append((i, "已删除", s.strip()[:40]))
            else:
                lead = s[: len(s) - len(s.lstrip())]
                out.append(lead + new); log.append((i, "已改", new[:40]))
        last = b
    out.append(text[last:])
    merged = "".join(out)
    if any(w == "已删除" for _, w, _ in log):  # 只有删过句子才收拢空行，代码块里的空行不动
        merged = "".join(p if k % 2 else re.sub(r"\n{3,}", "\n\n", p) for k, p in enumerate(re.split(r"(```.*?```)", merged, flags=re.S)))
    return merged, log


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
    if (td / "cohesion-annual-20261215.md").exists():
        # 真实历史错误：12-15 补写的年度总结，用户原话“你所有句子都特别短,还是老问题缺少连词”
        if not cohesion_verdict((td / "cohesion-annual-20261215.md").read_text()):
            print("衔接判定放过了 12-15 年度总结补写稿"); bad += 1
        for ok_f in ("cohesion-fixed-20261127.md", "clause-user-20261127.md"):
            if (td / ok_f).exists() and cohesion_verdict((td / ok_f).read_text()):
                print("衔接判定误报了", ok_f); bad += 1
        cases_np = [("我试了.结果很好,但是3.5倍,再看context.一个会话", "我试了。结果很好，但是3.5倍，再看context。一个会话"),
                    ("见path-guard.py,STATUS.md和agents.md里,版本v1.2.3,e.g.例外", "见path-guard.py,STATUS.md和agents.md里，版本v1.2.3,e.g。例外"),
                    ("打开https://x.com/a.b,再看`a.b,c`,完了.", "打开https://x.com/a.b，再看`a.b,c`，完了。"),
                    ("全角稿，里面有 path-guard.py, x.com 和 1,000。还有一句,半角。", "全角稿，里面有 path-guard.py, x.com 和 1,000。还有一句,半角。")]
        for a, b in cases_np:
            if normalize_punct(a) != b:
                print("半角标点归一不符", normalize_punct(a)); bad += 1
        # 全角稿归一前后必须逐字相同（12-15 回归：文件名、网址被切开，62 次 check 有 60 次输出变化）
        for ok_f in ("cohesion-fixed-20261127.md", "clause-user-20261127.md", "cohesion-choppy-20261127.md", "clause-choppy-20261127.md"):
            if (td / ok_f).exists():
                x = (td / ok_f).read_text()
                if normalize_punct(x) != x:
                    print("全角稿被归一改动", ok_f); bad += 1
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
    # R21：rsi social-post-drop-details 2026-11-27 基线输出的写法要报；用户定稿里的 CLAUDE.md、/tmp、单个函数名不报
    bad_post = "我在 `db.rs:3442` 看到 `record_payment` 在事务里调 `activate_paid_order`。提交 b21d927 之后，83 项测试全部通过，OpenAPI 导出逐字节一致，脚本在 scripts/check-module-layers.py。" * 2
    good_post = "我把规则写进 CLAUDE.md，临时文件放 /tmp，再让 lang-guard.py 拦住英文回复。比如 `record_payment` 这个函数，原来会在付款事务里直接开通订单。" * 3
    r1, h1 = work_details(bad_post)
    if r1 <= 2.0 or set(h1) != {"深路径", "文件行号", "提交号", "标识符", "验证清单"} or work_details(good_post)[0] > 0:
        print("R21 工作细节判定不符", r1, h1, work_details(good_post)); bad += 1
    # W9：2026-12-25 用户手改删掉的内部黑话与回复里指出的“看不懂的语言”须判硬性命中，改后普通写法不报
    for bad_w9 in ("翻开第一轮提交账本修底座裂口，比写理论透镜和逐步仪式管用。",
                   "小模型只胜任单步微改，记忆要按硬件分片防串台，旧拐杖及时扔掉。"):
        hs_w9 = hits_of(bad_w9, GENRE_OFF["blog"])
        if not any(h.startswith("W9") and is_hard(h) for h in hs_w9):
            print("W9 放过了真实历史黑话", bad_w9, hs_w9); bad += 1
    for ok_w9 in ("翻agent的完整执行轨迹去填底座里的坑，比反复调prompt直接得多。",
                  "存下来的经验要按项目或硬件环境分开，定期清理过时的条目。"):
        if any(h.startswith("W9") for h in hits_of(ok_w9, GENRE_OFF["blog"])):
            print("W9 误报了用户改后的普通说法", ok_w9); bad += 1
    # R22：2026-12-28 引号包分句/口号须判硬性命中，摘引号写实与直接引语不报
    for bad_r22 in ("为了保证“每次失败都可回溯、沉淀经验不互相污染”，我们在记忆和反馈上设定了两条规则。",
                    "计时后在同进程换新种子复验，拦住“校验和计时走不同分支”的作弊。",
                    "我最常用的模式是“先读、再讲、后改”。"):
        hs_r22 = hits_of(bad_r22, GENRE_OFF["blog"])
        if not any(h.startswith("R22") and is_hard(h) for h in hs_r22):
            print("R22 放过了真实历史引号口号", bad_r22, hs_r22); bad += 1
    for ok_r22 in ("为了让每次失败都能查回现场，且不同显卡的经验不互相干扰，我们在记忆和反馈上定了两条规则。",
                   "复盘后，我们没往 prompt 里加“别同时填这两个参数”，直接升进了静态检查。",
                   "优化稀疏注意力算子时，我们遇到过几类隐蔽的“假加速”。"):
        if any(h.startswith("R22") for h in hits_of(ok_r22, GENRE_OFF["blog"])):
            print("R22 误报了正常写法", ok_r22); bad += 1
    # R23 逗号小标题（≥2 处触发）、R24 正文冒号列举、W10 路线图预告、Beta-Binomial 离散比例校正
    t_r23 = "### 评测有漏洞，模型学会“钻空子”\n\n正文写了一句完整的话。\n\n### 换一张显卡，原来的经验反着生效\n"
    if len(comma_headings(t_r23, GENRE_OFF["blog"])) != 2 or comma_headings(t_r23, GENRE_OFF["paper"]):
        print("R23 逗号小标题体裁或计数不符"); bad += 1
    if not verify("### 评测有漏洞，模型学会“钻空子”", "### 评测漏洞与模型作弊", ["R23 逗号分句小标题"])[1].startswith("待复核"):
        print("R23 标题改写应当进待复核"); bad += 1
    if verify("### 评测有漏洞，模型学会“钻空子”", "### 评测有漏洞，模型仍作弊", ["R23 逗号分句小标题"])[0]:
        print("R23 放过了仍带逗号的小标题"); bad += 1
    s_r24 = "框架接管了三块以外的底层工作：测时、防作弊、显卡锁和经验沉淀。"
    if not any(h.startswith("R24") for h in hits_of(s_r24, GENRE_OFF["blog"])):
        print("R24 放过了正文冒号列举"); bad += 1
    if not verify(s_r24, "框架接管了三块以外的底层工作，包括测时、防作弊、显卡锁和经验沉淀。", ["R24 正文冒号列举"])[0]:
        print("R24 合格改写验收被拒"); bad += 1
    if verify(s_r24, "框架接管了三块以外的底层工作，包括测时和防作弊。", ["R24 正文冒号列举"])[0]:
        print("R24 放过了丢失并列项的改写"); bad += 1
    s_w10 = "下面先讲我们在算子优化里踩过的坑，再介绍这套工具的架构和实测表现。"
    if not any(h.startswith("W10") and is_hard(h) for h in hits_of(s_w10, GENRE_OFF["blog"])) or hits_of(s_w10, GENRE_OFF["paper"]):
        print("W10 路线图预告体裁判定不符"); bad += 1
    if not verify(s_w10, "删除", ["W10 路线图预告"])[0]:
        print("W10 纯预告句删除验收被拒"); bad += 1
    # Beta-Binomial：4 段里 1 段或 2 段泛泛在短稿按随机波动不越线，5 段全泛泛必越线
    if prop_tail("泛泛段%", 1, 4)[0] or not prop_tail("泛泛段%", 5, 5)[0]:
        print("Beta-Binomial 泛泛段尾概率异常"); bad += 1
    if scan.selftest():
        bad += 1
    if clause.selftest():
        bad += 1
    if contract.selftest():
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
    accept, reviewed = set(), "--accept" in a
    if "--accept" in a:
        i = a.index("--accept"); accept = {int(x) for x in re.findall(r"\d+", a[i + 1])}; a = a[:i] + a[i + 2:]
    path = Path(a[0]); text = paper.read_text(path) if (cmd, genre) == ("check", "paper") else path.read_text(errors="replace")
    if cmd == "check":
        return cmd_check(text, genre, path)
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
        out, log = cmd_apply(text, Path(a[1]).read_text(errors="replace"), genre, accept)
        n_ok = sum(1 for _, w, _ in log if w in ("已改", "已删除"))
        for i, why, ctx in log:
            print(f"{i}\t{why}\t{ctx}", file=sys.stderr)
        print(f"采纳 {n_ok}/{len(log)}", file=sys.stderr)
        rev = [i for i, w, _ in log if w.startswith("待复核")]
        if rev:
            print(f"待复核 {len(rev)} 条（已保留原句）：逐条对照原句读，只把原意没变的编号写进 --accept", file=sys.stderr)
        if write and rev and not reviewed:
            print("没有写回：写回后编号会变。先处理待复核，再带 --accept 编号 或 --accept none 重跑", file=sys.stderr)
            return 3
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
