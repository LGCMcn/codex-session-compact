# Codex Session Compact · 会话压缩与恢复

[English](README.en.md) · [MIT License](LICENSE) · [技能工作流程](skills/session-compact/SKILL.md)

为 **Codex 桌面应用原会话**提供本地上下文压缩与恢复流程。面向 `Error running remote compact task: invalid_prompt`、上下文过大、自动压缩反复失败后原会话无法继续等情况。保留会话 ID，用经过审阅的任务摘要替换活跃历史，并保留完整离线备份。

**它不是解除限流的工具。** 本地压缩步骤不请求远程压缩接口，可以减少反复压缩请求、重试和下一次请求携带的历史；不能绕过 HTTP 429、RPM/TPM、使用额度、订阅限制或服务端封禁。生成摘要、诊断和恢复后的模型回复仍可能产生正常请求并受限流。`tokens_used=0` 只是重建本地会话状态，不会重置账单或账号额度。

非官方社区工具，未获 OpenAI 背书。它会修改本地会话文件和 SQLite 索引；依赖当前已识别的存储结构，未知结构会停止。字段匹配不代表所有版本均兼容。Windows 为本地修复主要验证环境；Linux CI 仅验证合成数据与安装，不代表各平台桌面端恢复均已验证。

## 一键安装

要求：Python 3.10+；Windows PowerShell 5.1+ 或 PowerShell 7。安装只复制技能，**不会立即压缩或改写任何会话**。

Windows PowerShell：

```powershell
irm https://raw.githubusercontent.com/LGCMcn/codex-session-compact/v0.1.1/install.ps1 | iex
```

命令会下载并执行该标签的安装脚本，默认装入 `~/.agents/skills/session-compact`。可先查看 [install.ps1](install.ps1) 和 [install.py](install.py)。更新会保留旧技能到技能目录之外的 `.session-compact-backups`，不会把旧技能一并加载。

已有 Git 的 macOS / Linux / Windows 用户也可用：

```sh
git clone --branch v0.1.1 --depth 1 https://github.com/LGCMcn/codex-session-compact.git
cd codex-session-compact
python3 install.py
```

Windows 将 `python3` 换为 `python`。重复安装可复用已有检出目录。需要旧版或特定宿主的 `.codex/skills` 路径时：

```powershell
python install.py --skills-dir "$HOME/.codex/skills"
```

安装后打开一个新会话，输入 `$session-compact`。若宿主尚未识别，重新打开应用；技能列表应显示“会话压缩与恢复”。安装程序不更改应用配置。

## 使用

在**另一个会话**中输入，避免改写正在执行的当前会话：

```text
使用 $session-compact 压缩并恢复“目标会话名称”。
保留最新用户要求、当前版本和未完成事项；完成后测试原会话能否正常回复。
```

中英文都可触发。任务名不唯一时需要明确目标 UUID。安装本身不授予修复任何会话的权限；用户指定目标后才执行。若还想恢复后继续制作，请明确写出后续业务任务。

流程：定位原会话 → 检查最新任务与报错 → 审阅文字续接摘要 → 确认空闲并通过应用临时归档 → 预演 → 校验并备份 → 本地压缩与索引同步 → 恢复可见性 → 原会话回复验证。

**恢复成功标准：** 原会话的测试回合实际 `completed`、`error=null`，且回复正确的当前基线和待办。摘要已保存、脚本成功或状态显示 idle，都不单独算恢复成功。只有用户授权时才向原会话发送测试或继续任务。

## 适用报错与限流边界

下表兼顾检索关键词，不意味着对每种错误均已实测修复。

