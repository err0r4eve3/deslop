"""改写契约：判定一处改写是否只用了规则允许的编辑。纯标准库，供 deslop.py 的 fix 和 apply 调用。

    python3 contract.py --selftest

每条规则声明若干“改写边”：原句的一段（起、止）可以换成哪几个写法。一条边是一个整体，不能只用一半。
原句加上命中规则的边，生成一个有限的句子集合 L(原句, 规则)。验收就是判定新句在不在这个集合里：

    在集合里               → 通过：除了声明过的边，每个字都和原句相同、顺序也相同
    不在，且动了保护成分   → 拒绝：数字、英文标识、否定、情态、数量范围、因果词的序列变了
    不在，保护成分没变     → 待复核：代码证明不了，由主模型读过再决定

边本身是否保持原意由规则作者负责（每条边都能单独审）；代码保证的是没有声明过的编辑一律不会自动采纳。
"""
import re
import sys

# 保护成分：按出现顺序比较，不按集合比较（“从 20 降到 5”和“从 5 降到 20”集合相同，序列不同）
PROTECTED = {
    "数字": r"\d+(?:\.\d+)?%?|[一二两三四五六七八九十百千万亿]+(?=\s*(?:个|条|次|倍|成|天|年|月|小时|分钟|秒|人|项|种|篇|轮|台|张|元|万|亿))",
    "英文标识": r"[A-Za-z][A-Za-z0-9_.+/-]*",
    "否定": r"不(?!过|但|仅|断|同|管|论)|没有?|无法|未(?!来)|并非|(?<![特区分级类识个派])别(?!人|的|处)|勿|莫",
    "情态": r"必须|应该|应当|可以|可能|也许|或许|似乎|大概|大约|恐怕|通常|往往|一般|多半|据说|约(?!束|定)|左右|需要|能够|禁止|允许|只能|一定",
    "数量范围": r"所有|全部|全都|每[个次条项一]|任何|部分|有些|一些|少数|多数|大多|几乎|至少|至多|最多|最少|超过|不足|仅|只有|唯一",
    "因果": r"因为|由于|所以|因此|导致|使得|从而|于是",
}
_PROT = {k: re.compile(v) for k, v in PROTECTED.items()}

# 引号和行内代码里是别人的话或原文，自动修正不动它们
SHIELD = re.compile(r"`[^`\n]*`|“[^”\n]*”|「[^」\n]*」|《[^》\n]*》|<!--.*?-->")
# 删改以后常见的残片。只看新增的：原句已有的不算
FRAGMENT = re.compile(r"[，；：。]的(?!确)|^的(?!确)|[，；：][，；：。！？]|。[，。；：]|[，；：]$|^[，。；：！？]|（）|\(\)|“”")

AT = r"(?:(?<=^)|(?<=[，。；：！？\n]))"  # 分句开头
VERB = r"(?:分析|调整|优化|支持|评估|检查|讨论|研究|处理|改进|提升|说明|解释|判断|选择|升级)"
OBJ = r"[^，。；：！？、\n对的]{1,12}"

WORDS = {  # 整词替换表：规则 → {原词: 允许的写法}
    "W6": {"痛点": ["问题"], "赋能": ["帮助"]},
    "W8": {"兜底": ["最后一道检查"], "关口": ["检查"], "收口": ["收尾"], "卡点": ["卡住的地方"]},
    "T1": {"子代理": ["subagent"], "编程代理": ["coding agent", "agent"], "编码代理": ["coding agent", "agent"],
           "智能体": ["agent"], "基准测试": ["benchmark"], "嵌入向量": ["embedding"], "前缀缓存": ["prefix cache"], "词元": ["token"]},
}
PREFIX = {  # 只能在分句开头整段删除的引导语
    "R9": r"(?:说白了|说穿了|先说结论)[，：:,]?",
    "R5": r"(?:一句话(?:总结|说|概括)|简单(?:来)?说|总结一下|总结|小结|结论|核心(?:是|在于)|关键(?:是|在于)|重点(?:是)?|本质上|答案是|换句话说|也就是说)[：:]",
    "W1": r"(?:值得注意的是|需要指出的是|需要注意的是|不难看出|不难发现|毋庸置疑|众所周知|综上所述|总而言之|总的来说|归根结底|简而言之|由此可见|不可否认|显而易见)[，,：:]?",
    "W7": r"(?:说实话|坦率地说|不得不说|可以说)[，,]",
    "R10 冗余引导": r"(?:可以看出|不难发现)[，,]",
    "R10 复述句": r"(?:这意味着|这表明|这说明|换句话说)[，,：:]?",
}
LIGHT_START = ("而", "但", "不过", "可是")  # 只放分句开头：“乙组不过是新来的”意思变了
LIGHT_SAFE = ("却", "则", "也", "还")  # 不引入因果断言的关联词；所以、因为、于是、结果等走待复核


