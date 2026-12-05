"""深入浅出检查：量一篇解释性文字“讲得深不深”和“说得浅不浅”。规则和出处见 references/explain.md。

    python3 explain.py <文件.md|.txt>
    python3 explain.py <文件> --reader peer     # 写给同行：术语不必解释
    python3 explain.py <文件> --json
    python3 explain.py --selftest

深入 = 写出了为什么和在什么条件下（因果、条件、转折、数字）。
浅出 = 用读者已有的东西接新东西（例子、类比、改述、定义、设问、对读者说话），抽象名词和长分句少。
只报告，不改稿。适用于教程、科普、分享文、讲稿、对外的技术说明；论文和公文不适用。
"""
import importlib.util
import json
import re
import statistics as st
import sys
from pathlib import Path

_spec = importlib.util.spec_from_file_location("logic", Path(__file__).parent / "logic.py")
L = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(L)

P = {
    "举例": r"假设|假如|设想|例如|比如|譬如|比方说|举个例子|举例来说|以.{1,12}为例|拿.{1,12}来说",
    "类比": r"好比|就像|就好像|像.{1,20}一样|如同|仿佛|相当于|类似于|打个比方|这个比喻|这个类比|想象一下|可以想象|设想|不妨把|可以看成|可以看作|可以把.{1,20}(看作|看成|想成|理解为)|跟.{1,15}差不多",
    "改述": r"也就是(?!在)|换句话说|换言之|意思是|意思就是|简单(来|地)?说|通俗(地|点)?(说|讲)|具体(来|地)说|说得.{1,4}一点|即[，,]",
    "定义": r"所谓|是指|指的是|[，,]指|叫做|叫作|这叫|就叫|[，,]叫|称为|称作|称之为|简称|全称|顾名思义",
    "设问": r"[？?]",
    "读者": r"你|我们|咱们|大家|读者",
    "我": r"(?<![们])我(?!们)",
    "为什么": r"为什么|为何|怎么|怎样|如何|原因|原理|道理",
    "步骤": r"第[一二三四五六七八九十]步|首先|然后|接着|最后|下一步",
}
PR = {k: re.compile(v) for k, v in P.items()}
ABSTRACT = re.compile(r"(?:(?![的了是在和与也就都而及或这那着过把被])[一-鿿]){2}(性|化)(?![一-鿿]{0,1}(格|别|质|命|能|学|妆|石|验|工|肥|解|名|身|为|成|作))|机制|体系|范式|维度|层面|模式|路径|格局|生态|赋能|抓手|闭环|底层|本质|价值|意义|理念|战略|框架|视角|语境|逻辑")
PAREN = re.compile(r"（[^）]{1,40}）|\([^)]{1,40}\)")
LATIN = re.compile(r"[A-Za-z][A-Za-z0-9\-\.]{1,}")
ACRO = re.compile(r"(?<![A-Za-z])[A-Z][A-Z0-9]{1,6}(?![a-z])")
NUM = re.compile(r"\d+(?:\.\d+)?")
UNITS = {"GB", "MB", "KB", "TB", "PB", "GHZ", "MHZ", "KHZ", "MS", "KM", "CM", "MM", "KG", "AM", "PM", "OK", "ID", "II", "III", "IV"}
FUNC = set("的了是在和与也就都而及或这那我你他她它们有不为以于着过吗呢吧啊么之")
ORAL = re.compile(r"呢|吧|啊|嘛|呀|咱|其实|当然|说白了|反正|倒是")


_MARK = re.compile(P["举例"] + "|" + P["类比"] + "|" + P["改述"] + "|" + ORAL.pattern + "|因此|所以|因为|但是|然而|不过")


