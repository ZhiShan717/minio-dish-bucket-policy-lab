#!/usr/bin/env python3
"""匿名 HTTP 验证 MinIO 菜品公开桶与证件私有桶。

只使用 Python 标准库、不携带任何 Cookie 或签名：
  * dish-images 中两张菜品图必须直接 GET 200，类型 image/jpeg，内容与本地文件逐字节一致；
  * id-cards 中示例文件必须直接 GET 403 AccessDenied，并且响应不能泄露文件内容。
"""

import argparse
import hashlib
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener


ROOT = Path(__file__).resolve().parent.parent
TIMEOUT = 20

PUBLIC_OBJECTS = [
    {
        "bucket": "dish-images",
        "key": "gongbao-chicken.jpg",
        "local": ROOT / "assets" / "dishes" / "gongbao-chicken.jpg",
        "contentType": "image/jpeg",
    },
    {
        "bucket": "dish-images",
        "key": "mapo-tofu.jpg",
        "local": ROOT / "assets" / "dishes" / "mapo-tofu.jpg",
        "contentType": "image/jpeg",
    },
]
PRIVATE_OBJECT = {
    "bucket": "id-cards",
    "key": "sample-id-card.txt",
    "local": ROOT / "assets" / "private" / "sample-id-card.txt",
}
API = os.environ.get("MINIO_URL", "http://127.0.0.1:9000").rstrip("/")


class Lab:
    def __init__(self, base_url):
        self.base_url = base_url
        self.opener = build_opener(ProxyHandler({}))
        self.records = []
        self.checks = []

    def check(self, name, condition, detail=""):
        if not condition:
            self.checks.append({"name": name, "passed": False, "detail": detail})
            print(f"[FAIL] {name}" + (f" :: {detail}" if detail else ""))
            raise AssertionError(name + (f": {detail}" if detail else ""))
        self.checks.append({"name": name, "passed": True, "detail": detail})
        print(f"[PASS] {name}" + (f" :: {detail}" if detail else ""))

    def get(self, group, path, expected):
        url = self.base_url + path
        request = Request(url, method="GET", headers={"User-Agent": "minio-lab-verifier/1.0"})
        try:
            with self.opener.open(request, timeout=TIMEOUT) as response:
                status = response.status
                headers = dict(response.headers.items())
                body = response.read()
        except HTTPError as error:
            status = error.code
            headers = dict(error.headers.items())
            body = error.read()
        except URLError as error:
            raise AssertionError(f"HTTP request failed: GET {url}: {error}") from error
        content_type = headers.get("Content-Type", "")
        record = {
            "seq": len(self.records) + 1,
            "group": group,
            "method": "GET",
            "url": url,
            "status": status,
            "contentType": content_type,
            "contentLength": headers.get("Content-Length"),
            "etag": headers.get("ETag"),
            "lastModified": headers.get("Last-Modified"),
            "responseHeaders": headers,
            "bodyBytes": len(body),
            "bodySha256": hashlib.sha256(body).hexdigest(),
            "at": datetime.now().astimezone().isoformat(timespec="milliseconds"),
        }
        if content_type.startswith("text/") or "xml" in content_type or "json" in content_type:
            record["responseBody"] = body.decode("utf-8", errors="replace")
        self.records.append(record)
        if status != expected:
            raise AssertionError(f"GET {url}: expected HTTP {expected}, got {status}: {record.get('responseBody', body[:500])!r}")
        return record, body


