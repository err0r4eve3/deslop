"""定位中文稿里去 slop 规则的候选位置。只定位，不改稿；每处命中都要读过再决定。

用法：
    python3 scan.py <文件> [更多文件...]        逐条列出命中
    python3 scan.py --only D <文件...>           只看防御性（D1–D12）
    python3 scan.py --only R <文件...>           只看频率规则（R1–R11）
    python3 scan.py --only P <文件...>           只看作者偏好（P13–P16）
    python3 scan.py --summary <文件...>          每条规则的命中数和每千字密度
    python3 scan.py --selftest

输入是纯文本、Markdown 或 LaTeX。编号对应 references/zh-rules.md 和 references/defensive.md。
退出码：有命中为 1，没有为 0，自检失败为 2。
"""
import re
import sys
from pathlib import Path

HAN = re.compile(r"[一-鿿]")
NUM = re.compile(r"\d")
SENT = re.compile(r"[^。！？!?\n]+[。！？!?]?")

LINE_RULES = {
    # ---- 防御性 ----
    "D1 声明没做什么": r"不推测|不报告|不讨论|不涉及|不代表|不计为|不将其计为|不作(?:进一步)?(?:展开|讨论)|不给[^，。；\n]{0,10}结论",
    "D2 效力与用途限定": r"(?:仅|只)用于(?:示意|演示|参考|说明|展示|讨论|本文)|仅供参考|仅作(?:示意|参考)|[^，。；\n]{1,12}(?:作|当|作为)参考[。；）)]|以[^，。；\n]{1,12}为准|不作为[^，。\n]{0,8}依据",
    "D3 免责括注": r"[（(][^（()）\n]{0,14}(?:节选|已脱敏|示意|仅展示|仅显示|不画|略去|非最终|仅供)[^（()）\n]{0,10}[)）]",
    "D4 防御列": r"不能推出|不能写成|不适用于",
    "D5 段尾限定句": r"(?:依赖|取决于|受限于)[^，。；\n]{0,14}(?:假设|前提)[。；，]",
    "D6 防御性小字": r"(?m)^\s*(?:来源|数据来源|注)[:：]|见第\s*[\d一二三四五六七八九十]+\s*页",
    "D7 防御性页面": r"(?m)^[#\s\d.、]*(?:合规说明|合规页|合规性说明|正确性检查|边界与(?:应对|局限)|免责声明)\s*$",
    "D8 道歉式收尾": r"仍需进一步(?:研究|验证|探讨)|有待进一步|这只是[^，。\n]{0,10}之一",
    "D9 资质背书词": r"(?:官方|合规|权威)(?:的)?(?=[一-鿿A-Za-z])",
    "D10 否定陈述": r"不等于|没那么|不用|不必|不能直接|并非|不只是|不再是|不仅仅是",
    "D10 双重否定": r"不得不|不能不|并非不|没有[^，。\n]{0,10}不[^同仅过]|无不",
    "D11 界面防御与工程叙述": r"暂不提供|暂不支持|后续接入|敬请期待|TODO|幂等键|后端错误",
    "D13 过程与口径外露": r"口径|补测|数据(?:由|来自)[^，。\n]{2,30}(?:跑出|得出|内含|提供)?[。）)]|每(?:目标|组|项)\s*\d+\s*次|取中位|对照标称|[（(][^（()）\n]{0,16}(?:代表点|保守|各\s*\d+\s*秒)[^（()）\n]{0,10}[)）]",
    "D12 待核实的声明": r"AI\s*辅助(?:编写|生成|完成)",
    # ---- 套话与残留（社区词表与多模型实测）----
    "W1 路标句": r"值得注意的是|需要指出的是|需要注意的是|不难看出|不难发现|毋庸置疑|众所周知|综上所述|总而言之|总的来说|归根结底|简而言之|由此可见|不可否认|显而易见|拭目以待|未来可期|让我们(?:一起)?|接下来(?:我)?将|在当今[^，。\n]{0,10}(?:时代|社会|背景)|随着[^，。\n]{2,16}的(?:不断|快速|飞速)?发展",
    "W2 客服收尾": r"希望(?:这|以上|本文)?[^，。\n]{0,8}对(?:你|您|大家)有(?:所)?帮助|如果(?:你|您)(?:愿意|需要|想)[^。\n]{0,24}(?:我(?:还)?可以|可以继续|随时)|要不要我|需要我[^。\n]{0,10}吗",
    "W3 无源引用": r"(?:研究|数据|调查|统计|实践)(?:表明|显示|证明)|专家(?:认为|指出)|业内(?:人士)?(?:普遍)?认为",
    "W4 重要性套话": r"至关重要|发挥(?:着|了)?[^，。\n]{0,4}(?:重要|关键)作用|具有(?:重要|深远)(?:的)?意义|不可或缺|扮演[^，。\n]{0,6}角色|举足轻重",
    "W5 万能动词": r"(?:进行|作出|做出|造成|加以|予以|给予|开展)了?[^，。\n]{0,6}(?:分析|调整|优化|支持|评估|检查|讨论|研究|处理|改进|提升|说明|解释|判断|选择|决定)",
    "W6 空泛行话": r"痛点|赋能|抓手|闭环(?!控制|反馈|系统|增益)|打法|底层逻辑|降维打击|颗粒度|用户心智|赛道|拉通|一图看懂|无缝|颠覆|硬核|避坑|干货|组合拳|降本增效|顶层设计|全链路|飞轮|重塑",
    "W8 比喻词": r"兜底|关口|杠杆(?!率)|收口|闸门|卡点|(?<!直角)(?<!笛卡尔)(?<!参考)(?<!极)坐标系",
    "T1 术语直译": r"智能体|子代理|编程代理|AI ?代理|基准测试|嵌入向量",
    "W7 分析师口吻": r"拆开来看|掰开|盘一盘|摊开来看|说实话|坦率地说|不得不说|可以说",
    # ---- 频率规则 ----
    "R1 翻案腔": (r"(?:不是|并非)[^，。；\n]{1,20}[，,]?\s*而是|不在于[^，。\n]{1,20}而在于|与其说[^，。\n]{1,20}不如说|"
                r"看似[^，。\n]{1,20}实则|表面[^，。\n]{1,16}实际|你以为[^。\n]{1,30}其实|不重要，重要的是|答案恰恰相反"),
    "R2 顿号罗列": r"[^，。；：！？\n]*、[^，。；：！？\n]*、[^，。；：！？\n]*",
    "R4 破折号": r"——",
    "R5 提示语冒号": (r"(?:一句话(?:总结|说|概括)|简单说|总结|小结|结论|核心(?:是|在于|观点)?|关键(?:是|在于)?|重点(?:是)?|"
                   r"原因(?:如下|在于)|问题(?:是|在于)|答案是|本质(?:是|上)?|换句话说|也就是说|我的(?:观点|判断|结论))[：:]"),
    "R5 空转句": r"(?m)^(?![#|>\-*\d])[^。\n]{2,40}[：:]\s*\n+\s*(?:[-*•]|\d+[.、])\s",
    "R7 拟人喻体": r"(?:像|相当于|如同|好比)[^，。\n]{0,10}(?:一个|一位|一名)[^，。\n]{0,14}(?:导师|秘书|助手|顾问|管家|审查员|实习生|教练|向导|伙伴)",
    "R8 概括与名词化": r"显著提升|大幅(?:增长|提升|降低)|明显改善|(?:完成|实现|进行|开展)了?(?:对)?[^，。\n]{1,14}的(?:提升|优化|调整|分析|检查|改进|升级)",
    "R9 起手式": r"说白了|说穿了|先说结论",
    "R10 长前置定语": r"(?:一个|一种|一套|这种|这个)[^，。、；：！？\n]{15,}的[一-鿿]{2,5}",
    "R10 当…时": r"(?:^|[。！？\n])\s*当[^，。\n]{4,30}时，",
    "R10 话题壳": r"(?:^|[。！？\n])\s*(?:对于[^，。\n]{2,15}来说|对[^，。\n]{2,15}而言|就[^，。\n]{2,15}而言|关于[^，。\n]{2,12}，|在[^，。\n]{2,12}方面)",
    "R10 复述句": r"(?:^|[。！？\n])\s*(?:这意味着|这表明|这说明|换句话说)",
    "R10 双层引导": r"结果表明[^。\n]{4,80}[，；](?:这)?说明",
    "R10 冗余引导": r"最终得到|提出采用|可以看出，|不难发现",
    # ---- 作者偏好（幻灯片与讲稿）----
    "P16 数量预告": r"(?:分享|讲|说|聊)[一二三四五六七八九十两\d]+(?:件事|个方面|点|部分|块)",
    "P16 说教句": r"希望(?:大家|同学们|各位)|大家[^，。\n]{0,6}(?:不用|不必|一定要|要记住)",
    "P16 流程词堆叠": r"先[^。\n]{2,30}然后[^。\n]{2,30}(?:接着|再)[^。\n]{2,30}",
    "P16 判断句副标题": r"(?m)^(?:先[^，。；\n]{2,16}[，、]?再[^，。；\n]{2,16}|已[^，。；\n]{2,14}[，；]尚[^，。；\n]{2,14})$",
}
RULES = {k: re.compile(v) for k, v in LINE_RULES.items()}

