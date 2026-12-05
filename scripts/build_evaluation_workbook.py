#!/usr/bin/env python3
"""Create an Excel workbook with tables and charts from saved v5 predictions."""
import argparse
import csv
import hashlib
import json
import re
from pathlib import Path

from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter


def read_csv(path):
    with path.open(newline='') as stream:
        return list(csv.DictReader(stream))


def add_table(workbook, title, rows):
    sheet = workbook.create_sheet(title)
    if not rows:
        raise ValueError(f'No rows in {title}')
    headers = list(rows[0])
    sheet.append(headers)
    for row in rows:
        values = []
        for key in headers:
            value = row.get(key)
            if isinstance(value, str) and re.fullmatch(r'-?\d+(?:\.\d+)?', value):
                value = float(value) if '.' in value else int(value)
            values.append(value)
        sheet.append(values)
    sheet.freeze_panes = 'A2'
    sheet.auto_filter.ref = sheet.dimensions
    for cell in sheet[1]:
        cell.font = Font(bold=True, color='FFFFFF')
        cell.fill = PatternFill('solid', fgColor='1D4ED8')
    for index, header in enumerate(headers, 1):
        sheet.column_dimensions[get_column_letter(index)].width = min(max(len(header) + 3, 14), 32)
    return sheet, headers


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--evaluation', type=Path, required=True, help='Directory containing metrics.json and summary CSVs')
    parser.add_argument('--output', type=Path, required=True, help='New .xlsx path; existing files are never overwritten')
    args = parser.parse_args()
    manifest_path = args.output.with_suffix('.manifest.json')
    if args.output.exists() or manifest_path.exists():
        raise SystemExit(f'Refusing to overwrite {args.output} or its manifest')

    diagnosis_path = args.evaluation / 'diagnosis_summary.csv'
    recovery_path = args.evaluation / 'recovery_summary.csv'
    metrics_path = args.evaluation / 'metrics.json'
    for path in (diagnosis_path, recovery_path, metrics_path):
        if not path.is_file():
            raise SystemExit(f'Missing saved evaluation input: {path}')
    diagnosis = read_csv(diagnosis_path)
    recovery = read_csv(recovery_path)
    ids_d = {row['matched_input_set_sha256'] for row in diagnosis}
    ids_r = {row['matched_input_set_sha256'] for row in recovery}
    if len(ids_d) != 1 or len(ids_r) != 1:
        raise ValueError('Evaluation tables do not each describe one matched input set')

    workbook = Workbook()
    overview = workbook.active
    overview.title = 'Overview'
    metrics = json.loads(metrics_path.read_text())
    overview.append(['Evaluation', metrics.get('evaluation_kind', 'saved predictions')])
    overview.append(['Cases', metrics.get('case_count')])
    overview.append(['Cause-scored cases', metrics.get('cause_scored_cases')])
    overview.append(['Recovery-eligible cases', metrics.get('recovery_eligible_cases')])
    overview.append(['Diagnosis input SHA256', next(iter(ids_d))])
    overview.append(['Recovery input SHA256', next(iter(ids_r))])
    overview.append(['Interpretation', 'Exact-set accuracy requires the complete predicted cause set to match truth.'])
    overview.column_dimensions['A'].width = 30
    overview.column_dimensions['B'].width = 100

    diagnosis_sheet, diagnosis_headers = add_table(workbook, 'Diagnosis', diagnosis)
    accuracy_col = diagnosis_headers.index('exact_set_accuracy') + 1
    diagnosis_chart = BarChart()
    diagnosis_chart.type = 'bar'
    diagnosis_chart.style = 10
    diagnosis_chart.title = 'Exact-set accuracy by method'
    diagnosis_chart.x_axis.title = 'Accuracy (0–1)'
    diagnosis_chart.y_axis.title = 'Method'
    diagnosis_chart.add_data(Reference(diagnosis_sheet, min_col=accuracy_col, min_row=1, max_row=diagnosis_sheet.max_row), titles_from_data=True)
    diagnosis_chart.set_categories(Reference(diagnosis_sheet, min_col=1, min_row=2, max_row=diagnosis_sheet.max_row))
    diagnosis_chart.height = 8
    diagnosis_chart.width = 18
    diagnosis_sheet.add_chart(diagnosis_chart, 'N2')

    recovery_sheet, recovery_headers = add_table(workbook, 'Recovery', recovery)
    outcome_cols = [recovery_headers.index(key) + 1 for key in ('modeled_feasible', 'modeled_infeasible', 'refused')]
    recovery_chart = BarChart()
    recovery_chart.type = 'bar'
    recovery_chart.style = 11
    recovery_chart.title = 'Modeled recovery outcomes by policy'
    recovery_chart.x_axis.title = 'Cases'
    recovery_chart.y_axis.title = 'Policy'
    for col in outcome_cols:
        recovery_chart.add_data(Reference(recovery_sheet, min_col=col, min_row=1, max_row=recovery_sheet.max_row), titles_from_data=True)
    recovery_chart.set_categories(Reference(recovery_sheet, min_col=1, min_row=2, max_row=recovery_sheet.max_row))
    recovery_chart.height = 8
    recovery_chart.width = 18
    recovery_sheet.add_chart(recovery_chart, 'J2')

    args.output.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(args.output)
    manifest = {
        'schema_version': 1,
        'workbook': args.output.name,
        'workbook_sha256': hashlib.sha256(args.output.read_bytes()).hexdigest(),
        'input_sha256': {path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                         for path in (metrics_path, diagnosis_path, recovery_path)},
        'diagnosis_input_ids_sha256': next(iter(ids_d)),
        'recovery_input_ids_sha256': next(iter(ids_r)),
    }
    manifest_path.write_text(json.dumps(manifest, indent=2) + '\n')
    print('Workbook:', args.output)
    print('Manifest:', manifest_path)


if __name__ == '__main__':
    main()
