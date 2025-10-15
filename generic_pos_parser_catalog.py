"""
Programme : generic_pos_parser_catalog.py
Description :
    Ce script lit des fichiers texte soit en position fixe (type: fixed),
    soit délimités (type: delimited), applique une configuration et un mapping
    définis dans un fichier YAML, et exporte les données transformées.

    Il permet la validation, l’inclusion conditionnelle, les expressions Python,
    les séquences, et la configuration dynamique du format d’entrée.

Date de génération : 2025-10-15
"""

import yaml
import re
import logging
import csv
from pathlib import Path
from datetime import datetime
from string import Template

# === Constantes / Configuration ===
DATE_FORMAT = "%Y%m%d%H%M%S%f"
DEFAULT_ENCODING = "utf-8"
LOG_LEVEL = logging.INFO

logging.basicConfig(
    level=LOG_LEVEL,
    format="%(asctime)s - %(levelname)s - %(message)s",
)

# === Fonctions Utilitaires ===

def resolve_io_paths(io_config):
    resolved = {}
    for key, val in io_config.items():
        if isinstance(val, str):
            try:
                resolved[key] = Template(val).substitute(io_config)
            except KeyError:
                resolved[key] = val
        else:
            resolved[key] = val
    return resolved

def pos(start, end):
    return CURRENT_LINE[start-1:end]

def seq(counter=[0]):
    counter[0] += 1
    return counter[0]

def val(col_name):
    return CURRENT_ROW.get(col_name, "")

def fixed(value):
    return value

def ifmatch(col, pattern, val_if_true, val_if_false):
    return val_if_true if re.match(pattern, val(col)) else val_if_false

def ifstartswith(col, prefix, val_if_true, val_if_false):
    return val_if_true if val(col).startswith(prefix) else val_if_false

# === Fonction principale de parsing ===

def parse_file(file_path, config, mapping):
    input_cfg = config.get("input", {})
    input_type = input_cfg.get("type", "fixed")
    encoding = input_cfg.get("encoding", DEFAULT_ENCODING)
    include_rule = input_cfg.get("include_rule", "True")

    output_cfg = config.get("output", {})
    output_type = output_cfg.get("type", "delimited")
    output_encoding = output_cfg.get("encoding", DEFAULT_ENCODING)
    output_delimiter = output_cfg.get("delimiter", ";")
    output_quotechar = output_cfg.get("quotechar", '"')
    output_lineterminator = output_cfg.get("line_terminator", "\n")

    output_path = Path(config["io"]["dir_output"])
    output_path.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now().strftime(DATE_FORMAT)[:-3]
    filename_template = Template(output_cfg.get("filename", "output_${timestamp}.csv"))
    output_file = output_path / filename_template.substitute(timestamp=timestamp)

    global CURRENT_LINE, CURRENT_ROW

    try:
        with open(file_path, encoding=encoding, errors="ignore") as fin, \
             open(output_file, "w", encoding=output_encoding, newline='') as fout:

            if output_type != "delimited":
                logging.warning(f"Type de sortie '{output_type}' non pris en charge, utilisation du format délimité par défaut.")

            writer = csv.writer(
                fout,
                delimiter=output_delimiter,
                quotechar=output_quotechar,
                lineterminator=output_lineterminator,
            )
            if output_cfg.get("header", True):
                writer.writerow([col["col"] for col in mapping])

            if input_type == "fixed":
                for line in fin:
                    CURRENT_LINE = line
                    CURRENT_ROW = {}
                    try:
                        if not eval(include_rule):
                            continue
                    except Exception as e:
                        logging.warning(f"Échec include_rule: {e}")
                        continue

                    evaluate_and_write_row(writer, mapping)

            elif input_type == "delimited":
                delimiter = input_cfg.get("delimiter", ";")
                quotechar = input_cfg.get("quotechar", '"')
                skip_lines = input_cfg.get("skip_header_lines", 0)
                header_line_index = input_cfg.get("header_line_index", 0)
                has_header = input_cfg.get("has_header", True)

                reader = csv.reader(fin, delimiter=delimiter, quotechar=quotechar)
                all_lines = list(reader)

                data_start = skip_lines
                headers = []

                if has_header:
                    headers = all_lines[header_line_index]
                    data_start = header_line_index + 1

                for row in all_lines[data_start:]:
                    CURRENT_ROW = dict(zip(headers, row)) if has_header else {}
                    CURRENT_LINE = ""  # non utilisé ici
                    try:
                        if not eval(include_rule):
                            continue
                    except Exception as e:
                        logging.warning(f"Échec include_rule: {e}")
                        continue

                    evaluate_and_write_row(writer, mapping)

    except Exception as e:
        logging.error(f"Erreur lors du traitement de {file_path.name} : {e}")

# === Évaluation + écriture ===

def evaluate_and_write_row(writer, mapping):
    for col in mapping:
        col_name = col["col"]
        expr = col.get("transform", "").strip()
        value = ""

        try:
            value = str(eval(expr)).strip() if expr else ""
            logging.debug(f"[DEBUG] Évaluation de '{col_name}' → '{value}' via transform='{expr}'")
        except Exception as e:
            logging.warning(f"Échec évaluation (col:{col_name}) transform=\"{expr}\": {e}")

        if col.get("required", False) and not value:
            logging.warning(f"Valeur manquante pour champ requis '{col_name}'")

        expected_type = col.get("datatype", "str")
        if value:
            if expected_type == "int" and not value.isdigit():
                logging.warning(f"Type incorrect pour '{col_name}': attendu int, obtenu '{value}'")
            elif expected_type == "float":
                try:
                    float(value)
                except ValueError:
                    logging.warning(f"Type incorrect pour '{col_name}': attendu float, obtenu '{value}'")

        regexp = col.get("regexp", "").strip()
        if value and regexp:
            if not re.fullmatch(regexp, value):
                logging.warning(f"Non-conformité regexp pour '{col_name}': valeur '{value}' ne correspond pas à '{regexp}'")

        max_length = col.get("length")
        if max_length and len(value) > max_length:
            logging.warning(f"Trop long pour '{col_name}': longueur {len(value)} > {max_length}")

        CURRENT_ROW[col_name] = value

    writer.writerow([CURRENT_ROW.get(col["col"], "") for col in mapping])

# === Main ===

def main():
    import sys
    if len(sys.argv) != 2:
        logging.error("Usage: python generic_pos_parser_catalog.py <mapping_yaml_file>")
        return

    yaml_path = sys.argv[1]
    try:
        with open(yaml_path, encoding="utf-8") as f:
            config = yaml.safe_load(f)
    except Exception as e:
        logging.error(f"Erreur de lecture YAML : {e}")
        return

    config["config"]["io"] = resolve_io_paths(config["config"]["io"])
    data_dir = Path(config["config"]["io"]["dir_input"])
    logging.info(f"Répertoire d'entrée : {data_dir}")

    if not data_dir.exists():
        logging.error(f"Répertoire introuvable : {data_dir}")
        return

    input_pattern = config["config"]["input"].get("pattern", "*.dat")
    for f in sorted(data_dir.glob(input_pattern)):
        logging.info(f"Traitement de : {f.name}")
        parse_file(f, config["config"], config["mapping"])


if __name__ == "__main__":
    main()
