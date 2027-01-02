<img src="docs/banner.svg" width="100%" alt="Comments: read first, then put up">

# Comments

[简体中文](README.md) | English

[![Version](https://img.shields.io/github/v/release/eavekit/eavekit-plugin-comments?label=Version)](https://github.com/eavekit/eavekit-plugin-comments/releases/latest)
[![Tests](https://img.shields.io/github/actions/workflow/status/eavekit/eavekit-plugin-comments/check.yml?event=pull_request&label=Tests)](https://github.com/eavekit/eavekit-plugin-comments/actions/workflows/check.yml)
[![Framework](https://img.shields.io/badge/dynamic/regex?url=https%3A%2F%2Fraw.githubusercontent.com%2Feavekit%2Feavekit-plugin-comments%2Fmain%2Fpyproject.toml&search=eavekit%3E%3D%28%5B0-9.%5D%2B%29&replace=%E2%89%A5%20$1&label=Framework&color=blue)](https://github.com/eavekit/eavekit/releases)
[![Python](https://img.shields.io/python/required-version-toml?tomlFilePath=https%3A%2F%2Fraw.githubusercontent.com%2Feavekit%2Feavekit-plugin-comments%2Fmain%2Fpyproject.toml&label=Python)](https://www.python.org/downloads/)
[![License](https://img.shields.io/github/license/eavekit/eavekit-plugin-comments?label=License)](LICENSE)

Comments for your website, with moderation, replies, bans and visitor login.

## What it does

- By default, every comment is published only after moderation. If you relax this, visitors whose email and IP address both match an earlier approved comment are published directly.
- Recognizes spam automatically: sent too soon after opening the page, too many links, repeated content, or a hidden field filled in. Visitors still only see “Pending” when a comment is treated as spam.
- When moderating, you can search by name, text, post and email, and act on many comments at once.
- With [Visitor Login](https://github.com/eavekit/eavekit-plugin-visitor) installed and enabled, people have to sign in to comment. Their name matches their account, and they can edit and delete their own comments. Edited comments are moderated again. Visitors you trust can skip moderation.
- Up to 3 pinned comments for each post. The owner can edit their own replies, but not visitors' comments.
- Five minutes after a reply is published, the person it answers gets an email. Every email has an unsubscribe link.
- Email addresses are encrypted, and deleted after a year without new replies. Only fingerprints of IP addresses are kept, and they're deleted when they expire.
- Available in Simplified Chinese and English.

It doesn't support likes or uploading images.

## Install and turn on

Requires protocol 0.1 and framework 0.1.32. Supports SQLite, PostgreSQL, MySQL and MariaDB. Creating the plugin takes no arguments.

```bash
pip install vendor/*.whl
```

```python
kit = Kit(Site(), [Comments()])
```

1. Fill in `comments_sites`. No comments are accepted without it.
2. If your website and the API are on different domains, your site has to allow cross-origin requests itself.
3. To require signing in, install and enable Visitor Login, then turn on `comments_login`.
4. For reply notifications, install the Mail plugin, then fill in `comments_api`.

On a site with Plugin Manager, install it from the admin panel and it's ready to use. To add the page yourself:

```js
import comments from 'eavekit-comments-web/page.js'
```

Put `comments(host)` in the `plugins` of `createKit`.

“Comments to moderate” can go in the sidebar, on the home page, in the top bar or in a dialog. Choose the place in your site.

To pause comments, change `comments` to `off`. No restart is needed. Changing it to `trust` relaxes moderation, so we recommend that your site verifies identity again first.

To stop using it, first turn off the comment box on your website, or it will say it can't connect. Then remove the plugin from the list and restart.

### Import from Twikoo

Add the import command to your site's own command line. By default it only lists what it would do. Once you've checked that, add `--go`:

```python
from eavekit_comments import commands
commands.add(parser.add_subparsers(), kit_of=lambda args: kit)
```

## Dependencies

- Install together with: [Safeguards](https://github.com/eavekit/eavekit-plugin-safety) 0.1.x. If your site provides `vault` and `safety` itself, say so in `site.toml`. Otherwise startup fails with an error that shows how to write it:

```toml
[replace]
"eavekit/eavekit-plugin-safety" = "site"
```

- Works better with: [Mail](https://github.com/eavekit/eavekit-plugin-mail).
- Works better with: [Visitor Login](https://github.com/eavekit/eavekit-plugin-visitor).
- Required: the site provides `people`, used to tell those with `comments:manage` about new comments. The site's `client_ip` must be protected against forgery. It also needs two capabilities, from the site or another plugin:

| Capability | Functions needed |
|---|---|
| `vault` | `seal(purpose, text)` encrypts, `open(purpose, sealed)` decrypts and raises `ValueError` if it can't, and `tag(purpose, value)` calculates a fingerprint that can't be reversed, up to 32 characters |
| `safety` | `limiter(count, seconds)` returns a counter with `hit(who)`, which returns false when over the limit; `banned(db, who)` says whether someone is banned; `strike(db, who, reason)` records suspicious behavior; `ban(db, who, reason, actor)` returns `{"id": …}`. `who` is the fingerprint of the visitor's IP address |

- Optional: the `mail` capability from the Mail plugin. Without it, no reply notifications are sent.
- Optional: the `visitor` capability from Visitor Login 0.1.1. If it isn't installed or enabled, people can comment without signing in, but if `comments_login` is on, nobody can comment. With Visitor Login, your site has to allow cross-origin requests with cookies to `/v1/comments`, from your website's addresses only.
- Listens for the event `visitor.purged`: when a visitor deletes their account, their comments are kept, kept without their name or deleted, as they chose. Comments that others replied to leave a placeholder, so other people's replies aren't affected.
- For other plugins: `menu.badge` has the number of comments waiting for moderation. If `comments_login` is on but Visitor Login isn't available, `monitor.checks` reports it.

## Settings

| Key | Name | Default | Description |
|---|---|---|---|
| `comments` | Comments | `review` | `off` turns them off; `review` publishes only after moderation; `trust` lets visitors with an approved comment skip moderation. Any other value counts as off. Visitors set to skip moderation are published directly under both `review` and `trust` |
| `comments_login` | Sign in to comment | Off | Turn it on together with Visitor Login. If it's on and Visitor Login isn't available, nobody can comment |
| `comments_sites` | Website addresses | Empty | Only comments from these websites are accepted. Separate with commas. The first one is used for post links |
| `comments_page` | Moderation page address | Empty | Used in notifications about new comments |
| `comments_api` | Public API address | Empty | Used for unsubscribe links. No slash at the end |
| `comments_owner` | Name for the owner's replies | `站长` (“Owner”) | Visitors can't use this name, even with different capitals or added spaces |
| `comments_reserved` | Reserved names | Empty | Separate with commas |
| `comments_page_size` | Comments per page | 20 | 1 to 100 |
| `comments_min_stay` | Minimum time on page | 3 | In seconds. Comments sent sooner than this after opening the page count as spam. 0 to 600 |
| `comments_per_visitor` | Limit per visitor | 5 | Within the rate limit period, 0 to 1000 |
| `comments_per_site` | Limit for the whole site | 30 | Within the rate limit period, 0 to 10000 |
| `comments_window` | Rate limit period | 600 | In seconds, 1 to 2592000, which is 30 days |
| `comments_trash_days` | Keep deleted comments for | 7 | In days, 0 to 3650 |
| `comments_tag_days` | Keep IP fingerprints for | 30 | In days, 0 to 3650 |

## Permissions

| Key | What it allows | Suggested for |
|---|---|---|
| `comments:manage` | Moderate and reply to comments | The owner |

## API

| Route | Who can call it | What it does |
|---|---|---|
| `GET /v1/comments` | Public. Returns only published comments | Returns a post's comments page by page, and the `token` needed to post one. With Visitor Login, it also returns `login` and the visitor's own pending comments in `waiting`, and each comment has `mine`, `old`, `edited` and `face`. If signing in is required but not available, it returns `away` and `open` is false, and comments can still be read |
| `POST /v1/counts` | Public, only for requests from your website | Returns the number of comments for each of several posts |
| `POST /v1/comments` | Public, only for requests from your website. With Visitor Login, the visitor has to sign in first | Posts a comment and returns the `key` for withdrawing it |
| `POST /v1/comments/{cid}/edit` | A signed-in visitor, only for their own comments | Once edited, it's moderated again. Until it's approved, neither it nor the replies below it are shown |
| `POST /v1/comments/{cid}/delete` | The comment's author, by being signed in or with the `key` returned when posting | Withdraws their own comment |
| `GET /v1/unsubscribe/{cid}/{sign}` | Public, through the link in an email | The unsubscribe page, with just one button |
| `POST /v1/unsubscribe/{cid}/{sign}` | Public, with the signature from the email | Unsubscribes. For comments posted without signing in, the email address is deleted too. For those posted while signed in, the account's notifications are turned off |
| `GET /admin/comments` | `comments:manage` | Lists comments by status, with the number in each. `q` is the search text. Comments posted while signed in also have `who`, the account's details |
| `POST /admin/comments/state` | `comments:manage` | Changes the status of up to 100 comments at once, and returns what each was before |
| `POST /admin/comments/{cid}/state` | `comments:manage` | Changes the status: publish, hide, spam, delete or restore |
| `POST /admin/comments/{cid}/reply` | `comments:manage` | Replies as the owner. A pending comment is published at the same time |
| `POST /admin/comments/{cid}/pin` | `comments:manage` | Pins or unpins it. Pinned comments come first on the first page and don't count towards the page size |
| `POST /admin/comments/{cid}/edit` | `comments:manage` | Edits the owner's own reply. Notifications not yet sent are updated too |
| `POST /admin/comments/{cid}/ban` | `comments:manage` | Bans where the comment came from |

## Tables

| Table | What it stores | Personal data |
|---|---|---|
| `comments` | Comments | Yes: name, web address, text and the visitor's account ID. Email addresses are encrypted, and only fingerprints of IP addresses are kept, which are deleted when they expire |

## Disable and remove

Comments stay in the table after you disable the plugin, and come back when you install it again. Expired IP fingerprints and deleted comments aren't cleaned up while it's disabled. The first cleanup after you install it again catches up.

If you no longer need it, back up first, then drop the `comments` table. The audit log has no comment text or email addresses.

## Upgrade notes

For what changed in each version, how to upgrade and whether you can roll back, see [CHANGELOG.md](CHANGELOG.md) (Chinese).

## Development

```bash
pip install vendor/*.whl
pip install --find-links vendor -e '.[dev]'
pytest && (cd web && node --test)
```

[Testing](https://github.com/eavekit/eavekit/blob/main/docs/en/test-a-plugin.md) · [Releasing](https://github.com/eavekit/eavekit/blob/main/docs/release.md) (Chinese)

## License

[Apache-2.0](LICENSE)