def measure(text):
    title, paras = L.parse(text)
    sents = [s for p in paras for s, _ in p["sents"]]
    body = "".join(sents)
    han = len(L.HAN.findall(body))
    total = max(L.size(body), 1)
    k = total / 1000
    M = {}
    for name, rx in PR.items():
        M[f"{name}/千字"] = len(rx.findall(body)) / k
    M["解释手段/千字"] = sum(M[f"{n}/千字"] for n in ("举例", "类比", "改述", "定义"))
    import collections
    mc = collections.Counter(m.group(0) for m in _MARK.finditer(body)).most_common(1)
    M["单一标记最高/千字"] = mc[0][1] / k if mc else 0.0
    M["_最高标记"] = mc[0][0] if mc else ""
    M["解释手段种类"] = sum(1 for n in ("举例", "类比", "改述", "定义") if M[f"{n}/千字"] > 0)
    words = [m.group(0) for m in ABSTRACT.finditer(body)]
    freq = {w: words.count(w) for w in set(words)}
    terms = {w for w, c in freq.items() if c >= 4 or w in title}
    generic = [w for w in words if w not in terms]
    M["抽象名词/千字"] = len(generic) / k
    M["括注/千字"] = len(PAREN.findall(body)) / k
    M["拉丁词/千字"] = len(LATIN.findall(body)) / k
    M["数字/千字"] = len(NUM.findall(body)) / k
    M["口语词/千字"] = len(ORAL.findall(body)) / k
    M["功能字占比%"] = sum(1 for c in body if c in FUNC) * 100 / max(han, 1)
    slen = [L.size(s) for s in sents] or [0]
    clauses = [L.size(c) for s in sents for c in re.split(r"[，,、：:；;]", s) if L.size(c) >= 2] or [0]
    M["句长中位"] = float(st.median(slen))
    M["长句占比%"] = sum(1 for x in slen if x > 60) * 100 / len(slen)
    M["分句长中位"] = float(st.median(clauses))
    M["长分句占比%"] = sum(1 for x in clauses if x > 25) * 100 / len(clauses)
    # 缩写首现有解释：首次出现处前后 20 字内有括号、“是／指／即／叫”
    seen, ok, bare = set(), 0, []
    for m in ACRO.finditer(body):
        a = m.group(0)
        if a in seen or a in UNITS:
            continue
        seen.add(a)
        ctx = body[max(m.start() - 20, 0): m.end() + 20]
        if re.search(r"[（(）)]|是|指|即|叫|称", ctx):
            ok += 1
        else:
            bare.append(a)
    M["缩写数"] = len(seen)
    M["缩写首现有解释%"] = ok * 100 / len(seen) if seen else 100.0
    # 例子跟在抽象句后面：含抽象名词的句子，其后两句内出现举例、类比、数字或专名
    ab = [i for i, s in enumerate(sents) if len(ABSTRACT.findall(s)) >= 2]
    grounded = sum(1 for i in ab if re.search(P["举例"] + "|" + P["类比"] + r"|\d|《|[A-Z][a-z]{2,}", " ".join(sents[i: i + 3])))
    M["抽象句落地率%"] = grounded * 100 / len(ab) if ab else 100.0
    LM = L.measure(text)[0]
    for n in ("因果/千字", "条件/千字", "转折/千字", "断链率%", "段间承接率%"):
        M[n] = LM[n]
    M["推理标记/千字"] = LM["因果/千字"] + LM["条件/千字"] + LM["转折/千字"]
    M["_字数"] = total
    M["_句数"] = len(sents)
    M["_未解释缩写"] = bare[:15]
    M["_抽象句"] = [s for s in sents if sum(1 for m in ABSTRACT.finditer(s) if m.group(0) not in terms) >= 3][:12]
    M["_本文术语"] = sorted(terms)
    M["_套路句"] = [s for s in sents if re.search(r"有人会问|你(也许|可能)会(问|想|觉得|好奇)|比喻.{0,8}失效", s)][:8]
    M["_假设例子"] = sum(1 for s in sents if re.match(r"^(设|假设|假如|设想)", s))
    M["_免责句"] = [s for s in sents if re.search(r"不代表.{0,8}真实|为了说明.{0,10}而设|这(一点)?(同样)?(只)?是推断|未在.{0,12}(测量|验证|测试)|仅(为|供)(示意|参考)|本文不(展开|讨论)|(数字|数据|例子)(是|为)(虚构|假设|编)的", s)][:8]
    M["_无名归属"] = [s for s in sents if re.search(r"(有人|很多人|不少人|人们常)(会)?(以为|认为|觉得|说)", s)][:8]
    M["_对应清单句"] = [s for s in sents if s.count("对应") >= 3][:8]
    return M


