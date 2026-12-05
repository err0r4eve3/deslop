"""整篇改写的保真检查：比较改写前后两份文本，报出丢失的信息和文风的漂移。只报告。

    python3 fidelity.py <原稿> <改写稿>          # 纯文本、Markdown 或 .docx
    python3 fidelity.py --selftest

查五样：数字和英文标识是否都在；限定词和因果词的数量变化；正文缩减比例；
全文密度指标（了、就、这/那、句长变异系数等）改写后是否更偏离人写基线。
退出码：有丢失或缩减超过 20% 为 1。
"""
import importlib.util
import re
import sys
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).parent
spec = importlib.util.spec_from_file_location("deslop", HERE / "deslop.py")
D = importlib.util.module_from_spec(spec)
spec.loader.exec_module(D)
HAN = re.compile(r"[一-鿿]")
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
CAUSAL = r"所以|因为|因此|由于|根因|原因是|导致|使得|也就是说|这样|于是"
HEDGE = r"可能|也许|大概|通常|往往|约|左右|估计|预计|尚未|未验证|待验证|推断"


def read(path):
    p = Path(path)
    if p.suffix == ".docx":
        root = ET.fromstring(zipfile.ZipFile(p).read("word/document.xml"))
        out = []
        for el in root.find(W + "body"):
            if el.tag == W + "p":
                s = "".join(t.text or "" for t in el.iter(W + "t")).strip()
                if s:
                    out.append(s)
            elif el.tag == W + "tbl":
                for r in el.iter(W + "tr"):
                    out.append("| " + " | ".join("".join(t.text or "" for t in c.iter(W + "t")) for c in r.iter(W + "tc")) + " |")
        return "\n".join(out)
    return p.read_text(errors="replace")


def prose(t):
    return "\n".join(l for l in t.split("\n") if not l.startswith("|"))


def compare(a, b):
    bad = 0
    num = lambda t: set(re.findall(r"\d+(?:\.\d+)?%?", t))
    ident = lambda t: set(re.findall(r"[A-Za-z][A-Za-z0-9_./+-]{2,}", t))
    ln, le = sorted(num(a) - num(b)), sorted(ident(a) - ident(b))
    print(f"数字：原 {len(num(a))} 个，丢失 {len(ln)} 个 {ln[:20]}；新增 {len(num(b) - num(a))} 个 {sorted(num(b) - num(a))[:12]}")
    print(f"英文标识：丢失 {len(le)} 个 {le[:20]}；新增 {sorted(ident(b) - ident(a))[:12]}")
    bad += bool(len(ln) > 2 or len(le) > 2)
    pa, pb = prose(a), prose(b)
    ha, hb = len(HAN.findall(pa)), len(HAN.findall(pb))
    shrink = (ha - hb) * 100 / max(ha, 1)
    print(f"正文汉字：{ha} → {hb}（{'-' if shrink >= 0 else '+'}{abs(shrink):.0f}%）" + ("  ← 缩减超过 20%，逐段核对被压掉的解释和因果" if shrink > 20 else ""))
    bad += shrink > 20
    for name, pat in (("因果词", CAUSAL), ("限定词", HEDGE), ("第一人称（我们）", "我们")):
        ca, cb = len(re.findall(pat, pa)), len(re.findall(pat, pb))
        flag = "  ← 少了一半以上" if ca >= 6 and cb < ca * 0.5 else ""
        bad += bool(flag) and name != "第一人称（我们）"
        print(f"{name}：{ca} → {cb}{flag}")
    da, db = D.density(pa), D.density(pb)
    worse = []
    for k, (lo, hi) in D.BASE.items():
        dev = lambda v: (hi is not None and v > hi) or (lo is not None and v < lo)
        if dev(db[k]) and not dev(da[k]):
            worse.append(f"{k} {da[k]:.2f} → {db[k]:.2f}")
    print(f"改写后新偏离人写基线的密度指标：{len(worse)} 项 {worse}")
    sa = sum(1 for _ in D.iter_sentences(pa)); sb = sum(1 for _ in D.iter_sentences(pb))
    print(f"句数：{sa} → {sb}")
    return 1 if bad else 0


def selftest():
    a = "我们试过打破串行，结果更慢。所以 c5 保持现在的结构。耗时约 76 µs，因为带宽不够。" * 4
    good = "我们试过打破串行，结果更慢，所以 c5 保持现在的结构。耗时约 76 µs，因为带宽不够。" * 4
    bad = "已有并行尝试更慢。c5 受带宽限制。" * 4
    import io, contextlib
    r = []
    for x in (good, bad):
        with contextlib.redirect_stdout(io.StringIO()):
            r.append(compare(a, x))
    print("selftest OK" if r == [0, 1] else f"selftest FAILED {r}")
    return 0 if r == [0, 1] else 2



def _cli():
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):
        print(__doc__); sys.exit(0)
    if sys.argv[1] == "--selftest":
        sys.exit(selftest())
    sys.exit(compare(read(sys.argv[1]), read(sys.argv[2])))


def _guard(fn):
    """缺参数、文件不存在或读不了时给一行可操作的报错（退出码 2），不抛 Traceback。"""
    try:
        return fn()
    except (IndexError, FileNotFoundError, IsADirectoryError, PermissionError) as e:
        name = getattr(e, "filename", None)
        print(("找不到或读不了文件：" + str(name)) if name else "缺少参数", file=sys.stderr)
        print("用法：python3 fidelity.py <原稿> <改写稿>", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(_guard(_cli))
