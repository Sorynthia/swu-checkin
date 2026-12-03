# GitHub Actions 自动签到配置指南

## ⚠️ 重要提示：GitHub Actions 延迟问题

**GitHub Actions 的定时任务存在严重的排队延迟问题：**

- ❌ **实际执行时间严重不可控**：定时任务可能延迟几分钟、几十分钟，甚至数小时才执行
- ❌ **高峰期更严重**：在 UTC 整点附近（北京时间 8:00/16:00/0:00 等）延迟尤其明显
- ❌ **免费账户优先级低**：GitHub 会优先调度付费用户的任务，免费用户排队时间更长
- ❌ **无法保证准时签到**：如果学校签到时间窗口较短（如 21:00-23:30），可能因延迟错过

**建议：**
- 如果你对签到时间有严格要求，建议使用云服务器定时任务（如阿里云、腾讯云）或本地部署
- GitHub Actions 更适合作为备用方案，或者签到时间窗口较宽松的场景
- 本项目设置了两个执行时间（21:15、21:45），第二次执行可作为第一次延迟的补偿

---

## 功能说明

- **自动签到**: 每天北京时间 21:15、21:45 自动执行签到
- **多账号支持**: 一个 workflow 支持多个账号并行签到
- **手动触发**: 支持在 GitHub Actions 页面手动运行
- **自动重试**: 登录/网络/无任务等瞬时失败会自动重试，多次失败才发邮件
- **智能通知**: 签到异常时自动发送详细邮件通知
- **详细日志**: 完整记录每步执行情况，便于排查问题
- **停用方式**: 使用 GitHub 官方 Disable workflow，不要在 YAML 里加开关

---

## 快速开始（单账号）

### 第一步：配置账号密码

进入仓库页面: **Settings** → **Secrets and variables** → **Actions** → **New repository secret**

添加以下 secrets（⚠️ 不要提交到代码里）:

| Secret 名称 | 说明 | 示例 |
|------------|------|------|
| SWU_USERNAME | 校园网账号 | 2021xxxxxx |
| SWU_PASSWORD | 校园网密码 | your_password |

### 第二步：配置邮件通知（可选）

如果需要签到异常时收到邮件通知，继续添加以下配置：

| Secret 名称 | 说明 | 示例 |
|------------|------|------|
| MAIL_SERVER | SMTP 服务器地址 | smtp.gmail.com / smtp.qq.com |
| MAIL_PORT | SMTP 端口 | 587 (TLS) 或 465 (SSL) |
| MAIL_USERNAME | 发件邮箱账号 | your_email@gmail.com |
| MAIL_PASSWORD | 邮箱授权码（不是登录密码） | xxxx xxxx xxxx xxxx |
| NOTIFY_EMAIL | 接收通知的邮箱 | your_email@qq.com |

---

## 多账号配置

### 添加第二个账号

#### 步骤 1：编辑 workflow 文件

打开 `.github/workflows/checkin.yml`，找到第 19-29 行：

```yaml
matrix:
  account:
    - name: "账号1"
      username_secret: SWU_USERNAME
      password_secret: SWU_PASSWORD
    # 如需添加更多账号，取消下面的注释并配置对应的 Secrets
    # - name: "账号2"
    #   username_secret: SWU_USERNAME_2
    #   password_secret: SWU_PASSWORD_2
```

**取消注释并修改账号名称**：

```yaml
matrix:
  account:
    - name: "张三"
      username_secret: SWU_USERNAME
      password_secret: SWU_PASSWORD
    - name: "李四"
      username_secret: SWU_USERNAME_2
      password_secret: SWU_PASSWORD_2
```

#### 步骤 2：添加第二个账号的 Secrets

在 GitHub Secrets 中添加：

| Secret 名称 | 说明 |
|------------|------|
| SWU_USERNAME_2 | 第二个账号 |
| SWU_PASSWORD_2 | 第二个密码 |

### 添加更多账号

继续在 `matrix.account` 数组中添加：

```yaml
matrix:
  account:
    - name: "张三"
      username_secret: SWU_USERNAME
      password_secret: SWU_PASSWORD
    - name: "李四"
      username_secret: SWU_USERNAME_2
      password_secret: SWU_PASSWORD_2
    - name: "王五"
      username_secret: SWU_USERNAME_3
      password_secret: SWU_PASSWORD_3
```

对应添加 Secrets：`SWU_USERNAME_3`、`SWU_PASSWORD_3`

### 多账号特性

- ✅ **并行执行**: 所有账号同时签到，速度快
- ✅ **互不干扰**: 一个账号失败不影响其他账号
- ✅ **独立日志**: 每个账号有独立的执行日志
- ✅ **分别通知**: 每个账号异常时分别发送邮件

---

## 邮件通知规则

### 正常情况（不发邮件）
- ✅ `[1]` 签到成功
- ✅ `[2]` 已签到
- ℹ️ `[5]` 请假期间跳过签到

### 异常情况（自动发邮件）
- ⚠️ `[0]` 今日暂无签到任务（会重试，耗尽后通知）
- ❌ `[3]` 登录失败（账号密码错误）
- ❌ `[4]` 网络错误或数据异常
- ❌ `[6]` 未能找到通过位置验证的坐标，未提交签到

