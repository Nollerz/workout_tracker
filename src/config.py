from pathlib import Path

try:
    import yaml
except ImportError:
    yaml = None

REPO_ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = REPO_ROOT / "config"
DATA_DIR = REPO_ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
SAMPLE_DIR = DATA_DIR / "sample"
WAREHOUSE_DIR = DATA_DIR / "warehouse"
DB_PATH = WAREHOUSE_DIR / "workouts.db"
SQL_DIR = REPO_ROOT / "sql"
EXERCISE_MAPPING_PATH = CONFIG_DIR / "exercise_mapping.csv"
PRECEDENCE_CONFIG_PATH = CONFIG_DIR / "source_precedence.yaml"


def _parse_simple_yaml(text: str) -> dict:
    """Minimal fallback parser for flat two-level YAML configs."""
    data = {}
    current_section = None
    for raw_line in text.splitlines():
        line = raw_line.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        if not raw_line.startswith(" ") and line.endswith(":"):
            current_section = line[:-1].strip()
            data[current_section] = {}
        elif ":" in line and current_section is not None:
            k, v = line.strip().split(":", 1)
            v = v.strip()
            if v.lower() == "true":
                parsed = True
            elif v.lower() == "false":
                parsed = False
            else:
                try:
                    parsed = int(v)
                except ValueError:
                    try:
                        parsed = float(v)
                    except ValueError:
                        parsed = v
            data[current_section][k.strip()] = parsed
    return data


def load_precedence_config() -> dict:
    text = PRECEDENCE_CONFIG_PATH.read_text(encoding="utf-8")
    if yaml is not None:
        return yaml.safe_load(text)
    return _parse_simple_yaml(text)
