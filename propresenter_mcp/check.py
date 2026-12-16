"""Quick connection test:  python -m propresenter_mcp.check"""
from .client import ProPresenterClient, ProPresenterError
from .server import status_text


def main() -> None:
    c = ProPresenterClient()
    print(f"Connecting to {c.base_url} ...")
    try:
        v = c.version()
    except ProPresenterError as e:
        raise SystemExit(f"FAILED: {e}")
    print(f"OK: {v.get('host_description')} on {v.get('name')} (API {v.get('api_version')})")
    print(status_text())


if __name__ == "__main__":
    main()