# R17 标签冒号句：句首一个短片段直接接冒号，后面是整句（“技能按白名单改写：没命中的句子逐字保留。”）。
# deslop.density 口径：人写博客 104 篇中位 0.16/千字、P90 1.1；名家说理文 P90 1.0；带规则的 sonnet P90 2.4。数量总说、引语、R5 提示语另算。
_LBL_SKIP_END = re.compile(r"(?:说|道|问|写道|表示|指出|认为|如下|例如|比如|包括|是|在于)$")
_LBL_TOTAL = re.compile(r"[一二两三四五六七八九十几\d]+\s*(?:个|条|种|点|项|步|处|类|件|层|样|次|句|方面|部分|件事)[一-鿿]{0,4}[^一-鿿]*$")


def label_colon(sent):
    s = sent.strip()
    if "：" not in s:
        return False
    pre, post = s.split("：", 1)
    pre = pre.strip()
    if re.search(r"[，,、；“”「」（）()]", pre) or not (2 <= len(HAN.findall(pre)) <= 10) or len(pre) > 24:
        return False
    if _LBL_SKIP_END.search(pre) or _LBL_TOTAL.search(pre) or RULES["R5 提示语冒号"].search(pre + "："):
        return False
    return len(HAN.findall(post)) >= 4
NEED_NO_NUM = {"D1 声明没做什么", "D2 效力与用途限定", "D5 段尾限定句"}

