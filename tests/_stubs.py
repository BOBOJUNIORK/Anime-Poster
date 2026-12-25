"""
Remplace les paquets lourds (aiosqlite, pyrogram) par des coquilles minimales
pour que la LOGIQUE du bot se teste sans les installer ni toucher au réseau.
Sur une vraie machine avec les dépendances installées, ces coquilles ne sont
posées que si l'import réel échoue.
"""
import os
import sys
import types

os.environ.setdefault("VBOT_SKIP_DOTENV", "1")
for key, value in {"API_ID": "1", "API_HASH": "x", "BOT_TOKEN": "1:x", "OWNER_ID": "42"}.items():
    os.environ.setdefault(key, value)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

try:
    import aiosqlite  # noqa: F401
except ImportError:
    sys.modules["aiosqlite"] = types.ModuleType("aiosqlite")
    sys.modules["aiosqlite"].Connection = object

try:
    import pyrogram  # noqa: F401
except ImportError:
    pyro = types.ModuleType("pyrogram")
    errors = types.ModuleType("pyrogram.errors")

    class RPCError(Exception):
        ID = "RPC"

    class FloodWait(RPCError):
        def __init__(self, value=1):
            super().__init__("flood")
            self.value = value

    class MessageNotModified(RPCError):
        pass

    errors.RPCError, errors.FloodWait, errors.MessageNotModified = RPCError, FloodWait, MessageNotModified
    pyro.errors = errors
    sys.modules["pyrogram"], sys.modules["pyrogram.errors"] = pyro, errors
