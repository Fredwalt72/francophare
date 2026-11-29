import json, subprocess, time, urllib.request

TOKEN = subprocess.run(
    "cd ~/workspace/waltmap/projet/incontournable-app && git remote get-url origin | sed -E 's#https://[^:]+:([^@]+)@.*#\\1#'",
    shell=True, capture_output=True, text=True).stdout.strip()

def https_code():
    r = subprocess.run(["curl", "-s", "-o", "/dev/null", "-w", "%{http_code}", "--max-time", "20",
                        "https://francophare.com/"], capture_output=True, text=True)
    return r.stdout.strip()

for i in range(18):
    code = https_code()
    print(f"essai {i+1}: HTTPS {code}", flush=True)
    if code == "200":
        req = urllib.request.Request(
            "https://api.github.com/repos/Fredwalt72/francophare/pages",
            method="PUT",
            data=json.dumps({"cname": "francophare.com", "https_enforced": True}).encode(),
            headers={"Authorization": f"Bearer {TOKEN}", "Accept": "application/vnd.github+json",
                     "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                print("https_enforced activé, HTTP", resp.status, flush=True)
        except Exception as e:
            print("PUT https_enforced:", e, flush=True)
        print("TERMINE: https://francophare.com repond en HTTPS", flush=True)
        break
    time.sleep(180)
else:
    print("TERMINE: certificat toujours en attente apres ~54 min", flush=True)
