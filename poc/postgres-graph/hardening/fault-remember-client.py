#!/usr/bin/env python3
"""Send one real remember request from inside the isolated PoC network."""

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from uuid import uuid4


BASE = "http://127.0.0.1:28000"


def login():
    body = urllib.parse.urlencode({"username": os.environ["DEFAULT_USER_EMAIL"],
                                   "password": os.environ["DEFAULT_USER_PASSWORD"]}).encode()
    request = urllib.request.Request(BASE + "/api/v1/auth/login", data=body,
                                     headers={"Content-Type": "application/x-www-form-urlencoded"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)["access_token"]


def send(dataset_id, marker):
    token = login()
    boundary = "pggraph-fault-" + uuid4().hex
    fields = {"datasetId": dataset_id, "raw_data": marker + ": project color is amber.",
              "self_improvement": "false", "run_in_background": "false"}
    body = b"".join(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()
                    for key, value in fields.items()) + f"--{boundary}--\r\n".encode()
    request = urllib.request.Request(BASE + "/api/v1/remember", data=body, method="POST",
                                     headers={"Authorization": f"Bearer {token}",
                                              "Content-Type": f"multipart/form-data; boundary={boundary}"})
    try:
        with urllib.request.urlopen(request, timeout=240) as response:
            result = json.load(response)
            print(json.dumps({"http_status": response.status, "remember_status": result.get("status"),
                              "dataset_id": result.get("dataset_id")}))
    except urllib.error.HTTPError as error:
        error.read()
        print(json.dumps({"http_status": error.code}))
    except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
        print(json.dumps({"transport_error": type(error).__name__}))


if __name__ == "__main__":
    send(sys.argv[1], sys.argv[2])
