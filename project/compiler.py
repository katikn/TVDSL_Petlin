import argparse
import json
from pathlib import Path
import sys
import subprocess
from ir import lower, optimized_functions, build_cfg
from codegen import compile_class
from runner import run_class


def checked_ast(text):
    from frontend import parse_source, desugar, ProjectTypeChecker
    ast, errors = parse_source(text)
    if errors: raise ValueError('\n'.join(map(str,errors)))
    ast = desugar(ast)
    checker = ProjectTypeChecker()
    checker.check_module(ast)
    if checker.errors: raise ValueError('\n'.join(map(str,checker.errors)))
    return ast


def main():
    p = argparse.ArgumentParser(description='Funny → JVM')
    p.add_argument('file',type=Path)
    p.add_argument('--stage',choices=['tokens','ast','desugar','types','ir','cfg','compile','run'],default='types')
    p.add_argument('--class-name',default='Main')
    p.add_argument('-o','--out',type=Path,default=Path('build'))
    p.add_argument('--no-opt',action='store_true')
    p.add_argument('--runtime-asserts',action='store_true')
    p.add_argument('--run',metavar='FUNCTION')
    p.add_argument('--arg',action='append',default=[],help='Argument: integer or [1,2] (repeat for each)')
    p.add_argument('--runtime',type=Path,help='Path to official funny-runtime.jar')
    args=p.parse_args()
    try:
        text=args.file.read_text(encoding='utf-8')
        from frontend import scan, parse_source, desugar
        if args.stage=='tokens' and not args.run:
            tokens=scan(text)
            print(json.dumps([dict(type=t.type,lexeme=t.lexeme,line=t.line,col=t.col) for t in tokens],indent=2,ensure_ascii=False))
            return int(any(t.type=='ERROR' for t in tokens))
        if args.stage in ('ast','desugar') and not args.run:
            ast,errors=parse_source(text)
            if errors: raise ValueError('\n'.join(map(str,errors)))
            if args.stage=='desugar': ast=desugar(ast)
            print(json.dumps(ast.to_dict(),indent=2,ensure_ascii=False)); return 0
        ast=checked_ast(text)
        if args.stage=='types' and not args.run:
            print(json.dumps(ast.to_dict(),indent=2,ensure_ascii=False)); return 0
        funcs=lower(ast,args.runtime_asserts)
        if not args.no_opt: funcs=optimized_functions(funcs)
        if args.stage in ('ir','cfg') and not args.run:
            for f in funcs.values():
                print(f'function {f.name}')
                if args.stage=='ir':
                    for i in f.code: print(i)
                else:
                    for b in build_cfg(f.code):
                        print(f'{b.label} -> {b.succs}')
                        for i in b.instrs: print(i)
            return 0
        path=compile_class(funcs,args.class_name,args.out)
        if args.run or args.stage=='run':
            result=run_class(path,args.run or 'main',args.arg,args.runtime)
            print(result.stdout,end=''); print(result.stderr,end='',file=sys.stderr)
            return result.returncode
        print(path); return 0
    except (ValueError,OSError,subprocess.CalledProcessError,ImportError) as e:
        print(e,file=sys.stderr); return 1


if __name__=='__main__':
    sys.exit(main())
