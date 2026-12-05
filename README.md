# deslop

去 AI 味和去防御性语言的 Claude Code 技能。按明确列出的规则识别并改写中文、英文文字里的 AI 痕迹，覆盖论文、幻灯片、讲稿、技术方案、分享文和界面文案。只改命中规则的文字，其余原样保留。

## 内容

- `SKILL.md`：入口、规则总表、验收标准
- `references/`：中文规则、英文规则、防御性语言、体裁、逻辑、受控写法（ASD-STE100）和阈值数据
- `scripts/`：`scan.py`、`deslop.py`、`logic.py`、`ste.py` 等检查脚本（Python 3，无第三方依赖）

## 安装

```bash
git clone https://github.com/err0r4eve3/deslop ~/.claude/skills/deslop
python3 ~/.claude/skills/deslop/scripts/scan.py <文件>
```

## 来源

规则 1–11 的测量结论蒸馏自 lieflat-less-ai-tone（MIT）。其余规则、脚本和阈值数据为自有内容。

## 许可

MIT