def _on(hs, code):
    return any(h == code or h.startswith(code + " ") or (" " in code and h.startswith(code)) for h in hs)


def edges(old, hs, flagged=()):
    """命中规则的改写边 [(起, 止, {写法}, 组)]。组为 "C" 的边整句最多用一次。flagged 是 C2 标出的分句。"""
    out = []

    def add(code, pat, reps, group=""):
        if _on(hs, code):
            for m in re.finditer(pat, old):
                r = reps(m) if callable(reps) else reps
                if r:
                    out.append((m.start(), m.end(), frozenset(r), group))
    for code, pat in PREFIX.items():
        add(code, AT + pat + r"\s*", [""])
    free_of_num = lambda m, r: [] if re.search(r"\d", m.group("x")) else r
    add("R1", r"(?<![是不])(?:不是|并非)(?P<x>[^，。；\n]{1,24}?)[，,]?\s*而是", lambda m: free_of_num(m, ["是"]))
    add("R1", r"不在于(?P<x>[^，。\n]{1,20}?)[，,]?\s*而在于", lambda m: free_of_num(m, ["在于"]))
    add("W5", r"对(?P<o>" + OBJ + r")(?:进行|作出|做出|加以|予以|开展)(?P<l>了?)(?P<v>" + VERB + r")(?=[，。；！？]|$)",
        lambda m: [m["v"] + m["l"] + m["o"]])
    add("W5", r"(?:进行|作出|做出|加以|予以|开展)(?P<l>了?)(?P<v>" + VERB + r")(?=[，。；！？]|$)", lambda m: [m["v"] + m["l"]])
    add("R8", r"(?:完成|进行|开展)(?P<l>了?)对(?P<o>" + OBJ + r")的(?P<v>" + VERB + r")(?=[，。；！？]|$)",
        lambda m: [m["v"] + m["l"] + m["o"]])
    add("R10 当", AT + r"当(?P<x>[^，。\n]{4,30})时，", lambda m: [m["x"] + "，", m["x"] + "时，"])
    add("R10 话题壳", AT + r"(?:对于(?P<x>[^，。\n]{2,15})来说|对(?P<y>[^，。\n]{2,15})而言)，", lambda m: [(m["x"] or m["y"]) + "，"])
    add("R4", r"\s*——\s*", ["，", "。"])
    add("R24", r"：", ["，包括", "，如", "，比如", "，有", "包括"])
    add("R22", r"“(?P<x>[^”\n]{4,60})”|「(?P<y>[^」\n]{4,60})」", lambda m: [m["x"] or m["y"]])
    add("D3", r"[（(][^（()）\n]{0,14}(?:节选|已脱敏|示意|仅展示|仅显示|不画|略去|非最终|仅供)[^（()）\n\d]{0,10}[)）]", [""])
    add("D2", r"[，；](?:仅供参考|仅作(?:示意|参考))(?=[，。；]|$)", [""])
    add("S1", r"，", ["。"])
    for code, table in WORDS.items():
        for w, reps in table.items():
            add(code, re.escape(w), reps)
    spots = []
    if _on(hs, "C1"):
        spots.append((0, re.split(r"[，。；]", old)[0]))
    if _on(hs, "C2"):
        spots += [(old.find(c.strip()), c.strip()) for c in flagged if old.find(c.strip()) >= 0]
    for a, c in spots:
        for i in range(a, a + len(c)):
            # 插入点只能在字词边界的近似：英文、数字内部不插，否定词和情态词之后不插
            if i > a and (re.match(r"[A-Za-z0-9_.`]", old[i]) and re.match(r"[A-Za-z0-9_.`]", old[i - 1]) or old[i - 1] in "不没未可必"):
                continue
            out.append((i, i, frozenset(LIGHT_START if i == a else LIGHT_SAFE), "C"))
    return out


def derivable(old, new, es):
    """new 是否属于 L(old, es)。在 (原句位置, 新句位置, 是否用过 C 边) 上做可达性搜索；状态有限，必停机。"""
    at = {}
    for a, b, reps, g in es:
        at.setdefault(a, []).append((b, reps, g))
    seen, todo = set(), [(0, 0, False)]
    while todo:
        s = todo.pop()
        if s in seen:
            continue
        seen.add(s)
        i, j, used = s
        if i == len(old) and j == len(new):
            return True
        if i < len(old) and j < len(new) and old[i] == new[j]:
            todo.append((i + 1, j + 1, used))
        for b, reps, g in at.get(i, ()):
            if g == "C" and used:
                continue
            todo += [(b, j + len(r), used or g == "C") for r in reps if new.startswith(r, j)]
    return False


