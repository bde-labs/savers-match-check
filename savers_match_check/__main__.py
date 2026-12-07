from __future__ import annotations

import json
import sys
from .core import Invalid, evaluate, household_schema, load, rules_schema

USAGE = 'usage: python3 -B -m savers_match_check --rules RULES.json [--json] FILE...'

def main(args):
    rules_path, files, json_mode, options = None, [], False, True
    i = 0
    try:
        while i < len(args):
            arg = args[i]
            if options and arg == '--':
                options = False
            elif options and arg in ('-h', '--help'):
                print(USAGE)
                return 0
            elif options and (arg == '--rules' or arg.startswith('--rules=')):
                if rules_path is not None:
                    raise Invalid('duplicate --rules')
                if arg == '--rules':
                    i += 1
                    if i >= len(args) or not args[i]:
                        raise Invalid('missing --rules value')
                    rules_path = args[i]
                else:
                    rules_path = arg[len('--rules='):]
                    if not rules_path:
                        raise Invalid('missing --rules value')
            elif options and arg == '--json':
                json_mode = True
            elif options and arg.startswith('-'):
                raise Invalid('unknown option')
            else:
                files.append(arg)
            i += 1
        if rules_path is None or not files:
            raise Invalid('rules and at least one file are required')
        rules = rules_schema(load(rules_path))
        households = [household_schema(load(path), rules) for path in files]
        results = [evaluate(h, rules[h['tax_year']], path) for path, h in zip(files, households)]
    except (Invalid, ArithmeticError, RecursionError) as exc:
        print('error: {}'.format(exc), file=sys.stderr)
        return 2
    findings = [finding for result in results for finding in result['findings']]
    errors = sum(f['severity'] == 'error' for f in findings)
    warnings = sum(f['severity'] == 'warning' for f in findings)
    if json_mode:
        print(json.dumps({'files': results, 'summary': {'files': len(files), 'errors': errors, 'warnings': warnings}}))
    else:
        for f in findings:
            print('{file}:{subject} {check} {severity}: {message}; expected={expected} stated={stated}'.format(**f))
    return 1 if errors else 0

def main_cli() -> int:
    """Console-script entry point: run main on the process arguments."""
    return main(sys.argv[1:])

if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
