# scripts/inspect_schemas.py
import json
from collections import Counter
from pathlib import Path
import httpx

TMS_BASE = "https://d2fx6o52qv8n2b.cloudfront.net"
# Reads TMS_API_KEY from .env if set, else uses your created sandbox key
API_KEY = "tms_bac4e154676c32f5ea84e53349af49a11c40"
env_path = Path(".env")
if env_path.exists():
    for line in env_path.read_text(encoding="utf-8").splitlines():
        if line.startswith("TMS_API_KEY=") and "replace" not in line:
            API_KEY = line.split("=", 1)[1].strip()

headers = {"Authorization": f"Bearer {API_KEY}"}

print("=== 1. LIVE TMS RESPONSE SHAPES ===")
with httpx.Client(base_url=TMS_BASE, headers=headers, timeout=15.0) as client:
    r = client.get("/v1/ndr", params={"status": "open", "page": 1, "per_page": 2})
    print("GET /v1/ndr ->", r.status_code)
    ndr_body = r.json()
    print(json.dumps(ndr_body, indent=2)[:1500])

    # Extract first AWB dynamically
    items = ndr_body.get("items") or ndr_body.get("data") or ndr_body.get("ndrs") or []
    if items:
        awb = items[0]["awb"]
        r2 = client.get(f"/v1/shipments/{awb}")
        print(f"\nGET /v1/shipments/{awb} ->", r2.status_code)
        print(json.dumps(r2.json(), indent=2)[:1200])

    for pin in ["560038", "999999"]:
        rp = client.get(f"/v1/pincodes/{pin}")
        print(f"\nGET /v1/pincodes/{pin} ->", rp.status_code, rp.text[:300])

print("\n=== 2. DATASET DISTRIBUTIONS (UTF-8) ===")
ndrs = [
    json.loads(line)
    for line in Path("data/pilot_pack/ndr_events.jsonl").read_text(encoding="utf-8").splitlines()
    if line.strip()
]
print("NDR reason_codes:", Counter(x.get("reason_code") for x in ndrs))
print("NDR brands:", Counter(x.get("brand") for x in ndrs))
print("NDR payment_modes:", Counter(x.get("payment_mode") for x in ndrs))
print("NDR preferred_languages:", Counter(x.get("customer", {}).get("preferred_language") for x in ndrs))

convos = [
    json.loads(line)
    for line in Path("data/pilot_pack/sample_conversations.jsonl").read_text(encoding="utf-8").splitlines()
    if line.strip()
]
print("\nConvo reason_codes:", Counter(x.get("reason_code") for x in convos))
print("Convo languages:", Counter(x.get("language") for x in convos))
print("Convo gold actions:", Counter(x.get("gold", {}).get("action") for x in convos))

# Print 1 example of every distinct gold action
seen = set()
print("\n=== 3. ONE SAMPLE PER GOLD ACTION ===")
for c in convos:
    act = c.get("gold", {}).get("action")
    if act not in seen:
        seen.add(act)
        print(f"\n[{act}] {json.dumps(c, ensure_ascii=False)}")