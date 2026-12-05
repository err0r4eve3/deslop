"""受控写法（ASD-STE100，80% 达标）检查。规则见 references/ste100.md。只报告，不改稿。

用法：
    python3 ste.py <文件...>                 达标率、各项比例、未达标句子（最多 40 句）
    python3 ste.py --summary <文件...>       只看达标率和各项比例
    python3 ste.py --max-len 40 <文件...>    句长上限（博客、短文用 40）
    python3 ste.py --target 70 <文件...>     达标线（默认 80）
    python3 ste.py --selftest

自动判断中文或英文。标题、列表项、表格、代码块、公式行、引文不计入。
退出码：达标 0，未达标 1，自检失败 2。
"""
import re
import sys
from pathlib import Path

HAN = re.compile(r"[一-鿿]")

ZH = {
    "S3 被动": re.compile(r"被[^，。]{0,12}(?:所)?[一-鿿]|由[^，。]{1,12}所|得到了?[^，。]{1,10}的(?:认可|关注|支持|验证|应用)"),
    "S5 模糊词": re.compile(r"可能|也许|或许|大概|似乎|好像|某种程度|一定程度|相对(?:而言|来说|较)|比较[一-鿿]|或多或少|差不多|一些|若干|诸多|等等"),
    "S6 否定": re.compile(r"不等于|没那么|不用|不必|不能直接|并非|不只是|不再是|不仅仅是|不得不|不能不|并非不|无不"),
    "S7 名词化": re.compile(r"(?:进行|作出|做出|加以|予以|给予|实现|开展|完成)了?(?:对)?[^，。]{0,14}(?:的)?(?:分析|调整|优化|评估|检查|讨论|研究|处理|改进|提升|说明|解释|判断|验证|计算|求解)"),
    "S8 长定语": re.compile(r"的[^，。、；]{1,8}的[^，。、；]{1,8}的|(?:一个|一种|一套|这种|这个)[^，。、；：！？]{15,}的[一-鿿]{2,5}"),
}
EN = {
    "S3 passive": re.compile(r"\b(?:is|are|was|were|been|being|be)\s+(?:\w+ly\s+)?\w+(?:ed|en)\b(?!\s+(?:to|that))", re.I),
    "S5 vague": re.compile(r"\b(?:may|might|perhaps|possibly|somewhat|relatively|fairly|rather|quite|various|several|some|etc)\b\.?", re.I),
    "S6 negative": re.compile(r"\bnot un\w+|\b(?:cannot|can't) (?:help )?but\b|\bnot only\b|\bno(?:t)? [^.]{0,30}\bwithout\b", re.I),
    "S7 nominalization": re.compile(r"\b(?:make|makes|made|perform|performs|performed|conduct|conducts|conducted|carry out|carries out|carried out|do|does|did)\s+(?:a|an|the)?\s*\w+(?:tion|ment|sis|ance|ence)s?\b", re.I),
    "S8 noun cluster": re.compile(r"\b(?:[A-Za-z]+(?:tion|ment|ity|ness|ance|ence|er|or|al|ing)\s+){3,}[A-Za-z]+\b"),
}


def clean(text):
    text = re.sub(r"```.*?```", "", text, flags=re.S)
    text = re.sub(r"(?m)(?<!\\)%.*$", "", text)
    text = re.sub(r"\$\$.*?\$\$|\\begin\{(?:equation|align|table|figure|tabular)[^}]*\}.*?\\end\{[^}]*\}", "", text, flags=re.S)
    text = re.sub(r"\\(?:label|ref|cite[a-z]*|eqref|includegraphics)(?:\[[^\]]*\])?\{[^}]*\}", "", text)
    out = []
    for line in text.split("\n"):
        s = line.strip()
        if not s or s.startswith(("#", "|", ">", "- ", "* ", "•", "!", "\\", "---")) or re.match(r"\d+[.、)]\s", s):
            out.append("")
        else:
            out.append(s)
    return "\n".join(out)


def is_zh(text):
    return len(HAN.findall(text)) > len(re.findall(r"[A-Za-z]+", text))


def sentences(text, zh):
    paras = [p for p in re.split(r"\n\s*\n|\n", text) if p.strip()]
    for p in paras:
        if zh:
            ss = [s.strip() for s in re.findall(r"[^。！？]+[。！？]?", p) if len(HAN.findall(s)) >= 4]
        else:
            ss = [s.strip() for s in re.split(r"(?<=[.!?])\s+(?=[A-Z])", p) if len(s.split()) >= 3]
        if ss:
            yield ss


def check(sent, zh, max_len):
    bad = []
    if zh:
        n = len(HAN.findall(sent))
        if n > max_len:
            bad.append(f"S1 句长{n}")
        if len([c for c in re.split(r"[，；：]", sent) if HAN.search(c)]) > 3:
            bad.append("S2 分句>3")
        rules = ZH
    else:
        n = len(sent.split())
        if n > max_len:
            bad.append(f"S1 length {n}")
        if len(re.split(r"[,;:]", sent)) > 3:
            bad.append("S2 clauses>3")
        rules = EN
    for name, rx in rules.items():
        if rx.search(sent):
            if name.startswith("S5") and re.search(r"已验证|推断|未验证|\d", sent) and zh:
                continue
            bad.append(name)
    return bad


