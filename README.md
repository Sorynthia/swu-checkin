# SWU 查寝打卡脚本

西南大学钉钉查寝自动打卡脚本，可在本地或 GitHub Actions 中运行。程序使用校园网账号登录统一身份认证，读取当日签到任务和宿舍信息，并在位置验证通过后提交签到。

## 功能

- 统一身份认证登录与验证码 OCR
- 获取当日签到任务、学号、宿舍地址及签到半径
- 检测请假状态，并跳过已完成的签到
- 使用位置验证接口寻找有效坐标；验证未通过时不会提交签到
- 对无任务、登录和网络等可重试状态进行指数退避重试
- GitHub Actions 定时运行、多账号矩阵和异常邮件通知
- 默认隐藏账号凭证、token 等敏感信息

## 环境要求

- Python 3.13 或更高版本
- 本地运行时需要校园网账号和密码

## 本地运行

在仓库根目录安装项目：

```powershell
python -m pip install -e .
```

设置凭证后启动。PowerShell 示例：

```powershell
$env:SWUDK_USERNAME = "你的学号"
$env:SWUDK_PASSWORD = "你的密码"
swu-checkin
```

也可以直接运行模块：

```powershell
python -m check_in
```

Linux/macOS 使用 `export SWUDK_USERNAME="你的学号"` 和 `export SWUDK_PASSWORD="你的密码"` 设置环境变量，再运行 `swu-checkin` 或 `python -m check_in`。没有设置环境变量时，程序会交互式询问账号和密码。

## Python 调用

安装项目后，可从扁平模块调用流程函数：

```python
from check_in import run_check_in

status = run_check_in("你的学号", "你的密码")
print(status)
```

`run_check_in` 执行一次流程并返回状态码；需要自动重试时，可调用 `check_in_with_retry`。命令行入口 `main()` 会从环境变量读取凭证并处理重试。

## 状态码

| 状态码 | 含义 | 自动重试 |
| --- | --- | --- |
| `0` | 今日暂无签到任务 | 是 |
| `1` | 签到成功 | 否 |
| `2` | 今日已签到 | 否 |
| `3` | 登录失败 | 是 |
| `4` | 网络错误或数据异常 | 是 |
| `5` | 请假期间，跳过签到 | 否 |
| `6` | 未能找到通过验证的签到位置，未提交 | 否 |

命令行只在状态 `1` 或 `2` 时以退出码 `0` 结束；其他状态返回退出码 `1`。GitHub Actions 会将最终异常状态作为失败结果处理。

## 配置

| 环境变量 | 必需 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `SWUDK_USERNAME` | 否 | 交互输入 | 校园网账号/学号 |
| `SWUDK_PASSWORD` | 否 | 交互输入 | 校园网密码 |
| `SWUDK_MAX_ATTEMPTS` | 否 | `3` | 总尝试次数，必须为正整数 |
| `SWUDK_RETRY_DELAY` | 否 | `8` | 首次重试等待秒数，之后按 2 倍递增 |
| `SWUDK_DEBUG_CREDENTIALS` | 否 | 关闭 | 设为 `1` 输出额外调试信息；可能包含敏感数据，勿在 CI 或共享日志中启用 |

默认重试状态为 `0`、`3`、`4`。状态 `6` 不会重试，因为位置验证算法已经完成尝试；状态 `1`、`2`、`5` 是终态。

## GitHub Actions

Fork 仓库后，在 **Settings → Secrets and variables → Actions** 添加：

| Secret | 说明 |
| --- | --- |
| `SWU_USERNAME` | 校园网账号/学号 |
| `SWU_PASSWORD` | 校园网密码 |

工作流默认每天按北京时间 21:15 和 21:45 触发，也支持手动触发。GitHub Actions 的定时任务可能排队延迟，不能保证准点；如签到窗口较短，应考虑在自己的服务器或设备上运行。邮件通知是可选项，配置项和多账号设置见 [GitHub Actions 指南](GITHUB_ACTIONS.md)。

## 项目结构

```text
.
├── .github/workflows/checkin.yml  # 定时/手动运行与通知
├── src/
│   ├── check_in.py                # 主流程和命令行入口
│   ├── get_info.py                # 登录、任务与宿舍信息
│   ├── location.py                # 位置验证与坐标求解
│   ├── verify.py                  # 统一身份认证辅助逻辑
│   ├── identity.py                # 身份选择
│   ├── des.py                     # DES 工具
│   └── cache.py                   # 单次流程上下文
├── tests/                         # 流程、位置与安全测试
├── pyproject.toml                 # 项目、打包和工具配置
├── CONTRIBUTING.md
└── GITHUB_ACTIONS.md
```

`src/` 下的 Python 文件作为顶层模块安装，不再使用 `swu_checkin/` 包子目录。

## 开发与测试

安装开发依赖：

```powershell
python -m pip install -e ".[dev]"
```

运行完整测试集和 lint：

```powershell
python -m pytest
python -m ruff check .
```

贡献流程见 [CONTRIBUTING.md](CONTRIBUTING.md)。

## 安全提示

- 不要把账号、密码、token 或邮箱授权码写入源码、提交记录、Issue 或日志。
- GitHub Actions 凭证应保存在 GitHub Secrets 中。
- `SWUDK_DEBUG_CREDENTIALS=1` 可能输出敏感调试信息，仅限受控的本地排查。
- 使用前确认符合学校相关系统的使用要求，并自行检查签到结果。

## 相关项目

- [swu-login](https://github.com/Sorynthia/swu-login)：西南大学统一身份认证独立登录模块
- [swudk-dingtalk](https://github.com/Sorynthia/swudk-dingtalk)：钉钉扫码打卡前端工具

本项目采用 MIT License。引用时建议注明 `Sorynthia/swu-checkin`。
