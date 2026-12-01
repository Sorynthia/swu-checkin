# SWU 查寝打卡脚本

西南大学钉钉查寝自动打卡独立脚本。适用于需要在本地或云函数中运行自动打卡的场景。

## 功能特性

- ✅ 自动获取当日打卡任务
- ✅ 支持统一身份认证登录
- ✅ OCR 自动识别验证码
- ✅ 自动填写宿舍信息和位置
- ✅ 支持请假状态检测
- ✅ 防重复打卡
- ✅ 详细状态码返回
- ✅ GitHub Actions 定时任务
- ✅ 瞬时失败自动重试（多次失败才算失败）
- ✅ 失败邮件通知

## 环境要求

- Python 3.13+
- 依赖库：requests, beautifulsoup4, Pillow, ddddocr

## 快速开始

### 方式一：GitHub Actions 自动签到

⚠️ **重要提示：GitHub Actions 存在严重的排队延迟问题**
- 定时任务可能延迟数分钟、数十分钟，甚至数小时才执行
- 免费账户优先级低，高峰期延迟更严重
- 无法保证准时签到，可能因延迟错过签到时间窗口
- **如对签到时间有严格要求，建议使用云服务器或本地部署**

基本配置：
1. Fork 本仓库到你的账号
2. 在仓库 **Settings** → **Secrets** 中配置账号密码
3. 设置每天北京时间 21:15、21:45 自动签到（实际执行时间不可控）

**详细配置教程**: [GITHUB_ACTIONS.md](GITHUB_ACTIONS.md)

### 方式二：本地运行

#### 1. 安装依赖

```bash
# 使用 pip
pip install -e .

# 或使用 uv（推荐）
uv sync
```

#### 2. 运行脚本

安装后可直接使用命令行工具：

```bash
# 设置环境变量后运行
export SWUDK_USERNAME="你的学号"
export SWUDK_PASSWORD="你的密码"
swu-checkin
```

或作为 Python 模块调用：

```python
from swu_checkin import run_check_in

# 从环境变量读取账号密码
run_check_in()
```

> 函数已从 `check_in` 更名为 `run_check_in`，避免和模块名 `swu_checkin.check_in` 撞名。
> 旧写法 `from swu_checkin.check_in import check_in` 仍然可用。

##### Windows PowerShell

```powershell
$env:SWUDK_USERNAME="你的学号"
$env:SWUDK_PASSWORD="你的密码"
swu-checkin
```

##### Linux / macOS

```bash
export SWUDK_USERNAME="你的学号"
export SWUDK_PASSWORD="你的密码"
swu-checkin
```

## 返回状态码

| 状态码 | 含义 |
|-------|------|
| 0 | 今日暂无签到任务 |
| 1 | 签到成功 |
| 2 | 今日已签到，无需重复操作 |
| 3 | 账号或密码验证失败 |
| 4 | 连接错误或请求超时 |
| 5 | 请假中，跳过打卡 |
| 6 | 无法反推到签到范围内（未提交签到） |

## 项目结构

```
.
├── .github/
│   └── workflows/
│       └── checkin.yml       # GitHub Actions 工作流
├── src/
│   └── swu_checkin/
│       ├── __init__.py
│       ├── check_in.py       # 主打卡脚本（登录 → 取信息 → 反推 → 签到）
│       ├── get_info.py       # 信息获取模块
│       ├── location.py       # verify 接口封装与经纬度反推
│       ├── cache.py          # 单次 action 内的会话上下文
│       ├── verify.py         # 登录验证模块
│       ├── identity.py       # 身份选择处理
│       └── des.py            # DES 加密工具
├── pyproject.toml            # 项目配置和依赖
├── README.md
└── GITHUB_ACTIONS.md         # Actions 配置指南
```

## 工作流程

1. 使用校园网账号密码登录统一身份认证
2. 通过 OCR 识别验证码自动登录
3. 获取 token 后先取齐学号、签到地址、签到半径（宿舍接口空 body 请求即可拿到地址与半径）
4. 检测请假状态与今日签到任务
5. 从默认经纬度（或接口给出的坐标）开始调 verify 接口反推经纬度，直到判定落在签到范围内
6. 坐标到范围后才提交签到表单；反推不通过就返回状态码 6，不会提交

## 环境变量配置

### 必需配置
- `SWUDK_USERNAME` - 校园网账号（学号）
- `SWUDK_PASSWORD` - 校园网密码

### 可选配置
- `SWUDK_MAX_ATTEMPTS` - 签到失败重试次数（默认 3 次）
- `SWUDK_RETRY_DELAY` - 首次重试等待秒数，后续指数退避（默认 8 秒）
- `SWUDK_CACHE_TTL` - 缓存有效期秒数（默认 3600 秒，1 小时）
- `SWUDK_DEBUG_CREDENTIALS` - 调试模式，输出敏感信息（`1` 启用，默认关闭）

## 注意事项

### 安全性
- ⚠️ **脚本仅从环境变量读取账号密码，切勿硬编码或提交到仓库**
- ⚠️ **GitHub Actions 使用 Secrets 存储敏感信息，不会泄露到日志**
- ⚠️ **正常模式下不会输出 token、ticket 等敏感信息**
- ⚠️ **调试模式（`SWUDK_DEBUG_CREDENTIALS=1`）会输出敏感信息，仅用于本地开发，切勿在 GitHub Actions 中启用**

### 功能特性
- ✅ 验证码识别失败自动重试（每次登录尝试最多识别 3 次验证码）
- ✅ 登录失败自动重试（验证码错误时自动重新登录，最多 3 次）
- ✅ 网络异常、今日任务暂未生成时自动重试 3 次，打满才算失败
- ✅ 一次签到流程中复用 token、学号、宿舍信息等，避免重复请求
- ✅ 建议在正式使用前先手动测试一次

## 相关项目

- **[swu-login](https://github.com/Sorynthia/swu-login)** - 西南大学统一身份认证独立登录模块
- **[swudk-dingtalk](https://github.com/Sorynthia/swudk-dingtalk)** - 钉钉扫码打卡前端工具

## 贡献指南

欢迎提交 Issue 和 Pull Request！请查看 [CONTRIBUTING.md](CONTRIBUTING.md) 了解详细信息。

## 引用与归属

如果你在项目中使用或参考了本代码，建议按以下方式标注：

```
基于 Sorynthia/swu-checkin 开发
GitHub: https://github.com/Sorynthia/swu-checkin
```

本项目采用 MIT 许可证，欢迎使用和修改，但请保留原作者信息。

## 许可证

MIT License
