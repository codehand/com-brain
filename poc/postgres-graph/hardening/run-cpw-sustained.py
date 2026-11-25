#!/usr/bin/env python3
"""One fresh 10-user/180s Responses run with write reconciliation and profile."""

import argparse
import importlib.util
import json
from pathlib import Path
import subprocess


ROOT = Path(__file__).resolve().parents[1]
DIND = "mcom-pggraph-poc-dind"
API = "mcom-pggraph-poc-cognee-1-1"
DEFAULT_IMAGE = "mcom-pggraph-cpw-responses:1.6.7-local"


def run(*args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--image", default=DEFAULT_IMAGE,
                        help="expected image tag on both staging APIs")
    args = parser.parse_args()
    work = args.work.resolve()
    work.mkdir(mode=0o700, parents=True, exist_ok=False)
    for api in (API, "mcom-pggraph-poc-cognee-2-1"):
        image = subprocess.check_output(("docker", "exec", DIND, "docker", "inspect", "--format",
                                         "{{.Config.Image}}", api), text=True).strip()
        assert image == args.image, (api, image, args.image)
    run("docker", "exec", DIND, "docker", "cp", "/smoke/llm-acl-smoke.py", f"{API}:/tmp/llm-acl-smoke.py")
    run("docker", "exec", DIND, "docker", "cp", "/poc/hardening/api-load.py", f"{API}:/tmp/api-load.py")
    run("docker", "exec", DIND, "docker", "exec", API, "rm", "-f",
        "/tmp/rbac-restore-fixture.json", "/tmp/pggraph-load-users.json")
    run("docker", "exec", DIND, "docker", "exec", "-e", "RBAC_RESTORE_FIXTURE_ONLY=1",
        "-e", "RBAC_RESTORE_FIXTURE_OUT=/tmp/rbac-restore-fixture.json",
        API, "python", "/tmp/llm-acl-smoke.py")
    run("docker", "exec", DIND, "docker", "exec", API, "python", "/tmp/api-load.py", "prepare")
    with (work / "capacity-before.json").open("w") as output:
        run("python3", str(ROOT / "measure-capacity.py"), "before-cpw", stdout=output)

    spec = importlib.util.spec_from_file_location("run_api_load", ROOT / "hardening/run-api-load.py")
    load = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(load)
    writes, report = load.run_phase(work, "10-sustained", "--users", "10", "--layout", "split",
                                    "--sustained", "--seconds", "180")
    (work / "summary.json").write_text(json.dumps({"10-sustained": report}, indent=2))
    phase = json.loads((work / "10-sustained.json").read_text())
    unknown = phase.get("unknown_writes", [])
    with (work / "write-verification.json").open("w") as output:
        verified = subprocess.run(("docker", "exec", "-i", DIND, "docker", "exec", "-i", API,
                                   "python", "/tmp/api-load.py", "verify"),
                                  input=json.dumps({"writes": writes, "unknown_writes": unknown}),
                                  text=True, stdout=output, timeout=420)
    with (work / "profile.json").open("w") as output:
        profile = subprocess.run(("python3", str(ROOT / "hardening/report-remember-profile.py"),
                                  str(work), "--require-coordination"), stdout=output, timeout=30)
    with (work / "capacity-after.json").open("w") as output:
        run("python3", str(ROOT / "measure-capacity.py"), "after-cpw", stdout=output)
    result = {"work": str(work), "passed": report["passed"] and verified.returncode == 0
              and profile.returncode == 0, "writes": len(writes), "unknown": len(unknown),
              "remember_p95_s": report["operations"]["remember"]["p95_s"],
              "verify_exit": verified.returncode, "profile_exit": profile.returncode}
    print(json.dumps(result), flush=True)
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
