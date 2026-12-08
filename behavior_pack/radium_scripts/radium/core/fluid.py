# coding=utf-8
from collections import OrderedDict
from .transaction import Cell, TransactionError
from .values import INFINITY, fluid_amount, integer_types, fluid_delta, exact_fluid_sum
from .resource import normalize_fluid


class FluidHandler(object):
    """Sparse slot IDs; amounts in mB. Storage cells hold (resource_id, amount)."""
    def __init__(self, cells, capacity, input_slots=None, output_slots=None,
                 accepts=None, valid=None):
        if not cells or any(isinstance(s, bool) or not isinstance(s, integer_types)
                            or s < 0 for s in cells):
            raise ValueError("Fluid handlers need nonempty, nonnegative integer slots")
        sorted_items = sorted(cells.items())
        cell_values = [cell for _, cell in sorted_items]
        if len(set(cell_values)) != len(cell_values):
            raise ValueError("Each fluid slot needs a distinct cell")
        manager = cell_values[0].manager
        if any(c.manager is not manager for c in cell_values):
            raise ValueError("All cells must belong to one manager")
        self._manager = manager
        self.cells = OrderedDict(sorted_items)
        self._slots = tuple(slot for slot, _ in sorted_items)
        self._storage_ids = frozenset(cell_values)
        self.capacity = capacity
        self.input_slots = self._slots if input_slots is None else tuple(input_slots)
        self.output_slots = self._slots if output_slots is None else tuple(output_slots)
        for slots in (self.input_slots, self.output_slots):
            if len(set(slots)) != len(slots) or any(s not in cells for s in slots):
                raise ValueError("Slot filters must name unique existing slots")
        self.accepts = accepts or (lambda slot, fluid: True)
        self.valid = valid or (lambda: True)
        self._valid_guard = lambda: self.valid()

    @property
    def manager(self):
        return self._manager

    @property
    def storage_ids(self):
        return self._storage_ids

    def _check(self, tx=None):
        self._manager.assert_access()
        if tx is not None:
            if tx.manager is not self._manager:
                raise TransactionError("Handler belongs to a different manager")
            tx.guard(self._valid_guard)
        elif not self.valid():
            raise TransactionError("Fluid handler is no longer available")

    def get_storage_ids(self, slots=None):
        self._check()
        if slots is None:
            return self._storage_ids
        return frozenset(self.cells[s] for s in slots)

    def get_slots(self):
        self._check()
        return self._slots

    def _read(self, slot, tx):
        self._check(tx)
        cell = self.cells[slot]
        return tx.read(cell) if tx is not None else cell.get()

    def get_resource(self, slot, tx=None):
        resource, amount = self._read(slot, tx)
        return resource if amount > 0 else None

    def get_amount(self, slot, tx=None):
        return self._read(slot, tx)[1]

    def get_capacity(self, slot, fluid_id=None):
        self._check()
        if fluid_id is not None and not self.is_valid(slot, fluid_id):
            return 0.0
        return self.capacity(slot)

    def is_valid(self, slot, fluid_id):
        self._check()
        fluid_id = normalize_fluid(fluid_id)
        return slot in self.input_slots and self.accepts(slot, fluid_id)

    def insert(self, fluid_id, amount, tx, slot=None):
        fluid_id = normalize_fluid(fluid_id)
        amount = fluid_amount(amount)
        total = 0.0
        self._check(tx)
        slots = self.input_slots if slot is None else (slot,)
        for index in slots:
            if index not in self.cells or not self.is_valid(index, fluid_id):
                continue
            current, stored = self._read(index, tx)
            if stored > 0 and current != fluid_id:
                continue
            capacity = self.capacity(index)
            if capacity != INFINITY:
                capacity = fluid_amount(capacity)
            tx.guard(lambda i=index, cap=capacity:
                     self.capacity(i) == cap and self.is_valid(i, fluid_id))
            if capacity == INFINITY:
                if current is None and amount > total:
                    # Explicit creative supply: first insertion configures its type.
                    tx.write(self.cells[index], (fluid_id, INFINITY))
                    return amount
                continue
            stored = fluid_amount(stored)
            requested = min(amount - total, max(0.0, capacity - stored))
            final, moved = fluid_delta(stored, requested, True, capacity)
            combined = exact_fluid_sum(total, moved)
            if combined is None or combined > amount:
                continue
            if moved > 0:
                tx.write(self.cells[index], (fluid_id, final))
                total = combined
            if total == amount:
                break
        return total

    def extract(self, fluid_id, amount, tx, slot=None):
        fluid_id = normalize_fluid(fluid_id)
        amount = fluid_amount(amount)
        total = 0.0
        self._check(tx)
        slots = self.output_slots if slot is None else (slot,)
        for index in slots:
            if index not in self.cells or index not in self.output_slots:
                continue
            current, stored = self._read(index, tx)
            if current != fluid_id or stored <= 0:
                continue
            tx.guard(lambda i=index: i in self.output_slots)
            if stored == INFINITY:
                return amount
            stored = fluid_amount(stored)
            rest, moved = fluid_delta(stored, min(stored, amount - total), False)
            combined = exact_fluid_sum(total, moved)
            if combined is None or combined > amount:
                continue
            if moved > 0:
                tx.write(self.cells[index], (None, 0.0) if rest <= 0
                         else (current, rest))
                total = combined
            if total == amount:
                break
        return total


class FluidStorage(FluidHandler):
    def __init__(self, manager, capacities, persist=None, changed=None, owner=None):
        self.limits = {}
        for slot, capacity in capacities.items():
            self.limits[slot] = (INFINITY if capacity == INFINITY
                                 else fluid_amount(capacity))
        cells = dict((slot, Cell(manager, (None, 0.0), persist=persist,
                                changed=changed, owner=self if owner is None else owner)) for slot in self.limits)
        super(FluidStorage, self).__init__(cells, lambda slot: self.limits[slot])
