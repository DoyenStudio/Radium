# coding=utf-8
"""Synchronous, explicit transactions. No engine imports or persistence on abort."""
from collections import OrderedDict, deque
import math
from .values import integer_types, string_types

try:
    from thread import get_ident as _get_ident
except ImportError:
    try:
        from _thread import get_ident as _get_ident
    except ImportError:
        from threading import current_thread as _current_thread
        _get_ident = lambda: _current_thread().ident

_SCALAR_STATE_TYPES = integer_types + string_types + (float, bool)


def immutable_state(value):
    if value is None or type(value) is int or type(value) is str:
        return value
    if isinstance(value, tuple):
        for part in value:
            immutable_state(part)
    elif not isinstance(value, _SCALAR_STATE_TYPES):
        raise TypeError("Cell state must contain only immutable scalars and tuples")
    elif isinstance(value, float) and math.isnan(value):
        raise ValueError("Cell state must not contain NaN")
    return value


class TransactionError(RuntimeError):
    pass


class RecoveryError(TransactionError):
    """A failed commit could not be restored; its storage remains quarantined."""
    def __init__(self, message, fault_id=None):
        super(RecoveryError, self).__init__(message)
        self.fault_id = fault_id


class TransactionManager(object):
    def __init__(self, report=None):
        self.current = None
        self.epoch = 0
        self.thread = _get_ident()
        self.report = report or self._report
        self.report_failures = deque(maxlen=16)
        self.dirty = OrderedDict()
        self.notifications = deque()
        self.dispatching = False
        self.persisting = False
        self.applying = False
        self.deferred = deque()
        self.faults = OrderedDict()
        self._fault_serial = 0
        self._has_quarantine = False
        self._quarantined_cells = {}
        self._quarantined_owners = {}
        self._quarantined_participants = {}

    @staticmethod
    def _report(message):
        print("[radium] " + message)

    def _log(self, message):
        # Diagnostic failures must not turn an already committed transfer into
        # an apparent failure, or hide the RecoveryError that isolates storage.
        try:
            self.report(message)
        except Exception as exc:
            self.report_failures.append((message, repr(exc)))

    def assert_thread(self):
        if _get_ident() != self.thread:
            raise TransactionError("radium is server-thread only")

    def assert_idle(self):
        if _get_ident() != self.thread:
            raise TransactionError("radium is server-thread only")
        if self.applying:
            raise TransactionError("Resource access is forbidden during commit or recovery")
        if self.persisting:
            raise TransactionError("Persistence callbacks must not mutate resources")
        if self.current is not None:
            raise TransactionError("Use explicit handlers inside an open transaction")

    def assert_access(self):
        if _get_ident() != self.thread:
            raise TransactionError("radium is server-thread only")
        if self.applying:
            raise TransactionError("Resource access is forbidden during commit or recovery")

    def is_quarantined(self, cell=None, participant=None, owner=None):
        if _get_ident() != self.thread:
            raise TransactionError("radium is server-thread only")
        if not self._has_quarantine:
            return False
        return bool((cell is not None and (
            cell in self._quarantined_cells or cell.owner in self._quarantined_owners or
            cell.participant in self._quarantined_participants)) or
            (participant is not None and participant in self._quarantined_participants) or
            (owner is not None and owner in self._quarantined_owners))

    def _check_cell(self, cell):
        if not self._has_quarantine:
            return
        fault_id = self._quarantined_cells.get(cell)
        if fault_id is None:
            fault_id = self._quarantined_owners.get(cell.owner)
        if fault_id is None:
            fault_id = self._quarantined_participants.get(cell.participant)
        if fault_id is not None:
            raise RecoveryError("Storage is quarantined by recovery fault %s" % fault_id,
                                fault_id)

    def defer(self, callback):
        """Defer internal invalidation until a committing root has closed."""
        self.assert_thread()
        if not callable(callback):
            raise TypeError("Deferred action must be callable")
        if self.applying:
            self.deferred.append(callback)
        else:
            callback()

    def _drain_deferred(self):
        if self.current is not None or self.applying or not self.deferred:
            return
        while self.deferred:
            callback = self.deferred.popleft()
            try:
                callback()
            except Exception as exc:
                self._log("Deferred invalidation failed: %s" % exc)

    def _quarantine(self, entries, entry_order, cause, failures):
        self._fault_serial += 1
        fault_id = self._fault_serial
        self._has_quarantine = True
        cells = []
        participants = []
        for cell in entry_order:
            entry = entries[cell]
            self._quarantined_cells[cell] = fault_id
            self._quarantined_owners[cell.owner] = fault_id
            cells.append((cell, entry[1], entry[2]))
            if cell.participant is not None:
                self._quarantined_participants[cell.participant] = fault_id
                if cell.participant not in participants:
                    participants.append(cell.participant)
        self.faults[fault_id] = {
            "cause": repr(cause), "failures": tuple(failures),
            "cells": tuple(cells), "participants": tuple(participants)}
        message = ("Recovery fault %s: %s; storage quarantined; manual reconciliation "
                   "is required before reload. Failures: %s" %
                   (fault_id, cause, "; ".join(failures)))
        self._log(message)
        return RecoveryError(message, fault_id)

    def open(self, parent=None):
        self.assert_access()
        if self.persisting or self.applying:
            raise TransactionError("Storage callbacks must not open transactions")
        if self.current is not parent:
            raise TransactionError("Pass the current transaction as parent")
        return Transaction(self, parent)

    def tick(self):
        self.assert_access()
        self.epoch += 1
        # A transaction must not survive a server tick, even if never committed.
        if self.current is not None:
            self._log("Aborting a transaction that crossed a tick")
            while self.current is not None:
                self.current.abort()
        self.flush()

    def flush(self):
        self.assert_idle()
        if self.dirty:
            self.persisting = True
            try:
                for key, callback in list(self.dirty.items()):
                    try:
                        callback()
                    except Exception as exc:
                        self._log("Persistence remains dirty: %s" % exc)
                    else:
                        self.dirty.pop(key, None)
            finally:
                self.persisting = False
        if self.dispatching or not self.notifications:
            return
        self.dispatching = True
        try:
            while self.notifications:
                callback, args = self.notifications.popleft()
                try:
                    callback(*args)
                except Exception as exc:
                    # State is already committed. Never replay the transfer.
                    self._log("Post-commit notification failed: %s" % exc)
        finally:
            self.dispatching = False


