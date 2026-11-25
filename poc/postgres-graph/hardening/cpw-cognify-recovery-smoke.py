#!/usr/bin/env python3
"""Reconcile a failed staging remember without replaying its payload.

Run prepare on the real proxy, fail while API 1 points at an unavailable proxy,
then recover after restoring API 1. The commands print only fake fixture IDs.
"""

import argparse
import json
import os
import runpy
import secrets


smoke = runpy.run_path("/tmp/llm-acl-smoke.py")
BASE = smoke["BASE"]
call = smoke["call"]
login = smoke["login"]
remember = smoke["remember"]


def owner(base):
    return login(base, os.environ["DEFAULT_USER_EMAIL"], os.environ["DEFAULT_USER_PASSWORD"])


def read_state(base, token, dataset):
    status, count = call(base, "GET", f"/api/v1/datasets/{dataset}/data/count", token)
    assert status == 200, (status, count)
    status, items = call(base, "GET", f"/api/v1/datasets/{dataset}/data", token)
    assert status == 200 and isinstance(items, list), (status, items)
    status, pipeline = call(base, "GET", f"/api/v1/datasets/status?dataset={dataset}", token)
    assert status == 200, (status, pipeline)
    ids = sorted(item["id"] for item in items)
    assert count["count"] == len(ids), (count, ids)
    return {"count": count["count"], "ids": ids, "status": pipeline.get(dataset)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("phase", choices=("prepare", "fail", "recover"))
    parser.add_argument("--dataset")
    parser.add_argument("--marker")
    parser.add_argument("--data-id")
    args = parser.parse_args()
    if args.phase == "prepare":
        token = owner(BASE[1])
        marker = "CPW_RECOVERY_" + secrets.token_hex(6).upper()
        dataset = smoke["create_dataset"](BASE[1], token, marker.lower())
        assert read_state(BASE[1], token, dataset)["count"] == 0
        print(json.dumps({"phase": "prepare", "dataset": dataset, "marker": marker}))
        return

    assert args.dataset and args.marker
    if args.phase == "fail":
        token = owner(BASE[0])
        before = read_state(BASE[0], token, args.dataset)
        assert before["count"] == 0, before
        status, _ = remember(BASE[0], token, args.dataset,
                             f"{args.marker}: The staging recovery color is ochre.", timeout=45)
        assert status == 409, status
        after = read_state(BASE[0], token, args.dataset)
        assert after["count"] == 1 and after["status"] == "DATASET_PROCESSING_ERRORED", after
        print(json.dumps({"phase": "fail", "http": status, "dataset": args.dataset,
                          "marker": args.marker, **after}))
        return

    assert args.data_id
    token = owner(BASE[1])
    before = read_state(BASE[1], token, args.dataset)
    assert before["count"] == 1 and before["ids"] == [args.data_id], before
    status, result = call(BASE[1], "POST", "/api/v1/cognify", token,
                          {"datasetIds": [args.dataset], "runInBackground": False}, timeout=150)
    assert status == 200, (status, result)
    for base in BASE:
        token = owner(base)
        after = read_state(base, token, args.dataset)
        assert after == {"count": 1, "ids": [args.data_id],
                         "status": "DATASET_PROCESSING_COMPLETED"}, (base, after)
        status, hits = smoke["recall"](base, token, args.marker, [args.dataset])
        assert status == 200 and smoke["has_chunk"](hits, args.dataset, args.marker), (base, status, hits)
    print(json.dumps({"phase": "recover", "http": status, "dataset": args.dataset,
                      "data_id": args.data_id, "count": 1, "status": "DATASET_PROCESSING_COMPLETED",
                      "replicas": 2}))


if __name__ == "__main__":
    main()
