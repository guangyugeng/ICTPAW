"""Load local SOP transformations only inside the isolated, pinned batch worker."""

from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

spec = spec_from_file_location(
    "qwenpaw.agents.tools.sop_data",
    Path(__file__).resolve().parents[2]
    / "qwenpaw"
    / "agents"
    / "tools"
    / "sop_data.py",
)
tools = module_from_spec(spec)
spec.loader.exec_module(tools)
transform = tools.transform