class Cell(object):
    """Immutable state; apply updates memory only, without events.

    An optional internal participant prepares a detached token from immutable
    (cell, original, final) changes, then writes and verifies native state.
    restore(token) must verify the original native state or raise. None/True
    indicate completion; an explicit False is treated as a failure.
    """
    def __init__(self, manager, state, read=None, apply=None, persist=None,
                 changed=None, owner=None, valid=None, participant=None):
        for callback in (read, apply, persist, changed, valid):
            if callback is not None and not callable(callback):
                raise TypeError("Cell callbacks must be callable")
        if (read is None) != (apply is None):
            raise ValueError("External cells require both read and apply")
        if participant is not None:
            hash(participant)
            if not all(callable(getattr(participant, name, None))
                       for name in ("prepare", "write", "restore")):
                raise TypeError("Participants require prepare, write and restore methods")
        self.manager = manager
        self.state = immutable_state(state)
        self.read = read
        self.apply = apply
        self.persist = persist
        self.changed = changed
        self.owner = self if owner is None else owner
        hash(self.owner)
        self.valid = valid or (lambda: True)
        self.version = 0
        self.participant = participant

    def get(self):
        self.manager.assert_access()
        self.manager._check_cell(self)
        return self._get_unchecked()

    def _get_unchecked(self):
        return self.state if self.read is None else immutable_state(self.read())

    def _apply(self, state):
        if self.apply is not None:
            self.apply(state)
        else:
            self.state = state

    def set(self, state):
        """Legacy immediate write: persist, but do not synthesize business events."""
        self.manager.assert_idle()
        self.manager._check_cell(self)
        if self.participant is not None:
            raise TransactionError("Participant cells require an explicit transaction")
        immutable_state(state)
        if not self.valid():
            raise TransactionError("Storage is no longer available")
        if state == self.get():
            return
        self._apply(state)
        self.version += 1
        if self.persist is not None:
            self.manager.dirty[self.owner] = self.persist
            self.manager.flush()


