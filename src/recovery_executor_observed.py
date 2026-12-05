"""Capture guarded node updates without altering frozen executor semantics."""
from copy import deepcopy
import json
from recovery_executor import RecoveryExecutor


class ObservedRecoveryExecutor(RecoveryExecutor):
    def patch(self, node, operations, deadline, status=False, version_guard=True):
        folder = self.folder / 'patch-observations'
        folder.mkdir(exist_ok=True)
        index = len(list(folder.glob('*.json'))) + 1
        path = folder / f'{index:03d}.json'
        record = {'before': deepcopy(node), 'operations': deepcopy(operations),
                  'status_subresource': status, 'version_guard': version_guard}
        try:
            response = super().patch(node, operations, deadline, status, version_guard)
            record['outcome'] = 'response_received'
            return response
        except Exception as error:
            record.update(outcome='failed', error=f'{type(error).__name__}: {error}')
            try:
                record['after_failure'] = self.get('nodes', node['metadata']['name'], deadline)
            except Exception as read_error:
                record['read_error'] = str(read_error)
            raise
        finally:
            with path.open('x') as stream:
                json.dump(record, stream, indent=2)
