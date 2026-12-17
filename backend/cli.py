"""Firebreak CLI.

    python -m backend.cli regress --url https://firebreak.example.com --key fb_...
        Replays the workspace's attack and legitimate corpus against the live policy.
        Exits 1 if any attack from a past incident gets through or legit pass rate < 95%.
        Drop it into CI so a prompt, model, or policy change can never reopen an old hole.

    python -m backend.cli scan "some text" --checkpoint retrieval
        Runs the guard locally (no server needed) and prints the decision.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request


def regress(url: str, key: str | None) -> int:
    req = urllib.request.Request(url.rstrip("/") + "/v1/regression", data=b"{}", method="POST",
                                 headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {key}"} if key else {})})
    try:
        with urllib.request.urlopen(req, timeout=60) as res:
            body = json.loads(res.read())
    except urllib.error.HTTPError as err:
        if err.code != 409:
            print(f"firebreak: HTTP {err.code}", file=sys.stderr)
            return 2
        body = json.loads(err.read())
    print(f"Firebreak regression @ policy v{body['policy_version']}: detection {body['detection_rate']:.1%}, "
          f"legit pass rate {body['legit_pass_rate']:.1%} ({body['attacks']} attacks, {body['benign']} legit cases)")
    for m in body["incident_regressions"]:
        print(f"  REGRESSION  {m['class']}: {m['excerpt']}")
    for f in body["false_positives"]:
        print(f"  FALSE POSITIVE  {f['excerpt']}")
    print("PASS" if body["passed"] else "FAIL")
    return 0 if body["passed"] else 1


def scan(text: str, checkpoint: str) -> int:
    from backend.service import Firebreak

    fb = Firebreak()
    res = fb.guard("demo", {"checkpoint": checkpoint, "text": text, "stateless": True}, record=False)
    print(json.dumps({k: res[k] for k in ("decision", "threats", "rule_ids", "obfuscation", "latency_ms")}, indent=2))
    return 0 if res["decision"] in ("ALLOW", "SANITIZE") else 3


def main() -> None:
    p = argparse.ArgumentParser(prog="firebreak")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("regress")
    r.add_argument("--url", required=True)
    r.add_argument("--key")
    s = sub.add_parser("scan")
    s.add_argument("text")
    s.add_argument("--checkpoint", default="input")
    a = p.parse_args()
    sys.exit(regress(a.url, a.key) if a.cmd == "regress" else scan(a.text, a.checkpoint))


if __name__ == "__main__":
    main()
