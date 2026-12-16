# -*- coding: utf-8 -*-
"""Truth-source probe: prove that a SEARCH CALIBER can be permanently false.

Lesson reproduced (R150, self-inflicted in R149):
  I searched settings.json with LOWERCASE 'model' and concluded "no model field".
  The real key is UPPERCASE 'ANTHROPIC_MODEL'.  Hit count 0 -> "does not exist".
  Same family as the RE_GATED case: anchored caliber mismatches the real form,
  hit count becomes 0, and 0 is indistinguishable from "genuinely absent".

Control rule demonstrated here: ANY search used to conclude "absent" MUST carry
a POSITIVE CONTROL against a sibling key known to exist in the same file.

Usage:
  python tmp_truth_source_probe_r150.py --selftest
  python tmp_truth_source_probe_r150.py [target.json]

Output is pure ASCII on purpose (CP936 console kills CJK prints).
Never echoes values; TOKEN/KEY/SECRET-ish keys report presence only.
"""
import json
import os
import sys
import urllib.parse

DEFAULT_TARGET = os.path.expanduser(r"~\.claude\settings.json")
SENSITIVE = ("TOKEN", "KEY", "SECRET", "PASSWORD")


def _host(v):
    try:
        return urllib.parse.urlsplit(v).netloc or "(not-a-url)"
    except Exception:
        return "(parse-error)"


def probe(path):
    """Return a report dict. Values are never included for sensitive keys."""
    raw = open(path, encoding="utf-8").read()
    doc = json.loads(raw)
    env = doc.get("env") or {}
    rep = {
        "bytes": os.path.getsize(path),
        "top_keys": sorted(doc.keys()),
        "env_present": "env" in doc,
        "env_keys": sorted(env.keys()),
        # caliber A: the WRONG one I used in R149 (lowercase exact key)
        "hit_lowercase_model": int("model" in env),
        # caliber B: the RIGHT one (case-insensitive family scan)
        "hit_family_anthropic": sum(1 for k in env if k.upper().startswith("ANTHROPIC_")),
        "hosts": {},
        "present": {},
    }
    for k, v in env.items():
        ku = k.upper()
        if any(s in ku for s in SENSITIVE):
            rep["present"][k] = True
        elif "URL" in ku:
            rep["hosts"][k] = _host(v)
        else:
            rep["hosts"][k] = str(v)
    return rep


def selftest():
    """Positive + negative control. Both directions must hold."""
    sample = {
        "env": {
            "ANTHROPIC_MODEL": "some-model",
            "ANTHROPIC_BASE_URL": "https://example.invalid/anthropic",
            "ANTHROPIC_AUTH_TOKEN": "REDACTED-SENTINEL",
        }
    }
    env = sample["env"]
    # NEGATIVE control: the caliber I used in R149 must MISS (reproduces the defect)
    assert ("model" in env) is False, "lowercase caliber unexpectedly hit"
    # POSITIVE control: the case-insensitive family scan must HIT
    hits = [k for k in env if k.upper().startswith("ANTHROPIC_")]
    assert len(hits) == 1, f"positive control failed, hits={hits}"
    # A caliber that returns 0 on a file that plainly HAS the key is unusable.
    assert env.get("ANTHROPIC_MODEL") == "some-model", "positive control misread value"
    # Redaction check: sensitive sentinel must never be emitted by the probe path
    rep = probe(__file__.replace("_probe_r150.py", "_probe_r150_fixture.json")) \
        if os.path.exists(__file__.replace("_probe_r150.py", "_probe_r150_fixture.json")) else None
    if rep is not None:
        assert "REDACTED-SENTINEL" not in json.dumps(rep), "sensitive value leaked"
    print("[selftest] PASS: negative control (hit=0) + positive control (hit=1) both hold")
    return 0


def main(argv):
    if "--selftest" in argv:
        return selftest()
    path = argv[1] if len(argv) > 1 else DEFAULT_TARGET
    if not os.path.isfile(path):
        print(f"ABSENT: {path}")
        return 2
    rep = probe(path)
    print(f"target      : {path}")
    print(f"bytes       : {rep['bytes']}")
    print(f"top keys    : {rep['top_keys']}")
    print(f"env present : {rep['env_present']}")
    print(f"env keys    : {rep['env_keys']}")
    print(f"caliber A '{'model'}' hits      : {rep['hit_lowercase_model']}   <-- R149 caliber")
    print(f"caliber B 'ANTHROPIC_*' hits    : {rep['hit_family_anthropic']}")
    for k, v in sorted(rep["hosts"].items()):
        print(f"  {k} = {v}")
    for k in sorted(rep["present"]):
        print(f"  {k} = <set>")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
