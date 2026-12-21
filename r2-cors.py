#!/usr/bin/env python3
"""Reads or sets the CORS rules of the R2 bucket behind dl.slateinside.com,
with the S3 API (stdlib only, SigV4). Keys come from the environment:
R2_ACCOUNT_ID, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY, R2_BUCKET.

    r2-cors.py get
    r2-cors.py set-status     allow GET from status.slateinside.com
"""
import base64
import datetime
import hashlib
import hmac
import os
import sys
import urllib.error
import urllib.request

ACC, KEY, SECRET, BUCKET = (os.environ[k] for k in ("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET"))
HOST = f"{ACC}.r2.cloudflarestorage.com"

CORS = """<?xml version="1.0" encoding="UTF-8"?>
<CORSConfiguration xmlns="http://s3.amazonaws.com/doc/2006-03-01/">
  <CORSRule>
    <AllowedOrigin>https://status.slateinside.com</AllowedOrigin>
    <AllowedOrigin>http://localhost:8765</AllowedOrigin>
    <AllowedMethod>GET</AllowedMethod>
    <AllowedMethod>HEAD</AllowedMethod>
    <AllowedHeader>*</AllowedHeader>
    <MaxAgeSeconds>3600</MaxAgeSeconds>
  </CORSRule>
</CORSConfiguration>"""


def sign(key, msg):
    return hmac.new(key, msg.encode(), hashlib.sha256).digest()


def request(method, body=b""):
    now = datetime.datetime.now(datetime.timezone.utc)
    amz, day = now.strftime("%Y%m%dT%H%M%SZ"), now.strftime("%Y%m%d")
    payload = hashlib.sha256(body).hexdigest()
    headers = {"host": HOST, "x-amz-content-sha256": payload, "x-amz-date": amz}
    if body:
        headers["content-md5"] = base64.b64encode(hashlib.md5(body).digest()).decode()
        headers["content-type"] = "application/xml"
    names = sorted(headers)
    canonical = "\n".join([method, f"/{BUCKET}", "cors=",
                           "".join(f"{h}:{headers[h]}\n" for h in names), ";".join(names), payload])
    scope = f"{day}/auto/s3/aws4_request"
    to_sign = "\n".join(["AWS4-HMAC-SHA256", amz, scope, hashlib.sha256(canonical.encode()).hexdigest()])
    k = sign(sign(sign(sign(("AWS4" + SECRET).encode(), day), "auto"), "s3"), "aws4_request")
    sig = hmac.new(k, to_sign.encode(), hashlib.sha256).hexdigest()
    headers["authorization"] = (f"AWS4-HMAC-SHA256 Credential={KEY}/{scope}, "
                                f"SignedHeaders={';'.join(names)}, Signature={sig}")
    req = urllib.request.Request(f"https://{HOST}/{BUCKET}?cors=", data=body or None, method=method,
                                 headers={k: v for k, v in headers.items() if k != "host"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "get"
    if cmd == "get":
        print(*request("GET"))
    elif cmd == "set-status":
        print(*request("PUT", CORS.encode()))
    else:
        print(__doc__)
