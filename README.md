<img src="docs/banner.svg" width="100%" alt="评论：先看过，再挂出来">

# 评论

简体中文 | [English](README.en.md)

[![版本](https://img.shields.io/github/v/release/eavekit/eavekit-plugin-comments?label=%E7%89%88%E6%9C%AC)](https://github.com/eavekit/eavekit-plugin-comments/releases/latest)
[![测试](https://img.shields.io/github/actions/workflow/status/eavekit/eavekit-plugin-comments/check.yml?event=pull_request&label=%E6%B5%8B%E8%AF%95)](https://github.com/eavekit/eavekit-plugin-comments/actions/workflows/check.yml)
[![框架](https://img.shields.io/badge/dynamic/regex?url=https%3A%2F%2Fraw.githubusercontent.com%2Feavekit%2Feavekit-plugin-comments%2Fmain%2Fpyproject.toml&search=eavekit%3E%3D%28%5B0-9.%5D%2B%29&replace=%E2%89%A5%20$1&label=%E6%A1%86%E6%9E%B6&color=blue)](https://github.com/eavekit/eavekit/releases)
[![Python](https://img.shields.io/python/required-version-toml?tomlFilePath=https%3A%2F%2Fraw.githubusercontent.com%2Feavekit%2Feavekit-plugin-comments%2Fmain%2Fpyproject.toml&label=Python)](https://www.python.org/downloads/)
[![许可证](https://img.shields.io/github/license/eavekit/eavekit-plugin-comments?label=%E8%AE%B8%E5%8F%AF%E8%AF%81)](LICENSE)

网站评论，支持审核、回复、封禁和访客登录。

## 做什么

- 默认所有评论审核后公开。放宽后，邮箱和 IP 地址都相同并且曾通过审核的访客直接公开。
- 自动识别垃圾评论：打开页面后过快提交、链接过多、内容重复、填写了隐藏的输入框。识别为垃圾评论时，仍只向访客显示“待审核”。
- 可启用关键词、AI 和外部服务审阅，默认都关闭，人工审核始终保留。审阅结论和理由显示在审核页，人工可以更改；审阅失败或无法判断时转人工审核。
- 审核时可搜索昵称、正文、文章和邮箱，支持批量操作。
- 安装并启用[访客登录](https://github.com/eavekit/eavekit-plugin-visitor)后，需要登录才能评论。昵称与账号一致，访客可以编辑和删除自己的评论，编辑后重新审核；可将信任的访客设为免审核。
- 每篇文章最多置顶 3 条，站长可以编辑自己的回复，不能编辑访客的评论。
- 回复公开 5 分钟后，邮件通知被回复的人，每封邮件都包含退订链接。
- 邮箱加密保存，一年没有新回复时清除；IP 只保存指纹，到期清除。
- 界面支持简体中文和英文。

不支持：点赞、上传图片。

## 安装和开关

需要协议 0.1、框架 0.1.33，支持 SQLite、PostgreSQL、MySQL 和 MariaDB，创建插件时无需参数。

```bash
pip install vendor/*.whl
```

```python
kit = Kit(Site(), [Comments()])
```

1. 填写 `comments_sites`，否则无法接收评论。
2. 网站和接口不在同一个域名时，站点需要自行允许跨域请求。
3. 需要登录后才能评论时，安装并启用访客登录，再启用 `comments_login`。
4. 需要回复通知时，安装邮件插件，再填写 `comments_api`。

安装了插件管理的站点，在后台安装后即可使用。自行接入页面时：

```js
import comments from 'eavekit-comments-web/page.js'
```

将 `comments(host)` 放进 `createKit` 的 `plugins`。

“待审核评论”可放在侧边栏、首页、顶栏和弹窗，位置在站点中调整。

暂停评论：将 `comments` 改为 `off`，无需重启。改为 `trust` 会放宽审核，建议站点在修改前重新验证身份。

停用：先关闭网站上的评论框，否则会显示无法连接；再从清单中移除插件，然后重启。

### 启用审阅

在设置页填写，无需重启。三种方式相互独立，可单独启用：

1. 关键词：填写 `comments_words`，启用 `comments_words_on`。检查正文、昵称和网址，用 `comments_words_to` 选择命中后转人工审核还是标为垃圾评论。
2. AI：选择 `comments_ai_kind`，填写 `comments_ai_url`、`comments_ai_model` 和 `comments_ai_key`，再启用 `comments_ai`。地址可填到接口的开头，例如 `https://api.openai.com/v1`、`https://api.anthropic.com`，也可填完整的接口地址。
3. 外部服务：填写 `comments_hook_url` 和 `comments_hook_key`，再启用 `comments_hook`。接口格式见下面的“审阅接口”。

启用后发表一条测试评论，在审核页查看结论。AI 审阅按两种接口的公开文档编写，尚未连接真实的 AI 服务测试。启用 AI 或外部服务前，请先更新网站的隐私政策。

- 依次检查关键词、AI、外部服务，前一种未通过时不再进行下一种。
- 审阅在评论提交后进行，不影响提交速度。等待期间评论保持待审核，访客看不到审阅方式和理由。
- 审阅通过的评论默认仍需人工审核。启用 `comments_review_publish` 后，已启用的 AI 和外部服务都通过时直接公开。未命中关键词不算通过。
- 自动公开的评论在人工通过之前，不会让该访客在 `trust` 下免审核。
- 超时、出错、超出每日上限、无法识别返回内容时，评论转人工审核。最近三次审阅都失败时，在 `monitor.checks` 中提醒。
- AI 的结论可能有误，也可能受评论内容影响。启用直接公开后，请定期查看已公开的评论。
- 标为垃圾的评论不会自动删除，可在审核页恢复。
- 访客编辑评论后重新审阅。直接公开的免审核访客只检查关键词，不发送给 AI 和外部服务。

发送的内容：

| 方式 | 发给谁 | 发送的内容 |
|---|---|---|
| 关键词 | 不发送 | 在服务器上检查 |
| AI | `comments_ai_url` 填写的服务 | 评论正文、固定的审阅要求、模型名称；密钥放在请求头中 |
| 外部服务 | `comments_hook_url` 填写的服务 | 评论正文、随机编号；时间和签名放在请求头中 |

不发送昵称、邮箱、网址、IP、账号、文章地址和评论编号。正文中由访客自己写下的个人信息会一并发送。服务商如何保存和使用收到的内容，以服务商的政策为准。

### 审阅接口

自行实现外部服务时，接收 `POST` 请求，正文为 JSON：

```json
{"id": "随机编号，每次不同", "text": "评论正文"}
```

请求头 `X-Eavekit-Timestamp` 为秒级时间戳，`X-Eavekit-Signature` 为 `sha256=` 加签名。签名是以 `comments_hook_key` 为密钥，对“时间戳、英文句点、原始正文”依次拼接后计算的 HMAC-SHA256，十六进制小写：

```python
good = "sha256=" + hmac.new(key, stamp.encode() + b"." + body, hashlib.sha256).hexdigest()
ok = hmac.compare_digest(good, signature) and abs(time.time() - int(stamp)) < 300
```

返回状态码 200 和 JSON，`verdict` 为 `pass`（通过）、`hold`（转人工）或 `spam`（垃圾），`reason` 可省略，最多显示 200 个字：

```json
{"verdict": "hold", "reason": "包含联系方式"}
```

### 从 Twikoo 导入

将导入命令加到站点自己的命令行中。默认只列出清单，确认后再添加 `--go`：

```python
from eavekit_comments import commands
commands.add(parser.add_subparsers(), kit_of=lambda args: kit)
```

## 依赖

- 要一起装：[安全防护](https://github.com/eavekit/eavekit-plugin-safety) 0.1.x。站点自行提供 `vault`、`safety` 时，在 `site.toml` 中写明替代，否则启动时报错，报错中有写法：

```toml
[replace]
"eavekit/eavekit-plugin-safety" = "site"
```

- 一起装更好：[邮件](https://github.com/eavekit/eavekit-plugin-mail)。
- 一起装更好：[访客登录](https://github.com/eavekit/eavekit-plugin-visitor)。
- 必需：站点提供 `people`，用于将新评论通知给拥有 `comments:manage` 的人。站点的 `client_ip` 必须能防止伪造。还需要两个能力，由站点或其他插件提供：

| 能力 | 需要的函数 |
|---|---|
| `vault` | `seal(用途, 文字)` 加密，`open(用途, 密文)` 解密，无法解密时抛出 `ValueError`，`tag(用途, 值)` 计算无法反查的指纹，最长 32 个字符 |
| `safety` | `limiter(次数, 秒数)` 返回带 `hit(谁)` 的计数器，超出时返回假；`banned(db, 谁)` 查询是否已封禁；`strike(db, 谁, 原因)` 记录一次可疑行为；`ban(db, 谁, 原因, 操作的人)` 返回 `{"id": …}`。“谁”为访客 IP 的指纹 |

- 可选：能力 `mail`，由邮件插件提供，没有时不发送回复通知。
- 可选：能力 `visitor`，由访客登录插件 0.1.1 提供。未安装或未启用时无需登录即可评论，但启用了 `comments_login` 时所有人都无法评论。启用访客登录时，站点需要允许 `/v1/comments` 接收带 Cookie 的跨域请求，来源只填写网站地址。
- 会连接的外部服务：启用 AI 或外部服务审阅后，连接设置中填写的地址。只支持 HTTPS 和公网地址，不支持跳转和代理服务器。无法连接时评论照常提交，转人工审核。
- 监听事件 `visitor.purged`：访客注销时，按其选择保留评论、移除昵称或全部删除。有其他人回复的评论保留占位，不影响他人的回复。
- 提供给其他插件：在 `menu.badge` 中提供待审核的数量；启用了 `comments_login` 但访客登录不可用时，在 `monitor.checks` 中报告，最近三次审阅都失败时也会报告。

## 设置

| 键 | 名称 | 默认 | 说明 |
|---|---|---|---|
| `comments` | 评论开关 | `review` | `off` 关闭；`review` 全部审核后公开；`trust` 曾通过审核的访客免审核。其他值视为关闭。设为免审核的访客，在 `review` 和 `trust` 下都直接公开 |
| `comments_login` | 登录后才能评论 | 关 | 启用访客登录时一并启用。启用后如果访客登录不可用，所有人都无法评论 |
| `comments_sites` | 网站地址 | 空 | 只接收来自这些网站的评论，多个用逗号分隔；第一个用于生成文章链接 |
| `comments_page` | 审核页地址 | 空 | 用于新评论通知 |
| `comments_api` | 公开接口地址 | 空 | 用于生成退订链接，末尾不带斜杠 |
| `comments_owner` | 站长回复名称 | 站长 | 访客不能使用此昵称，更改大小写或添加空格也不行 |
| `comments_reserved` | 保留昵称 | 空 | 多个用逗号分隔 |
| `comments_page_size` | 每页评论数 | 20 | 1 到 100 |
| `comments_min_stay` | 最短停留时间 | 3 | 单位为秒，打开页面后在此时间内提交的评论视为垃圾评论，0 到 600 |
| `comments_per_visitor` | 单个访客评论上限 | 5 | 在限频周期内的数量，0 到 1000 |
| `comments_per_site` | 全站评论上限 | 30 | 在限频周期内的数量，0 到 10000 |
| `comments_window` | 限频周期 | 600 | 单位为秒，1 到 2592000，最长 30 天 |
| `comments_trash_days` | 已删除评论保留天数 | 7 | 0 到 3650 |
| `comments_tag_days` | IP 指纹保留天数 | 30 | 0 到 3650 |
| `comments_words_on` | 关键词审阅 | 关 | 在服务器上检查新评论的正文、昵称和网址 |
| `comments_words` | 关键词 | 空 | 多个用逗号分隔。不区分大小写和全角半角；英文按整个单词匹配，其他文字忽略中间的空格 |
| `comments_words_to` | 命中关键词后 | `hold` | `hold` 转人工审核；`spam` 标为垃圾评论 |
| `comments_ai` | AI 审阅 | 关 | 启用后将评论正文发送给 AI 服务 |
| `comments_ai_kind` | AI 接口格式 | `openai` | `openai` 为 OpenAI 兼容的 Chat Completions；`anthropic` 为 Anthropic 的 Messages |
| `comments_ai_url` | AI 服务地址 | 空 | 只支持 HTTPS 的公网地址 |
| `comments_ai_model` | AI 模型 | 空 | 服务商文档中的模型名称 |
| `comments_ai_key` | AI 密钥 | 空 | 加密保存，不显示 |
| `comments_hook` | 外部服务审阅 | 关 | 启用后将评论正文发送给审阅接口 |
| `comments_hook_url` | 审阅接口地址 | 空 | 只支持 HTTPS 的公网地址 |
| `comments_hook_key` | 审阅接口签名密钥 | 空 | 与对方保持一致。加密保存，不显示 |
| `comments_review_publish` | 审阅通过后直接公开 | 关 | 关闭时，审阅通过的评论仍需人工审核 |
| `comments_review_timeout` | 审阅等待时间 | 20 | 单位为秒，每个服务最长等待时间，5 到 60 |
| `comments_review_daily` | 每日审阅上限 | 200 | 24 小时内调用 AI 和外部服务的总次数，0 到 10000 |

## 权限

| 键 | 能做什么 | 建议给谁 |
|---|---|---|
| `comments:manage` | 审核和回复评论 | 站长 |

## 接口

| 接口 | 谁能调 | 做什么 |
|---|---|---|
| `GET /v1/comments` | 公开，只返回已公开的评论 | 分页返回一篇文章的评论，以及发表评论需要的 `token`。启用访客登录时另外返回 `login` 和自己待审核的 `waiting`，每条评论增加 `mine`、`old`、`edited`、`face`。需要登录但登录不可用时返回 `away`，`open` 为假，仍可查看评论 |
| `POST /v1/counts` | 公开，只接受来自网站的请求 | 返回多篇文章各自的评论数 |
| `POST /v1/comments` | 公开，只接受来自网站的请求；启用访客登录时需要先登录 | 发表评论，返回撤回时使用的 `key` |
| `POST /v1/comments/{cid}/edit` | 登录的访客，只能编辑自己的评论 | 编辑后重新审核，通过前不显示，其下的回复也不显示 |
| `POST /v1/comments/{cid}/delete` | 评论的作者，凭登录状态或发表时返回的 `key` | 撤回自己的评论 |
| `GET /v1/unsubscribe/{cid}/{sign}` | 公开，通过邮件中的链接访问 | 退订页面，只有一个按钮 |
| `POST /v1/unsubscribe/{cid}/{sign}` | 公开，凭邮件中的签名 | 退订。未登录时发表的评论同时删除邮箱，登录后发表的评论停用账号的通知 |
| `GET /admin/comments` | `comments:manage` | 按状态列出评论，返回各状态的数量和每条评论的审阅结论 `review`。`q` 为搜索内容。登录后发表的评论增加 `who`，为账号资料 |
| `POST /admin/comments/state` | `comments:manage` | 批量修改状态，每次最多 100 条，返回每条原来的状态 |
| `POST /admin/comments/{cid}/state` | `comments:manage` | 修改状态：公开、隐藏、垃圾、删除、恢复 |
| `POST /admin/comments/{cid}/reply` | `comments:manage` | 以站长身份回复，待审核的评论同时公开 |
| `POST /admin/comments/{cid}/pin` | `comments:manage` | 置顶或取消置顶。置顶的评论排在第一页最前面，不计入每页数量 |
| `POST /admin/comments/{cid}/edit` | `comments:manage` | 编辑站长自己的回复，尚未发出的通知同步更新 |
| `POST /admin/comments/{cid}/ban` | `comments:manage` | 封禁该评论的来源 |

## 数据表

| 表 | 存什么 | 有没有个人信息 |
|---|---|---|
| `comments` | 评论 | 有，昵称、网址、正文和访客账号的编号；邮箱加密，IP 只保存指纹，到期清除 |
| `comments_reviews` | 每条评论的审阅结论和理由、调用次数 | 可能有，理由由 AI 或外部服务填写。评论彻底删除后一并删除 |

## 停用和移除

停用后评论保留在数据表中，重新安装后恢复。停用期间不清理到期的 IP 指纹和已删除的评论，重新安装后第一次清理时补上。

不再使用时，先备份，再删除 `comments` 和 `comments_reviews` 表。操作日志中没有正文和邮箱。

## 升级记录

### 0.4.0

各版本的更新内容、升级方法和能否回退，见 [CHANGELOG.md](CHANGELOG.md)。

## 开发

```bash
pip install vendor/*.whl
pip install --find-links vendor -e '.[dev]'
pytest && (cd web && node --test)
```

[测试方法](https://github.com/eavekit/eavekit/blob/main/docs/test-a-plugin.md) · [发版方法](https://github.com/eavekit/eavekit/blob/main/docs/release.md)

## 许可证

[Apache-2.0](LICENSE)
