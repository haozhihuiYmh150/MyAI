# OpenCode Desktop 打包方案

## 结论

v0.1 默认入口继续使用 OpenCode CLI/TUI，不把 Desktop 作为离线包的硬依赖。当前 CLI 包更小、无安装、已经在 Linux 和 Windows 包 CI 中通过启动自检，也符合“U 盘复制后双击即可运行”的产品目标。

OpenCode Desktop 作为后续可选前端单独评估。它可以在 Linux/macOS 上做成便携运行时，但 Windows 官方产物是 NSIS 按用户安装器，不是可直接复制的绿色目录；在解决这个分发形态前，不使用 Desktop 替换 Windows 默认入口。

## 官方产物 (v1.18.18)

| 平台 | 产物 | 大小 | 形态与限制 |
|---|---|---:|---|
| Linux x64 | `opencode-desktop-linux-x86_64.AppImage` | ~159 MB | 单文件，适合改造为运行时；部分系统需要 FUSE，或使用 `--appimage-extract-and-run` / 提取后运行；无 GPU/显示环境需 Xvfb 验证 |
| Linux x64 | `.deb` / `.rpm` | ~107–123 MB | 系统安装包，不适合便携包 |
| macOS arm64 | `opencode-desktop-mac-arm64.zip` | ~149 MB | 解压得到 `.app`；需要处理 quarantine、签名和 Gatekeeper |
| Windows x64 | `opencode-desktop-win-x64.exe` | ~126 MB | electron-builder NSIS：`oneClick: true`、`perMachine: false`，是按用户安装器，不是便携 exe |

Desktop 基于 Electron，并内置自己的 sidecar `opencode` server。它仍然需要读取本地 provider 配置（`llama.cpp` 指向 `127.0.0.1:<port>/v1`）；打包前必须验证 Desktop 实际读取的全局配置路径、隔离 HOME/APPDATA 后的行为，以及是否能完全关闭 Electron 自动更新。

## 方案

### 方案 A：仅保留 CLI（v0.1 默认）

- 使用现有 `runtime/opencode/opencode`。
- 保留 `runtime/rg/rg` 并加入 `PATH`，保证 OpenCode 离线搜索不联网。
- 优点：包体小、三平台可用、无需安装、CI 已验证。
- 缺点：界面是终端 TUI，不是图形应用。

### 方案 B：增加可选 Desktop 启动器（后续）

1. 在 manifest 增加 `opencode_desktop` 档位，不改现有 `opencode` CLI 档位。
2. Linux：打包 AppImage，启动器设置隔离的 HOME/XDG 配置和 `PATH`，先尝试直接运行，失败则用 `--appimage-extract-and-run`。
3. macOS：打包 `.app`（来自 zip 或 app tar.gz），处理 `chmod`/quarantine，启动器写入隔离配置并启动 app。
4. Windows：不把 NSIS 安装器伪装成绿色包。若确实需要 Desktop，改为“首次启动静默安装到用户目录 + 启动已安装应用”的独立发布形态，或继续保持 Windows 使用 CLI。
5. 启动器为 Desktop 写入全局 `opencode.json`，并通过环境变量关闭自动更新、遥测、LSP 和 provider 下载。
6. 增加真实断网 + 有显示环境 smoke：Linux Xvfb、Windows 桌面 runner、macOS 本机/签名环境；确认 Desktop 能连接本地 llama-server、执行读写工具、退出后释放 server。

### 当前不做

- 不在 v0.1 中引入 Electron 体积和安装器复杂度。
- 不通过非官方方式强行解包 Windows NSIS 安装器；升级脆弱且不利于验证。
- 不把未在真实 GUI/断网环境验证的 Desktop 包标记为可用。

## 验证清单（实现 Desktop 时）

- [ ] Desktop 读取到隔离目录下的 `opencode.json`，provider 指向本地 `llama.cpp`
- [ ] 无网络时启动、聊天、读写文件、grep 搜索、退出清理全部可用
- [ ] 自动更新、遥测、LSP 下载、provider 下载、插件/MCP 在线安装全部关闭
- [ ] 退出 Desktop 后 llama-server 子进程被正确结束
- [ ] 三平台包体、解压时间和首次启动时间满足发布要求
