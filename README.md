# winc-markdown-assets

## llwwds 的话

### 这个项目的意义是什么

为了用轻量的桌面编辑器 Winc 替代 Obsidian 编辑本地 Markdown 笔记，需要补齐 Obsidian `obsidian-custom-attachment-location` 的核心附件管理体验：不仅粘贴图片时按 `assets/${filename}` 规整存放，在重命名或移动 `.md` 文档时，配套的图片文件夹和文档内相对链接也能同步跟进、避免散落和断链。

受限于 Winc v1 声明式插件架构无法拦截原生重命名/拖拽事件，本项目将这项能力封装为一个极简、零外部依赖的 Winc 声明式插件，作为个人版本化项目独立维护。

### 对你而言这个项目怎么用

1. 配合 Winc 原生设置 `markdown.imageFolder: "assets/${filename}"` 和 `markdown.imageName: "file-${date}"`，日常截图或粘贴图片由 Winc 自动存入配套目录。
2. 当需要给 `.md` 改名或换目录时，在 Winc 的**文件树 / 标签页 / 编辑器右键菜单**（或命令面板）中触发：
   - **重命名 Markdown（同步图片目录与链接）**：一次性完成 `.md` 改名、`assets/<旧名>` → `assets/<新名>` 重命名、文档内图片链接批量更新。
   - **移动 Markdown（同步图片目录）**：一次性把 `.md` 与 `assets/<文档名>` 一起移到目标目录，相对链接天然继续有效，并自动清理空的旧 `assets/` 父目录。

## How to start（for your agent）

- **前置条件**：Winc `>= 0.3.798`（开启「设置 → 模块 → 插件」）、本机 `python3`（Python 3.9+ 标准库，无第三方依赖）。
- **校验插件清单**：

```bash
winc plugin check .
```

（macOS 若未把 `winc` 加入 `PATH`，可调用 `/Applications/winc.app/Contents/MacOS/winc plugin check .`。）

- **运行自动化测试**：

```bash
python3 -m unittest discover -s tests -v
```

- **打包可安装 ZIP**：

```bash
winc plugin pack plugins/markdown-assets -o dist/llwwds.markdown-assets-0.1.0.zip
```

- **本地开发加载**：在 Winc 的「设置 → 插件 → 添加插件 → 加载开发插件」选择本仓库下的 `plugins/markdown-assets/` 目录（或在 Winc `config.json` 的 `plugins.dev` 中登记该目录），启用插件并在首次运行时批准 `python3` 脚本执行权限。

## 文件夹定义

- `plugins/markdown-assets/`：符合 Winc Registry 目录约定的插件本体，是交付、校验和打包的唯一权威来源。
  - `plugin.json`：Winc v1 声明式插件清单（权限、设置、输入项、命令、右键菜单）。
  - `scripts/sync_assets.py`：核心同步脚本（`rename` / `move` 与 Markdown/Wikilink/HTML 相对链接重写）。
  - `locales/`：中英文界面文案（`zh-CN.json`、`en-US.json`）。
  - `README.md` / `README.zh-CN.md` / `CHANGELOG.md` / `LICENSE`：Winc 插件详情页展示与打包必需文件。
- `tests/`：基于标准库 `unittest` 的单元与文件系统集成测试。
- `AGENTS.md`：本仓库的 Agent 工作契约。
- `.gitignore`：排除 `dist/`、`*.zip`、`__pycache__/`、`.DS_Store` 等本地产物与缓存，不进入版本管理。

## 设计思路讲解

### 核心架构决策

- **纯声明式插件 + 最小权限本地脚本**：Winc v1 仅支持 `"type": "declarative"`，因此采用 `shell: false` 直接调用 `python3` 并用 `permissions.args` 将授权精确限定在 `${plugin:dir}/scripts/sync_assets.py`，避免宽泛的进程权限。
- **宁可中止绝不覆盖**：重命名或移动前先检查目标 `.md` 与目标图片目录冲突；发生写入异常时自动尝试回滚目录与文件，同时妥善处理 macOS 大小写不敏感文件系统（APFS）上的仅改大小写重命名。
- **结构感知的链接重写**：先剥离围栏代码块与行内代码，再按路径段精确匹配并重写标准 Markdown 链接（含尖括号与嵌套括号）、带相对路径的 `![[...]]` Wikilink、HTML `<img>` 及引用式链接定义；保留 `./` 前缀与 URL 百分号编码习惯，并在新文件名含空格时自动套用 `<...>`。

### 数据流

```text
Winc 右键菜单 / 命令面板
  └─> 自动保存当前文档 (save: "file") & 弹窗收集 newName / targetDir
        └─> 后台执行 python3 scripts/sync_assets.py (rename | move)
              ├─> 校验目标路径与冲突（不覆盖）
              ├─> 移动/重命名 assets/<文档名> 目录（必要时清理空父目录）
              ├─> 移动/重命名 .md 并在 rename 时原子重写相对链接
              └─> stdout 输出中文结果摘要 -> Winc 通知栏展示
```

### 模块耦合关系

- `plugin.json` 通过 CLI 参数契约（`--file`、`--new-name` / `--target-dir`、`--asset-template`、`--prune-empty-parents` / `--keep-empty-parents`）单向调用 `scripts/sync_assets.py`。
- `scripts/sync_assets.py` 默认的 `assetFolderTemplate`（`assets/${filename}`）应与 Winc 用户配置中的 `markdown.imageFolder` 保持一致；修改任一侧目录规则时需同步调整另一侧。

## 当前版本状态

- **当前版本**：`0.1.0`（开发中 / 首版可用）。
- **已验证能力**：`rename`、`move`、大小写重命名、空格/中文/URL 编码路径、代码块保护、冲突中止、共享目录模板保护。
- **已知局限**：
  - 无法拦截 Winc 原生文件树重命名或拖拽事件，需通过右键菜单或命令面板显式触发。
  - 若旧 `.md` 标签页原本处于打开状态，磁盘改名/移动后需手动关闭旧标签页并从文件树打开新文件。
  - 仅更新当前 `.md` 内部指向其配套图片目录的相对链接，不负责维护其他文档指向该 `.md` 的跨文档反向链接。
