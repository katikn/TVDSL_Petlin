import argparse
import json
from pathlib import Path
import sys

from frontend import scan, parse_source, desugar, ProjectTypeChecker


def main():
    parser = argparse.ArgumentParser(description='Funny: T0')
    parser.add_argument('file', type=Path)
    parser.add_argument('--stage', choices=['tokens', 'ast', 'desugar', 'types'], default='types')
    args = parser.parse_args()
    text = args.file.read_text(encoding='utf-8')

    if args.stage == 'tokens':
        tokens = scan(text)
        result = [dict(type=t.type, lexeme=t.lexeme, line=t.line, col=t.col) for t in tokens]
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return int(any(t.type == 'ERROR' for t in tokens))

    ast, errors = parse_source(text)
    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        return 1
    if args.stage in ('desugar', 'types'):
        ast = desugar(ast)
    if args.stage == 'types':
        checker = ProjectTypeChecker()
        checker.check_module(ast)
        if checker.errors:
            for error in checker.errors:
                print(error, file=sys.stderr)
            return 1
    print(json.dumps(ast.to_dict(), indent=2, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
