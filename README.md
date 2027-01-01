# deslop

去 AI 味和去防御性语言的 Claude Code 技能。按明确列出的规则识别并改写中文、英文文字里的 AI 痕迹，覆盖论文、幻灯片、讲稿、技术方案、分享文和界面文案。只改命中规则的文字，其余原样保留。

## 内容

- `SKILL.md`：入口、规则总表、验收标准
- `references/`：中文规则、英文规则、防御性语言、体裁、逻辑、受控写法（ASD-STE100）和阈值数据
- `scripts/`：检查脚本，只用 Python 3 标准库
- `THIRD_PARTY.md`、`licenses/`：第三方来源与许可证原文

## 安装

```bash
git clone https://github.com/err0r4eve3/deslop ~/.claude/skills/deslop
```

## 用法

| 脚本 | 检查什么 |
|---|---|
| `scan.py <文件>` | 中文规则逐条命中 |
| `deslop.py check <文件> --genre blog\|paper\|report\|slides\|speech` | 按体裁对照人写文本的密度范围。另有 `fix` 自动修正、`card` 和 `apply` 逐句改写 |
| `scan-english.py --density\|--blog\|--paper <文件>` | 英文通用、博客、论文前部规则 |
| `logic.py`、`outline.py`、`explain.py` | 逻辑衔接、大纲、讲解类文章 |
| `ste.py` | 受控写法（ASD-STE100） |
| `fidelity.py <原稿> <改写稿>` | 改写后数字、引用等内容有没有丢 |

脚本在 `~/.claude/skills/deslop/scripts/`，每个都能用 `--selftest` 自测。论文阈值的语料和误报率见 [references/paper-corpus.md](references/paper-corpus.md)。

## 来源

规则 1–11 的测量结论蒸馏自 [lieflat-less-ai-tone](https://github.com/larashero3-dotcom/lieflat-less-ai-tone)（MIT）。英文规则部分条目以 Wikipedia “Signs of AI writing” 为线索。完整清单见 [THIRD_PARTY.md](THIRD_PARTY.md)。

## 许可

[MIT](LICENSE)