# 范围取 36 篇“深入浅出”正例的 P25 或 P90（references/explain.md 的校准表）。全部是软提示。
RANGE = {
    "功能字占比%": (17.3, None, "实词太密；把名词短语拆成带动词的小句，补回“的、了、就、是”"),
    "抽象名词/千字": (None, 4.5, "抽象名词多；换成它指的那件具体的事，或把“X 的提升”写回“X 提高了”"),
    "解释手段/千字": (1.5, 6.7, "低：新概念出现的地方补一种解释；高：标记堆得比人写 P95 还多，删掉不引出实际解释的"),
    "推理标记/千字": (7.8, 21.5, "低：把“为什么”和“什么情况下”写成小句；高：连接词堆砌，只留真有因果的"),
    "口语词/千字": (0.5, 6.4, "低：全是书面语；高：口语词堆砌"),
    "单一标记最高/千字": (None, 5.4, "同一个词反复出现，换说法或删掉"),
    "读者/千字": (None, 12.3, "对读者说话太多，像模板文"),
    "缩写首现有解释%": (50.0, None, "缩写第一次出现时没有解释"),
}
MEDIAN = {"功能字占比%": 19.4, "抽象名词/千字": 1.2, "解释手段/千字": 2.5, "推理标记/千字": 10.8, "口语词/千字": 1.4,
          "因果/千字": 3.2, "条件/千字": 2.4, "为什么/千字": 1.3, "定义/千字": 0.8, "句长中位": 23.0}
GROUPS = [("浅出：说法", ["功能字占比%", "抽象名词/千字", "口语词/千字", "单一标记最高/千字", "句长中位"]),
          ("浅出：解释手段", ["解释手段/千字", "定义/千字", "举例/千字", "类比/千字", "改述/千字", "缩写首现有解释%", "读者/千字"]),
          ("深入：写出为什么", ["推理标记/千字", "因果/千字", "条件/千字", "转折/千字", "为什么/千字"])]


PEER_OFF = ("解释手段/千字", "缩写首现有解释%", "口语词/千字")


