# 贡献指南

欢迎通过 Issue 和 Pull Request 报告问题或提交改进。报告问题时请提供复现步骤、Python 版本、运行方式和脱敏后的错误信息；不要附上账号、密码、token、验证码或其他个人信息。

## 开发环境

项目要求 Python 3.13 或更高版本。推荐在虚拟环境中安装开发依赖：

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
```

Linux/macOS 激活命令为 `source .venv/bin/activate`。

## 项目布局

运行模块直接放在 `src/` 根目录，例如 `src/check_in.py`。本项目采用扁平模块布局，不要新建 `src/swu_checkin/` 包目录。模块之间使用顶层导入；命令行入口和 GitHub Actions 调用方式为 `check_in`。

## 验证修改

提交前在仓库根目录运行完整测试和 lint：

```powershell
python -m pytest
python -m ruff check .
```

涉及打包、模块导入或命令行入口的修改，还应确认可编辑安装成功，并能解析 `swu-checkin` 命令入口。新增行为应配套测试，相关操作或配置变化应更新 README 或 GitHub Actions 指南。

## Pull Request

- 描述问题、实现方式和用户可见影响。
- 列出实际运行过的测试和检查命令及结果。
- 避免夹带无关格式化或依赖升级。
- 不提交 `.venv`、缓存文件、凭证或运行日志。

提交贡献即表示你同意该贡献按项目的 MIT License 发布。
