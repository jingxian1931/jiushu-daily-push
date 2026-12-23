#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""推送幂等标记：用仓库 data/sent/<kind>-<mmdd>.done 记录当天已推送。

设计目的：
- 外部常开定时器（准点 workflow_dispatch）先到先推并落标记；
- GitHub Actions 免费版 schedule 延迟到达时检测到标记即跳过，不重复打扰；
- 若外部定时器故障，旧 schedule 因无标记自动兜底推送。
- 按 (kind, mmdd) 分文件，避免三类并发写冲突；任何 API 异常都降级为「不阻断推送」。
"""
import base64
import json
import os
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

import requests

try:
    from zoneinfo import ZoneInfo
    TZ = ZoneInfo("Asia/Shanghai")
except Exception:
    TZ = timezone(timedelta(hours=8), "UTC+8")

DEFAULT_REPO = "jingxian1931/jiushu-daily-push"
API = "https://api.github.com/repos/{repo}/contents/{path}"


def _ctx():
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    repo = os.environ.get("GITHUB_REPOSITORY", DEFAULT_REPO).strip() or DEFAULT_REPO
    return token, repo


def _flag_path(kind, mmdd):
    return "data/sent/{}-{}.done".format(kind, mmdd)


def _headers(token):
    return {
        "Authorization": "Bearer {}".format(token),
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "jiushu-push-idempotency",
    }


def already_sent(kind, mmdd):
    if os.environ.get("FORCE_SEND", "").strip() == "1":
        return False
    token, repo = _ctx()
    if not token:
        return False
    url = API.format(repo=repo, path=quote(_flag_path(kind, mmdd), safe="/"))
    try:
        r = requests.get(url, headers=_headers(token), timeout=15)
        if r.status_code == 200:
            return True
        if r.status_code == 404:
            return False
        print("[{}] 幂等检查异常 HTTP {}，按未推送继续".format(
            datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S"), r.status_code), flush=True)
    except Exception as exc:
        print("[{}] 幂等检查异常 {}，按未推送继续".format(
            datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S"), exc), flush=True)
    return False


def mark_sent(kind, mmdd, note=""):
    token, repo = _ctx()
    if not token:
        return
    path = _flag_path(kind, mmdd)
    url = API.format(repo=repo, path=quote(path, safe="/"))
    content = json.dumps({
        "kind": kind,
        "mmdd": mmdd,
        "sent_at": datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S %z"),
        "source": os.environ.get("GITHUB_EVENT_NAME", "unknown"),
        "note": note,
    }, ensure_ascii=False)
    payload = {
        "message": "mark sent {} {}".format(kind, mmdd),
        "content": base64.b64encode(content.encode("utf-8")).decode("ascii"),
    }
    try:
        r = requests.put(url, headers=_headers(token), json=payload, timeout=15)
        if r.status_code in (201, 200):
            return
        if r.status_code == 422:
            print("[{}] 标记已存在 {}，跳过写入".format(
                datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S"), path), flush=True)
            return
        print("[{}] 写标记失败 HTTP {}（不影响本次已送达）".format(
            datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S"), r.status_code), flush=True)
    except Exception as exc:
        print("[{}] 写标记异常 {}（不影响本次已送达）".format(
            datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S"), exc), flush=True)
