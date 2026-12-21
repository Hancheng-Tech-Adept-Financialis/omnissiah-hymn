# 机魂唤起 · Omnissiah Hymn

> 侦测到 `python.exe` 在跑，就自动循环播放欧姆弥赛亚赞歌；Python 全部退场后圣歌渐弱、归寂，下一次再响。

一个面向 Windows 10/11 的桌面小工具：常驻托盘，用原生 Windows Toolhelp API 轮询进程名，发现 Python 解释器后由 `pygame-ce` 播放本地音轨。**代码公开；受版权保护的赞歌音频不随仓库分发。**

[![License: MITNC-1.0](https://img.shields.io/badge/License-MITNC--1.0-red.svg)](https://github.com/the-shop/mitnc/blob/main/LICENSE)

![运行中的界面](docs/screenshots/playing.png)

## 功能

- 每 0.35 秒枚举一次进程名，匹配 `python` / `pythonw` / `py` / `pyw` 及带版本号的变体（如 `python3.12.exe`、`pythonw3.exe`），排除自身 PID。
- 发现 Python 后下一帧（约 60 ms 内）立刻起播，0.45 秒渐入到设定音量；整首循环直到没有理由继续。
- 最后一个 Python 退出（或开启静默 / 停止试听）后，1.4 秒渐弱至静音、停止、进度归零。渐弱途中 Python 又出现会接着淡入同一遍，不重启。
- 自绘 Tk 仪表盘：开/关状态文案（机魂沉眠 / 机魂已苏醒 / 静默监视中 / 圣歌机魂受滞等）、实时 Python 进程数与 PID、曲目进度、音量滑块、静默开关、试听按钮、托盘。
- 托盘菜单：显示控制台、试听/停止试听、静默模式、随 Windows 启动（默认关）、退出。关闭窗口只会缩到托盘。
- 音频失败有明确错误态与“重试音频”，不会热循环重试；进程侦测继续工作。
- 不联网（除可选的构建期下载脚本）、无遥测、无需管理员权限。配置与日志写到 `%APPDATA%\OmnissiahHymn\`。

界面预览：

| 机魂沉眠（待机） | 机魂已苏醒（检测到 Python） |
| --- | --- |
| ![idle](docs/screenshots/idle.png) | ![playing](docs/screenshots/playing.png) |

## 重要：音频不包含在本仓库

原始的 *War Cant of Mars*（署名 **TheAnarchistMuffin**）以及 B 站二创视频 **BV1dd4y157WM** 的音轨都是有版权的作品，公开仓库**不包含、也不授权再分发任何音频**。仅标注作者不等于拿到再分发许可。详见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

要在自己机器上运行完整版本，需要自备有权使用的 `assets/hymn.ogg`（Ogg Vorbis，建议 44.1 kHz 立体声，当前 UI 时长显示按约 193.074 秒设计）。仓库提供了仅供个人合规使用的辅助脚本：

```powershell
python -m pip install -r requirements-build.txt
python tools/fetch_audio.py      # 从用户指定的 B 站视频取得音轨到 assets/source_bilibili.m4s
python tools/convert_audio.py   # 本地转码为 assets/hymn.ogg（不进 git）
```

这两个脚本不改变原作品的权利归属，也不会授予任何再分发权；请只在你拥有相应权利或法律允许的范围内使用。没有 `assets/hymn.ogg` 时界面仍可启动，起播时会显示音频错误并允许重试。

## 从源码运行（Windows）

需要 Windows 10/11、64 位 Python 3.12（3.10+ 理论上可用，未逐一测试）。

```powershell
python -m pip install -r requirements.txt
# 先按上一节准备好本地的 assets/hymn.ogg
$env:PYTHONPATH = "src"
python main.py
```

`pythonw main.py` 可无控制台运行。可选的静音自检（使用 SDL `dummy` 声卡、不打开窗口、不需要音频设备）：

```powershell
$env:SDL_AUDIODRIVER = "dummy"
python main.py --smoke-test .\smoke-report.json
```

常用参数：`--minimized` 启动后只驻留托盘；`--smoke-test REPORT_JSON` 写自检报告并退出。

快捷键：鼠标滚轮或 `←` `→` 每次调音量 5%；`M` 切换静默模式；`Esc` 收起至托盘。真正退出用托盘菜单或界面右下角“退出”。

## 打包成单文件 exe

```powershell
python -m pip install -r requirements-build.txt
powershell -ExecutionPolicy Bypass -File .\build.ps1 -Python (Get-Command python).Source
```

- `build.ps1` 默认也会尝试本机 DSH 自带运行时；普通环境请用 `-Python` 指定带依赖的解释器。
- 输出：`dist\OmnissiahHymn.exe`，约 36 MB，内嵌 `hymn.ogg`、图标和署名。
- **完整性级别提醒**：如果构建目录带有 Windows 的 Low Mandatory Level（本次开发的工作区就是如此），生成的 exe 会继承 Low 标签；低完整性进程只能看到约 40 个带界面的进程，看不到控制台 `python.exe`，会表现为永远待机。把 exe 复制到普通目录（桌面、`%LOCALAPPDATA%\Programs\` 等）再运行即可恢复 Medium 完整性。不要靠放宽系统权限解决。
- 运行 `OMNISSIAH_HYMN_NO_TRAY=1` 可在开发测试时关闭托盘；`OMNISSIAH_HYMN_HOME=<目录>` 可重定向配置/日志目录。

## 测试

```powershell
python -m pip install -r requirements.txt
$env:PYTHONPATH = "src"
python -m unittest discover -s tests -v
```

- 17 项单元测试：播放状态机（待机、检测即播、循环、渐弱、回场续播、静默、手动试听与自动交接、错误与重试、音量钳制、关闭幂等）及原生场景下的进程名匹配、真实临时 `python.exe` 侦测、轮询线程异常恢复。
- 开发期间的端到端验证（在 Windows 11、Python 3.12、pygame-ce 2.5.8 上）：打包版用虚拟声卡实测真实 `python.exe` 出现后约 0.5 秒内进入 `playing`，解释器退出后 `fading` → 约 1.4 秒回到 `idle`；托盘启动正常，关闭窗口后继续驻留。图标、音频解码、资源完整性均通过打包自检。
- 自动化测试使用虚拟声卡，未在 CI/开发机扬声器上实际出声；请自行控制系统音量。

## 架构

```
main.py                        入口
src/omnissiah/
  app.py                       CLI、日志、静音自检、启动流程
  ui.py                        自绘 Tk 仪表盘 + pystray 托盘 + 事件循环
  engine.py                    纯逻辑状态机（无 Tk/线程依赖，便于测试）
  detector.py                  Windows Toolhelp 快照枚举 + 后台轮询线程
  audio.py                     pygame.mixer 懒加载音频后端
  config.py                    %APPDATA%\OmnissiahHymn\config.json
  winutil.py                   DPI、单实例互斥/唤起事件、可选开机启动
assets/
  emblem.png, icon.png, icon.ico          由开源图标合成（CC BY 3.0）
  vendor/lorc_cog.png, lorc_omega.png     原始图标（Lorc / Game-icons.net，CC BY 3.0）
  source.json                              视频/音轨来源元数据
  hymn.ogg                                 ★ 本地自备，不随仓库分发
tests/                          单元测试
tools/                          取音频/图标、转码、合成图标
build.ps1                       PyInstaller 单文件构建（Windows PowerShell 5.1 兼容）
```

- **侦测**：`CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS)` 遍历 `PROCESSENTRY32W.szExeFile`，不打开目标进程、不读命令行。名字被改成 `blender.exe` 之类的内嵌解释器不算；`pythonw.exe` 无控制台的脚本照样会触发。
- **播放**：`HymnEngine` 驱动 `PygamePlayer`；`pygame.mixer.music.play(loops=0, start=0.0)` 后由状态机在曲终时重播以检测退出与循环；渐入渐弱用每帧音量包络实现。
- **界面**：单个 Canvas 按 DPI 缩放绘制全部控件，自管 hover/press/drag；托盘跑在后台线程，动作通过 `queue.Queue` 回主线程。

## 许可证（务必看清）

- **项目原创代码、构建脚本、测试和文档**：采用 **[MIT + NO CLAUDE License 1.0（MITNC-1.0）](LICENSE)**，SPDX 标识符 `LicenseRef-MITNC-1.0`，协议上游为 [the-shop/mitnc](https://github.com/the-shop/mitnc)。它对除 Excluded Party 外的所有人给予 MIT 式的宽松授权（使用、复制、修改、合并、发布、分发、再许可、销售）；排除 Anthropic PBC 及其关联方、代表其行事的人，以及 Claude、Claude Code、ClaudeBot 等由其拥有或运营的爬虫、训练/后训练/评测管线、模型、产品与服务，并明确保留文本与数据挖掘权利。本项目只删改了版权人一行（`The Shop` → `The Omnissiah Hymn Authors`），协议正文未改。该许可仅适用于本项目有权许可的原创部分；图标与音频不在其内。由于限制特定主体，MITNC-1.0 属于 **source-available**，不是 OSI 开源许可，GitHub 会显示为 `Other`。
- **图标与徽记**（`assets/icon.png`、`icon.ico`、`emblem.png`、`assets/vendor/*` 及展示它们的截图）：**是开源的，采用 CC BY 3.0**，原作者 **Lorc / Game-icons.net**（[Cog](https://game-icons.net/1x1/lorc/cog.html)、[Omega](https://game-icons.net/1x1/lorc/omega.html)）。可自由复用（包括被 Claude / Anthropic 使用），条件是保留署名；本项目做的上色、缩放、合成同样按 CC BY 3.0 提供，**不适用** MITNC-1.0 的排除条款。
- **音频**：不在仓库中，不适用上述任何许可。原曲 *War Cant of Mars* 署名 TheAnarchistMuffin；B 站二创来源 BV1dd4y157WM / UP 主歌者的诗云。详见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
- **第三方依赖**（PyInstaller、pygame-ce、pystray、Pillow、FFmpeg 等）保留各自许可证，不因本项目而改变。

> 说明：以上是对许可证文本的通俗摘要，不构成法律意见；发生冲突时以 [LICENSE](LICENSE) 原文和各第三方许可证为准。
