r"""
Evennia settings file.

The available options are found in the default settings file found
here:

https://www.evennia.com/docs/latest/Setup/Settings-Default.html

Remember:

Don't copy more from the default file than you actually intend to
change; this will make sure that you don't overload upstream updates
unnecessarily.

When changing a setting requiring a file system path (like
path/to/actual/file.py), use GAME_DIR and EVENNIA_DIR to reference
your game folder and the Evennia library folders respectively. Python
paths (path.to.module) should be given relative to the game's root
folder (typeclasses.foo) whereas paths within the Evennia library
needs to be given explicitly (evennia.foo).

If you want to share your game dir, including its settings, you can
put secret game- or server-specific settings in secret_settings.py.

"""

# Use the defaults from Evennia unless explicitly overridden
from evennia.settings_default import *

######################################################################
# Evennia base server config
######################################################################

# This is the name of your game. Make it catchy!
SERVERNAME = "testgame"

# mudderd test target: local only, telnet + GMCP, no web.
TELNET_PORTS = [4100]
import os as _os

# Inside a container, 0.0.0.0 is needed for a published port; the host side stays on 127.0.0.1.
TELNET_INTERFACES = [_os.environ.get("MUD_TELNET_BIND", "127.0.0.1")]
TELNET_OOB_ENABLED = True
WEBSERVER_ENABLED = False
WEBSOCKET_CLIENT_ENABLED = False
AMP_PORT = 4106
AMP_INTERFACE = "127.0.0.1"
IDLE_TIMEOUT = -1
MULTISESSION_MODE = 1
AUTO_CREATE_CHARACTER_WITH_ACCOUNT = True
AUTO_PUPPET_ON_LOGIN = True


######################################################################
# Settings given in secret_settings.py override those in this file.
######################################################################
try:
    from server.conf.secret_settings import *
except ImportError:
    print("secret_settings.py file not found or failed to import.")
