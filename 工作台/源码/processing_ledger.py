"""Honest per-element editability and retained-pixel ledger; no image manipulation."""
from core import GateError
from scientific_gate import indexed


def validate_ledger(ledger):
    rows = indexed(ledger['elements'])
    required = set(ledger['required_ids'])
    if not required <= set(rows):
        raise GateError('REQUIRED_ELEMENTS_UNACCOUNTED')
    for row in rows.values():
        omitted=row.get('treatment')=='omitted_pending_review' and row.get('uncertain') and row.get('review_status')=='PENDING'
        if not row.get('source_ref') or (not row.get('output_ids') and not omitted):
            raise GateError('ELEMENT_PROVENANCE_OR_OUTPUT_MISSING')
        if row.get('uncertain') and row.get('review_status') == 'APPROVED':
            raise GateError('UNCERTAINTY_SILENTLY_APPROVED')
        if row['treatment'] == 'retained_pixels':
            if row['editability'] != 'MOVE_SCALE_REPLACE' or not row.get('source_sha256'):
                raise GateError('RETAINED_PIXELS_NOT_FULL_NATIVE')
            box = row.get('crop_box_normalized', [0, 0, 1, 1])
            if len(box) != 4 or not 0 <= box[0] < box[2] <= 1 or not 0 <= box[1] < box[3] <= 1:
                raise GateError('CROP_BOX_INVALID')
            if row.get('content_kind') not in ('scientific_image', 'photograph', 'texture'):
                raise GateError('RASTER_SUBSTITUTE_FOR_SEMANTIC_OBJECT')
        elif row['treatment'] not in ('native_text', 'native_geometry', 'editable_path', 'native_bound_connector') and not omitted:
            raise GateError('UNKNOWN_ELEMENT_TREATMENT')
    # Semantic rectangles/arrows/text must be separately accounted; overlapping crops do not earn native credit.
    native_required = set(ledger.get('native_required_ids', []))
    if any(rows[key]['treatment'] == 'retained_pixels' for key in native_required):
        raise GateError('REQUIRED_NATIVE_ELEMENT_RASTERIZED')
    return dict(status='PASS', required=len(required), accounted=len(rows),
                native_count=sum(r['treatment'] in ('native_text','native_geometry','editable_path','native_bound_connector') for r in rows.values()),
                retained_pixel_count=sum(r['treatment'] == 'retained_pixels' for r in rows.values()),
                omitted_pending_review_count=sum(r['treatment']=='omitted_pending_review' for r in rows.values()),
                scope='ACCOUNTING_ONLY_NOT_VISUAL_OR_SCIENTIFIC_ACCEPTANCE')


def from_scene(graph):
    rows = []
    for key in ('objects', 'arrow_objects', 'text_objects'):
        for o in graph[key]:
            if key == 'text_objects':
                treatment, editability = 'native_text', 'TEXT'
            elif key == 'arrow_objects':
                treatment, editability = 'editable_path', 'PATH_NODES_SCRIPT_MAINTAINED'
            elif o.get('geometry', {}).get('kind') == 'PATH':
                treatment, editability = 'editable_path', 'PATH_NODES'
            else:
                treatment, editability = 'native_geometry', 'MOVE_SCALE_STYLE'
            rows.append(dict(id=o['id'], source_ref=dict(scientific_refs=o['scientific_refs'], layer_id=o['layer_id']),
                             output_ids=[o['id']], treatment=treatment, editability=editability,
                             uncertain=False, review_status='PENDING'))
    ledger = dict(schema_version='element-ledger-0.1', required_ids=[r['id'] for r in rows],
                  native_required_ids=[r['id'] for r in rows], elements=rows,
                  source='APPROVED_SCENE_CONTRACT', scientific_review='PENDING', visual_review='PENDING')
    ledger['check'] = validate_ledger(ledger)
    return ledger


def add_unresolved(ledger,inspection):
    reconstruction=inspection['reconstruction']
    for row in reconstruction.get('unresolved_elements',[]):
        if not row.get('output_ids'):
            ledger['required_ids'].append(row['id'])
            ledger['elements'].append(dict(id=row['id'],source_ref=dict(source_sha256=reconstruction['source_sha256'],source_boxes_px=row.get('source_boxes_px',[row.get('source_box_px')])),output_ids=[],
                                          treatment='omitted_pending_review',editability='NOT_RECONSTRUCTED',uncertain=True,review_status='PENDING'))
    ledger['check']=validate_ledger(ledger)
    return ledger


def bounded_review(rounds, max_rounds=None):
    """Advise continuation. Only an explicit task budget limits review rounds.

    A newly discovered defect does not cancel progress on the previous ones.
    Repeated unchanged findings ask for a different approach, not task completion.
    """
    if max_rounds is not None and (type(max_rounds) is not int or max_rounds < 1):
        raise GateError('REVIEW_BUDGET_INVALID')
    previous = None
    stagnant = False
    for row in rounds:
        issues = set(row['unresolved_issue_ids'])
        stagnant = previous is not None and bool(issues) and issues == previous and not row.get('progress_evidence')
        previous = issues
    issues = previous if previous is not None else set()
    status = ('NOT_REVIEWED' if not rounds else 'PASS_RECORDED_SCOPE' if not issues
              else 'STOP_BUDGET' if max_rounds is not None and len(rounds) >= max_rounds
              else 'CHANGE_APPROACH_REQUIRED' if stagnant else 'TARGETED_FIX_REQUIRED')
    return dict(status=status, automatic_retry=False, unresolved=sorted(issues), max_rounds=max_rounds,
                task_complete=bool(rounds) and not issues,
                scope='RECORDED_REVIEW_ONLY_NOT_AUTHOR_ACCEPTANCE')