def report(M, reader="lay"):
    print(f"约 {M['_字数']} 字，{M['_句数']} 句")
    if M["_句数"] < 20:
        print("正文少于 20 句（列表、表格、代码不计），数值仅供参考。")
    n_flag = 0
    for gname, names in GROUPS:
        print(f"[{gname}]")
        for n in names:
            v = M[n]
            lo, hi, note = RANGE.get(n, (None, None, ""))
            if reader == "peer" and n in PEER_OFF:
                lo = None
            flag = f" ← {note}" if (lo is not None and v < lo) or (hi is not None and v > hi) else ""
            n_flag += bool(flag)
            rng = f"（常见范围 {'' if lo is None else lo}–{'' if hi is None else hi}）" if n in RANGE else ""
            med = f"［正例中位 {MEDIAN[n]}］" if n in MEDIAN else ""
            extra = f"（“{M['_最高标记']}”）" if n == "单一标记最高/千字" and M["_最高标记"] else ""
            print(f"  {n}: {v:.1f}{extra}{rng}{med}{flag}")
    if M["_本文术语"]:
        print("\n按本文术语处理、不计入抽象名词的词（题目里有，或出现 4 次以上）：" + "、".join(M["_本文术语"]))
    if M["_假设例子"] > 2:
        print(f"\n“设／假设／假如”开头的例子 {M['_假设例子']} 处（全文最多两处；观点文缺的是亲历，留给作者补）")
    if M["_未解释缩写"] and reader != "peer":
        print("\n首次出现没有解释的缩写或专名：" + "、".join(M["_未解释缩写"]))
    if M["_套路句"]:
        print(f"\n“你也许会问”“有人会问”“比喻有一处失效”类句子 {len(M['_套路句'])} 处（人写语料里出现 0 次；换自己的说法，见 explain.md 技巧 4、12）")
        for s in M["_套路句"]:
            print("  " + s[:70])
    if M["_免责句"]:
        print(f"\n免责句 {len(M['_免责句'])} 处（假设的例子用“设”“假如”开头就够，删掉这类声明；见 explain.md 技巧 3、defensive.md）")
        for s in M["_免责句"]:
            print("  " + s[:70])
    if M["_无名归属"]:
        print(f"\n“有人说／很多人以为”{len(M['_无名归属'])} 处（转述真实存在的说法就保留，最好写出是谁；为了引出自己的观点而虚设的，删）")
        for s in M["_无名归属"]:
            print("  " + s[:70])
    if M["_对应清单句"]:
        print(f"\n类比对应关系写成清单的句子 {len(M['_对应清单句'])} 处（放进叙述里；见技巧 4）")
        for s in M["_对应清单句"]:
            print("  " + s[:70])
    if M["_抽象句"]:
        print(f"\n抽象名词 ≥3 个的句子 {len(M['_抽象句'])} 处")
        for s in M["_抽象句"]:
            print("  " + s[:70])
    print(f"\n偏离 {n_flag} 项。数值对照的是教程、科普、讲解类正例；论文和公文不按这组范围要求。")
    return 0


def selftest():
    good = "# 哈希表\n\n" + "哈希表是什么？你可以把它想象成一排带编号的抽屉。比如你要存“张三”，先用一个函数把名字算成一个编号，假设是 7，然后把东西放进 7 号抽屉。所谓哈希函数，就是这个把名字算成编号的函数。因为编号可以直接算出来，所以取东西的时候只要再算一次，打开 7 号抽屉就行。但是两个名字可能算出同一个编号，这种情况叫做冲突。如果发生冲突，就在这个抽屉里挂一条链子。\n\n" * 3
    bad = "# 哈希表\n\n" + "哈希表作为一种基于键值映射机制的高效数据结构体系，其核心价值在于通过散列化处理实现访问路径的常数级复杂度，从而在存储层面与检索层面构建起系统性的性能优化框架。该机制的本质逻辑体现为映射关系的确定性与冲突消解模式的完备性。\n\n" * 3
    g, b = measure(good), measure(bad)
    ok = (g["解释手段/千字"] > b["解释手段/千字"] and g["抽象名词/千字"] < b["抽象名词/千字"]
          and g["分句长中位"] < b["分句长中位"] and g["推理标记/千字"] > b["推理标记/千字"])
    print("selftest OK" if ok else f"selftest FAILED\n{g}\n{b}")
    return 0 if ok else 2



def _cli():
    a = sys.argv[1:]
    if not a or a[0] in ("-h", "--help"):
        print(__doc__); sys.exit(0)
    if a[0] == "--selftest":
        sys.exit(selftest())
    M = measure(Path(a[0]).read_text(errors="replace"))
    if "--json" in a:
        print(json.dumps(M, ensure_ascii=False)); sys.exit(0)
    sys.exit(report(M, a[a.index("--reader") + 1] if "--reader" in a else "lay"))


def _guard(fn):
    """缺参数、文件不存在或读不了时给一行可操作的报错（退出码 2），不抛 Traceback。"""
    try:
        return fn()
    except (IndexError, FileNotFoundError, IsADirectoryError, PermissionError) as e:
        name = getattr(e, "filename", None)
        print(("找不到或读不了文件：" + str(name)) if name else "缺少参数", file=sys.stderr)
        print("用法：python3 explain.py <文件> [--reader lay]", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(_guard(_cli))
