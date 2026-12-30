"""Seed a new, stopped Hub using the pinned upstream config store."""

import os

from qwenpaw.hub.bootstrap import get_hub_root
from qwenpaw.hub.config import HubConfig, HubConfigStore


def main():
    os.umask(0o077)
    db = get_hub_root() / "control.db"
    if not db.is_file():
        raise SystemExit("Initialize the first administrator on this volume first")
    image = os.environ["RUNTIME_IMAGE"]
    if not image.startswith(("ictpaw-runtime:", "ictpaw-stock-runtime:")) or image.endswith((":latest", ":")):
        raise SystemExit("Expected a versioned ictpaw-runtime image from release.env")
    config = HubConfig.model_validate({
        "version": 1,
        "control_plane": {"registration": {"mode": "closed"}},
        "runtime": {
            "provisioner": "docker",
            "docker": {"source": "custom", "image": image, "pull_policy": "never"},
        },
    })
    current = HubConfigStore(db).ensure(config, available_provisioners={"docker", "local"})
    if current.runtime != config.runtime or current.control_plane.registration.mode != "closed":
        raise SystemExit("Existing policy retained. Review Hub settings as administrator.")
    print("Docker runtime policy verified:", image, "never")


if __name__ == "__main__":
    main()
