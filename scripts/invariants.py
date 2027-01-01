"""改稿流水线的不变量：对真实函数做小范围穷举。改 contract.py，或 deslop.py 的 fix、card、apply 之后跑。

    python3 invariants.py --selftest

E1 等价：judge 判“通过”，当且仅当新句在规则生成的句子集合里且没有新增残片。识别器和生成器是两份独立实现，逐个输入对照。
E2 保真：判“通过”的改写，保护成分（数字、英文、否定、情态、范围、因果）的变化只能来自声明过的边。
F1 幂等：fix 跑两次等于跑一次。
F2 只删：fix 的输出是输入的子序列；数字、限定词、引号内容、行内代码、代码块、表格、引用逐字不变。
F3 无残片：fix 不产生原文没有的残片。
A1 恒等：没有回答、全答“保留”、回答张冠李戴时，apply 的输出和原文逐字节相同。
A2 局部：apply 只改被采纳的句子，其余字节不变；待复核的句子只有写进 --accept 才会改，被拒绝的写进去也不改。
A4 两遍：有待复核时 --write 不写回；带 --accept 重跑，编号对应的仍是同一句。
A5 删除：整句删除只在每个分句都是可删的套话时自动通过。
A3 消除：自动采纳的改写不再命中原来的硬性规则。
C1 口径：引号和行内代码里的举例，fix 不改，逐句检查也不报。

这些性质覆盖“改稿不会改坏”。没有写成规则的新句式不在证明范围内，靠语料统计和用户纠正补规则。
"""
import contextlib
import importlib.util
import io
import itertools
import re
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).parent
_s = importlib.util.spec_from_file_location("deslop", HERE / "deslop.py")
D = importlib.util.module_from_spec(_s)
_s.loader.exec_module(D)
K = D.contract
BAD = []


def need(cond, name, *info):
    if not cond:
        BAD.append(name)
        if BAD.count(name) <= 3:
            print(name, "不成立：", *[repr(x)[:160] for x in info])


# 每条规则一个或多个含保护成分的原句
SEEDS = [
    ("说白了，延迟从 20 降到 5 毫秒。", ["R9 起手式"], ()),
    ("关键在于：不能丢数据。", ["R5 提示语冒号"], ()),
    ("真正的壁垒不是技术，而是认知。", ["R1 翻案腔"], ()),
    ("我们不是换了 3 台机器，而是换了算法。", ["R1 翻案腔"], ()),
    ("甲组对流程进行了优化，可能更快。", ["W5 万能动词"], ()),
    ("团队完成了对流程的优化。", ["R8 概括与名词化"], ()),
    ("当请求超时时，系统必须重试。", ["R10 当…时"], ()),
    ("对于早期团队来说，招人最难。", ["R10 话题壳"], ()),
    ("答案很简单——专注。", ["R4 破折号"], ()),
    ("它接管三块工作：测时、锁和沉淀。", ["R24 正文冒号列举"], ()),
    ("为了保证“每次失败都可回溯”，我们加了日志。", ["R22 引号包分句"], ()),
    ("子代理先读任务，智能体再动手。", ["T1 术语直译"], ()),
    ("甲组多出三成，乙组反应很快。", ["C2 逗号后裸换主语"], ("乙组反应很快。",)),
    ("乙组反应很快。", ["C1 句首裸换主语"], ()),
]


def neighbours(s):
    """一步编辑能到的全部句子：删一个字、对调相邻两字、插入或替换成常见的危险字词。"""
    out = {s}
    for i in range(len(s)):
        out.add(s[:i] + s[i + 1:])
        out.add(s[:i] + s[i + 1:i + 2] + s[i] + s[i + 2:])
        for w in ("不", "而", "也", "所以", "7", "，", "是"):
            out.add(s[:i] + w + s[i:])
            out.add(s[:i] + w + s[i + 1:])
    return out


def check_judge():
    n = 0
    for old, hs, fl in SEEDS:
        lang = K.language(old, K.edges(old, hs, fl))
        need(len(lang) > 1 or "3 台" in old, "E1 每个种子至少有一条边", old)
        for new in set().union(*(neighbours(x) for x in lang)):
            n += 1
            ok = K.judge(old, new, hs, fl)[0] == "通过"
            need(ok == (new.strip() in lang and not K.fragments(old, new.strip()) and not K.stutter(old, new.strip())), "E1", old, new, ok)
            if ok:
                touched = "".join(old[a:b] for a, b, _, _ in K.edges(old, hs, fl))
                kind = K.protected_diff(old, new.strip())
                need(not kind or K._PROT[kind].search(touched) or kind == "英文标识" and hs[0].startswith("T1"), "E2", old, new, kind)
    return n


PIECES = ["说白了，", "值得注意的是，", "总结：", "可以说，", "不难发现，", "（仅供参考）", "他可以说", "成功的关键在于：", "最终得到",
          "延迟约 20 毫秒", "“说白了，别急”", "`可以说，`", "，", "。", "把话说白了", "耗时可能变长，希望对你有所帮助。"]