class Transaction(object):
    def __init__(self, manager, parent):
        self.manager = manager
        self.parent = parent
        self.epoch = manager.epoch
        self.entries = {}
        self._entry_order = []
        self.guards = []
        self._guard_set = set()
        self.effects = {}
        self._effect_order = []
        self.closed = False
        manager.current = self

    def __enter__(self):
        self.check()
        return self

    def __exit__(self, exc_type, exc, traceback):
        if not self.closed:
            self.abort()
        return False

    def check(self):
        mgr = self.manager
        if _get_ident() != mgr.thread:
            raise TransactionError("radium is server-thread only")
        if mgr.applying:
            raise TransactionError("Resource access is forbidden during commit or recovery")
        if self.closed or mgr.current is not self:
            raise TransactionError("Transaction is closed or not current")
        if self.epoch != mgr.epoch:
            raise TransactionError("Transaction crossed a tick")

    def read(self, cell):
        self.check()
        mgr = self.manager
        if cell.manager is not mgr:
            raise TransactionError("Storage belongs to a different manager")
        if mgr._has_quarantine:
            mgr._check_cell(cell)
        existing = self.entries.get(cell)
        if existing is not None:
            return existing[2]
        ancestor = self.parent
        entry = None
        while ancestor is not None:
            entry = ancestor.entries.get(cell)
            if entry is not None:
                break
            ancestor = ancestor.parent
        if entry is None:
            state = cell._get_unchecked()
            record = [cell.version, state, state]
        else:
            record = [entry[0], entry[1], entry[2]]
        self._entry_order.append(cell)
        self.entries[cell] = record
        return record[2]

    def write(self, cell, state):
        immutable_state(state)
        self.read(cell)
        self.entries[cell][2] = state

    def _add_guard(self, predicate):
        try:
            if predicate in self._guard_set:
                return
            self._guard_set.add(predicate)
        except TypeError:
            pass
        self.guards.append(predicate)

    def guard(self, predicate):
        self.check()
        if not predicate():
            raise TransactionError("Resource endpoint is no longer available")
        self._add_guard(predicate)

    def record(self, key, callback, amount):
        self.check()
        if callback is None or amount == 0:
            return
        previous = self.effects.get(key)
        if previous is None:
            self._effect_order.append(key)
            self.effects[key] = (callback, amount)
        else:
            self.effects[key] = (callback, amount + previous[1])

    def abort(self):
        self.manager.assert_access()
        if self.manager.current is not self:
            raise TransactionError("Close child transactions first")
        self.closed = True
        self.manager.current = self.parent
        self.manager._drain_deferred()

    def commit(self):
        self.check()
        for guard in self.guards:
            if not guard():
                raise TransactionError("Resource endpoint changed before commit")
        if self.parent is not None:
            parent = self.parent
            parent_entries = parent.entries
            parent_entry_order = parent._entry_order
            for cell in self._entry_order:
                if cell not in parent_entries:
                    parent_entry_order.append(cell)
                parent_entries[cell] = self.entries[cell]
            for guard in self.guards:
                parent._add_guard(guard)
            parent_effects = parent.effects
            parent_effect_order = parent._effect_order
            for key in self._effect_order:
                callback, amount = self.effects[key]
                previous = parent_effects.get(key)
                if previous is None:
                    parent_effect_order.append(key)
                    parent_effects[key] = (callback, amount)
                else:
                    parent_effects[key] = (callback, amount + previous[1])
            self.abort()
            return
        mgr = self.manager
        changed = []
        for cell in self._entry_order:
            version, original, final = self.entries[cell]
            if mgr._has_quarantine:
                mgr._check_cell(cell)
            if not cell.valid() or cell.version != version or cell._get_unchecked() != original:
                raise TransactionError("Resource storage changed before commit")
            if original != final:
                changed.append((cell, original, final))
        self._apply_root(changed)
        self._finish_root(changed)

    def _apply_root(self, changed):
        participants = {}
        participant_order = []
        for cell, original, final in changed:
            participant = cell.participant
            if participant is not None:
                bucket = participants.get(participant)
                if bucket is None:
                    bucket = []
                    participants[participant] = bucket
                    participant_order.append(participant)
                bucket.append((cell, original, final))
        prepared = []
        applied = []
        attempted = []
        failure = None
        recovery_failures = []
        self.manager.applying = True
        try:
            for participant in participant_order:
                prepared.append((participant, participant.prepare(tuple(participants[participant]))))
            for cell, original, final in changed:
                applied.append((cell, original))
                cell._apply(final)
            for participant, token in prepared:
                # A failing writer may already have changed its native owner.
                attempted.append((participant, token))
                if participant.write(token) is False:
                    raise TransactionError("Participant write returned False")
            # A later native writer can trigger synchronous engine events that
            # modify an earlier owner. Verify the complete final read set too.
            for cell in self._entry_order:
                if cell._get_unchecked() != self.entries[cell][2]:
                    raise TransactionError("Resource state changed during commit")
        except Exception as exc:
            failure = exc
            for participant, token in reversed(attempted):
                try:
                    if participant.restore(token) is False:
                        raise TransactionError("Participant restore returned False")
                except Exception as restore_exc:
                    recovery_failures.append("native %r: %s" % (participant, restore_exc))
            for cell, original in reversed(applied):
                try:
                    cell._apply(original)
                except Exception as restore_exc:
                    recovery_failures.append("memory %r: %s" % (cell.owner, restore_exc))
            for cell, original in applied:
                try:
                    if cell._get_unchecked() != original:
                        raise TransactionError("Restored state differs from its original")
                except Exception as restore_exc:
                    recovery_failures.append("verify %r: %s" % (cell.owner, restore_exc))
        finally:
            self.manager.applying = False
        if failure is not None:
            error = (self.manager._quarantine(self.entries, self._entry_order,
                                              failure, recovery_failures)
                     if recovery_failures else TransactionError("Commit restored after failure: %s" % failure))
            self.abort()
            raise error

    def _finish_root(self, changed):
        groups = {}
        group_order = []
        for cell, original, final in changed:
            cell.version += 1
            if cell.persist is not None:
                self.manager.dirty[cell.owner] = cell.persist
            if cell.changed is not None:
                group = groups.get(cell.owner)
                if group is None:
                    group = (cell.changed, [])
                    groups[cell.owner] = group
                    group_order.append(cell.owner)
                group[1].append((cell, original, final))
        self.abort()
        for owner in group_order:
            callback, changes = groups[owner]
            self.manager.notifications.append((callback, (changes,)))
        for key in self._effect_order:
            callback, amount = self.effects[key]
            self.manager.notifications.append((callback, (amount,)))
        self.manager.flush()
