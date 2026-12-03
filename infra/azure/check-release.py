"""Initialize the contract and designed controller from an extracted production archive."""
from pathlib import Path
import sys


def main() -> None:
    release = Path(__file__).resolve().parents[2]
    sys.path[:0] = [str(release / "brain"), str(release / "contract")]
    import yaml
    from flybot_brain.config import DEFAULT_CONFIG, load_config
    from flybot_brain.core import Brain
    from flybot_contract import CONTRACT_MD, Contract

    if CONTRACT_MD.resolve() != release / "docs/message-contract.md" or not CONTRACT_MD.is_file():
        raise SystemExit("Release is missing docs/message-contract.md")
    contract = Contract()  # Load and check every production schema.
    config = yaml.safe_load(DEFAULT_CONFIG.read_text(encoding="utf-8"))
    config["controller"] = "neural"
    config["persistence"]["dir"] = "/var/lib/flybot/snapshots/designed"
    production = DEFAULT_CONFIG.with_name("production.yaml")
    production.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    cfg = load_config(production)
    if cfg.neural.circuit_path().resolve() != release / "brain/circuits/designed":
        raise SystemExit("Production config must reference the release's designed circuit")
    Brain(cfg, contract)
    print(f"Validated {len(contract.validators)} MQTT schemas and initialized the designed neural brain")


if __name__ == "__main__":
    main()
