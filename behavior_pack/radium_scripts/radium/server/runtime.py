# coding=utf-8
import mod.server.extraServerApi as serverApi
from radium_scripts.tooldelta.srv import CF, LEVEL_ID
from radium_scripts.tooldelta.events.server.command import CustomCommandTriggerServerEvent
from radium_scripts.tooldelta.events.server.world import (
    OnSimTickServerEvent, ChunkAcquireDiscardedServerEvent, ChunkLoadedServerEvent)
from radium_scripts.tooldelta.events.server.block import (
    BlockRemoveServerEvent, BlockNeighborChangedServerEvent, EntityPlaceBlockAfterServerEvent)

CAULDRON_SETTING = "radium:cauldron_interact"


def _horizontal_cluster(x, y, z):
    return ((x, y, z), (x - 1, y, z), (x + 1, y, z), (x, y, z - 1), (x, y, z + 1))


class RadiumServer(serverApi.GetServerSystemCls()):
    def __init__(self, namespace, name):
        super(RadiumServer, self).__init__(namespace, name)
        path = "radium_scripts.radium.server.component.TransferComponent"
        if not serverApi.RegisterComponent(namespace, "transfer", path):
            raise RuntimeError("radium: component registration failed")
        self.component = serverApi.CreateComponent(LEVEL_ID, namespace, "transfer")
        if self.component is None:
            raise RuntimeError("radium: component creation failed")

        self.settings = CF.CreateExtraData(LEVEL_ID)
        if self.settings.GetExtraData(CAULDRON_SETTING) == 1:
            self.component.vanilla.set_cauldron_interact(True)
        CustomCommandTriggerServerEvent.Listen(self, self._on_command)
        OnSimTickServerEvent.Listen(self, self._on_tick)
        BlockRemoveServerEvent.Listen(self, self._on_block_remove)
        EntityPlaceBlockAfterServerEvent.Listen(self, self._on_block_place)
        BlockNeighborChangedServerEvent.Listen(self, self._on_neighbor_changed)
        ChunkAcquireDiscardedServerEvent.Listen(self, self._on_chunk_discarded)
        ChunkLoadedServerEvent.Listen(self, self._on_chunk_loaded)

    def _save_cauldron_setting(self):
        enabled = self.component.vanilla.cauldron_interact
        if not self.settings.SetExtraData(CAULDRON_SETTING, int(enabled), True):
            raise RuntimeError("radium: could not save cauldron_interact")

    def _on_command(self, event):
        if event.get("command") != "radium" or self.component is None:
            return
        args = [arg.get("value") for arg in event["args"]]
        if args == ["version"]:
            version = ".".join(map(str, self.component.API_VERSION))
            event["return_msg_key"] = "radium API %s" % version
            return
        if (len(args) != 3 or args[0] != "feature" or args[1] not in ("enable", "disable")
                or args[2] != "cauldron_interact"):
            event["return_failed"] = True
            event["return_msg_key"] = "用法：/radium feature <enable|disable> cauldron_interact"
            return
        enabled = args[1] == "enable"
        vanilla = self.component.vanilla
        if enabled != vanilla.cauldron_interact:
            try:
                vanilla.set_cauldron_interact(enabled)
            except (ValueError, self.component.TransactionError) as exc:
                event["return_failed"] = True
                event["return_msg_key"] = "切换 cauldron_interact 失败：%s" % exc
                return
            self.component.manager.dirty[CAULDRON_SETTING] = self._save_cauldron_setting
        event["return_msg_key"] = "cauldron_interact 已启用" if enabled else "cauldron_interact 已禁用"

    def _on_tick(self, event):
        if self.component is not None:
            self.component.tick()

    def _on_block_remove(self, event):
        if self.component is None:
            return
        dim = event.get("dimension")
        x, y, z = event.get("x"), event.get("y"), event.get("z")
        if dim is not None and x is not None and y is not None and z is not None:
            self.component.invalidate_world_event(dim, _horizontal_cluster(x, y, z))
        else:
            self.component.invalidate()

    def _on_block_place(self, event):
        if self.component is None:
            return
        dim = event.get("dimensionId")
        x, y, z = event.get("x"), event.get("y"), event.get("z")
        if dim is not None and x is not None and y is not None and z is not None:
            self.component.invalidate_world_event(dim, _horizontal_cluster(x, y, z))
        else:
            self.component.invalidate()

    def _on_neighbor_changed(self, event):
        if self.component is None:
            return
        dim = event.get("dimensionId")
        nx = event.get("neighborPosX")
        ny = event.get("neighborPosY")
        nz = event.get("neighborPosZ")
        px, py, pz = event.get("posX"), event.get("posY"), event.get("posZ")
        if dim is not None and nx is not None and ny is not None and nz is not None:
            positions = _horizontal_cluster(nx, ny, nz)
            if px is not None and py is not None and pz is not None:
                positions = positions + ((px, py, pz),)
            self.component.invalidate_world_event(dim, positions)
        else:
            self.component.invalidate()

    def _on_chunk_discarded(self, event):
        if self.component is None:
            return
        dim = event.get("dimension")
        cx, cz = event.get("chunkPosX"), event.get("chunkPosZ")
        if dim is not None and cx is not None and cz is not None:
            self.component.invalidate_world_event(dim, chunk=(cx, cz))
        else:
            self.component.invalidate()

    def _on_chunk_loaded(self, event):
        if self.component is not None:
            self.component.invalidate_world_event()

    def _invalidate(self, event):
        if self.component is not None:
            self.component.invalidate()

    def Destroy(self):
        if self.component is not None:
            self.component.tick()
            self.component.invalidate()
            self.component.registry.providers.clear()
            self.component = None
