# coding=utf-8
from ..core.transaction import TransactionError, RecoveryError
from .backend import Engine, ItemBackend, CauldronBackend, UnsupportedContainer
from .owner import NativeOwner
from .items import NativeItemHandler
from .cauldron import CauldronHandler
from . import rules


class VanillaRegistry(object):
    def __init__(self, service, factory, level_id):
        self.service = service
        self.engine = Engine(factory, level_id)
        self.owners = {}
        self._by_pos = {}
        self.blocked = set()
        self.reported = set()
        self.cauldron_interact = False
        for name in sorted(rules.ITEM_BLOCKS):
            service.register_provider(service.ITEM, name, self.item_provider)

    def set_cauldron_interact(self, enabled):
        service = self.service
        service.manager.assert_idle()
        if enabled == self.cauldron_interact:
            return
        if enabled:
            try:
                for name in sorted(rules.CAULDRONS):
                    service.register_provider(service.FLUID, name, self.fluid_provider)
            except Exception:
                # Undo only our registrations if either block ID is unavailable.
                for name in rules.CAULDRONS:
                    service.unregister_provider(service.FLUID, name, self.fluid_provider)
                raise
        else:
            for name in rules.CAULDRONS:
                service.unregister_provider(service.FLUID, name, self.fluid_provider)
            for key, owner in list(self.owners.items()):
                if key[0] == service.FLUID:
                    self._evict_owner(key, owner)
        self.cauldron_interact = enabled

    def _sync_quarantine(self):
        if not self.service.manager._quarantined_participants:
            return
        for cached in self.owners.values():
            if self.service.manager.is_quarantined(participant=cached):
                self.blocked.update((cached.backend.dimension, p)
                                    for p in cached.backend.positions)

    def _evict_owner(self, key, owner):
        if self.service.manager.is_quarantined(participant=owner):
            self.blocked.update((owner.backend.dimension, p)
                                for p in owner.backend.positions)
        owner.alive = False
        if self.owners.get(key) is owner:
            del self.owners[key]
        capability, dimension, positions = key
        for position in positions:
            if self._by_pos.get((capability, dimension, position)) is owner:
                del self._by_pos[(capability, dimension, position)]

    def _report_unsupported(self, dimension, pos, exc):
        key = (dimension, pos, str(exc))
        if key not in self.reported:
            self.reported.add(key)
            self.service.manager.report(
                "Vanilla port unavailable at %r: %s" % ((dimension, pos), exc))

    def invalidate(self):
        for owner in self.owners.values():
            if self.service.manager.is_quarantined(participant=owner):
                self.blocked.update((owner.backend.dimension, p) for p in owner.backend.positions)
            owner.alive = False
        self.owners.clear()
        self._by_pos.clear()

    def invalidate_positions(self, dimension, positions):
        if not self._by_pos:
            return
        for pos in positions:
            for capability in (self.service.ITEM, self.service.FLUID):
                owner = self._by_pos.get((capability, dimension, pos))
                if owner is not None:
                    self._evict_owner((capability, dimension, owner.backend.positions), owner)

    def invalidate_chunk(self, dimension, chunk_x, chunk_z):
        if not self.owners:
            return
        for key, owner in list(self.owners.items()):
            if key[1] == dimension and any((p[0] >> 4) == chunk_x and (p[2] >> 4) == chunk_z
                                           for p in key[2]):
                self._evict_owner(key, owner)

    def _owner(self, capability, dimension, pos):
        self.service.manager.assert_access()
        self._sync_quarantine()
        if (dimension, pos) in self.blocked:
            raise RecoveryError("Native container is quarantined; manual reconciliation required")
        cached = self._by_pos.get((capability, dimension, pos))
        if cached is not None:
            cached_key = (capability, dimension, cached.backend.positions)
            if self.service.manager.is_quarantined(participant=cached):
                self.blocked.update((dimension, p) for p in cached.backend.positions)
                raise RecoveryError("Native container is quarantined")
            if any((dimension, p) in self.blocked for p in cached.backend.positions):
                raise RecoveryError("A paired native container is quarantined")
            if cached.alive:
                try:
                    if capability == self.service.ITEM:
                        if cached.backend._identity() == cached.backend.identity:
                            cached.backend.validate_live_nbt()
                            return cached
                    else:
                        cached.backend.check()
                        return cached
                except UnsupportedContainer as exc:
                    self._report_unsupported(dimension, pos, exc)
                    return None
                except TransactionError:
                    pass
            self._evict_owner(cached_key, cached)
        cls = ItemBackend if capability == self.service.ITEM else CauldronBackend
        try:
            backend = cls(self.engine, dimension, pos)
            if any((dimension, p) in self.blocked for p in backend.positions):
                raise RecoveryError("A paired native container is quarantined")
            key = (capability, dimension, backend.positions)
            owner = self.owners.get(key)
            if owner is not None:
                if self.service.manager.is_quarantined(participant=owner):
                    self.blocked.update((dimension, p) for p in backend.positions)
                    raise RecoveryError("Native container is quarantined")
                old_identity = getattr(owner.backend, "identity", None)
                if old_identity == getattr(backend, "identity", None) and owner.alive:
                    for position in backend.positions:
                        self._by_pos[(capability, dimension, position)] = owner
                    return owner
                self._evict_owner(key, owner)
            size = backend.size if capability == self.service.ITEM else 1
            for previous_key, previous in list(self.owners.items()):
                if (previous.backend.dimension == dimension and
                        set(previous.backend.positions).intersection(backend.positions)):
                    self._evict_owner(previous_key, previous)
            owner = NativeOwner(self.service.manager, backend, size)
            self.owners[key] = owner
            for position in backend.positions:
                self._by_pos[(capability, dimension, position)] = owner
            return owner
        except UnsupportedContainer as exc:
            self._report_unsupported(dimension, pos, exc)
            return None

    def item_provider(self, dimension, pos, face):
        owner = self._owner(self.service.ITEM, dimension, pos)
        if owner is None:
            return None
        handler = owner.handlers.get(face)
        if handler is None:
            handler = NativeItemHandler(owner, face)
            owner.handlers[face] = handler
        return handler

    def fluid_provider(self, dimension, pos, face):
        owner = self._owner(self.service.FLUID, dimension, pos)
        if owner is None:
            return None
        handler = owner.handlers.get(None)
        if handler is None:
            handler = CauldronHandler(owner.cells[0], owner.valid)
            owner.handlers[None] = handler
        return handler
