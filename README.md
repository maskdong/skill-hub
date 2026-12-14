<div align="center">

# ✦ SkillHub

**专治 AI 编程工具的「Skill 房产分家综合征」**  
*一户一档 · 软链影分身 · 零依赖本地可视化向导*

<p>
  <img src="https://img.shields.io/badge/Python-3.8%2B%20Stdlib%20Only-18181B?style=flat-square&logo=python&logoColor=white" alt="Python Stdlib" />
  <img src="https://img.shields.io/badge/Dependencies-Zero%20(0%20pip%20install)-10B981?style=flat-square" alt="Zero Dependencies" />
  <img src="https://img.shields.io/badge/Harnesses-Claude%20%7C%20Codex%20%7C%20Antigravity%20%7C%20Baidu--CX-2563EB?style=flat-square" alt="Harnesses" />
  <img src="https://img.shields.io/badge/Safety-Dry--Run%20%2B%20Auto%20Backup-D97706?style=flat-square" alt="Safe Backup" />
</p>

<img src="./docs/assets/hero-banner.svg" alt="SkillHub Before & After" width="100%" />

</div>

---

## 🩺 病症诊断：当代 AI 程序员的「四重人格分裂」

如果你同时用着 **Claude Code**、**Codex**、**Antigravity** 和 **Baidu-CX**，你的 `$HOME` 目录大概率已经演变成了春秋战国：

- **Claude Code** 在 `~/.claude/skills` 圈了一块地；
- **Codex** 在 `~/.codex/skills` 立了山头；
- **Antigravity** 住进了 `~/.gemini/config/skills`；
- **Baidu-CX** 又在 `~/.baidu-cx/skills` 开了分号。

于是每次你心血来潮给自己的 `SKILL.md` 优化了一句绝妙的 Prompt，就得像送外卖一样手动 `cp -r` 四遍。  
**更可怕的是忘拷了一个**：周三下午你对着某个 Agent 咆哮了两个小时「为什么不按规范输出？！」，最后发现它读的是上个月的古董 v1 版本。

**SkillHub 的药方很简单：**
> 把所有需要跨工具共享的 Skill 实体集中搬进**唯一金库**（如 `~/.agents/skills`，顺手还能 `git init` 备份），然后在各大 AI 工具目录下精准发射 `ln -s` 目录级软链接。**从此改一处，四端秒同步。**

---

## 🎨 界面巡礼：四步分页向导（拒绝春运仪表盘）

我们深知「把 40 个按钮塞进同一屏」是对视网膜的不尊重，因此 SkillHub 采用了清爽的 **四步独立 HTML 分页向导**（自适应 macOS 浅色 / 深色模式）：

<div align="center">
  <img src="./docs/assets/wizard-preview.svg" alt="SkillHub 4-Step Wizard UI" width="100%" />
</div>

| 步骤 | 页面 | 这一页只干一件事 |
| :--- | :--- | :--- |
| **Step 01** | `scan.html` · **全局扫描** | 自动摸排四大工具目录，智能剔除 `.system` / `builtin` 等两千多个系统内置缓存噪音，只给你看真正属于你的 Skill。 |
| **Step 02** | `config.html` · **统一库设置** | 大卡片单选金库位置（推荐 `~/.agents/skills` 或沙箱友好的 `~/.gemini/config/skills`，也支持任意自定义路径）+ 勾选默认共享工具。 |
| **Step 03** | `organize.html` · **归集与拖拽** | 点一下 **「✦ 一键归集自建 Skill」** 自动入库；想把 Obsidian 或其他社区 Skill 也顺手共享？按住 `⠿` 直接拖过去！每个 Skill 都能单独开关 `🔗 Claude / 🔗 Codex / 🔗 Antigravity`。 |
| **Step 04** | `apply.html` · **确认生效** | 先看清晰的人类语言摘要（也可一键偷看底层 `mv` / `ln -s` 指令），确认无误再落盘。 |

---

## 🚀 30 秒极速发车（比泡面还少两步）