def run(text, max_len=None):
    text = clean(text)
    zh = is_zh(text)
    max_len = max_len or (30 if zh else 25)
    total = ok = long_paras = paras = 0
    counts, fails = {}, []
    for ss in sentences(text, zh):
        paras += 1
        long_paras += len(ss) > 6
        for s in ss:
            total += 1
            bad = check(s, zh, max_len)
            if bad:
                fails.append((len(bad), s, bad))
                for b in bad:
                    k = b.split()[0] + " " + re.sub(r"\d+$", "", b.split(" ", 1)[1]).strip()
                    counts[k] = counts.get(k, 0) + 1
            else:
                ok += 1
    return {"zh": zh, "total": total, "ok": ok, "rate": ok * 100 / max(total, 1), "counts": counts,
            "fails": sorted(fails, key=lambda x: -x[0]), "paras": paras, "long_paras": long_paras}


def selftest():
    bad = 0
    good_zh = "针对温湿耦合及尺寸收缩，本文建立径向热湿扩散模型。离散输入用 PCHIP 重建。方程用守恒型有限体积法求解。"
    r = run(good_zh)
    if r["rate"] < 100:
        print("误报", r["fails"]); bad += 1
    cases = {
        "S1": "本文针对药材烘干过程中温度场与含水率场相互耦合以及药材尺寸在整个过程中持续收缩的实际情况建立了模型。",
        "S2": "先停服务，再删缓存，然后重启，最后检查日志，确认无报错。",
        "S3": "该方法被广泛认为是有效的做法。",
        "S5": "这个问题似乎是缓存配置引起的。",
        "S6": "代码跑出结果，不等于结果是对的。",
        "S7": "团队对流程进行了全面的优化。",
        "S8": "这是一个能够让团队在不增加人力的情况下显著提升审核速度的工具。",
    }
    for k, s in cases.items():
        hit = [b for _, _, bs in run(s)["fails"] for b in bs]
        if not any(b.startswith(k) for b in hit):
            print("漏报", k, s, hit); bad += 1
    en = run("Stop the service. Delete the cache directory. Start the service again.")
    if en["zh"] or en["rate"] < 100:
        print("英文误报", en["fails"]); bad += 1
    en2 = [b for _, _, bs in run("The cache was deleted by the operator and it may be somewhat slow.")["fails"] for b in bs]
    if not (any(b.startswith("S3") for b in en2) and any(b.startswith("S5") for b in en2)):
        print("英文漏报", en2); bad += 1
    if run("该问题由缓存配置引起（推断：复现 3 次，可能与版本有关）。")["rate"] < 100:
        print("证据等级误报"); bad += 1
    print("selftest OK" if not bad else f"selftest FAILED {bad}")
    return 2 if bad else 0


def main():
    args = sys.argv[1:]
    if not args or args[0] in ("-h", "--help"):
        print(__doc__); return 0
    if args[0] == "--selftest":
        return selftest()
    summary, max_len, target = False, None, 80.0
    while args and args[0].startswith("--"):
        if args[0] == "--summary":
            summary, args = True, args[1:]
        elif args[0] == "--max-len":
            max_len, args = int(args[1]), args[2:]
        elif args[0] == "--target":
            target, args = float(args[1]), args[2:]
        else:
            print("未知参数", args[0]); return 2
    worst = 100.0
    for f in args:
        r = run(Path(f).read_text(errors="replace"), max_len)
        worst = min(worst, r["rate"])
        mark = "达标" if r["rate"] >= target else "未达标"
        print(f"{f}: {r['ok']}/{r['total']} 句达标，{r['rate']:.1f}%（目标 {target:.0f}%，{mark}）；超过 6 句的段 {r['long_paras']}/{r['paras']}")
        for k in sorted(r["counts"], key=lambda k: -r["counts"][k]):
            print(f"  {k}: {r['counts'][k]} 句（{r['counts'][k] * 100 / max(r['total'], 1):.1f}%）")
        if not summary:
            for n, s, bs in r["fails"][:40]:
                print(f"  [{'; '.join(bs)}] {s[:80]}")
    return 0 if worst >= target else 1



def _cli():
    sys.exit(main())


def _guard(fn):
    """缺参数、文件不存在或读不了时给一行可操作的报错（退出码 2），不抛 Traceback。"""
    try:
        return fn()
    except (IndexError, FileNotFoundError, IsADirectoryError, PermissionError) as e:
        name = getattr(e, "filename", None)
        print(("找不到或读不了文件：" + str(name)) if name else "缺少参数", file=sys.stderr)
        print("用法：python3 ste.py <文件> [--max-len 40 --target 70]", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(_guard(_cli))