| 错误 / 现象 | 能做什么 | 边界 |
| --- | --- | --- |
| `Error running remote compact task: invalid_prompt` | 在受支持结构上，用本地文字检查点替代失败的远程压缩步骤并重新加载原会话 | 主要场景；也可能有其他原因，必须实测回复 |
| `Error running remote compact task`、反复自动压缩失败 | 检查错误、体积和最新任务，尝试有备份的本地恢复 | 不承诺所有远程故障均可恢复 |
| `ContextLimit` / `PreTurn`、上下文过大 | 减少活跃历史，避免继续携带巨大工具输出或内嵌图片 | 压缩触发条件不等于具体服务端根因 |
| `context_length_exceeded` / `context_window_exceeded` / `maximum context length` / `too many tokens` | 若确因该会话历史超出窗口，压缩历史可能有帮助 | 排查词，不代表已逐一兼容验证 |
| `400 Bad Request` / `invalid_request_error` / `413 Payload Too Large` | 排查是否与历史内容或请求体大小有关 | 不能仅凭 HTTP 代码判断可修复 |
| `stream disconnected before completion` | 区分压缩阶段与普通回复阶段，保留证据 | 网络故障或服务中断应另行处理 |
| `429 Too Many Requests` / `rate_limit_exceeded` / RPM / TPM | 本地压缩本身不发远程压缩请求，可减少此环节的额外请求与重试 | **不能解除实际限流**；恢复测试仍受限流 |
| `insufficient_quota` / `usage limit reached` / `You have hit your usage limit` | 帮助区分额度问题与上下文问题 | **不能增加额度或缩短重置时间** |
| `401` / `403` / `500` / `502` / `503` | 可记录错误供判断 | 不修复认证、权限或服务端可用性 |

OpenAI 的 [限流说明](https://developers.openai.com/api/docs/guides/rate-limits) 可用于理解 API 限流概念；API 额度和 Codex 订阅限制不是同一套承诺。技能目录与发现方式见 [官方技能说明](https://developers.openai.com/codex/skills)。

## 直接使用脚本

设定真实会话 UUID 和独立输出目录；本地数据默认取 `CODEX_HOME`，否则取 `~/.codex`，可用 `--home` 指定。

```powershell
python skills/session-compact/scripts/compact_session.py inspect --thread "<UUID>" --out "./recovery"
# 阅读 inspection.json，编写 UTF-8 summary.md；确认目标空闲并在应用中归档后预演：
python skills/session-compact/scripts/compact_session.py compact --thread "<UUID>" --summary "./summary.md" --out "./recovery"
# 核对预演后执行；随后通过应用取消归档并测试原会话：
python skills/session-compact/scripts/compact_session.py compact --thread "<UUID>" --summary "./summary.md" --out "./recovery" --apply
```

脚本不会替你归档、取消归档、生成摘要或发模型消息；由获得授权的宿主流程负责。缺少线程控制工具时，在应用中手动完成对应步骤。不要直接改数据库的归档字段来代替卸载与重新加载，也不要假定所有应用版本归档都会卸载缓存。

当前要求 `state_5.sqlite`、`thread_history_1.sqlite`、`turn_metadata_1.sqlite` 存在且匹配脚本所需字段。JSONL 首条 `session_meta.payload.id` 必须与目标 UUID 一致。压缩前备份三个数据库、完整原记录、摘要和目标状态；改写目标会话的历史投影与本地 token 计数。异常时尝试回滚事务并恢复原记录。文件与多个数据库不构成断电原子事务；保留备份，不要向运行中的全局数据库执行整库恢复。

活跃上下文只保留摘要，无法保证逐字保留每个细节。完整旧历史在离线备份内；备份包含全部本地数据库，可能涉及其他会话的私人信息，**不要上传备份、诊断报告、会话 JSONL 或认证信息到 Issues**。仓库仅含通用代码和合成测试，无用户会话数据。

## 测试与兼容性

```sh
python skills/session-compact/scripts/test_compact_session.py
python -m unittest discover -s tests -v
```

10 项压缩测试覆盖只读诊断、预演、备份、目标隔离、历史偏移、异常回滚、拒绝自改写、未归档目标、未知结构、错误 UUID / 空摘要和 Windows 文件替换回退。另有 5 项安装测试覆盖首次安装、升级保留旧版本、激活失败恢复、非法源路径和 ASCII 终端输出。

GitHub Actions 在 Windows / Ubuntu、Python 3.10 / 3.13 上运行合成测试；Windows 还测试 PowerShell 本地安装入口。CI 不连接真实账号，不向真实会话发请求。合成测试通过不等于真实会话恢复，后者必须单独验证。

欢迎提交脱敏复现、表结构差异和测试。提交前运行测试；请勿只凭 HTTP 状态码扩大修复承诺。

## 协议与关键词

[MIT](LICENSE)：允许使用、修改与分发，需保留许可声明；按现状提供，无担保。

关键词：Codex、ChatGPT、session recovery、context compaction、local compact、invalid_prompt、remote compact task、ContextLimit、PreTurn、context_length_exceeded、context_window_exceeded、invalid_request_error、413、429、rate_limit_exceeded、insufficient_quota、stream disconnected、上下文压缩、原会话恢复、压缩失败、限流排查、一键安装、SQLite、JSONL、SKILL.md。