本工具**零第三方依赖**——不需要 `npm install` 下半个地球的 `node_modules`，也不需要 `pip install` 污染环境，只要你电脑上有 Python 3 就能跑。

### 方式 A：Finder 优雅双击（推荐懒人）

直接在 macOS Finder 中找到仓库里的 **`SkillHub.command`**，双击它！  
它会自动挑一个空闲本地端口，并唤醒浏览器打开向导首页。用完关掉终端窗口即可深藏功与名。

### 方式 B：终端命令行

```bash
cd /Users/dongjiawei/baidu/tools/skill-hub
python3 skillhub.py
```

可选参数（给喜欢掌控一切的朋友）：

```bash
python3 skillhub.py --port 18765      # 指定端口（若被占用会自动优雅顺延）
python3 skillhub.py --no-browser      # 只起服务，不自动弹窗
```

---

## 🛡️ 后悔药管够：防手滑三大护法

涉及到移动你辛辛苦苦写的 Skill 文件，SkillHub 在安全感上拉满了三重保险：

```mermaid
flowchart LR
    A["散落物理目录<br/>~/.claude & ~/.codex"] --> B{"MD5 目录级哈希比对"}
    B -- "多端内容不一致" --> C["UI 高亮提醒<br/>由你钦点保留哪一版"]
    B -- "内容一致 / 单端独苗" --> D["Dry-Run 预演清单"]
    C --> D
    D --> E["被替换副本自动移入<br/>.skillhub-backups/时间戳/"]
    E --> F["唯一实体入驻统一库<br/>各工具目录建立 ln -s 软链"]
    F -. "随时拖回左侧" .-> G["自动解除软链<br/>无损还原为独立实体目录"]
```

1. **多版本冲突雷达**：如果同一个 Skill 在 Claude 和 Codex 里被你改出了两个平行宇宙，工具会通过目录内容哈希精准揪出差异，让你在页面上钦点保留哪一版，绝不静默覆盖。
2. **`.skillhub-backups/` 时间胶囊**：任何即将被软链替换掉的重复物理目录，都会先完整搬进带时间戳的 `.skillhub-backups/YYYYMMDD-HHMMSS/` 目录，一字节都不删。
3. **来去自由（双向可逆）**：哪天不想让某个 Skill 待在统一库了？在第 3 页把它拖回左边的「独立存放区」再点生效，SkillHub 会自动删掉软链、把真实文件夹原封不动还给各个工具。

---

## 🗂️ 仓库解剖图

```text
skill-hub/
├── SkillHub.command         # macOS 双击即用启动器
├── skillhub.py              # 零依赖核心引擎（目录扫描 / 哈希冲突检测 / 软链编排 / HTTP 服务）
├── scan.html                # Step 1: 全局扫描概览页
├── config.html              # Step 2: 统一库路径与分发目标配置页
├── organize.html            # Step 3: 一键归集与左右拖拽看板页
├── apply.html               # Step 4: Dry-Run 变更预览与一键生效页
├── assets/
│   ├── style.css            # 极简双主题样式系统（自适应浅色 / 深色模式）
│   └── app.js               # 跨分页状态同步与顶部步骤导航外壳
├── docs/assets/             # README 矢量插画与界面预览图
└── tests/
    └── test_skillhub.py     # 全自动自测套件（覆盖后端边界 + 前端 JS 语法校验）
```

---

## 🧪 自我验证（跑个分再下班）

每次改动后，一行命令即可跑完完整自测套件（包含 YAML 变体解析、路径越界防护、多端冲突检测、Dry-Run 与真实落盘 1:1 一致性、统一库与工具目录重合保护、断链修复与逆向还原、HTTP 路由以及 Node 语法检查）：

```bash
python3 -m unittest discover -s tests -v
```

---

<div align="center">
  <sub>Made with ☕ &amp; <code>ln -s</code> — 愿天下再无漏同步的 <code>SKILL.md</code>。</sub>
</div>