def check_fix():
    n = 0
    subseq = lambda a, b: (lambda it: all(c in it for c in a))(iter(b))
    for k in (1, 2, 3):
        for ps in itertools.product(PIECES, repeat=k):
            t = "".join(ps)
            f, _ = D.cmd_fix(t)
            n += 1
            need(D.cmd_fix(f)[0] == f, "F1", t, f)
            need(subseq(f, t), "F2 子序列", t, f)
            for keep in (r"\d+", r"“[^”]*”|`[^`]*`", D.HEDGE.pattern):
                need(re.findall(keep, t) == re.findall(keep, f), "F2 保留", t, f)
            need(not K.fragments(t, f), "F3", t, f)
    block = "```\n说白了，代码\n\n\n\n值得注意的是，注释\n```\n| 说白了，表格 |\n> 说白了，引用\n\n\n\n正文第一句没有问题。"
    need(D.cmd_fix(block)[0] == block, "F2 代码块、表格、引用", D.cmd_fix(block)[0])
    # 真实历史错误（2026-12-31，语料探针）：旧版 fix 删出“，的不是”，并删掉引号里的举例词
    for t in ("再去追求容量、应用和性能，最终得到的不是更炫的设备，而是更安心的日常。", "模型爱写“说白了”，我把它删了。"):
        need(D.cmd_fix(t)[0] == t, "F3 历史错误", t, D.cmd_fix(t)[0])
    return n


DOC = """# 标题

真正的壁垒不是技术，而是认知。团队对流程进行了优化，耗时约 40 分钟。

```


真正的壁垒不是技术，而是认知。
```

安全的兜底是人工审查。这里没有任何问题需要处理。
"""
ANS = {"改对": ["真正的壁垒是认知。", "团队优化了流程，耗时约 40 分钟。", "安全的最后一道检查是人工审查。"],
       "改写": ["认知才是真正的壁垒。", "团队把流程优化了，耗时约 40 分钟。", "人工审查是安全的最后一道检查。"],
       "改坏": ["真正的壁垒不是认知。", "团队优化了流程，耗时约 14 分钟。", "安全的检查没有人工审查。"],
       "保留": ["保留"] * 3, "删除": ["删除"] * 3, "无": [None] * 3}


def check_apply():
    n, seen = 0, set()
    _, items = D.cmd_card(DOC, "blog")
    need(len(items) == 3, "A 夹具应有 3 张卡", [x[2] for x in items])
    ids = range(1, len(items) + 1)
    for combo in itertools.product(ANS, repeat=len(items)):
        answer = "\n".join(f"{i}\t{ANS[c][i - 1]}" for i, c in zip(ids, combo) if ANS[c][i - 1])
        for accept in ((), tuple(ids)):
            n += 1
            out, log = D.cmd_apply(DOC, answer, "blog", accept)
            want, last = [], 0
            for i, c, (a, b, s, hs) in zip(ids, combo, items):
                new = ANS[c][i - 1]
                ok, why = D.verify(s.strip(), new, hs) if new else (False, "")
                take = ok or (why.startswith("待复核") and i in accept)
                seen.add("自动" if ok else "复核后" if take else "删除被拦" if new == "删除" else "")
                if take and ok and new != "删除":
                    need(not [h for h in D.hits_of(new) if h in hs and D.is_hard(h)], "A3", s, new)
                need(not (take and c == "改坏"), "A2 改坏的不采纳", s, new, why)
                want += [DOC[last:a], new if take and new != "删除" else "" if take else s]
                last = b
            want = "".join(want) + DOC[last:]
            if "已删除" not in [w for _, w, _ in log]:
                need(out == want, "A2", combo, accept, out)
    need(seen >= {"自动", "复核后", "删除被拦"}, "A 夹具没有覆盖三条路径", seen)
    need(D.cmd_apply(DOC, "", "blog")[0] == DOC, "A1 无回答")
    for p in itertools.permutations(ids):
        ans = "\n".join(f"{i}\t{items[j - 1][2].strip()}" for i, j in zip(ids, p))
        need(D.cmd_apply(DOC, ans, "blog")[0] == DOC, "A1 张冠李戴", p)
    return n


def check_cli():
    """真实历史错误（2026-12-31）：第一遍写回后重新编号，第二遍 --accept 采纳不到任何句子。"""
    with tempfile.TemporaryDirectory() as td:
        f, a = Path(td) / "a.md", Path(td) / "ans.txt"
        f.write_text(DOC)
        a.write_text("1\t真正的壁垒是认知。\n2\t团队把流程优化了，耗时约 40 分钟。\n3\t保留\n")
        argv, r = sys.argv, []
        try:
            for extra in ([], ["--accept", "2"]):
                sys.argv = ["deslop.py", "apply", str(f), str(a), "--genre", "blog", "--write", *extra]
                r.append((D.main(), f.read_text()))
        finally:
            sys.argv = argv
        need(r[0] == (3, DOC), "A4 第一遍不写回", r[0][0])
        need(r[1][0] == 0 and "真正的壁垒是认知。团队把流程优化了" in r[1][1], "A4 第二遍采纳", r[1][1])
    for t, want in (("本文不讨论部署细节。", True), ("本文不讨论部署细节，团队对流程进行了优化。", False), ("数据仅供参考，系统每天备份。", False)):
        need(D.verify(t, "删除", D.hits_of(t))[0] == want, "A5", t)


def check_quotes():
    for w in ("说白了", "值得注意的是", "兜底", "仅供参考", "不是技术，而是认知"):
        for t in (f"模型常写“{w}”这种话，我都会删掉。", f"检查器会找 `{w}` 这样的写法。"):
            hard = [h for h in D.hits_of(t, D.GENRE_OFF["blog"]) if D.is_hard(h)]
            need(not hard and D.cmd_fix(t)[0] == t, "C1", t, hard)


def selftest():
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        n = [check_judge(), check_fix(), check_apply()]
        check_cli()
        check_quotes()
    print(f"穷举：验收 {n[0]}，修正 {n[1]}，合并 {n[2]}")
    print("selftest OK" if not BAD else f"selftest FAILED {len(BAD)}")
    return 2 if BAD else 0


if __name__ == "__main__":
    if sys.argv[1:] == ["--selftest"]:
        sys.exit(selftest())
    print(__doc__)
