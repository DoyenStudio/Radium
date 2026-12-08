# coding=utf-8
import mod.server.extraServerApi as serverApi
from radium_scripts.tooldelta.srv import CF, LEVEL_ID
from radium_scripts.tooldelta.events.server.block import BlockRemoveServerEvent
from radium_scripts.radium.core.service import TransferService

ComponentBase = serverApi.GetComponentCls()


class TransferComponent(ComponentBase, TransferService):
    def __init__(self, entity_id):
        ComponentBase.__init__(self, entity_id)
        self._chunks = CF.CreateChunkSource(LEVEL_ID)
        self._blocks = CF.CreateBlockInfo(LEVEL_ID)
        TransferService.__init__(self, self._is_loaded, self._block_name)
        from radium_scripts.radium.vanilla.registry import VanillaRegistry
        self.vanilla = VanillaRegistry(self, CF, LEVEL_ID)

    def invalidate(self):
        def invalidate_now():
            self.vanilla.invalidate()
            self.registry.invalidate()
        self.manager.defer(invalidate_now)

    def invalidate_world_event(self, dimension=None, positions=None, chunk=None):
        def invalidate_now():
            if chunk is not None and dimension is not None:
                self.vanilla.invalidate_chunk(dimension, chunk[0], chunk[1])
            elif positions is not None and dimension is not None:
                self.vanilla.invalidate_positions(dimension, positions)
            self.registry.invalidate()
        self.manager.defer(invalidate_now)

    def _is_loaded(self, dimension, pos):
        return self._chunks.CheckChunkState(dimension, pos)

    def _block_name(self, dimension, pos):
        block = self._blocks.GetBlockNew(pos, dimension)
        return block.get("name") if block else None

    def register_provider(self, capability, block_id, provider):
        TransferService.register_provider(self, capability, block_id, provider)
        # Native removal events need explicit registration for custom blocks.
        BlockRemoveServerEvent.AddExtraBlocks((block_id,))
