import argparse
import os
from urllib.parse import urlsplit

import uvicorn

from .base import HUB


def main():
    parser = argparse.ArgumentParser(description="QwenPaw Hub extension gateway")
    parser.add_argument("--port", type=int, default=8088)
    args = parser.parse_args()
    if args.port == urlsplit(HUB).port:
        parser.error("Hub and gateway must use different ports")
    os.umask(0o077)
    from .gateway import create_app

    uvicorn.run(
        create_app(),
        host="127.0.0.1",
        port=args.port,
        access_log=False,
        proxy_headers=False,
    )


if __name__ == "__main__":
    main()
