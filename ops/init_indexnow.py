"""Create the public verification file once, outside the application checkout."""
import secrets
from pathlib import Path


def main():
    directory = Path("/var/lib/novateh/indexnow")
    directory.mkdir(mode=0o755, parents=True, exist_ok=True)
    if list(directory.glob("*.txt")):
        raise SystemExit("Existing proof found; not rotating")
    token = secrets.token_hex(16)
    with (directory / f"{token}.txt").open("x", encoding="ascii") as output:
        output.write(token)


if __name__ == "__main__":
    main()
