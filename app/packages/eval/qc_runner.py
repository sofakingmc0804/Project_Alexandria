"""
QC Runner - Orchestrates all quality checks and generates comprehensive QC report
Runs RAGAS, WER, LUFS checks and aggregates results
"""

import json
import sys
from pathlib import Path
from typing import Dict
import subprocess

if __package__:
    from ._paths import resolve_job_dir
else:
    from _paths import resolve_job_dir

EVAL_DIR = Path(__file__).resolve().parent


def _run_eval_script(script_name: str, job_dir: Path, report_name: str, label: str) -> Dict:
    script_path = EVAL_DIR / script_name
    try:
        proc = subprocess.run(
            [sys.executable, str(script_path), str(job_dir)],
            capture_output=True, text=True, timeout=30
        )
        if proc.returncode != 0:
            detail = proc.stderr.strip() or proc.stdout.strip() or f'exit code {proc.returncode}'
            print(f'Warning: {label} check exited {proc.returncode}: {detail}')
            return {'passed': False, 'error': detail}
        report_path = job_dir / report_name
        if report_path.exists():
            with open(report_path, 'r', encoding='utf-8') as f:
                return json.load(f)
        return {'passed': False, 'error': f'{report_name} not produced'}
    except Exception as e:
        print(f'Warning: {label} check failed: {e}')
        return {'passed': False, 'error': str(e)}


def run_ragas_check(job_dir: Path) -> Dict:
    return _run_eval_script('ragas_scorer.py', job_dir, 'ragas_scores.json', 'RAGAS')


def run_wer_check(job_dir: Path) -> Dict:
    return _run_eval_script('wer_calculator.py', job_dir, 'wer_report.json', 'WER')


def run_lufs_check(job_dir: Path) -> Dict:
    return _run_eval_script('lufs_checker.py', job_dir, 'lufs_report.json', 'LUFS')

def load_continuity_report(job_dir: Path) -> Dict:
    report_path = job_dir / 'continuity_report.json'
    if not report_path.exists():
        return {'blockers': 0, 'warnings': 0, 'passed': True}
    with open(report_path, 'r', encoding='utf-8') as f:
        data = json.load(f)
    issues = data.get('issues', [])
    issue_blockers = [i for i in issues if isinstance(i, dict) and i.get('severity') == 'blocker']
    issue_warnings = [i for i in issues if isinstance(i, dict) and i.get('severity') != 'blocker']

    raw_blockers = data.get('blockers', [])
    direct_blockers = len(raw_blockers) if isinstance(raw_blockers, list) else int(raw_blockers or 0)
    raw_warnings = data.get('warnings', [])
    direct_warnings = len(raw_warnings) if isinstance(raw_warnings, list) else int(raw_warnings or 0)

    blockers = len(issue_blockers) + direct_blockers
    warnings = len(issue_warnings) + direct_warnings
    explicit_passed = data.get('passed')
    passed = (blockers == 0) if explicit_passed is None else (bool(explicit_passed) and blockers == 0)
    return {
        'blockers': blockers,
        'warnings': warnings,
        'passed': passed
    }

def check_deliverables(job_dir: Path) -> Dict:
    required_files = ['script.md', 'outline.yaml']
    missing = []
    present = []
    for file in required_files:
        file_path = job_dir / file
        if file_path.exists():
            present.append(file)
        else:
            missing.append(file)
    return {
        'required': required_files,
        'present': present,
        'missing': missing,
        'passed': len(missing) == 0
    }

def _collect_check_issues(label: str, result: Dict) -> list[str]:
    reported = result.get('issues')
    if isinstance(reported, list) and reported:
        return [str(item) for item in reported]
    if 'error' in result:
        return [f"{label} check failed: {result['error']}"]
    return [f"{label} check failed"]


def run_qc(job_dir: str) -> Dict:
    job_path, job_id = resolve_job_dir(job_dir)

    print(f'Running QC checks for {job_id}...')
    print('1. RAGAS...')
    ragas_results = run_ragas_check(job_path)
    print('2. WER...')
    wer_results = run_wer_check(job_path)
    print('3. LUFS...')
    lufs_results = run_lufs_check(job_path)
    print('4. Continuity...')
    continuity_results = load_continuity_report(job_path)
    print('5. Deliverables...')
    deliverables_results = check_deliverables(job_path)
    
    all_passed = (
        ragas_results.get('passed', False) and
        wer_results.get('passed', False) and
        lufs_results.get('passed', False) and
        continuity_results.get('passed', True) and
        deliverables_results.get('passed', True)
    )
    
    issues = []
    if not ragas_results.get('passed', False):
        issues.extend(_collect_check_issues('RAGAS', ragas_results))
    if not wer_results.get('passed', False):
        if 'error' in wer_results:
            issues.append(f"WER check failed: {wer_results['error']}")
        elif 'wer_percent' in wer_results:
            issues.append(f"WER {wer_results['wer_percent']}% exceeds threshold")
        elif 'wer' in wer_results:
            issues.append(f"WER {wer_results['wer'] * 100:.1f}% exceeds threshold")
        else:
            issues.append('WER check failed')
    if not lufs_results.get('passed', False):
        issues.extend(_collect_check_issues('LUFS', lufs_results))
    if not continuity_results.get('passed', True):
        if continuity_results.get('blockers', 0) > 0:
            issues.append(f"{continuity_results['blockers']} continuity blockers found")
        else:
            issues.append('Continuity check failed')
    if deliverables_results.get('missing'):
        issues.append(f"Missing files: {', '.join(deliverables_results['missing'])}")
    
    report = {
        'job_id': job_id,
        'passed': all_passed,
        'checks': {
            'ragas': {'passed': ragas_results.get('passed', False)},
            'wer': {'passed': wer_results.get('passed', False)},
            'lufs': {'passed': lufs_results.get('passed', False)},
            'continuity': {'passed': continuity_results.get('passed', True)},
            'deliverables': {'passed': deliverables_results.get('passed', True)}
        },
        'issues': issues
    }
    
    output_path = job_path / 'qc_report.json'
    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(report, f, indent=2)
    
    print(f"QC Result: {'PASSED' if all_passed else 'FAILED'}")
    print(f'Report: {output_path}')
    return report

if __name__ == '__main__':
    if len(sys.argv) < 2:
        print('Usage: python qc_runner.py <job_dir>')
        sys.exit(1)
    run_qc(sys.argv[1])
