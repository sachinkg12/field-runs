"""Check recorded requests, actual tool executions, answers and usage charges."""
import argparse
import json
from pathlib import Path

from audit_study_v2 import audit


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', type=Path, default=Path(__file__).parent / 'results/paid-r1')
    parser.add_argument('--out', type=Path, help='Optional destination for the complete report')
    args = parser.parse_args()
    report = audit(args.run.resolve())
    if args.out:
        args.out.write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps({k: v for k, v in report.items() if k != 'cache_events'}, indent=2))


if __name__ == '__main__': main()
