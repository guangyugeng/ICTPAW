"""Start the local Hub without modifying the QwenPaw package."""

import argparse
import os

import uvicorn


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8088)
    args = parser.parse_args()
    os.environ["QWENPAW_TELEMETRY_DISABLED"] = "true"
    os.umask(0o077)
    from .hub import create_app

    uvicorn.run(
        create_app(), host="127.0.0.1", port=args.port, workers=1, proxy_headers=False
    )


if __name__ == "__main__":
    main()
