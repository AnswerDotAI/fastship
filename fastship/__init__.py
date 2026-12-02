"""Build, test, document, and ship Python, Rust, Zig, npm, and web projects fast"""

# - title: Top-level API

__version__ = "0.1.24"


def __getattr__(name):
    if name == "ship_export":
        from .export import ship_export
        return ship_export
    raise AttributeError(f"module 'fastship' has no attribute {name!r}")
