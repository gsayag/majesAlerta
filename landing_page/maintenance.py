"""Respaldos consistentes e inspección de SQLite; nunca sobrescribe un destino."""
import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path


def inspect_database(path):
    source = Path(path).resolve()
    if not source.is_file():
        raise ValueError('La base de datos no existe.')
    with closing(sqlite3.connect(source.as_uri()+'?mode=ro', uri=True)) as con:
        result = con.execute('PRAGMA integrity_check').fetchone()[0]
        tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
        counts = {table: con.execute('SELECT count(*) FROM "'+table.replace('"','""')+'"').fetchone()[0] for table in tables}
    return {'integrity': result, 'tables': counts}


def backup_database(path, destination):
    source, target = Path(path).resolve(), Path(destination).resolve()
    if not source.is_file() or target.exists() or source == target:
        raise ValueError('El origen debe existir y el destino debe ser un archivo nuevo.')
    target.parent.mkdir(parents=True, exist_ok=True)
    # La reserva exclusiva evita sobrescrituras por una carrera con otro respaldo.
    with target.open('xb'):
        pass
    src, dst = None, None
    try:
        src = sqlite3.connect(source.as_uri()+'?mode=ro', uri=True)
        dst = sqlite3.connect(target)
        src.backup(dst)
    finally:
        if src: src.close()
        if dst: dst.close()
    result = inspect_database(target)
    if result['integrity'] != 'ok':
        raise ValueError('El respaldo no pasó la comprobación de integridad.')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation', choices=['check','backup'])
    parser.add_argument('--db', required=True)
    parser.add_argument('--out')
    args = parser.parse_args()
    if args.operation == 'backup' and not args.out:
        parser.error('backup requiere --out con un archivo nuevo.')
    result = backup_database(args.db, args.out) if args.operation == 'backup' else inspect_database(args.db)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
