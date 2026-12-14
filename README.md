<div align="center">

# ✦ SkillHub v2

**专治 AI 编程工具的「Skill 房产分家综合征」**  
*一户一档 · 软链影分身 · 在线编辑升级 · `.tar.gz` 物理隔离时光机*

<p>
  <img src="https://img.shields.io/badge/Version-2.0-18181B?style=flat-square" alt="v2.0" />
  <img src="https://img.shields.io/badge/Python-3.8%2B%20Stdlib%20Only-18181B?style=flat-square&logo=python&logoColor=white" alt="Python Stdlib" />
  <img src="https://img.shields.io/badge/Dependencies-Zero%20(0%20pip%20install)-10B981?style=flat-square" alt="Zero Dependencies" />
  <img src="https://img.shields.io/badge/Harnesses-Claude%20%7C%20Codex%20%7C%20Antigravity%20%7C%20Baidu--CX-2563EB?style=flat-square" alt="Harnesses" />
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
> 把所有需要跨工具共享的 Skill 实体集中搬进**唯一技能库**（如 `~/.agents/skills`），然后在各大 AI 工具目录下精准发射 `ln -s` 目录级软链接。**从此改一处，四端秒同步。**

---

## 🏛️ 双核驱动架构：既管「搬家」，更管「过日子」

打开 SkillHub 首页（`index.html`），迎面就是两个平级核心工作台——**第一次用点右边搬家，搬完家每天点左边过日子**：

<div align="center">
  <img src="./docs/assets/dual-modules.svg" alt="SkillHub Dual Core Modules" width="100%" />
</div>

### 1️⃣ 核心入口一：`我的技能库`（日常全生命周期管理）
入库只是开始，日常迭代才是高频主战场：
- **在线直改 `SKILL.md`**：在浏览器里改完点保存，所有挂了软链的 AI 工具当场同步最新灵魂。
- **一键覆盖升级**：从别人那拿到了新版 `.zip` / `.tar.gz` 压缩包，或者下载了新版文件夹？直接拖进去覆盖升级，旧版自动打快照存档。
- **断链雷达 & 一键抢修**：手滑在终端删坏了某个工具下的软链？列表页自动亮黄灯提醒，点一下 **「⚡ 一键修复异常软链」** 瞬间满血。
- **新建全局 Skill**：输入名字和一句话描述，当场在统一库建好标准骨架并自动软链给三大主力工具。
- **防死链双模式删除**：
  - *彻底删除（封存回收站）*：自动把各工具下的软链清得干干净净（绝不留悬空死链！），实体打包进回收站，随时可一键复活；
  - *仅解除统一纳管*：删掉软链，把真实文件夹复制还原回各个工具目录，好聚好散。

### 2️⃣ 核心入口二：`技能库初始化`（四步清爽向导）
拒绝把 40 个按钮塞进同一屏的「春运火车站仪表盘」，拆分为 4 个专注分页：

<div align="center">
  <img src="./docs/assets/wizard-preview.svg" alt="SkillHub 4-Step Initialization Wizard" width="100%" />
</div>

1. **`scan.html` · 扫描目录**：摸排四大工具目录，自动过滤 `.system` / `builtin` 等两千多个系统内置噪音。
2. **`config.html` · 选择存放位置**：大卡片单选统一目录 + 勾选默认共享工具。
3. **`organize.html` · 选择要导入的 Skill**：点 **「✦ 一键选入自建 Skill」** 自动入列，也可按住 `⠿` 左右丝滑拖拽。
4. **`apply.html` · 确认并生效**：先看人类语言摘要（也可偷看底层 `mv` / `ln -s` 指令），确认后再落盘。

---

## 🛡️ 运行时 100% 物理隔离：Agent 绝不误读旧版本

很多同学会问：**「存了那么多历史版本和回收站备份，万一某个聪明的 Agent 全盘扫描把旧版本也当成新 Skill 加载了怎么办？」**

SkillHub 用 Python 标准库 `tarfile` 做了**双重物理隔离**：

```mermaid
flowchart LR
    subgraph Active["Agent 可见区 (仅存当前唯一生效版)"]
      C["~/.claude/skills/foo"] -- "ln -s" --> V["~/.agents/skills/foo/SKILL.md"]
      X["~/.codex/skills/foo"] -- "ln -s" --> V
      A["~/.gemini/config/skills/foo"] -- "ln -s" --> V
    end

    subgraph Isolated["~/.skillhub/ 隔离金库 (零明文 SKILL.md)"]
      B["backups/foo/20261214-231000.tar.gz"]
      T["trash/20261214__old-skill.tar.gz"]
    end

    V -. "编辑 / 升级前自动封存" .-> B
    B -. "时光机一键回滚" .-> V
```

1. **目录树隔离**：备份与回收站统一存放在 `~/.skillhub/`，与 `~/.claude`、`~/.codex`、`~/.gemini`、`~/.agents` 彻底分家。
2. **`.tar.gz` 二进制封存**：磁盘备份区里**连一个散落的明文 `SKILL.md` 文件都不存在**——就算某个工具把你整块硬盘 `find ~ -name SKILL.md` 翻个底朝天，也只可能找到当前正在生效的那唯一一份！

---

## 🚀 30 秒极速发车（零依赖，连 `pip install` 都省了）

### 方式 A：Finder 优雅双击（推荐）
直接在 macOS Finder 中双击 **`SkillHub.command`**，自动寻址空闲端口并弹出浏览器工作台。

### 方式 B：终端启动
```bash
cd /Users/dongjiawei/baidu/tools/skill-hub
python3 skillhub.py
```

---

## 🗂️ 仓库解剖图

```text
skill-hub/
├── SkillHub.command         # macOS 双击即用启动器
├── skillhub.py              # v2.0 零依赖引擎（初始化向导 + 技能库 CRUD + tar.gz 隔离快照）
├── index.html               # 双核心入口门户首页（「我的技能库」+「技能库初始化」）
├── vault.html               # 模块一：我的技能库（列表巡检 / 断链修复 / 新建 / 双模式删除 / 回收站）
├── vault-edit.html          # 模块一：Skill 详情台（在线编辑 SKILL.md / 压缩包升级 / 历史快照回滚）
├── scan.html                # 模块二 Step 1: 扫描目录
├── config.html              # 模块二 Step 2: 选择存放位置
├── organize.html            # 模块二 Step 3: 选择要导入的 Skill（拖拽看板）
├── apply.html               # 模块二 Step 4: 确认并生效
├── assets/
│   ├── style.css            # 极简双主题样式系统（自适应浅色 / 深色模式）
│   └── app.js               # 全局双模块顶栏导航与跨页状态同步
├── docs/assets/             # README 矢量架构插画与界面预览
└── tests/
    └── test_skillhub.py     # 全自动自测套件（含 .tar.gz 零明文物理隔离断言 + Zip-Slip 拦截 + JS 语法检查）
```

---

## 🧪 自我验证（跑个分再下班）

```bash
python3 -m unittest discover -s tests -v
```

---

<div align="center">
  <sub>Made with ☕ &amp; <code>ln -s</code> — 愿天下再无漏同步的 <code>SKILL.md</code>。</sub>
</div>
