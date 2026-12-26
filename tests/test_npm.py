import fastship.config as cfgmod
from fastcore.foundation import working_directory
from fastship.scaffold import ship_new, ship_npm_init


def test_npm_init_preserves_package_and_ship_settings(tmp_path):
    root = ship_new("demo", path=tmp_path)
    (root/"ship.toml").write_text('branch = "dev"')
    package = root/"package.json"
    before = '{\n  "name": "demo",\n  "version": "0.1.2",\n  "style": "demo-0.1.2.css"\n}\n'
    package.write_text(before)
    with working_directory(root): ship_npm_init(force=True)
    cfg = cfgmod.get_config(root)
    assert cfg.branch == "dev" and cfg.release == "tag" and cfg.version_files == [package]
    assert package.read_text() == before.replace('"version": "0.1.2"', f'"version": "{cfg.version}"')