邮件包含账号名称、状态码、详细原因和处理建议。

---

## 常见邮箱配置

### QQ 邮箱
```
MAIL_SERVER: smtp.qq.com
MAIL_PORT: 587
MAIL_USERNAME: your_qq@qq.com
MAIL_PASSWORD: 授权码（在 QQ 邮箱设置 → 账户 → 开启 SMTP 服务获取）
```

### Gmail
```
MAIL_SERVER: smtp.gmail.com
MAIL_PORT: 587
MAIL_USERNAME: your_email@gmail.com
MAIL_PASSWORD: 应用专用密码（在 Google 账户安全设置中生成）
```

### 163 邮箱
```
MAIL_SERVER: smtp.163.com
MAIL_PORT: 465
MAIL_USERNAME: your_email@163.com
MAIL_PASSWORD: 授权码（在邮箱设置 → POP3/SMTP/IMAP 中开启）
```

### Outlook
```
MAIL_SERVER: smtp-mail.outlook.com
MAIL_PORT: 587
MAIL_USERNAME: your_email@outlook.com
MAIL_PASSWORD: 邮箱密码或应用密码
```

---

## 使用说明

### 自动运行
配置完 Secrets 后，Actions 会在每天北京时间 21:15 和 21:45 自动执行。

⚠️ **注意：GitHub Actions 定时任务存在严重延迟问题**
- 实际执行时间可能晚于设定时间数分钟、数十分钟，甚至数小时
- 免费账户在高峰期延迟尤其严重，可能完全错过签到时间窗口
- 第二次执行（21:45）可作为第一次延迟的补偿，但仍不能保证准时
- 如果多次因延迟错过签到，建议改用云服务器或本地定时任务

### 手动触发
1. 进入仓库 **Actions** 页面
2. 选择 **自动签到** workflow
3. 点击 **Run workflow** → **Run workflow**

### 查看日志

**Actions** → 选择运行记录 → 展开对应账号 → 查看详细日志

多账号时日志结构：
```
签到 - 账号1
  ✅ 签到成功
签到 - 账号2
  ✅ 签到成功
```

---

## 日志示例

### 单账号成功签到
```
=========================================
开始执行签到任务
账号名称: 账号1
时间: 2024-01-15 21:00:15
账号: 2021****23
=========================================

[1] 签到成功

✅ 签到正常完成
```

### 瞬时失败后自动重试成功
```
第 1/3 次失败（登录失败），8 秒后重试
第 2/3 次失败（网络错误或数据异常），16 秒后重试
[1] 签到成功

✅ 签到正常完成
```

### 多账号执行
```
[签到 - 张三]
=========================================
开始执行签到任务
账号名称: 张三
账号: 2021****23
=========================================
✅ 签到成功

[签到 - 李四]
=========================================
开始执行签到任务
账号名称: 李四
账号: 2022****56
=========================================
✅ 签到成功
```

---

## 修改执行时间

编辑 `.github/workflows/checkin.yml`:

```yaml
schedule:
  # cron 格式: 分 时 日 月 周
  # 北京时间 = UTC + 8
  # ⚠️ GitHub Actions 定时任务存在严重延迟问题，实际执行时间可能晚数小时
  - cron: '15 13 * * *'  # 北京时间 21:15（实际执行时间不可控）
  - cron: '45 13 * * *'  # 北京时间 21:45（实际执行时间不可控）
```

常用时间：
- 每天 21:15: `15 13 * * *`
- 每天 21:45: `45 13 * * *`
- 每天 22:15: `15 14 * * *`

---

## 安全说明

✅ **安全实践**:
- 所有敏感信息存储在 GitHub Secrets，加密存储
- Secrets 不会出现在日志中
- 日志中账号显示为脱敏格式（如 `2021****23`）
- 代码仓库中不包含任何凭证

⚠️ **注意事项**:
- 不要在公开 Issue/PR 中提及凭证
- 定期更新密码和授权码
- 如果仓库变为公开，重新检查 Secrets 配置

---

## 故障排查

### Secret 未配置
**现象**: 日志显示 `⚠️ 账号未配置`
**解决**: 检查 Secret 名称是否与 workflow 中的配置一致

### 签到失败（状态码 3）
**原因**: 账号或密码错误
**解决**:
1. 检查对应的 Secret 是否正确
2. 确认账号未被锁定或冻结
3. 尝试在浏览器手动登录验证

### 网络错误（状态码 4）
**原因**: 网络超时或学校系统维护
**解决**:
1. 查看 Actions 日志中的具体错误信息
2. 等待下次自动重试
3. 检查学校系统是否正常

### 多账号部分失败
**现象**: 一个账号成功，另一个失败
**原因**: 多账号使用 `fail-fast: false`，互不影响
**解决**: 分别查看每个账号的日志，单独处理

---

## 禁用自动签到

### 方法一：官方 Disable workflow
**Actions** → **自动签到** → **Disable workflow**

GitHub 官方禁用后，定时任务和手动触发都会停止。需要恢复时再 **Enable workflow**。

### 方法二：永久删除
删除文件: `.github/workflows/checkin.yml`
