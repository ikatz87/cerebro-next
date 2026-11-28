"""Render Hermes Doctor declarations from a configured plugin's live registry."""

import argparse
import importlib.util
import json
import sys
from pathlib import Path


def render(template: Path, plugin_directory: Path) -> str:
    base = template.read_text(encoding="utf-8")
    if any(line.startswith("provides_tools:") for line in base.splitlines()):
        raise ValueError("Use the candidate's ungenerated Hermes manifest template.")

    spec = importlib.util.spec_from_file_location(
        "_cerebro_hermes_manifest", plugin_directory / "__init__.py",
    )
    if spec is None or spec.loader is None:
        raise ValueError("The configured Cerebro Hermes plugin could not be loaded.")
    plugin = importlib.util.module_from_spec(spec)
    previous = sys.dont_write_bytecode
    try:
        sys.dont_write_bytecode = True
        spec.loader.exec_module(plugin)
    finally:
        sys.dont_write_bytecode = previous

    names = set()

    class ManifestContext:
        def register_tool(self, *, name, toolset, schema, handler):
            names.add(name)

    plugin.register(ManifestContext())
    if not names:
        raise ValueError("The configured Cerebro Hermes plugin registered no tools.")
    return base.rstrip() + "\nprovides_tools:\n" + "".join(f"  - {json.dumps(name)}\n" for name in sorted(names))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plugin_directory", type=Path, help="Installed Cerebro plugin with its local binding.")
    options = parser.parse_args()
    sibling = Path(__file__).resolve().parent
    template = sibling / ("hermes_plugin" if (sibling / "hermes_plugin").is_dir() else "cerebro-notes") / "plugin.yaml"
    try:
        manifest = render(template, options.plugin_directory)
    except (OSError, ValueError, RuntimeError) as exc:
        parser.exit(1, f"Cannot render the Cerebro plugin manifest. {exc}\n")
    print(manifest, end="")


if __name__ == "__main__":
    main()
