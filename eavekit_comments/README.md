# 评论 comments

## 做什么

访客在网站上看评论、发评论、撤回自己的，不用注册；站长审核、回复、封禁来源。

- 默认全部先审后发。改成 `trust` 后，留过同一个邮箱、来自同一个地址、又通过过的人直接公开。
- 自动判垃圾：打开页面太快就发、链接太多、内容重复、填了藏起来的框。判成垃圾也只对访客说“待审”。
- 有人回复并公开 5 分钟后，发信告诉被回复的人，每封都带退订链接。
- 邮箱加密存，一年没有新回复就清掉；IP 只存指纹，到期清掉。
- 能把 Twikoo 导出的评论搬过来。

不做的：点赞、置顶、上传图片。

## 安装和开关

需要协议 0.1，数据库用 SQLite 或 PostgreSQL 都行，不用参数。

```python
kit = Kit(Site(), [Comments(), ...])
```

`comments_sites` 要填上，不然谁也发不了评论。网站和接口不在同一个域名时，站点要自己放行跨域请求。只想暂停，把 `comments` 改成 `off`，不用重启。

`comments` 改成 `trust` 是放宽，建议站点在改之前重新验证身份。

导入 Twikoo 的命令加到站点自己的命令行里，先只列清单，看过再加 `--go`：

```python
from eavekit_comments import commands
commands.add(parser.add_subparsers(), kit_of=lambda args: kit)
```

不要它：从清单里去掉，重启。网站上的评论框要先关掉，不然会显示连不上。

## 依赖

站点要给的能力：`people`，新评论通知有 `comments:manage` 的人。还要这两个，由站点或别的插件提供：

| 能力 | 要有的函数 |
|---|---|
| `vault` | `seal(用途, 文字)` 封起来，`open(用途, 密文)` 打开，打不开抛 `ValueError`，`tag(用途, 值)` 算不能反查的指纹，最长 32 个字符 |
| `safety` | `limiter(几次, 几秒)` 返回带 `hit(谁)` 的计数器，超了返回假；`banned(db, 谁)`；`strike(db, 谁, 原因)` 记一次可疑；`ban(db, 谁, 原因, 操作的人)` 返回 `{"id": …}` |

“谁”是访客 IP 的指纹，由 `host.client_ip` 算出来，所以站点的 `client_ip` 要能防伪造。

有就用的：能力 `mail`，有它才发回复通知，邮件插件就有。没填 `comments_api` 时给不出退订链接，也不发。

往 `menu.badge` 放了待审的条数，站点可以显示在菜单上。

## 设置

| 键 | 名字 | 默认 | 说明 |
|---|---|---|---|
| `comments` | 评论开关 | `review` | `off` 关闭，`review` 全部先审后发，`trust` 通过过的人直接发。写成别的都当关掉 |
| `comments_sites` | 网站地址 | 空 | 只收从这些网站发来的评论，逗号隔开，第一个用来拼文章链接 |
| `comments_page` | 审核页的地址 | 空 | 放在新评论的通知里 |
| `comments_api` | 接口的公开地址 | 空 | 退订链接用，后面不带斜杠 |
| `comments_owner` | 站长回复时的名字 | 站长 | 访客不能用这个昵称 |
| `comments_reserved` | 另外不许用的昵称 | 空 | 逗号隔开 |
| `comments_page_size` | 一页几条 | 20 | 1 到 100 |
| `comments_min_stay` | 最少停留几秒 | 3 | 打开页面不到这么久就发的，当成垃圾 |
| `comments_per_visitor` | 一个访客最多发几条 | 5 | 在 `comments_window` 这段时间里 |
| `comments_per_site` | 全站最多收几条 | 30 | 在 `comments_window` 这段时间里 |
| `comments_window` | 一段时间是几秒 | 600 | |
| `comments_trash_days` | 删掉的留几天 | 7 | |
| `comments_tag_days` | IP 指纹留几天 | 30 | |

## 权限

| 键 | 能做什么 | 建议给谁 |
|---|---|---|
| `comments:manage` | 审核和回复评论，收新评论的通知 | 站长 |

## 接口

| 接口 | 谁能调 | 做什么 |
|---|---|---|
| `GET /v1/comments` | 公开，只给已公开的 | 一篇文章的评论，一页一页给，带发评论要用的 `token` |
| `POST /v1/counts` | 公开，只从网站来 | 一批文章各有几条评论 |
| `POST /v1/comments` | 公开，只从网站来 | 发表评论，返回撤回要用的 `key` |
| `POST /v1/comments/{cid}/delete` | 公开，凭发表时拿到的 `key` | 撤回自己的评论 |
| `GET /v1/unsubscribe/{cid}/{sign}` | 公开，邮件里的链接 | 退订页，只有一个按钮 |
| `POST /v1/unsubscribe/{cid}/{sign}` | 公开，凭邮件里的签名 | 退订，并删掉留的邮箱 |
| `GET /admin/comments` | `comments:manage` | 按状态列评论，带各状态的条数 |
| `POST /admin/comments/{cid}/state` | `comments:manage` | 改状态：公开、隐藏、垃圾、删除、恢复 |
| `POST /admin/comments/{cid}/reply` | `comments:manage` | 以站长身份回复，待审的会一起公开 |
| `POST /admin/comments/{cid}/ban` | `comments:manage` | 封禁这条评论的来源 |

## 数据表

| 表 | 存什么 | 有没有个人信息 |
|---|---|---|
| `comments` | 评论 | 有，昵称、网址、正文；邮箱加密，IP 只存指纹，到期清掉 |

## 停用和移除

评论都留在表里，重新装上就回来。停用期间不清理到期的 IP 指纹和删掉的评论，装回来后第一次清理会补上。

不再要了，先备份，再删 `comments` 表。操作记录里没有正文和邮箱。

## 升级记录

### 0.1.0

第一版，没有升级步骤。原来就有 `comments` 表的站点直接接着用，`vault` 的钥匙没换就能读出访客的邮箱。
