"""Check an OpenAI-compatible endpoint before a run. The key is never printed.

python check_api.py               list the models (no generation)
python check_api.py --ping MODEL  one short harmless call, prints version and token use
"""
import argparse
import json
import os
import sys
import urllib.error
import urllib.request


def setting(name):
    """Process environment first, then the Windows user environment."""
    if os.environ.get(name):
        return os.environ[name].strip()
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
            return winreg.QueryValueEx(key, name)[0].strip()
    except (ImportError, OSError):
        return ""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):  # never forward the key to another host
        return None


def call(base, key, path, body=None):
    request = urllib.request.Request(
        base + path, data=json.dumps(body).encode() if body else None,
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"})
    try:
        with urllib.request.build_opener(NoRedirect).open(request, timeout=40) as response:
            limits = {k: v for k, v in response.headers.items() if "ratelimit" in k.lower()}
            return json.load(response), limits
    except urllib.error.HTTPError as error:
        text = error.read(500).decode(errors="replace").replace(key, "<key>")
        sys.exit(f"HTTP {error.code} on {path}: {text}")
    except (OSError, ValueError) as error:
        sys.exit(f"Failed on {path}: {type(error).__name__}: {str(error).replace(key, '<key>')}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--ping", metavar="MODEL")
    parser.add_argument("--extra", default="{}", help="JSON with the reasoning switch")
    args = parser.parse_args()
    base, key = setting("LAB_BASE_URL").rstrip("/"), setting("LAB_API_KEY")
    if not base or not key:
        sys.exit("Set LAB_BASE_URL and LAB_API_KEY first.")
    if not base.startswith("https://"):
        sys.exit("LAB_BASE_URL must start with https://")
    if args.ping:
        body = {"model": args.ping, "max_tokens": 64, "temperature": 0,
                "messages": [{"role": "user", "content": "Reply with the word ready."}],
                **json.loads(args.extra)}
        data, limits = call(base, key, "/chat/completions", body)
        message = data["choices"][0]["message"]
        print("returned model:", data.get("model"), "| fingerprint:", data.get("system_fingerprint"))
        print("text:", repr(message.get("content")), "| reasoning text:", bool(message.get("reasoning_content")))
        print("usage:", json.dumps(data.get("usage")))
    else:
        data, limits = call(base, key, "/models")
        for item in data.get("data", []):
            print(item.get("id"))
    print("rate limit headers:", limits or "no_control")


if __name__ == "__main__":
    main()
