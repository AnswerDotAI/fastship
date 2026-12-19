"""Build, test, document, and ship Python, Rust, Zig, npm, and web projects fast"""

# - title: Top-level API



def __getattr__(name):
    if name == "ship_export":
        from .export import ship_export
        return ship_export
    raise AttributeError(f"module 'fastship' has no attribute {name!r}")
