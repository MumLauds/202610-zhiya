"""Evaluate manually annotated physical video evidence; never modify original report."""
import argparse
import hashlib
import json
import math
from pathlib import Path
from h14_specialized import physical_result

def privacy_video_result(remaining, marker_to_clear, uncertainty):
    # Marker may appear after screen cleared. A lower bound cannot prove failure.
    if not all(math.isfinite(x) for x in (remaining, marker_to_clear, uncertainty)) or uncertainty < 0:
        return 'BLOCKED'
    return 'PASS' if marker_to_clear + uncertainty <= remaining else 'BLOCKED'

def evaluate(report, annotation):
    scenario=report['scenario']
    results=report['results']
    if scenario not in ('privacy','touch'):
        raise ValueError('Not an H14 report')
    if annotation.get('scenario')!=scenario:
        raise ValueError('Annotation scenario mismatch')
    if annotation.get('report_utc')!=report.get('utc'):
        raise ValueError('Annotation report mismatch')
    key='privacy_physical' if scenario=='privacy' else 'slow_touch_response'
    internal='privacy_internal' if scenario=='privacy' else 'slow_touch_internal'
    original=results[key]
    if original['status']=='FAIL':
        return 'FAIL', {'reason':'Original physical observation failed'}
    if results[internal]['status']!='PASS':
        return 'BLOCKED', {'reason':'Internal test not passed'}
    e=original['evidence']
    if (e.get('visual_clear') if scenario=='privacy' else e.get('visual_home'))!='PASS':
        return 'BLOCKED', {'reason':'Physical baseline not confirmed'}
    if annotation.get('continuous_video_reviewed') is not True:
        return 'BLOCKED', {'reason':'Continuous video not reviewed'}
    uncertainty=float(annotation['uncertainty_ms'])
    basis=annotation.get('uncertainty_basis','').strip()
    if not basis or not math.isfinite(uncertainty) or uncertainty<=0:
        return 'BLOCKED', {'reason':'Missing justified positive measurement uncertainty'}
    first=float(annotation['first_ms'])
    last=float(annotation['last_ms'])
    if not all(math.isfinite(x) and x>=0 for x in (first,last)):
        raise ValueError('Invalid video timestamps')
    elapsed=last-first
    if scenario=='privacy':
        limit=float(e['remaining_lower_bound_ms'])
        status=privacy_video_result(limit,elapsed,uncertainty)
    else:
        if annotation.get('physical_budget_approved') is not True:
            return 'BLOCKED', {'reason':'Physical response target not approved'}
        limit=float(annotation['physical_budget_ms'])
        status=physical_result(elapsed,uncertainty,limit)
    return status, {'video_elapsed_ms':elapsed,'uncertainty_ms':uncertainty,
                    'uncertainty_basis':basis,'limit_ms':limit,
                    'scope':'manual video annotation, not automated image recognition'}

def sha256(path):
    digest=hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):
            digest.update(block)
    return digest.hexdigest()

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--report',type=Path,required=True)
    p.add_argument('--video',type=Path,required=True)
    p.add_argument('--annotation',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    args=p.parse_args()
    report=json.loads(args.report.read_text(encoding='utf-8'))
    annotation=json.loads(args.annotation.read_text(encoding='utf-8'))
    if not args.video.is_file() or not args.video.stat().st_size:
        p.error('Video must be a nonempty local file')
    status,evidence=evaluate(report,annotation)
    out={'schema':1,'scenario':report['scenario'],'source_report_sha256':sha256(args.report),
         'video_sha256':sha256(args.video),'annotation_sha256':sha256(args.annotation),
         'status':status,'evidence':evidence}
    with args.output.open('x',encoding='utf-8') as stream:
        json.dump(out,stream,ensure_ascii=False,indent=2)
        stream.write('\n')
    print(status)
    return 0 if status=='PASS' else 1

if __name__=='__main__':
    raise SystemExit(main())
