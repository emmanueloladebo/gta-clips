import json
import os
import urllib.request
import urllib.parse

def test():
    # 1. Login. Credentials come from the environment, never from this file.
    password = os.environ.get("ADMIN_PASSWORD")
    if not password:
        raise SystemExit("Set ADMIN_PASSWORD before running this script.")
    username = os.environ.get("ADMIN_USERNAME", "admin")
    data = urllib.parse.urlencode({"username": username, "password": password}).encode()
    req = urllib.request.Request("http://localhost/api/auth/login", data=data, headers={"Content-Type": "application/x-www-form-urlencoded"})
    with urllib.request.urlopen(req) as resp:
        token = json.loads(resp.read().decode())["access_token"]
    print("Auth OK, token obtained.")

    # 2. Trigger instant capture
    req2 = urllib.request.Request("http://localhost/api/streamers/1/capture-now?duration=15", method="POST", headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req2) as resp2:
        print(f"Status Code: {resp2.status}")
        print(f"Response Body: {resp2.read().decode()}")

if __name__ == "__main__":
    test()