SELF = re.compile(r"^(?:本文|本研究|本工作)")
ORD_HEAD = re.compile(r"^(?:#{1,6}\s*|\*\*)\s*(?:[一二三四五六七八九十]+、|第[一二三四五六七八九十]+[，、 ])")
HEAD_CONN = re.compile(r"^(?:然而|因此|此外|与此同时|换言之|总而言之)")
COMMENT = re.compile(r"^(?:听起来|看起来|看上去|说到底|意味着|值得注意|不难看出|问题在于|原因在于|有意思的是|更重要的是|关键在于)")
ANAPHOR = re.compile(r"这|那|其|此|上面|前面|以上|该")


def clean(text):
    text = re.sub(r"(?m)(?<!\\)%.*$", "", text)
    return re.sub(r"\\(?:label|ref|cite[a-z]*|eqref|includegraphics)(?:\[[^\]]*\])?\{[^}]*\}", "", text)


def line_ctx(text, start, end):
    s = text.rfind("\n", 0, start) + 1
    e = text.find("\n", end)
    return text.count("\n", 0, start) + 1, text[s:e if e != -1 else len(text)].strip()


def signature(s):
    return (s.count("，"), "：" in s, len(s) // 15)


def scan(text):
    text = clean(text)
    hits = []
    for name, rx in RULES.items():
        for m in rx.finditer(text):
            line, ctx = line_ctx(text, m.start(), m.end())
            if name in NEED_NO_NUM:
                sent = next((x.group() for x in SENT.finditer(ctx) if m.group().strip() in x.group()), ctx)
                if NUM.search(sent):
                    continue
            if name == "R2 顿号罗列" and ctx.lstrip().startswith(("-", "*", "|", "•")):
                continue
            if name == "D12 待核实的声明":
                name_out = name + "（先查规则原文）"
            else:
                name_out = name
            hits.append((line, name_out, ctx[:90]))
    paras = text.split("\n")
    heads = []
    first_body = True
    prev_conn = False
    for i, para in enumerate(paras, 1):
        p = para.strip()
        if ORD_HEAD.match(p):
            heads.append((i, p))
        if len(p) < 8 or p.startswith(("#", "|", "```", ">", "- ", "* ", "!", "[")):
            continue
        sents = [s.strip() for s in SENT.findall(p) if len(HAN.findall(s)) >= 4]
        # R3 相邻句同骨架
        sigs = [signature(s) for s in sents if len(s) > 10]
        if any(a == b and a[0] >= 1 for a, b in zip(sigs, sigs[1:])):
            hits.append((i, "R3 相邻句同骨架", p[:90]))
        # R17 标签冒号句（只看正文段，列表、表格、标题已在上面跳过）
        for s in sents:
            if label_colon(s):
                hits.append((i, "R17 标签冒号", s[:90]))
        # R11 段首零主语评论
        if not first_body and COMMENT.match(p) and sents and not ANAPHOR.search(sents[0]):
            hits.append((i, "R11 段首零主语评论", p[:90]))
        first_body = False
        # R10 句首连接词：相邻两段以上连续以这些词开头才报
        if HEAD_CONN.match(p):
            if prev_conn:
                hits.append((i, "R10 句首连接词连续", p[:90]))
            prev_conn = True
        else:
            prev_conn = False
        # P14 “本文”连用
        flags = [bool(SELF.match(s)) for s in sents]
        if any(a and b for a, b in zip(flags, flags[1:])) or len(re.findall(r"本文|本研究|本工作", p)) >= 3:
            hits.append((i, "P14 本文连用", p[:90]))
    if len(heads) >= 3:
        hits += [(i, "R6 序数词小标题", p[:90]) for i, p in heads]
    return sorted(set(hits))


POS = {
    "D1": "本文没有验证集成绩，不报告测试排名。",
    "D2": "图中数据仅供参考。",
    "D3": "STATUS.md · 最近一次比赛（节选，已脱敏）",
    "D4": "| 交付 | 可用范围 | 不能推出 |",
    "D5": "绝对等级依赖刻度假设。",
    "D6": "来源：工信部，软件业统计公报",
    "D7": "## 合规说明",
    "D8": "当然，这只是众多因素之一，仍需进一步研究。",
    "D9": "收益只认官方测试结果。",
    "D10": "代码跑出结果，不等于结果是对的。",
    "D11": "该功能暂不提供。",
    "D12": "（绘图脚本 AI 辅助编写，队员复核）",
    "D13": "评分（线路机口径 · 保守）",
    "R1": "真正的壁垒不是技术，而是认知。",
    "R2": "无论是初创公司、中型企业、大型集团都能受益。",
    "R3": "这个功能上线后，用户反馈很好。团队的开发效率，提升非常明显。",
    "R4": "答案其实很简单——专注。",
    "R5": "一句话总结：这个方案成本太高。",
    "R17": "这是正文第一段。技能按白名单改写：没命中的句子逐字保留。",
    "R6": "## 一、开场\n正文正文正文正文。\n## 二、方法\n正文正文正文正文。\n## 三、结果\n",
    "R7": "它就像一位智慧的导师。",
    "R8": "团队完成了对流程的优化。",
    "R9": "说白了，这个项目预算不足。",
    "R10": "对于早期团队来说，招人是最难的事。",
    "R10 句首连接词连续": "然而这个方案成本偏高了一些。\n因此团队决定换一种做法试试。",
    "R11": "第一段写了一些内容在这里。\n听起来像一条功能描述，底下换掉了更根本的东西。",
    "P14": "本文建立扩散模型。本文采用有限体积法离散方程。",
    "P16": "今天想分享三件事。",
    "W1": "值得注意的是，这个方案成本偏高。",
    "W2": "希望这篇文章对你有帮助。",
    "W3": "研究表明，短视频会分散注意力。",
    "W4": "缓存在系统中发挥着重要作用。",
    "W5": "团队对流程进行了优化。",
    "W6": "这是用户的核心痛点。",
    "W7": "说实话，这个设计有问题。",
    "W8": "最后一道兜底是人工审查。",
    "T1": "我让子代理先读完任务再动手。",
    "P16 说教句": "所以大家组队时不用纠结这个。",
    "D5 段尾限定句": "绝对等级依赖刻度假设，另附等级表作对照。",
    "D2 效力与用途限定": "按线路机评,重点看去/回程跨境段与稳定性;解锁与 IP 作参考。",
    "D1 声明没做什么": "这类维度不给关键化合物结论。",
}
NEG = [
    "在直角坐标系里画出这条线。",
    "模型在 20–80 ℃ 内标定，仅用于该温度段。",
    "管理员账户只用于管理。",
    "两组差异不显著。",
    "采用有限体积法离散方程。1800 s 时温度趋于稳定。",
    "本文建立扩散模型，采用有限体积法。",
    "原因有两个：交付晚了，预算也超了。",
    "他在信里说：明天再来看看吧。",
    "能删整句的规则只有两条：防御性声明和页底总结句。",
    "另外四个脚本：`ste.py` 量达标率，`logic.py` 查衔接。",
    "- 检查：中心名词前的修饰不超过 15 字。",
    "高校也面临新的治理问题：作业里使用 AI 的程度如何界定？",
    "他像一个老师傅那样检查了每一道焊缝。",
    "然而这个方案成本偏高了一些。\n团队决定换一种做法试试看。",
]


def selftest():
    bad = 0
    for key, s in POS.items():
        if not any(h[1].startswith(key + " ") or h[1] == key for h in scan(s)):
            print("漏报", key, s); bad += 1
    for s in NEG:
        h = scan(s)
        if h:
            print("误报", h, s); bad += 1
    print("selftest OK" if not bad else f"selftest FAILED {bad}")
    return 2 if bad else 0


def main():
    args = sys.argv[1:]
    if not args or args[0] in ("-h", "--help"):
        print(__doc__); return 0
    if args[0] == "--selftest":
        return selftest()
    only, summary = None, False
    while args and args[0].startswith("--"):
        if args[0] == "--only":
            only, args = args[1].upper(), args[2:]
        elif args[0] == "--summary":
            summary, args = True, args[1:]
        else:
            print("未知参数", args[0]); return 2
    total = 0
    for f in args:
        text = Path(f).read_text(errors="replace")
        hits = [h for h in scan(text) if not only or h[1].startswith(only)]
        total += len(hits)
        han = max(len(HAN.findall(clean(text))), 1)
        if summary:
            count = {}
            for _, name, _ in hits:
                count[name] = count.get(name, 0) + 1
            print(f"{f}（{han} 汉字）")
            for name in sorted(count):
                print(f"  {name}: {count[name]}  ({count[name] * 1000 / han:.2f}/千字)")
        else:
            for line, name, ctx in hits:
                print(f"{f}:{line} [{name}] {ctx}")
            print(f"{f}: {len(hits)} 处候选")
    return 1 if total else 0



def _cli():
    sys.exit(main())


def _guard(fn):
    """缺参数、文件不存在或读不了时给一行可操作的报错（退出码 2），不抛 Traceback。"""
    try:
        return fn()
    except (IndexError, FileNotFoundError, IsADirectoryError, PermissionError) as e:
        name = getattr(e, "filename", None)
        print(("找不到或读不了文件：" + str(name)) if name else "缺少参数", file=sys.stderr)
        print("用法：python3 scan.py [--only D] <文件>", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(_guard(_cli))