def language(old, es, limit=5000):
    """列出 L(old, es)，只供小范围穷举测试。"""
    out, todo = set(), [(0, "", False)]
    while todo and len(out) < limit:
        i, acc, used = todo.pop()
        if i == len(old):
            out.add(acc)
        else:
            todo.append((i + 1, acc + old[i], used))
        for a, b, reps, g in es:
            if a == i and not (g == "C" and used):
                todo += [(b, acc + r, used or g == "C") for r in reps]
    return out


def protected_diff(old, new):
    """保护成分序列不同的类别名；全部相同返回空串。"""
    for k, rx in _PROT.items():
        if rx.findall(old) != rx.findall(new):
            return k
    return ""


def fragments(old, new):
    """改写新增的残片数大于 0。"""
    return len(FRAGMENT.findall(new)) > len(FRAGMENT.findall(old))


def stutter(old, new):
    return any(m.group() not in old for m in re.finditer(r"([一-鿿]{2,6})\1", new))


def judge(old, new, hs, flagged=()):
    """返回 (结论, 原因)。结论：通过 / 拒绝 / 待复核。"""
    old, new = old.strip(), new.strip()
    if fragments(old, new):
        return "拒绝", "语法残片"
    if stutter(old, new):
        return "待复核", "待复核：替换后出现叠词"
    if derivable(old, new, edges(old, hs, flagged)):
        return "通过", "通过"
    if _on(hs, "R1"):  # 只删一半会让否定落到肯定项上：“不是技术，而是认知”→“不是认知”
        for m in re.finditer(r"而(?:是|在于)([^，。；\n]{2})", old):
            if re.search(r"(?:不是|并非|不在于)" + re.escape(m[1]), new):
                return "拒绝", "否定落到了肯定项上"
    k = protected_diff(old, new)
    if k and not (k in ("否定", "情态") and any(_on(hs, c) for c in ("D10", "R1", "D1", "D2", "D8"))) and not (k == "因果" and any(_on(hs, c) for c in ("C1", "C2"))):
        return "拒绝", f"{k}变了"
    return "待复核", f"待复核：{k + '变了' if k else '有规则没有声明的编辑'}"


def removable(old, spans):
    """整句删除：每个分句都含命中跨度，且没有数字，才算只剩套话。spans 是命中的 (起, 止)。"""
    if re.search(r"\d", old):
        return False
    pos = 0
    for c in re.split(r"(?<=[，；。！？])", old):
        if re.search(r"[一-鿿A-Za-z]", c) and not any(a < pos + len(c) and b > pos for a, b in spans):
            return False
        pos += len(c)
    return True


def apply_fixes(line, fixes):
    """确定性修正一行。逐处替换；引号和代码不动；产生残片或含数字的那一处撤销。返回 (新行, [规则名])。"""
    log = []
    for name, pat, rep in fixes:
        pos = 0
        while True:
            shield = [m.span() for m in SHIELD.finditer(line)]
            m = next((m for m in re.finditer(pat, line) if m.start() >= pos and m.end() > m.start()
                      and not any(a < m.end() and m.start() < b for a, b in shield)), None)
            if not m:
                break
            new = line[:m.start()] + rep + line[m.end():]
            if fragments(line.strip(), new.strip()) or re.search(r"\d", m.group()):
                pos = m.end()
                continue
            line, pos = new, m.start()
            log.append(name)
    return line, log


def selftest():
    bad = 0
    J = [("团队对流程进行了优化，耗时约 40 分钟。", "团队优化了流程，耗时约 40 分钟。", ["W5 万能动词"], "通过"),
         ("系统不支持离线部署，团队进行了优化。", "系统支持离线部署，团队优化了。", ["W5 万能动词"], "拒绝"),
         ("延迟从 20 降到 5 毫秒，团队进行了优化。", "延迟从 5 降到 20 毫秒，团队优化了。", ["W5 万能动词"], "拒绝"),
         ("甲对乙进行了评估。", "乙评估了甲。", ["W5 万能动词"], "待复核"),
         ("真正的壁垒不是技术，而是认知。", "真正的壁垒是认知。", ["R1 翻案腔"], "通过"),
         ("真正的壁垒不是技术，而是认知。", "真正的壁垒是技术，而是认知。", ["R1 翻案腔"], "待复核"),
         ("甲多出三成，乙反应很快。", "甲多出三成，而乙反应很快。", ["C2 逗号后裸换主语"], "通过"),
         ("昨天团队修复了登录故障。", "昨天团队修复了登录故障，客户很满意。", ["W5 万能动词"], "待复核")]
    for o, n, hs, want in J:
        got = judge(o, n, hs, ["乙反应很快。"])
        if got[0] != want:
            print("judge 不符", o, n, got); bad += 1
    print("selftest OK" if not bad else f"selftest FAILED {bad}")
    return 2 if bad else 0


if __name__ == "__main__":
    if sys.argv[1:] == ["--selftest"]:
        sys.exit(selftest())
    print(__doc__)