def run(lab):
    _, live = lab.get("health", "/minio/health/live", 200)
    lab.check("MinIO 存活探针 /minio/health/live 返回 HTTP 200", True, "HTTP 200")

    for item in PUBLIC_OBJECTS:
        record, body = lab.get("public-object", f"/{item['bucket']}/{item['key']}", 200)
        local_bytes = item["local"].read_bytes()
        local_sha = hashlib.sha256(local_bytes).hexdigest()
        lab.check(
            f"匿名 GET /{item['bucket']}/{item['key']} 返回 HTTP 200",
            record["status"] == 200,
            f"Content-Type={record['contentType']} Content-Length={record['contentLength']} ETag={record['etag']}",
        )
        lab.check(
            f"{item['key']} 的 Content-Type 是 image/jpeg",
            item["contentType"] in record["contentType"],
            record["contentType"],
        )
        lab.check(
            f"{item['key']} 返回字节与本地原图完全一致（SHA-256）",
            record["bodySha256"] == local_sha and len(body) == len(local_bytes),
            f"sha256={local_sha} bytes={len(body)}",
        )

    list_record, _ = lab.get("public-list", "/dish-images/", 200)
    listing = list_record.get("responseBody", "")
    lab.check(
        "dish-images 的 public 策略允许匿名列出两个菜品对象",
        "<ListBucketResult" in listing
        and "<Key>gongbao-chicken.jpg</Key>" in listing
        and "<Key>mapo-tofu.jpg</Key>" in listing,
        "ListBucketResult 包含 gongbao-chicken.jpg 与 mapo-tofu.jpg",
    )

    private_record, private_body = lab.get(
        "private-object", f"/{PRIVATE_OBJECT['bucket']}/{PRIVATE_OBJECT['key']}", 403
    )
    private_text = private_record.get("responseBody", "")
    local_private = PRIVATE_OBJECT["local"].read_text(encoding="utf-8")
    lab.check(
        "匿名 GET /id-cards/sample-id-card.txt 返回 HTTP 403",
        private_record["status"] == 403,
        f"Content-Type={private_record['contentType']} bodyBytes={private_record['bodyBytes']}",
    )
    lab.check(
        "403 响应是 S3 XML 的 AccessDenied",
        "<Code>AccessDenied</Code>" in private_text
        and "<Message>Access Denied.</Message>" in private_text
        and "<BucketName>id-cards</BucketName>" in private_text
        and "<Key>sample-id-card.txt</Key>" in private_text,
        private_text.replace("\n", " ")[:500],
    )
    lab.check(
        "403 响应没有泄露私有文件内容",
        "DEMO ONLY" not in private_text and local_private not in private_text,
        "响应仅为 S3 错误 XML，不含示例文件正文",
    )
    lab.check(
        "私有桶根路径匿名列出也被拒绝（HTTP 403）",
        lab.get("private-list", "/id-cards/", 403)[0]["status"] == 403,
        "GET /id-cards/ -> HTTP 403",
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True)
    parser.add_argument("--summary")
    args = parser.parse_args()
    started = datetime.now().astimezone().isoformat(timespec="seconds")
    lab = Lab(API)
    result = {
        "task": "MinIO dish-images public / id-cards private",
        "baseUrl": API,
        "startedAt": started,
        "status": "failed",
    }
    exit_code = 1
    try:
        run(lab)
        result["status"] = "passed"
        exit_code = 0
    except Exception as error:  # noqa: BLE001 - preserve evidence on failure
        result["error"] = f"{type(error).__name__}: {error}"
        print(f"[ERROR] {result['error']}", file=sys.stderr)
    finally:
        result["finishedAt"] = datetime.now().astimezone().isoformat(timespec="seconds")
        result["passedChecks"] = sum(1 for check in lab.checks if check["passed"])
        result["failedChecks"] = sum(1 for check in lab.checks if not check["passed"])
        result["checks"] = lab.checks
        result["requests"] = lab.records
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if args.summary:
            summary = [
                f"验证状态：{result['status'].upper()}",
                f"通过断言：{result['passedChecks']}，失败：{result['failedChecks']}",
                f"HTTP 记录：{len(lab.records)} 条",
                f"原始证据：{args.output}",
                f"开始：{started}  结束：{result['finishedAt']}",
            ]
            Path(args.summary).parent.mkdir(parents=True, exist_ok=True)
            Path(args.summary).write_text("\n".join(summary) + "\n", encoding="utf-8")
        print()
        print(f"RESULT: {result['status'].upper()} | passed={result['passedChecks']} failed={result['failedChecks']} requests={len(lab.records)}")
        print(f"EVIDENCE: {args.output}")
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
