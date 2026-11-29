import subprocess, time

def https_code():
    r = subprocess.run(["curl", "-s", "-o", "/dev/null", "-w", "%{http_code}", "--max-time", "20",
                        "https://francophare.com/"], capture_output=True, text=True)
    return r.stdout.strip()

for i in range(36):
    code = https_code()
    print(f"essai {i+1}: HTTPS {code}", flush=True)
    if code == "200":
        print("TERMINE: https://francophare.com repond en HTTPS", flush=True)
        break
    time.sleep(300)
else:
    print("TERMINE: certificat toujours en attente apres ~3 h", flush=True)
