import argparse

from . import twikoo


def add(jobs, kit_of) -> None:
    """把命令加到站点自己的 argparse 子命令里。kit_of(args) 给出接好的 Kit。"""
    old = jobs.add_parser("import-twikoo", help="导入 Twikoo 导出的评论，先只列清单，看过再加 --go")  # i18n: 命令行
    old.add_argument("file", type=argparse.FileType("r", encoding="utf-8"), help="导出的 JSON，写 - 就从标准输入读")  # i18n: 命令行
    old.add_argument("--go", action="store_true", help="真的导入")  # i18n: 命令行
    old.add_argument("--move", action="append", default=[], metavar="旧地址=新地址", help="文章搬过家的，可以写多次")  # i18n: 命令行
    old.add_argument("--owner-mail", default="", help="你在 Twikoo 里用的邮箱，用来核对哪些是你自己写的")  # i18n: 命令行
    old.set_defaults(run=lambda args: import_twikoo(args, kit_of(args)))


def import_twikoo(args, kit) -> None:
    if any("=" not in m for m in args.move):
        raise SystemExit("--move 要写成 /旧地址/=/新地址/")  # i18n: 命令行
    with kit.host.background() as db:
        try:
            got = twikoo.bring(db, kit.service("vault"), twikoo.load(args.file.read()), moved=dict(m.split("=", 1) for m in args.move), owner_mail=args.owner_mail)
        except ValueError as e:
            raise SystemExit(str(e)) from e
        print("\n".join(got.lines()))
        if args.go and got.new:
            kit.host.audit(db, None, "comment.import", detail=str(got.new))
            db.commit()
            print(f"\n导入了 {got.new} 条。导出文件里有访客的邮箱和 IP，用完请删掉")  # i18n: 命令行
        elif got.new:
            print("\n本次为预览，未写入任何数据。确认无误后请加上 --go")  # i18n: 命令行
