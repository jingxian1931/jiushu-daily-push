#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""小说全文云端提醒：Server酱（主，微信服务号）+ PushPlus（可选）。

- 周一三五 21:14 触发，提醒开群发发表当天小说正文（发表时间按排期表 19:34）。
- 封面走 jsDelivr CDN，内嵌正文。
- 密钥走环境变量 / GitHub Secrets，不写入代码。
"""
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

import requests

import idempotency

KIND = "full"

BASE_DIR = Path(__file__).resolve().parent.parent
try:
    from zoneinfo import ZoneInfo
    TZ = ZoneInfo("Asia/Shanghai")
except Exception:
    TZ = timezone(timedelta(hours=8), "UTC+8")

SERVERCHAN_API = "https://sctapi.ftqq.com/{key}.send"
PUSHPLUS_API = "http://www.pushplus.plus/send"
DEFAULT_REPO = "jingxian1931/jiushu-daily-push"


def log(msg):
    print("[{}] {}".format(datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S"), msg), flush=True)


def load_content():
    with open(BASE_DIR / "data" / "full_article_content.json", "r", encoding="utf-8") as f:
        return json.load(f)


def pick_today(content, mmdd):
    for day in content["days"]:
        if day["mmdd"] == mmdd:
            return day
    return None


def get_image_url(item):
    repo = os.environ.get("GITHUB_REPOSITORY", DEFAULT_REPO).strip() or DEFAULT_REPO
    return "https://cdn.jsdelivr.net/gh/{}@main/images/{}".format(repo, quote(item["cover"]))


def get_moments_url(item):
    """朋友圈配图公网地址（封面+配文合成竖图）。"""
    repo = os.environ.get("GITHUB_REPOSITORY", DEFAULT_REPO).strip() or DEFAULT_REPO
    return "https://cdn.jsdelivr.net/gh/{}@main/images/{}".format(repo, quote(item["moments_image"]))


def task_body(item, content):
    return [
        "## 今日小说正文 · 待发表",
        "",
        "**{} {} · 19:34 发表**".format(item["date"], item["weekday"]),
        "",
        "![小说封面]({})".format(get_image_url(item)),
        "",
        "草稿已在公众号草稿箱写好，按题目取稿，不用现做图、不复制正文。",
        "",
        "**今天要发的小说正文**",
        "```\n{}\n```".format(item["title"]),
        "",
        "**发布 6 步**",
        "1. 电脑打开 mp.weixin.qq.com → 内容与互动 → 草稿箱 → 按上面题目找到这篇（带「上篇/下篇」角标）",
        "2. 打开确认封面（封面文件：{}，右上角带上下篇角标，别用错）".format(item.get("cover", "见排期表")),
        "3. 底部勾「声明原创」→ 作者「谢经娴」→ 转载「禁止转载」",
        "4. 添加到合集《九数档案的声音·坍缩》← 这是已认证的正文合集，不带「概要」二字，加入才同步小程序",
        "5. 点「发表」，弹窗里把「群发通知」开成绿色 ← 占当日 1 次群发名额，会推给粉丝，别关",
        "6. 发表后 → 右上「…」→「分享到朋友圈」→ 粘贴下面配文 → 发表",
        "",
        "**原创只能发布前勾，发完补不了；合集别选带「概要」的。**",
        "",
        "**朋友圈配文（复制这段）**",
        "```\n{}\n```".format(item["moments_text"]),
    ]


def send_serverchan(key, item, content):
    payload = {
        "title": "待发表 · 小说正文 {} · {}".format(item["mmdd"], item["title"]),
        "desp": "\n".join(task_body(item, content)),
    }
    r = requests.post(SERVERCHAN_API.format(key=key), data=payload, timeout=30)
    r.raise_for_status()
    result = r.json()
    if result.get("code") != 0:
        raise RuntimeError("Server酱返回: {}".format(result))
    log("Server酱（微信）已送达")


def send_pushplus(token, item, content):
    payload = {
        "token": token,
        "title": "待发表 · 小说正文 {} · {}".format(item["mmdd"], item["title"]),
        "content": "\n".join(task_body(item, content)),
        "template": "markdown",
    }
    r = requests.post(PUSHPLUS_API, json=payload, timeout=30)
    r.raise_for_status()
    result = r.json()
    if result.get("code") != 200:
        raise RuntimeError("PushPlus返回: {}".format(result))
    log("PushPlus（微信）已送达")


def resolve_mmdd():
    """GitHub Actions 免费版 cron 常延迟 4-7 小时；若跨过北京时间午夜才实际运行，
    提醒归属仍是前一晚的计划日，回退一天以免被误判为「无排期」静默丢弃。"""
    explicit = os.environ.get("TARGET_DATE", "").strip()
    if explicit:
        return explicit
    now = datetime.now(TZ)
    if os.environ.get("GITHUB_EVENT_NAME", "").strip() == "schedule" and now.hour < 8:
        now -= timedelta(days=1)
    return now.strftime("%m-%d")


def main():
    mmdd = resolve_mmdd()
    content = load_content()
    item = pick_today(content, mmdd)
    if item is None:
        log("{} 无小说正文排期，静默退出".format(mmdd))
        return

    sckey = os.environ.get("SERVERCHAN_KEY", "").strip()
    pptoken = os.environ.get("PUSHPLUS_TOKEN", "").strip()
    if not (sckey or pptoken):
        log("未配置 SERVERCHAN_KEY / PUSHPLUS_TOKEN，无法推送")
        sys.exit(1)

    if idempotency.already_sent(KIND, mmdd):
        log("{} {} 已推送过，跳过（防重复）".format(KIND, mmdd))
        return
    log("命中 {} · {} · {}".format(mmdd, item["weekday"], item["title"]))
    success = 0
    if sckey:
        try:
            send_serverchan(sckey, item, content)
            success += 1
        except Exception as exc:
            log("Server酱通道失败: {}".format(exc))
    if pptoken:
        try:
            send_pushplus(pptoken, item, content)
            success += 1
        except Exception as exc:
            log("PushPlus通道失败: {}".format(exc))

    if success == 0:
        log("全部通道失败，任务标记失败")
        sys.exit(1)
    log("推送完成，成功通道数: {}".format(success))
    idempotency.mark_sent(KIND, mmdd, item["title"])


if __name__ == "__main__":
    main()
