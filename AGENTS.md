# winc-markdown-assets · Agent 工作契约

本文件约束 `code_file/winc-markdown-assets/` 仓库内的所有开发与维护工作。上层工作区规则见 `../../AGENTS.md`。

## 项目定位

- 归属：llwwds 个人开发项目（Winc 声明式插件）。
- 目标：配合 Winc 原生 `markdown.imageFolder`（默认 `assets/${filename}`），提供显式命令完成 Markdown 重命名/移动时的配套图片目录同步与文档内相对链接重写。

## 关键目录与权威入口

- 插件本体：`plugins/markdown-assets/`（唯一交付与打包目录）。
  - 清单：`plugins/markdown-assets/plugin.json`（严格遵守 `https://winc.si/schema/plugin.schema.json`）。
  - 主脚本：`plugins/markdown-assets/scripts/sync_assets.py`（仅使用 Python 3.9+ 标准库，不引入第三方依赖）。
  - 国际化：`plugins/markdown-assets/locales/zh-CN.json`、`en-US.json`。
- 测试：`tests/test_sync_assets.py`。
- 说明文档：`README.md`（人类与 Agent 启动入口）、`plugins/markdown-assets/CHANGELOG.md`。

## 常用校验与测试命令

```bash
# 运行全部单元测试与文件系统集成测试
python3 -m unittest discover -s tests -v

# 用 Winc 官方 CLI 校验插件清单与引用文件（macOS 路径示例）
/Applications/winc.app/Contents/MacOS/winc plugin check .

# 打包为可安装 ZIP（产物输出到 dist/，不提交 Git）
/Applications/winc.app/Contents/MacOS/winc plugin pack plugins/markdown-assets -o dist/llwwds.markdown-assets-0.1.0.zip
```

## 变更与验证要求

- 修改 `plugin.json`、`locales/` 或插件内文件引用后，必须运行 `winc plugin check .` 并确保 **0 error、0 warning**。
- 修改 `scripts/sync_assets.py` 后，必须运行 `python3 -m unittest discover -s tests -v` 并为新增边界场景补齐测试。
- 保持 Python 3.9 兼容性（使用 `from __future__ import annotations`，不引入第三方包或 3.10+ 专属语法）。
- 权限最小化：`plugin.json` 的 `permissions` 必须保持 `"shell": false` 且限定为 `python3` + `${plugin:dir}/scripts/sync_assets.py`，不要放宽为无限制 `"process"`。
- `plugin.json` 的 `version` 字段需遵守 Winc 清单要求的标准三段式 SemVer（如 `0.1.0`）。

## 安全与 Git 边界

- 脚本任何情况下不得静默覆盖已有 `.md` 文件或已有非同源图片目录；遇到冲突必须中止并返回非零退出码。
- 清理空父目录时必须严格限制在原 `.md` 所在目录之内，不得向上越界删除祖先目录。
- 不在仓库中写入设备绝对路径、凭据或临时测试产物；构建 ZIP 仅输出到被 `.gitignore` 忽略的 `dist/`。
- 未经用户当次明确授权，不执行 `git commit`、`git tag`、创建远程仓库或 `git push`。
